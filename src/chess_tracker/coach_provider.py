"""Optional paid coach provider and a persistent local spending cap."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from chess_tracker.coach import CoachPrompt, CoachProvider, MockCoachProvider, ProviderUnavailable
from chess_tracker.coach_chat import MAX_OUTPUT_TOKENS, messages, post_chat, serialize_prompt
from chess_tracker.config import Settings
from chess_tracker.groq_provider import GroqCoachProvider

logger = logging.getLogger(__name__)
MODEL = "gpt-5.6-luna"
ENDPOINT = "https://api.openai.com/v1/chat/completions"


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
    model = MODEL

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
        chat = messages(serialize_prompt(prompt), retry=retry)
        # Count input bytes as an upper estimate for text tokens, plus request framing.
        # Reserve $0.25/M input (covers cache writes) and $1.20/M output, rounded up.
        input_bound = sum(len(message["content"].encode()) for message in chat) + 512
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
            "messages": chat,
        }
        try:
            response = post_chat(self.client, ENDPOINT, self.api_key, body)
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


def coach_provider(settings: Settings, engine: Engine) -> CoachProvider:
    """Build the provider selected by the local configuration."""
    if settings.llm_provider == "groq":
        return GroqCoachProvider.from_settings(settings, engine)
    if settings.llm_provider == "openai":
        return OpenAICoachProvider.from_settings(settings, engine)
    return MockCoachProvider()
