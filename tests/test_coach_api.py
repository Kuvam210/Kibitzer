import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.orm import Session

from chess_tracker import analytics_api, coach_api
from chess_tracker.app import app, create_app
from chess_tracker.coach import Coach, MockCoachProvider, build_prompt
from chess_tracker.coach_eval import generate_review
from chess_tracker.coach_provider import OpenAICoachProvider, UsageLedger
from chess_tracker.config import Settings
from chess_tracker.groq_provider import GroqCoachProvider
from chess_tracker.models import CoachUsage, Game
from test_coach import fork_position, profile


@pytest.fixture
def coach_db(tmp_path: Path) -> tuple[str, int]:
    url = f"sqlite:///{(tmp_path / 'coach.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    with Session(engine) as session:
        game = Game(
            platform="fixture",
            external_id="one",
            username="learner",
            raw_pgn="unused",
            result="1-0",
            user_color="white",
            white="learner",
            black="opponent",
            moves_san=[],
            clocks_seconds=[],
        )
        game_analysis = profile()
        move = fork_position()
        other_side = fork_position()
        other_side.ply = 2
        game.analyses.append(game_analysis)
        game_analysis.moves.extend((move, other_side))
        session.add(game)
        session.flush()
        game_id = game.id
        session.commit()
    engine.dispose()
    return url, game_id


def test_mock_move_and_summary_endpoints(
    coach_db: tuple[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, game_id = coach_db
    settings = Settings(database_url=url, llm_provider="mock")
    monkeypatch.setattr(analytics_api, "get_settings", lambda: settings)
    monkeypatch.setattr(coach_api, "get_settings", lambda: settings)
    path = f"/api/coach/games/{game_id}"
    with TestClient(app) as client:
        position = client.post(f"{path}/moves/1", params={"include_notes": "false"})
        assert position.status_code == 200, position.text
        assert position.json()["provider"] == "mock"
        assert position.json()["depth"] == 20
        assert position.json()["evidence"][0]["moves"] == ["e1e2"]
        assert position.json()["definitions"] == []
        assert "Nc7+" in position.json()["explanation"]
        summary = client.post(f"{path}/summary")
        assert summary.status_code == 200, summary.text
        assert "reviewed 1 move for the selected side" in summary.json()["explanation"]
        assert client.post(f"{path}/moves/99").status_code == 404
        assert client.post(f"{path}/summary", params={"depth": 20}).status_code == 422
    with TestClient(create_app(demo_mode=True)) as client:
        assert client.post(f"{path}/summary").status_code == 404


def test_budget_persists_on_restart_and_times_out_safely(coach_db: tuple[str, int]) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    calls: list[httpx.Request] = []
    now = datetime(2027, 1, 1, tzinfo=UTC)

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        ledger = UsageLedger(engine, 1_600, clock=lambda: now)
        provider = OpenAICoachProvider("fixture-key", ledger, client=client)
        prompt = build_prompt(profile(), [fork_position()], include_notes=False)
        assert Coach(provider).explain(prompt).provider == "template"
        restarted = UsageLedger(engine, 1_600, clock=lambda: now)
        assert (
            Coach(OpenAICoachProvider("fixture-key", restarted, client=client))
            .explain(prompt)
            .provider
            == "template"
        )
    assert len(calls) == 1
    assert b"eval_before_cp" in calls[0].content
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(CoachUsage)) == 1
    engine.dispose()


def test_usage_migration_can_be_downgraded(coach_db: tuple[str, int]) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    provider_tables = {"coach_usage", "coach_groq_requests", "coach_groq_answers"}
    assert provider_tables.issubset(inspect(engine).get_table_names())
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.downgrade(cfg, "0005_analysis_v2")
    assert provider_tables.isdisjoint(inspect(engine).get_table_names())
    assert "games" in inspect(engine).get_table_names()
    engine.dispose()


def test_concurrent_paid_requests_share_the_same_daily_cap(coach_db: tuple[str, int]) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    now = datetime(2027, 1, 1, tzinfo=UTC)
    ledger = UsageLedger(engine, 1000, clock=lambda: now)
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(ledger.reserve, [500] * 4)) == 2
    assert not ledger.reserve(1)
    tomorrow = datetime(2027, 1, 2, tzinfo=UTC)
    assert UsageLedger(engine, 1000, clock=lambda: tomorrow).reserve(1000)
    engine.dispose()


def test_review_pairs_the_same_tune_position_and_leaves_human_fields_blank(
    coach_db: tuple[str, int], tmp_path: Path
) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    input_sheet, output = tmp_path / "tune.csv", tmp_path / "review.csv"
    with input_sheet.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("split", "fen"))
        writer.writerow(("heldout", fork_position().fen))
    with Session(engine) as session:
        with pytest.raises(ValueError, match="only 0 usable"):
            generate_review(session, input_sheet, output, limit=1, engine_version="19", depth=20)
        assert not output.exists()
        with input_sheet.open("a", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow(("tune", fork_position().fen))
        assert (
            generate_review(session, input_sheet, output, limit=1, engine_version="19", depth=20)
            == 1
        )
    with output.open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["errors_a"] == row["errors_b"] == row["preferred"] == row["notes"] == ""
    assert "Nc7+" in row["answer_a"] and "Nc7+" in row["answer_b"]
    assert sorted("CC BY-SA" in row[column] for column in ("answer_a", "answer_b")) == [False, True]
    assert output.with_suffix(".key.csv").exists()
    engine.dispose()


def test_paid_review_rejects_mock_and_does_not_publish_a_partial_template_sheet(
    coach_db: tuple[str, int], tmp_path: Path
) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    tune, output = tmp_path / "tune.csv", tmp_path / "paid.csv"
    with tune.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("split", "fen"))
        writer.writerow(("tune", fork_position().fen))
    with Session(engine) as session:
        with pytest.raises(ValueError, match="requires OpenAI"):
            generate_review(
                session, tune, output, limit=1, engine_version="19", depth=20, require_paid=True
            )
        # The first paid answer succeeds. The other arm hits the guard twice.
        scripted = MockCoachProvider(
            [
                '{"facts":["p1-eval","p1-best","p1-reply","p1-fork"],"definitions":[]}',
                '{"facts":["unknown"]}',
                "{}",
            ]
        )
        scripted.name = "openai"
        scripted.model = "gpt-5.6-luna"
        with pytest.raises(ValueError, match="answer from OpenAI"):
            generate_review(
                session,
                tune,
                output,
                limit=1,
                engine_version="19",
                depth=20,
                provider=scripted,
                require_paid=True,
            )
        assert len(scripted.requests) == 3
    assert not output.exists()
    assert not output.with_suffix(".key.csv").exists()
    engine.dispose()


def test_groq_review_resumes_a_pair_without_requerying_its_first_answer(
    coach_db: tuple[str, int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    tune, output = tmp_path / "tune.csv", tmp_path / "groq.csv"
    with tune.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("split", "fen"))
        writer.writerow(("tune", fork_position().fen))
    identity = "openai/gpt-oss-20b"
    valid = {
        "model": identity,
        "choices": [
            {
                "message": {
                    "content": '{"facts":["p1-eval","p1-best","p1-reply","p1-fork"],'
                    '"definitions":[]}'
                }
            }
        ],
    }
    replies = iter(
        (httpx.Response(200, json=valid), httpx.Response(503), httpx.Response(200, json=valid))
    )
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return next(replies)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client, Session(engine) as session:
        config = Settings.model_validate({"llm_provider": "groq", "llm_api_key": "fixture-key"})

        def run(provider_settings: Settings) -> int:
            return generate_review(
                session,
                tune,
                output,
                engine_version="19",
                depth=20,
                limit=1,
                provider=GroqCoachProvider.from_settings(provider_settings, engine, client=client),
                require_live=True,
            )

        with pytest.raises(ValueError, match="valid answer from Groq"):
            run(config)
        assert not output.exists() and not output.with_suffix(".key.csv").exists()
        changed = config.model_copy(update={"llm_model": "qwen/qwen3.8-27b"})
        with pytest.raises(ValueError, match="different model or sample"):
            run(changed)
        assert run(config) == 1
    assert len(calls) == 3
    with output.with_suffix(".key.csv").open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert {row["variant_a"], row["variant_b"]} == {"with_notes", "without_notes"}
    assert row["provider_a"] == row["provider_b"] == "groq"
    assert row["model_a"] == row["model_b"] == identity
    assert "1 fallback in 3 answer attempts" in capsys.readouterr().out
    engine.dispose()
