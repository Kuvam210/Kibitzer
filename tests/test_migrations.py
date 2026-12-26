from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


def test_engine_version_migration_backfills_and_changes_cache_key(tmp_path: Path) -> None:
    database_path = tmp_path / "upgrade.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "0002_analysis")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO game_analyses "
                "(game_id, engine_name, depth, status) "
                "VALUES (1, 'Stockfish 19', 16, 'complete')"
            )
        )
    command.upgrade(config, "head")
    with engine.begin() as connection:
        prior_version = connection.scalar(
            text("SELECT engine_version FROM game_analyses WHERE id = 1")
        )
        connection.execute(
            text(
                "INSERT INTO game_analyses "
                "(game_id, engine_name, engine_version, depth, status) "
                "VALUES (1, 'Stockfish 19', '19', 16, 'complete')"
            )
        )
        version_count = connection.scalar(
            text("SELECT COUNT(*) FROM game_analyses WHERE game_id = 1")
        )
    assert prior_version == "unknown"
    assert version_count == 2
    engine.dispose()


def test_utc_timestamp_migration_backfills_valid_pgn_date_and_time(tmp_path: Path) -> None:
    database_path = tmp_path / "utc-backfill.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "0003_engine_version")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO games "
                "(platform, external_id, username, raw_pgn, result, user_color, played_date, "
                "utc_time, white, black, moves_san, clocks_seconds) "
                "VALUES ('lichess', 'utc-1', 'alice', 'pgn', '1-0', 'white', "
                "'2026.11.03', '00:30:00', 'alice', 'bob', '[]', '[]')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO games "
                "(platform, external_id, username, raw_pgn, result, user_color, played_date, "
                "utc_time, white, black, moves_san, clocks_seconds) "
                "VALUES ('lichess', 'utc-unknown', 'alice', 'pgn', '1-0', 'white', "
                "'????.??.??', '??:??:??', 'alice', 'bob', '[]', '[]')"
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        timestamp = connection.scalar(
            text("SELECT played_at_utc FROM games WHERE external_id = 'utc-1'")
        )
        missing_timestamp = connection.scalar(
            text("SELECT played_at_utc FROM games WHERE external_id = 'no-such-game'")
        )
        unknown_timestamp = connection.scalar(
            text("SELECT played_at_utc FROM games WHERE external_id = 'utc-unknown'")
        )
    assert timestamp == "2026-11-03 00:30:00.000000"
    assert missing_timestamp is None
    assert unknown_timestamp is None
    engine.dispose()


def test_analysis_v2_migration_preserves_v1_rows_and_sets_schema_version_1(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v1-to-v2.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "0004_analytics_timestamps_indexes")
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO game_analyses "
                "(game_id, engine_name, engine_version, depth, status) "
                "VALUES (1, 'Stockfish 19', '19', 16, 'complete')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO move_analyses "
                "(analysis_id, ply, fen, san, uci, best_move_uci, best_line_uci, "
                "eval_before_cp, eval_after_cp, centipawn_loss, classification, phase, critical) "
                "VALUES (1, 1, 'start', 'e4', 'e2e4', 'e2e4', '[]', 20, 20, 0, 'best', "
                "'opening', 0)"
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        schema_version = connection.scalar(
            text("SELECT schema_version FROM game_analyses WHERE id = 1")
        )
        row = (
            connection.execute(
                text(
                    "SELECT multipv_lines, refutation_line_uci, mate_before, mate_after "
                    "FROM move_analyses WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
    assert schema_version == 1
    assert row["multipv_lines"] == "[]"
    assert row["refutation_line_uci"] == "[]"
    assert row["mate_before"] is None
    assert row["mate_after"] is None
    command.downgrade(config, "0004_analytics_timestamps_indexes")
    command.upgrade(config, "head")
    engine.dispose()
