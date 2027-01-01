"""Optional paid coach provider and a persistent local spending cap."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from chess_tracker.coach import CoachPrompt, ProviderUnavailable
from chess_tracker.config import Settings

logger = logging.getLogger(__name__)
MODEL = "gpt-5.6-luna"
ENDPOINT = "https://api.openai.com/v1/chat/completions"
MAX_OUTPUT_TOKENS = 512
INSTRUCTIONS = (
    'Return JSON only: {"facts":["evidence ID"],"definitions":["note tag"]}. '
    "Select up to eight supplied facts and order them as a helpful chess explanation. "
    "Always include the first fact. Choose the scores and lines relevant to the move or "
    "turning points in a summary. Include up to three supplied definitions only when a "
    "selected fact has that motif. Use only the supplied IDs and no extra text or keys."
)


class UsageLedger:
    def __init__(
        self, engine: Engine, cap_microusd: int, *, clock: Callable[[], datetime] | None = None
    ) -> None:
        self.engine = engine
        self.cap = cap_microusd
        self.clock = clock or (lambda: datetime.now(UTC))

    def reserve(self, cost_microusd: int) -> bool:
        if cost_microusd < 1 or cost_microusd > self.cap:
            return False
        day = self.clock().astimezone(UTC).date().isoformat()
        if self.engine.dialect.name != "sqlite":
            raise ProviderUnavailable("Paid coach usage requires the local SQLite ledger")
        try:
            with self.engine.begin() as connection:
                # A single SQLite write checks and increments daily usage atomically.
                result = connection.execute(
                    text(
                        "INSERT INTO coach_usage (request_day, reserved_microusd) "
                        "SELECT :day, :cost WHERE :cost + "
                        "(SELECT COALESCE(SUM(reserved_microusd), 0) FROM coach_usage "
                        "WHERE request_day = :day) <= :cap"
                    ),
                    {"day": day, "cost": cost_microusd, "cap": self.cap},
                )
                reserved = result.rowcount == 1
        except SQLAlchemyError as error:
            raise ProviderUnavailable("Coach usage ledger unavailable; run migrations") from error
        if reserved:
            logger.info("coach_usage_reserved day=%s microusd=%d", day, cost_microusd)
        return reserved


class OpenAICoachProvider:
    name = "openai"

    def __init__(
        self, api_key: str, ledger: UsageLedger, *, client: httpx.Client | None = None
    ) -> None:
        self.api_key = api_key
        self.ledger = ledger
        self.client = client

    @classmethod
    def from_settings(cls, settings: Settings, engine: Engine) -> OpenAICoachProvider:
        key = settings.llm_api_key.get_secret_value().strip() if settings.llm_api_key else ""
        cap = int(settings.llm_daily_budget_usd * 1_000_000)
        if not key or cap < 1:
            raise ValueError("Set LLM_API_KEY and a positive LLM_DAILY_BUDGET_USD in .env")
        return cls(key, UsageLedger(engine, cap))

    def complete(self, prompt: CoachPrompt, *, retry: bool) -> str:
        instructions = INSTRUCTIONS
        if retry:
            instructions += (
                " The previous answer was rejected. Check every ID against this request."
            )
        data = json.dumps(asdict(prompt), separators=(",", ":"))
        # Count input bytes as an upper estimate for text tokens, plus request framing.
        # Reserve $0.25/M input (covers cache writes) and $1.20/M output, rounded up.
        input_bound = len(instructions.encode()) + len(data.encode()) + 512
        cost = (input_bound * 25 + MAX_OUTPUT_TOKENS * 120 + 99) // 100
        if not self.ledger.reserve(cost):
            logger.warning("coach_budget_exhausted provider=%s", self.name)
            raise ProviderUnavailable("Daily coach budget reached")
        body = {
            "model": MODEL,
            "store": False,
            "reasoning_effort": "none",
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": data},
            ],
        }
        try:
            headers = {"Authorization": f"Bearer {self.api_key}"}
            if self.client is None:
                with httpx.Client(timeout=20, trust_env=False) as client:
                    response = client.post(ENDPOINT, headers=headers, json=body)
            else:
                response = self.client.post(ENDPOINT, headers=headers, json=body)
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
            output = payload["choices"][0]["message"]["content"]
            usage = payload.get("usage") or {}
            logger.info(
                "coach_openai_usage input_tokens=%s output_tokens=%s",
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
            )
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
        ) as error:
            logger.warning("coach_openai_failed error_type=%s", type(error).__name__)
            raise ProviderUnavailable("Paid coach response unavailable") from error
        # An empty, refused, or malformed response goes through the same output guard.
        return output if isinstance(output, str) else ""
