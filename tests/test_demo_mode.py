from pathlib import Path
from sqlite3 import connect

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from chess_tracker import demo_database
from chess_tracker.analytics_api import get_demo_session
from chess_tracker.app import app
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


def test_demo_is_visible_and_real_app_stays_separate(demo_path: Path) -> None:
    seed_demo()
    with TestClient(demo_app) as client:
        assert "Demo data" in client.get("/").text
        response = client.get("/api/analytics")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["profile"]["engine_name"] == "Demo fixture"
        assert data["accuracy"]["phase"]
    with TestClient(app) as client:
        assert "Demo data" not in client.get("/").text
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


def test_demo_session_is_read_only(demo_path: Path) -> None:
    seed_demo()
    sessions = get_demo_session()
    try:
        session = next(sessions)
        with pytest.raises(OperationalError, match="readonly"):
            session.execute(text("CREATE TABLE unexpected (id INTEGER)"))
    finally:
        sessions.close()
