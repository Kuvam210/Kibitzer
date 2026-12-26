from pathlib import Path
from sqlite3 import connect
from urllib.parse import quote

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from chess_tracker import analytics_api, demo_database
from chess_tracker.analytics_api import get_demo_session
from chess_tracker.app import app
from chess_tracker.config import Settings
from chess_tracker.database import make_engine
from chess_tracker.demo_app import app as demo_app
from chess_tracker.models import Game, GameAnalysis
from chess_tracker.seed_demo import seed_demo


@pytest.fixture
def demo_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "demo" / "chess_tracker_demo.db"
    monkeypatch.setattr(demo_database, "demo_database_path", lambda: path)
    return path


def test_demo_seed_is_idempotent_and_only_writes_its_database(
    demo_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_path = tmp_path / "real.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{real_path.as_posix()}")
    first = seed_demo()
    second = seed_demo()
    assert first > 0
    assert second == 0
    assert not real_path.exists()
    assert demo_database.is_demo_database(demo_path)
    engine = make_engine(demo_database.demo_database_url(), allow_demo=True)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Game)) == first
        assert session.scalar(select(func.count()).select_from(GameAnalysis)) == first
    engine.dispose()


def test_demo_is_visible_and_real_app_stays_separate(
    demo_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_demo()
    personal_path = tmp_path / "personal.db"
    personal_url = f"sqlite:///{personal_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", personal_url)
    command.upgrade(config, "head")
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=personal_url))
    with TestClient(demo_app) as client:
        assert "Demo data" in client.get("/").text
        response = client.get("/api/analytics")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["profile"]["engine_name"] == "Demo fixture"
        assert data["accuracy"]["phase"]
    with TestClient(app) as client:
        assert "Demo data" not in client.get("/").text
        personal = client.get("/api/analytics")
        assert personal.status_code == 200, personal.text
        personal_data = personal.json()
        assert personal_data["empty"] is True
        assert personal_data["profile"] is None
    with pytest.raises(ValueError, match="demo database"):
        make_engine(f"sqlite:///{demo_path.as_posix()}")


def test_demo_refuses_an_existing_unmarked_database(demo_path: Path) -> None:
    demo_path.parent.mkdir(parents=True)
    with connect(demo_path) as connection:
        connection.execute("CREATE TABLE existing (value TEXT)")
    with pytest.raises(ValueError, match="not a demo database"):
        seed_demo()
    with connect(demo_path) as connection:
        assert connection.execute("SELECT count(*) FROM existing").fetchone() == (0,)
    with TestClient(demo_app) as client:
        assert client.get("/api/analytics").status_code == 503


def test_demo_app_requires_seed_and_rejects_copied_demo_as_real(
    demo_path: Path, tmp_path: Path
) -> None:
    with TestClient(demo_app) as client:
        assert "Demo data" in client.get("/").text
        assert client.get("/api/analytics").status_code == 503
    seed_demo()
    copy = tmp_path / "copied.db"
    copy.write_bytes(demo_path.read_bytes())
    with pytest.raises(ValueError, match="demo database"):
        make_engine(f"sqlite:///{copy.as_posix()}")


def test_make_engine_rejects_reserved_demo_path_and_file_uris(
    demo_path: Path, tmp_path: Path
) -> None:
    # Even before the file exists, the reserved demo path is rejected for normal use.
    with pytest.raises(ValueError, match="demo database"):
        make_engine(f"sqlite:///{demo_path.as_posix()}")
    # URI-form URLs must not bypass either the path or marker checks.
    seed_demo()
    copy = tmp_path / "copied demo.db"
    copy.write_bytes(demo_path.read_bytes())
    real_database = tmp_path / "real database.db"
    with connect(real_database) as connection:
        connection.execute("CREATE TABLE personal_data (value TEXT)")
    for url in (
        f"sqlite:///file:{demo_path.as_posix()}?uri=true",
        f"sqlite:///{demo_path.as_uri()}?mode=ro&uri=true",
        f"sqlite:///{copy.as_uri()}?uri=true",
        f"sqlite:///{real_database.as_uri()}?mode=ro&uri=true",
    ):
        with pytest.raises(ValueError, match="demo database"):
            make_engine(url)


def test_demo_app_returns_503_for_marked_unmigrated_database(demo_path: Path) -> None:
    demo_database.prepare_demo_database()
    assert demo_database.is_demo_database(demo_path)
    with TestClient(demo_app) as client:
        response = client.get("/api/analytics")
        assert response.status_code == 503
        assert "seed" in response.json()["detail"].lower()


def test_demo_app_returns_503_for_old_schema_and_requests_reseed(
    demo_path: Path,
) -> None:
    demo_database.prepare_demo_database()
    url = f"sqlite:///{demo_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["allow_demo"] = True
    command.upgrade(config, "0004_analytics_timestamps_indexes")
    with TestClient(demo_app) as client:
        response = client.get("/api/analytics")
    assert response.status_code == 503
    assert "re-run the demo seed command" in response.json()["detail"]


def test_sqlite_path_handles_file_uris_and_memory(tmp_path: Path) -> None:
    target = (tmp_path / "folder with spaces" / "chess_tracker_demo.db").resolve()
    assert demo_database.sqlite_path("sqlite:///:memory:") is None
    assert demo_database.sqlite_path("sqlite:///file::memory:?uri=true") is None
    assert demo_database.sqlite_path("postgresql://user:pass@localhost/db") is None
    assert demo_database.sqlite_path(f"sqlite:///{target.as_uri()}?mode=ro&uri=true") == target
    encoded_path = quote(target.as_posix(), safe="/:")
    assert demo_database.sqlite_path(f"sqlite:///file:{encoded_path}?uri=true") == target


def test_windows_file_uri_path_is_normalized(tmp_path: Path) -> None:
    target = (tmp_path / "folder with spaces" / "demo.db").resolve()
    uri = f"sqlite:///{target.as_uri()}?mode=ro&uri=true"
    assert demo_database.sqlite_path(uri) == target


def test_demo_session_is_read_only(demo_path: Path) -> None:
    seed_demo()
    sessions = get_demo_session()
    try:
        session = next(sessions)
        session.execute(text("PRAGMA query_only = OFF"))
        with pytest.raises(OperationalError, match="readonly"):
            session.execute(text("CREATE TABLE unexpected (id INTEGER)"))
    finally:
        sessions.close()
