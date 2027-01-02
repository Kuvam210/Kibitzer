import csv
import json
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
from chess_tracker.coach_verification import VerifiedEvidence
from chess_tracker.config import Settings
from chess_tracker.groq_provider import GroqCoachProvider
from chess_tracker.models import CoachUsage, Game, GameAnalysis, MoveAnalysis, MoveVerification
from chess_tracker.move_verification import POLICY_VERSION
from test_coach import fork_position, profile
from test_groq_provider import Clock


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


def test_coach_excludes_unstable_moves_and_shows_the_count(
    coach_db: tuple[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, game_id = coach_db
    database = create_engine(url)
    with Session(database) as session:
        game = session.get(Game, game_id)
        assert game is not None
        analysis = game.analyses[0]
        for move in analysis.moves:
            session.add(
                MoveVerification(
                    move_id=move.id,
                    policy_version=POLICY_VERSION,
                    status="unstable",
                    reason="below_threshold",
                    engine_name=analysis.engine_name,
                    engine_version=analysis.engine_version,
                    hash_mb=32,
                    threads=1,
                    preferred_uci="d5c7",
                    played_uci=move.uci,
                    checks=[
                        {
                            "depth": 22,
                            "preferred_cp": 70,
                            "played_cp": 60,
                            "preferred_mate": None,
                            "played_mate": None,
                        },
                    ],
                )
            )
        second = fork_position()
        second.ply = 3
        analysis.moves.append(second)
        session.commit()
    database.dispose()
    settings = Settings(database_url=url, llm_provider="mock")
    provider = MockCoachProvider()
    monkeypatch.setattr(analytics_api, "get_settings", lambda: settings)
    monkeypatch.setattr(coach_api, "get_settings", lambda: settings)
    monkeypatch.setattr(coach_api, "coach_provider", lambda settings, bind: provider)
    path = f"/api/coach/games/{game_id}"
    with TestClient(app) as client:
        blocked = client.post(f"{path}/moves/1")
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["excluded_unstable_moves"] == 1
        assert not provider.requests

        summary = client.post(f"{path}/summary").json()
        assert summary["excluded_unstable_moves"] == 1
        assert "Excluded 1 unstable move." in summary["explanation"]
        assert [p.ply for p in provider.requests[-1].positions] == [3]

        opt_in = client.post(f"{path}/moves/1", params={"include_unstable": True}).json()
        assert opt_in["excluded_unstable_moves"] == 0
        assert "evaluation is unstable" in opt_in["explanation"]
        assert "+0.70" in opt_in["explanation"] and "+0.60" in opt_in["explanation"]
        assert "fork" not in opt_in["explanation"].lower()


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


GROQ_FIXTURE_MODEL = "openai/gpt-oss-20b"


def _valid_groq_answer(ply: int, *, uncertain: bool = False) -> httpx.Response:
    consequence = "uncertain" if uncertain else "fork"
    definitions = [] if uncertain else ["fork"]
    raw = json.dumps(
        {
            "facts": [f"p{ply}-{suffix}" for suffix in ("eval", "best", "reply", consequence)],
            "definitions": definitions,
        }
    )
    return httpx.Response(
        200, json={"model": GROQ_FIXTURE_MODEL, "choices": [{"message": {"content": raw}}]}
    )


def test_single_review_uses_only_tune_and_leaves_three_human_fields_blank(
    coach_db: tuple[str, int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url, _ = coach_db
    engine = create_engine(url)
    source, output = tmp_path / "tune.csv", tmp_path / "review.csv"
    fen = fork_position().fen
    source.write_text(f"split,fen\nheldout,{fen}\ntune,{fen}\n", encoding="utf-8")
    settings = Settings.model_validate({"llm_provider": "groq", "llm_api_key": "fixture-key"})
    calls: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _valid_groq_answer(1)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client, Session(engine) as session:
        provider = GroqCoachProvider.from_settings(settings, engine, client=client)
        with pytest.raises(ValueError, match="only 0 usable"):
            generate_review(
                session, source, output, provider=provider, engine_version="19", depth=20, limit=1
            )
        assert not calls and not output.exists()
        source.write_text(f"split,fen\ntune,{fen}\n", encoding="utf-8")
        assert (
            generate_review(
                session, source, output, provider=provider, engine_version="19", depth=20, limit=1
            )
            == 1
        )
    with output.open(encoding="utf-8", newline="") as handle:
        (row,) = csv.DictReader(handle)
    assert row["factual_error"] == row["useful"] == row["comment"] == ""
    assert "Nc7+" in row["answer"] and "CC BY-SA" in row["answer"]
    assert row["model"] == GROQ_FIXTURE_MODEL
    assert "answer_a" not in row and not output.with_suffix(".key.csv").exists()
    assert len(calls) == 1
    assert "No clear reason: 0/1" in capsys.readouterr().out
    engine.dispose()


def test_groq_review_rejects_a_mock_provider(coach_db: tuple[str, int], tmp_path: Path) -> None:
    engine = create_engine(coach_db[0])
    provider = MockCoachProvider()
    with Session(engine) as session, pytest.raises(ValueError, match="requires Groq"):
        generate_review(
            session,
            tmp_path / "tune.csv",
            tmp_path / "review.csv",
            engine_version="19",
            depth=20,
            provider=provider,
        )
    assert not provider.requests
    engine.dispose()


def test_groq_review_resumes_and_reports_guard_and_rate_limit_retries(
    coach_db: tuple[str, int], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url, game_id = coach_db
    engine = create_engine(url)
    source, output = tmp_path / "tune.csv", tmp_path / "review.csv"
    second = fork_position()
    second.ply = 3
    second_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    second.fen = second_fen
    second.uci = "e2e4"
    second.best_line_uci = ["d2d4", "d7d5"]
    second.refutation_line_uci = ["e7e5"]
    source.write_text(
        f"split,fen\ntune,{fork_position().fen}\ntune,{second.fen}\n", encoding="utf-8"
    )
    with Session(engine) as session:
        game = session.get(Game, game_id)
        assert game is not None
        game.analyses[0].moves.append(second)
        session.commit()
    invalid = httpx.Response(
        200, json={"model": GROQ_FIXTURE_MODEL, "choices": [{"message": {"content": "{}"}}]}
    )
    replies = iter(
        (
            _valid_groq_answer(1),
            httpx.Response(503),
            httpx.Response(429, headers={"Retry-After": "1"}),
            invalid,
            _valid_groq_answer(3, uncertain=True),
        )
    )
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return next(replies)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client, Session(engine) as session:
        config = Settings.model_validate({"llm_provider": "groq", "llm_api_key": "fixture-key"})
        clock = Clock()

        def run(provider_settings: Settings) -> int:
            return generate_review(
                session,
                source,
                output,
                engine_version="19",
                depth=20,
                limit=2,
                provider=GroqCoachProvider.from_settings(
                    provider_settings, engine, client=client, clock=clock.time, sleep=clock.sleep
                ),
            )

        with pytest.raises(ValueError, match="valid answer from Groq"):
            run(config)
        assert not output.exists()
        changed = config.model_copy(update={"llm_model": "qwen/qwen3.8-27b"})
        with pytest.raises(ValueError, match="different model or sample"):
            run(changed)
        assert run(config) == 2
    assert len(calls) == 5
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert {row["fen"] for row in rows} == {fork_position().fen, second_fen}
    assert {row["model"] for row in rows} == {GROQ_FIXTURE_MODEL}
    report = capsys.readouterr().out
    assert "Fallbacks: 1/3" in report
    assert "Claim-guard retries: 1" in report
    assert "HTTP 429 retries: 1" in report
    assert "Groq HTTP requests: 5" in report
    assert "No clear reason: 1/2" in report
    engine.dispose()


def test_replay_review_preserves_order_and_validates_all_rows_before_verification(
    coach_db: tuple[str, int], tmp_path: Path
) -> None:
    url, game_id = coach_db
    engine = create_engine(url)
    source, prior, output = (tmp_path / name for name in ("tune.csv", "prior.csv", "new.csv"))
    first, second = fork_position(), fork_position()
    first_fen = first.fen
    second_fen = second.fen.replace("/8/4K3", "/7P/4K3")
    second.fen, second.ply = second_fen, 3
    with Session(engine) as session:
        game = session.get(Game, game_id)
        assert game is not None
        game.analyses[0].moves.append(second)
        session.commit()
    prior.write_text(
        "case,fen,played_san,eval_before_cp,eval_after_cp,preferred_line_san,reply_line_san\n"
        f"1,{second_fen},Ke2,500,50,Nc7+ Kd7 Nxa8,Ra2+\n"
        f"2,{first_fen},Ke2,500,50,Nc7+ Kd7 Nxa8,Ra2+\n",
        encoding="utf-8",
    )
    source.write_text(f"split,fen\ntune,{second_fen}\nheldout,{first_fen}\n", encoding="utf-8")
    verified: list[str] = []

    def verify(analysis: GameAnalysis, move: MoveAnalysis) -> VerifiedEvidence:
        verified.append(move.fen)
        return VerifiedEvidence(analysis.depth + 2, 500, 498, (), (), True)

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        prompt = json.loads(payload["messages"][1]["content"])
        ids = [fact["id"] for fact in prompt["facts"]]
        return httpx.Response(
            200,
            json={
                "model": GROQ_FIXTURE_MODEL,
                "choices": [
                    {"message": {"content": json.dumps({"facts": ids, "definitions": []})}}
                ],
            },
        )

    settings = Settings.model_validate({"llm_provider": "groq", "llm_api_key": "fixture-key"})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client, Session(engine) as session:
        provider = GroqCoachProvider.from_settings(settings, engine, client=client)

        def run() -> int:
            return generate_review(
                session,
                source,
                output,
                provider=provider,
                engine_version="19",
                depth=20,
                limit=2,
                replay=prior,
                verify=verify,
            )

        with pytest.raises(ValueError, match="outside the tune"):
            run()
        assert not verified and provider.http_requests == 0
        source.write_text(f"split,fen\ntune,{second_fen}\ntune,{first_fen}\n", encoding="utf-8")
        assert run() == 2
    with output.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["fen"] for row in rows] == verified == [second_fen, first_fen]
    assert all("evaluation is unstable" in row["answer"] for row in rows)
    assert all(row["verification_depth"] == "22" for row in rows)
    engine.dispose()
