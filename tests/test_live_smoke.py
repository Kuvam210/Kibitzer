"""Explicit live checks that are opt-in so ordinary CI never calls a service."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import chess.engine
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from chess_tracker.analysis import evaluate_game
from chess_tracker.analysis_jobs import run_pending_analyses
from chess_tracker.analytics_api import get_session
from chess_tracker.app import app
from chess_tracker.config import get_settings
from chess_tracker.database import save_games
from chess_tracker.importers.lichess import LichessImporter, sync_lichess_user
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("CHESS_TRACKER_LIVE_TESTS") != "1", reason="set CHESS_TRACKER_LIVE_TESTS=1"
)
def test_live_lichess_sync_imports_a_real_game_once(tmp_path: Path) -> None:
    database_path = tmp_path / "live-games.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    importer = LichessImporter(
        "ChessTracker live smoke (contact: set-your-email@example.com)",
        page_size=1,
        max_total_games=1,
    )
    try:
        with Session(engine) as session:
            first = sync_lichess_user("DrNykterstein", session, importer)
            second = sync_lichess_user("DrNykterstein", session, importer)
            stored_count = session.scalar(select(func.count()).select_from(Game))

        assert first.inserted_games == 1
        assert first.fetched_games == 1
        assert second.inserted_games == 0
        assert second.fetched_games == 0
        assert stored_count == 1
    finally:
        importer.close()
        engine.dispose()


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("CHESS_TRACKER_LIVE_TESTS") != "1", reason="set CHESS_TRACKER_LIVE_TESTS=1"
)
def test_live_stockfish_evaluates_one_completed_public_game() -> None:
    settings = get_settings()
    importer = LichessImporter(
        settings.import_user_agent,
        page_size=1,
        max_total_games=1,
    )
    try:
        games = importer.fetch_games("DrNykterstein")
    finally:
        importer.close()
    assert games, "the public account returned no completed games"

    with chess.engine.SimpleEngine.popen_uci(settings.stockfish_path) as engine:
        engine.configure({"Threads": 1})
        result = evaluate_game(games[0].raw_pgn, engine, depth=8)

    assert len(result.moves) == len(games[0].moves_san)
    assert result.moves[0].best_move_uci is not None


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("CHESS_TRACKER_LIVE_TESTS") != "1", reason="set CHESS_TRACKER_LIVE_TESTS=1"
)
def test_live_dashboard_aggregates_one_real_stockfish_analysis(tmp_path: Path) -> None:
    """Exercise import, default-depth analysis, and the dashboard API end to end."""
    settings = get_settings()
    importer = LichessImporter(
        settings.import_user_agent,
        page_size=1,
        max_total_games=1,
    )
    try:
        games = importer.fetch_games("DrNykterstein")
    finally:
        importer.close()
    assert games, "the public account returned no completed games"

    database_path = tmp_path / "live-dashboard.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with Session(engine) as session:
            assert save_games(session, "lichess", "DrNykterstein", games) == 1
            session.commit()
            processed = run_pending_analyses(session, settings.stockfish_path, depth=16)
            assert processed == 1

        def override_session() -> Iterator[Session]:
            with Session(engine) as session:
                yield session

        app.dependency_overrides[get_session] = override_session
        try:
            with TestClient(app) as client:
                response = client.get("/api/analytics")
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["empty"] is False
            assert data["profile"]["engine_version"] == "19"
            assert data["profile"]["depth"] == 16
            assert data["accuracy"]["phase"]
            assert data["accuracy"]["opening"]
            assert data["accuracy"]["time_control"]
            assert data["accuracy"]["colour"]
            assert data["accuracy"]["time_of_day"]
            assert data["accuracy"]["day_of_week"]
            assert data["rating_trend"]
        finally:
            app.dependency_overrides.clear()
    finally:
        engine.dispose()


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("CHESS_TRACKER_LIVE_TESTS") != "1", reason="set CHESS_TRACKER_LIVE_TESTS=1"
)
def test_live_stockfish_batch_analyzes_100_games_once(tmp_path: Path) -> None:
    """Depth-2 throughput/cache smoke test only; do not quote its accuracy values."""
    settings = get_settings()
    importer = LichessImporter(
        settings.import_user_agent,
        page_size=100,
        max_total_games=100,
    )
    try:
        games = importer.fetch_games("DrNykterstein")
    finally:
        importer.close()
    assert len(games) == 100, "expected at least 100 completed public games"

    database_path = tmp_path / "live-analysis.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    database_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with Session(database_engine) as session:
            assert save_games(session, "lichess", "DrNykterstein", games) == 100
            session.commit()
            processed = run_pending_analyses(session, settings.stockfish_path, depth=2, limit=100)
            cached_retry = run_pending_analyses(
                session, settings.stockfish_path, depth=2, limit=100
            )
            complete_count = session.scalar(
                select(func.count())
                .select_from(GameAnalysis)
                .where(GameAnalysis.status == "complete")
            )
            move_count = session.scalar(select(func.count()).select_from(MoveAnalysis))

        assert processed == 100
        assert cached_retry == 0
        assert complete_count == 100
        assert move_count is not None and move_count > 100
    finally:
        database_engine.dispose()
