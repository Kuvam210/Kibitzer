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
