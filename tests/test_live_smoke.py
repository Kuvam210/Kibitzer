"""Explicit live checks that are opt-in so ordinary CI never calls a service."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from chess_tracker.importers.lichess import LichessImporter, sync_lichess_user
from chess_tracker.models import Game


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
