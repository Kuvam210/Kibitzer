"""Groq free-tier coach with a local rate ledger and a validated answer cache."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Callable
from threading import Lock
from typing import Any

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from chess_tracker.coach import CoachPrompt, ProviderUnavailable, default_facts, validate_proposal
from chess_tracker.coach_chat import (
    INSTRUCTIONS,
    MAX_OUTPUT_TOKENS,
    messages,
    post_chat,
    serialize_prompt,
)
from chess_tracker.config import Settings
from chess_tracker.models import GroqAnswer, GroqRequest

logger = logging.getLogger(__name__)
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
MINUTE_MS = 60_000
DAY_MS = 24 * 60 * MINUTE_MS
_SERIAL_REQUESTS = Lock()


class GroqState:
    """Share request reservations and accepted responses across local invocations."""

    def __init__(
        self,
        engine: Engine,
        settings: Settings,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        if engine.dialect.name != "sqlite":
            raise ValueError("Groq coach requires the local SQLite rate ledger")
        self.engine, self.settings = engine, settings
        self.clock, self.sleep = clock, sleep

    def reserve(self, tokens: int) -> int:
        if tokens > min(self.settings.groq_tokens_per_minute, self.settings.groq_tokens_per_day):
            raise ProviderUnavailable("This prompt exceeds the local Groq token cap")
        while True:
            now = int(self.clock() * 1000)
            with Session(self.engine) as session:
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                rows = list(
                    session.scalars(
                        select(GroqRequest)
                        .where(
                            or_(
                                GroqRequest.requested_ms > now - DAY_MS,
                                GroqRequest.cooldown_until_ms > now,
                            )
                        )
                        .order_by(GroqRequest.requested_ms)
                    )
                )
                day = [row for row in rows if row.requested_ms > now - DAY_MS]
                if (
                    len(day) >= self.settings.groq_requests_per_day
                    or sum(row.tokens for row in day) + tokens > self.settings.groq_tokens_per_day
                ):
                    raise ProviderUnavailable("Local Groq daily cap reached; resume later")
                minute = [row for row in day if row.requested_ms > now - MINUTE_MS]
                wait_until = max((row.cooldown_until_ms for row in rows), default=0)
                minute_tokens = sum(row.tokens for row in minute)
                for index, row in enumerate(minute):
                    if (
                        len(minute) - index < self.settings.groq_requests_per_minute
                        and minute_tokens + tokens <= self.settings.groq_tokens_per_minute
                    ):
                        break
                    wait_until = max(wait_until, row.requested_ms + MINUTE_MS)
                    minute_tokens -= row.tokens
                if wait_until <= now:
                    reservation = GroqRequest(requested_ms=now, tokens=tokens)
                    session.add(reservation)
                    session.flush()
                    request_id = reservation.id
                    session.commit()
                    return request_id
            wait = (wait_until - now) / 1000
            if wait > 60:
                raise ProviderUnavailable("Groq cooldown exceeds one minute; resume later")
            logger.info("coach_groq_throttled wait_seconds=%.3f", wait)
            self.sleep(wait)

    def settle(self, request_id: int, *, tokens: int | None = None, cooldown: float = 0) -> None:
        values = {}
        if tokens is not None:
            values["tokens"] = tokens
        if cooldown:
            values["cooldown_until_ms"] = math.ceil((self.clock() + cooldown) * 1000)
        if values:
            with self.engine.begin() as connection:
                connection.execute(
                    update(GroqRequest).where(GroqRequest.id == request_id).values(values)
                )

    def cached(self, key: str) -> str | None:
        with self.engine.connect() as connection:
            return connection.scalar(select(GroqAnswer.proposal).where(GroqAnswer.cache_key == key))

    def cache(self, key: str, raw: str) -> None:
        with self.engine.begin() as connection:
            statement = insert(GroqAnswer).values(cache_key=key, proposal=raw)
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[GroqAnswer.cache_key], set_={"proposal": raw}
                )
            )


class GroqCoachProvider:
    name = "groq"

    def __init__(
        self,
        api_key: str,
        model: str,
        state: GroqState,
        *,
        client: httpx.Client | None,
        max_429_retries: int,
    ) -> None:
        if not model.strip() or max_429_retries < 0:
            raise ValueError("Groq requires a model and a nonnegative retry limit")
        self._api_key, self.model, self._state = api_key, model.strip(), state
        self._client, self._max_429_retries = client, max_429_retries
        self.http_requests = 0
        self.rate_limit_retries = 0

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        engine: Engine,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        max_429_retries: int = 2,
    ) -> GroqCoachProvider:
        key = settings.llm_api_key.get_secret_value().strip() if settings.llm_api_key else ""
        if not key:
            raise ValueError("Set LLM_API_KEY to your Groq key in .env")
        state = GroqState(engine, settings, clock, sleep)
        return cls(key, settings.llm_model, state, client=client, max_429_retries=max_429_retries)

    def complete(self, prompt: CoachPrompt, *, retry: bool) -> str:
        data = serialize_prompt(prompt)
        key = hashlib.sha256(
            "\0".join(("groq-chat-v1", self.model, INSTRUCTIONS, data)).encode()
        ).hexdigest()
        try:
            with _SERIAL_REQUESTS:
                cached = self._state.cached(key)
                if cached is not None and _accepted(prompt, cached):
                    logger.info("coach_groq_cache_hit")
                    return cached
                raw = self._complete_live(prompt, data, retry=retry)
                if _accepted(prompt, raw):
                    self._state.cache(key, raw)
                return raw
        except ProviderUnavailable as error:
            logger.warning("coach_groq_unavailable reason=%s", error)
            raise
        except (
            SQLAlchemyError,
            httpx.HTTPError,
            AttributeError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
        ) as error:
            status = (
                error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            )
            logger.warning("coach_groq_failed type=%s status=%s", type(error).__name__, status)
            raise ProviderUnavailable("Groq coach response unavailable") from error

    def _complete_live(self, prompt: CoachPrompt, data: str, *, retry: bool) -> str:
        example = None
        if retry:
            example = json.dumps(
                {"facts": [fact.id for fact in default_facts(prompt)], "definitions": []}
            )
        chat = messages(data, retry=retry, example=example)
        # UTF-8 bytes plus framing and full output are conservative before usage is known.
        tokens = sum(len(message["content"].encode()) for message in chat) + 512 + MAX_OUTPUT_TOKENS
        body: dict[str, Any] = {
            "model": self.model,
            "messages": chat,
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            "response_format": {"type": "json_object"},
        }
        if self.model.startswith("openai/gpt-oss-"):
            body["reasoning_effort"] = "low"
        for attempt in range(self._max_429_retries + 1):
            request_id = self._state.reserve(tokens)
            self.http_requests += 1
            self.rate_limit_retries += int(attempt > 0)
            response = post_chat(self._client, ENDPOINT, self._api_key, body)
            if response.status_code == 429:
                delay = _retry_delay(response.headers.get("retry-after"), attempt)
                self._state.settle(request_id, cooldown=delay)
                logger.warning("coach_groq_rate_limited retry_after_seconds=%.3f", delay)
                continue
            if response.status_code == 400 and _rejected_json(response):
                # Groq can reject generated JSON before returning a completion. Treat that
                # as malformed model output so the coach applies its usual single retry.
                logger.warning("coach_groq_json_rejected")
                return ""
            response.raise_for_status()
            payload = response.json()
            if payload["model"] != self.model:
                raise ProviderUnavailable("Groq returned a different model")
            used = (payload.get("usage") or {}).get("total_tokens")
            if type(used) is int and used > 0:
                self._state.settle(request_id, tokens=used)
                logger.info("coach_groq_usage model=%s total_tokens=%d", self.model, used)
            raw = payload["choices"][0]["message"]["content"]
            return raw if isinstance(raw, str) else ""
        raise ProviderUnavailable("Groq rate limit persists; resume later")


def _retry_delay(value: str | None, attempt: int) -> float:
    if value is not None:
        try:
            seconds = float(value)
        except ValueError:
            pass
        else:
            if math.isfinite(seconds) and seconds >= 0:
                return max(1.0, seconds)
    return float(min(2 ** (attempt + 1), 30))


def _rejected_json(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    error = body.get("error") if isinstance(body, dict) else None
    return isinstance(error, dict) and error.get("code") in {
        "json_validate_failed",
        "json_validation_failed",
    }


def _accepted(prompt: CoachPrompt, raw: str) -> bool:
    try:
        validate_proposal(prompt, raw)
    except ValueError:
        return False
    return True
