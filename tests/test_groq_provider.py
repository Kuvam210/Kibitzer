import json
from collections import Counter
from pathlib import Path

import httpx
from pydantic import SecretStr
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from chess_tracker.coach import Coach, build_prompt
from chess_tracker.config import Settings
from chess_tracker.groq_provider import GroqCoachProvider
from chess_tracker.models import Base, GroqRequest
from test_coach import fork_position, profile

GOOD = '{"facts":["p1-eval","p1-best","p1-reply","p1-fork"],"definitions":[]}'


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def settings(**overrides: object) -> Settings:
    return Settings.model_validate(
        {"llm_provider": "groq", "llm_api_key": SecretStr("fake-fixture"), **overrides}
    )


def response(*, raw: str = GOOD, model: str = "openai/gpt-oss-20b") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"content": raw}}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 70, "total_tokens": 470},
        },
    )


def test_free_groq_uses_configured_model_and_reuses_only_valid_answers(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    bodies = []
    model = "qwen/qwen3.8-27b"

    def reply(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == model and "store" not in body
        bodies.append(body)
        return response(model=model)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        configured = settings(llm_model=model, llm_daily_budget_usd=0)
        prompt = build_prompt(profile(), [fork_position()])
        no_notes = build_prompt(profile(), [fork_position()], include_notes=False)
        first = GroqCoachProvider.from_settings(configured, engine, client=client)
        assert Coach(first).explain(prompt).model == model
        restarted = GroqCoachProvider.from_settings(configured, engine, client=client)
        result = Coach(restarted).explain(prompt)
        assert result.provider == "groq" and result.model == model
        assert len(bodies) == 1
        assert Coach(restarted).explain(no_notes).provider == "groq"
        assert len(bodies) == 2
        assert len(json.loads(bodies[0]["messages"][1]["content"])["notes"]) > 0
        assert json.loads(bodies[1]["messages"][1]["content"])["notes"] == []
    engine.dispose()


def test_429_honors_retry_after_and_daily_cap_survives_restart(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    clock = Clock()
    calls: Counter[str] = Counter()

    def reply(_: httpx.Request) -> httpx.Response:
        calls["http"] += 1
        return (
            httpx.Response(429, headers={"Retry-After": "3"}) if calls["http"] == 1 else response()
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        configured = settings(groq_requests_per_day=2)
        provider = GroqCoachProvider.from_settings(
            configured,
            engine,
            client=client,
            clock=clock.time,
            sleep=clock.sleep,
        )
        assert (
            Coach(provider).explain(build_prompt(profile(), [fork_position()])).provider == "groq"
        )
        assert clock.sleeps == [3]
        new_provider = GroqCoachProvider.from_settings(
            configured,
            engine,
            client=client,
            clock=clock.time,
            sleep=clock.sleep,
        )
        other_arm = build_prompt(profile(), [fork_position()], include_notes=False)
        assert Coach(new_provider).explain(other_arm).provider == "template"
    assert calls["http"] == 2
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(GroqRequest)) == 2
    engine.dispose()


def test_token_window_throttles_and_wrong_model_cannot_be_cached(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    time = Clock()
    replies = iter((response(), response(model="a-different-model"), response()))
    with httpx.Client(transport=httpx.MockTransport(lambda _: next(replies))) as client:
        provider = GroqCoachProvider.from_settings(
            settings(groq_tokens_per_minute=8000),
            engine,
            client=client,
            clock=time.time,
            sleep=time.sleep,
        )
        prompt = build_prompt(profile(), [fork_position()])
        no_notes = build_prompt(profile(), [fork_position()], include_notes=False)
        assert Coach(provider).explain(prompt).provider == "groq"
        with Session(engine) as session:
            # Simulate earlier use in the same minute from another local process.
            session.add(GroqRequest(requested_ms=int(time.now * 1000), tokens=7000))
            session.commit()
        assert Coach(provider).explain(no_notes).provider == "template"
        assert time.sleeps == [60]
        assert Coach(provider).explain(no_notes).provider == "groq"
    engine.dispose()


def test_guard_retries_bad_groq_output_and_only_caches_accepted_response(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    time = Clock()
    replies = iter((response(raw='{"facts":["invented-move"],"definitions":[]}'), response()))
    with httpx.Client(transport=httpx.MockTransport(lambda _: next(replies))) as client:
        provider = GroqCoachProvider.from_settings(
            settings(),
            engine,
            client=client,
            clock=time.time,
            sleep=time.sleep,
        )
        prompt = build_prompt(profile(), [fork_position()])
        result = Coach(provider).explain(prompt)
        assert result.guard_rejections == 1 and result.provider == "groq"
        assert Coach(provider).explain(prompt).guard_rejections == 0
    engine.dispose()


def test_groq_json_mode_rejection_uses_the_claim_guard_retry(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    replies = iter(
        (
            httpx.Response(400, json={"error": {"code": "json_validate_failed"}}),
            response(),
        )
    )
    with httpx.Client(transport=httpx.MockTransport(lambda _: next(replies))) as client:
        provider = GroqCoachProvider.from_settings(settings(), engine, client=client)
        result = Coach(provider).explain(build_prompt(profile(), [fork_position()]))
        assert result.provider == "groq" and result.guard_rejections == 1
        assert provider.http_requests == 2 and provider.rate_limit_retries == 0
    engine.dispose()


def test_guard_retry_supplies_a_complete_proposal_for_the_same_position(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{(tmp_path / 'groq.db').as_posix()}")
    Base.metadata.create_all(engine)
    system_messages: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        instructions = json.loads(request.content)["messages"][0]["content"]
        system_messages.append(instructions)
        if len(system_messages) == 1:
            return response(raw='{"facts":["p1-eval"],"definitions":[]}')
        assert "Complete valid example" in instructions
        assert all(f'"p1-{kind}"' in instructions for kind in ("eval", "best", "reply", "fork"))
        return response()

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        provider = GroqCoachProvider.from_settings(settings(), engine, client=client)
        result = Coach(provider).explain(build_prompt(profile(), [fork_position()]))
        assert result.provider == "groq" and result.guard_rejections == 1
    assert "Complete valid example" not in system_messages[0]
    engine.dispose()
