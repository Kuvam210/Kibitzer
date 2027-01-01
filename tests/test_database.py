import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from chess_tracker.database import save_games
from chess_tracker.importers.chesscom import ChessComImporter, sync_chesscom_user
from chess_tracker.importers.lichess import LichessImporter, sync_lichess_user
from chess_tracker.importers.pgn import ParsedGame
from chess_tracker.models import Game


@pytest.fixture
def migrated_database(tmp_path: Path) -> tuple[Path, Config]:
    database_path = tmp_path / "games.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    return database_path, config


def sample_game() -> ParsedGame:
    return ParsedGame(
        external_id="game-1",
        raw_pgn='[Result "1-0"]\n\n1. e4 1-0',
        result="1-0",
        date="2026.11.30",
        utc_time="14:05:00",
        white="player_a",
        black="player_b",
        white_rating=1500,
        black_rating=1450,
        time_control="180+2",
        opening="Italian Game",
        moves_san=("e4",),
        clocks_seconds=(180.0,),
    )


def test_game_storage_is_idempotent_and_raw_pgn_is_immutable(
    migrated_database: tuple[Path, Config],
) -> None:
    database_path, _ = migrated_database
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with Session(engine) as session:
        assert save_games(session, "lichess", "Player_A", [sample_game()]) == 1
        session.commit()
        assert save_games(session, "lichess", "Player_A", [sample_game()]) == 0
        session.commit()
        assert session.scalar(select(func.count()).select_from(Game)) == 1
        game = session.scalar(select(Game))
        assert game is not None
        assert game.user_color == "white"
        game.raw_pgn = "changed"
        with pytest.raises(IntegrityError, match="raw imported PGN is immutable"):
            session.commit()
    engine.dispose()


def test_save_games_repairs_external_id_for_identical_existing_pgn(
    migrated_database: tuple[Path, Config],
) -> None:
    database_path, _ = migrated_database
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with Session(engine) as session:
        original = sample_game()
        assert save_games(session, "chesscom", "Player_A", [original]) == 1
        session.commit()

        canonical = replace(
            original, external_id="chesscom-canonical-id", legacy_external_id=original.external_id
        )
        assert save_games(session, "chesscom", "Player_A", [canonical]) == 0
        session.commit()
        assert session.scalar(select(func.count()).select_from(Game)) == 1
        stored = session.scalar(select(Game))
        assert stored is not None
        assert stored.external_id == "chesscom-canonical-id"
        assert stored.raw_pgn == original.raw_pgn
    engine.dispose()


def test_migration_can_downgrade_and_upgrade(
    migrated_database: tuple[Path, Config],
) -> None:
    database_path, config = migrated_database
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert "games" in connection.dialect.get_table_names(connection)
    engine.dispose()


def test_lichess_sync_is_incremental_and_does_not_duplicate_rows(
    migrated_database: tuple[Path, Config],
) -> None:
    database_path, _ = migrated_database
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    seen_since: list[datetime | None] = []

    class Importer:
        def fetch_games(self, username: str, since: datetime | None) -> list[ParsedGame]:
            assert username == "Player_A"
            seen_since.append(since)
            return [sample_game()] if len(seen_since) == 1 else [sample_game()]

    timestamps = iter([datetime(2026, 11, 30, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)])
    with Session(engine) as session:
        first = sync_lichess_user(
            "Player_A", session, cast(LichessImporter, Importer()), now=lambda: next(timestamps)
        )
        second = sync_lichess_user(
            "Player_A", session, cast(LichessImporter, Importer()), now=lambda: next(timestamps)
        )

        assert first.inserted_games == 1
        assert second.inserted_games == 0
        assert seen_since[0] is None
        assert seen_since[1] == datetime(2026, 11, 30)
    engine.dispose()


def test_chesscom_sync_imports_archives_once_then_checks_only_latest_month(
    migrated_database: tuple[Path, Config],
) -> None:
    database_path, _ = migrated_database
    fixture_directory = Path(__file__).parent / "fixtures"
    archive_index = json.loads(
        (fixture_directory / "chesscom_archives.json").read_text(encoding="utf-8")
    )
    november = json.loads((fixture_directory / "chesscom_month.json").read_text(encoding="utf-8"))
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/archives"):
            return httpx.Response(200, json=archive_index)
        if request.headers.get("if-none-match") == '"dec-v1"':
            return httpx.Response(304, headers={"ETag": '"dec-v1"'})
        if request.url.path.endswith("/2026/11"):
            return httpx.Response(200, json=november, headers={"ETag": '"nov-v1"'})
        return httpx.Response(200, json={"games": []}, headers={"ETag": '"dec-v1"'})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    importer = ChessComImporter(
        "ChessTracker test (contact: contact@example.com)", client=client, sleep=lambda _: None
    )
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with Session(engine) as session:
        first = sync_chesscom_user("Player_A", session, importer)
        second = sync_chesscom_user("Player_A", session, importer)
        stored_count = session.scalar(select(func.count()).select_from(Game))

    assert first.fetched_games == 1
    assert first.inserted_games == 1
    assert first.requested_archives == 2
    assert second.fetched_games == 0
    assert second.inserted_games == 0
    assert second.requested_archives == 1
    assert stored_count == 1
    assert [request.url.path for request in requests] == [
        "/pub/player/Player_A/games/archives",
        "/pub/player/player_a/games/2026/11",
        "/pub/player/player_a/games/2026/12",
        "/pub/player/Player_A/games/archives",
        "/pub/player/player_a/games/2026/12",
    ]
    assert requests[-1].headers["if-none-match"] == '"dec-v1"'
    client.close()
    engine.dispose()
