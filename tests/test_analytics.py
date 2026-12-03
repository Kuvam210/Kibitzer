from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from chess_tracker.analytics_api import get_session
from chess_tracker.app import app
from chess_tracker.database import save_games
from chess_tracker.importers.pgn import ParsedGame
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis

AnalyticsClient = tuple[TestClient, sessionmaker[Session], Engine]


@pytest.fixture
def analytics_client(
    tmp_path: Path,
) -> Iterator[AnalyticsClient]:
    database_path = tmp_path / "analytics.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    db_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as client:
        yield client, factory, db_engine
    app.dependency_overrides.clear()
    db_engine.dispose()


def seed_game(
    session: Session,
    *,
    external_id: str,
    platform: str,
    user_color: str,
    played_at: datetime,
    time_control: str,
    opening: str,
    white_rating: int,
    black_rating: int,
    loss_cp: int,
    phase: str,
    version: str = "19",
    depth: int = 16,
    completed_at: datetime | None = None,
) -> None:
    game = Game(
        platform=platform,
        external_id=external_id,
        username="alice",
        raw_pgn='[Result "1-0"]\n\n1. e4 1-0',
        result="1-0",
        user_color=user_color,
        played_date=played_at.strftime("%Y.%m.%d"),
        utc_time=played_at.strftime("%H:%M:%S"),
        played_at_utc=played_at,
        white="alice" if user_color == "white" else "opponent",
        black="alice" if user_color == "black" else "opponent",
        white_rating=white_rating,
        black_rating=black_rating,
        time_control=time_control,
        opening=opening,
        moves_san=["e4", "e5"],
        clocks_seconds=[300.0, 299.0],
    )
    session.add(game)
    session.flush()
    analysis = GameAnalysis(
        game_id=game.id,
        engine_name=f"Stockfish {version}",
        engine_version=version,
        depth=depth,
        status="complete",
        white_accuracy=90.0,
        black_accuracy=90.0,
        completed_at=completed_at or played_at,
    )
    analysis.moves.append(
        MoveAnalysis(
            ply=2 if user_color == "black" else 1,
            fen="startpos",
            san="e5" if user_color == "black" else "e4",
            uci="e7e5" if user_color == "black" else "e2e4",
            best_move_uci="e2e4",
            best_line_uci=["e2e4"],
            eval_before_cp=0,
            eval_after_cp=0,
            centipawn_loss=loss_cp,
            classification="best",
            phase=phase,
            critical=loss_cp >= 100,
        )
    )
    session.add(analysis)


def seed_hand_check_dataset(session: Session) -> None:
    # G1: black, 0 cp loss => 100% accuracy; Los Angeles local time is Nov 2, 16:30.
    seed_game(
        session,
        external_id="g1",
        platform="lichess",
        user_color="black",
        played_at=datetime(2026, 11, 3, 0, 30, tzinfo=UTC),
        time_control="300+0",
        opening="Italian Game",
        white_rating=1520,
        black_rating=1480,
        loss_cp=0,
        phase="opening",
        completed_at=datetime(2026, 11, 10, tzinfo=UTC),
    )
    # G2: white, 200 cp => 200/(1+exp(0.736416)) = 64.76%; local 20:30 on Nov 2.
    seed_game(
        session,
        external_id="g2",
        platform="lichess",
        user_color="white",
        played_at=datetime(2026, 11, 3, 4, 30, tzinfo=UTC),
        time_control="600+0",
        opening="Sicilian Defense",
        white_rating=1500,
        black_rating=1490,
        loss_cp=200,
        phase="middlegame",
        completed_at=datetime(2026, 11, 11, tzinfo=UTC),
    )
    # G3: white, 50 cp => 200/(1+exp(0.184104)) = 90.82%; local Nov 3, 17:30.
    seed_game(
        session,
        external_id="g3",
        platform="chesscom",
        user_color="white",
        played_at=datetime(2026, 11, 4, 1, 30, tzinfo=UTC),
        time_control="300+0",
        opening="Italian Game",
        white_rating=1530,
        black_rating=1505,
        loss_cp=50,
        phase="opening",
        completed_at=datetime(2026, 11, 12, tzinfo=UTC),
    )
    # G4 is the newest engine profile; it must not be averaged with G1-G3 by default.
    seed_game(
        session,
        external_id="g4",
        platform="chesscom",
        user_color="black",
        played_at=datetime(2026, 11, 5, 12, 0, tzinfo=UTC),
        time_control="600+0",
        opening="Sicilian Defense",
        white_rating=1600,
        black_rating=1610,
        loss_cp=100,
        phase="endgame",
        version="20",
        completed_at=datetime(2026, 11, 20, tzinfo=UTC),
    )
    session.commit()


def test_dashboard_accuracy_groups_match_hand_calculation(
    analytics_client: AnalyticsClient,
) -> None:
    client, factory, _engine = analytics_client
    with factory() as session:
        seed_hand_check_dataset(session)

    response = client.get(
        "/api/analytics",
        params={"engine_version": "19", "depth": 16, "timezone": "America/Los_Angeles"},
    )
    assert response.status_code == 200, response.json()
    data = response.json()
    assert data["profile"] == {
        "engine_name": "Stockfish 19",
        "engine_version": "19",
        "depth": 16,
    }
    # Italian and 300+0 each contain G1 (100%) and G3 (90.82%): mean 95.41%.
    # Opening has those same two moves; middlegame is only G2 (64.76%).
    assert _group(data["accuracy"]["phase"], "opening")["average_accuracy"] == pytest.approx(
        (100 + 90.82071248) / 2,
        abs=0.01,
    )
    assert _group(data["accuracy"]["phase"], "opening")["sample_games"] == 2
    assert _group(data["accuracy"]["phase"], "opening")["sample_moves"] == 2
    assert _group(data["accuracy"]["phase"], "middlegame")["average_accuracy"] == pytest.approx(
        64.75767250,
        abs=0.01,
    )
    assert _group(data["accuracy"]["opening"], "Italian Game")["sample_games"] == 2
    assert _group(data["accuracy"]["time_control"], "300+0")["sample_games"] == 2
    assert _group(data["accuracy"]["colour"], "white")["average_accuracy"] == pytest.approx(
        (64.75767250 + 90.82071248) / 2,
        abs=0.01,
    )
    assert _group(data["accuracy"]["colour"], "black")["sample_games"] == 1
    assert {row["hour"] for row in data["accuracy"]["time_of_day"]} == {16, 20, 17}
    assert _group(data["accuracy"]["day_of_week"], "Monday")["sample_games"] == 2
    assert _group(data["accuracy"]["day_of_week"], "Tuesday")["sample_games"] == 1


def test_latest_profile_is_selected_without_mixing_versions_or_depths(
    analytics_client: AnalyticsClient,
) -> None:
    client, factory, _engine = analytics_client
    with factory() as session:
        seed_hand_check_dataset(session)

    latest = client.get("/api/analytics")
    old_profile = client.get("/api/analytics", params={"engine_version": "19", "depth": 16})
    wrong_depth = client.get("/api/analytics", params={"engine_version": "19", "depth": 12})

    assert latest.json()["profile"]["engine_version"] == "20"
    assert latest.json()["profile"]["depth"] == 16
    assert latest.json()["accuracy"]["phase"] == [
        {
            "key": "endgame",
            "average_accuracy": pytest.approx(81.79482056, abs=0.01),
            "sample_games": 1,
            "sample_moves": 1,
        }
    ]
    assert old_profile.json()["profile"]["engine_version"] == "19"
    assert sum(row["sample_games"] for row in old_profile.json()["accuracy"]["phase"]) == 3
    assert wrong_depth.json()["profile"] is None
    assert wrong_depth.json()["empty"] is True


@pytest.mark.parametrize(
    ("params", "expected_games"),
    [
        ({"platform": "lichess"}, 2),
        ({"time_control": "300+0"}, 2),
        ({"colour": "black"}, 1),
        (
            {
                "start_date": "2026-11-02",
                "end_date": "2026-11-02",
                "timezone": "America/Los_Angeles",
            },
            2,
        ),
    ],
)
def test_dashboard_filters_are_applied(
    analytics_client: AnalyticsClient, params: dict[str, str], expected_games: int
) -> None:
    client, factory, _engine = analytics_client
    with factory() as session:
        seed_hand_check_dataset(session)
    response = client.get("/api/analytics", params={**params, "engine_version": "19", "depth": 16})
    assert response.status_code == 200
    data = response.json()
    assert sum(row["sample_games"] for row in data["accuracy"]["colour"]) == expected_games


def test_empty_one_game_and_no_match_states_have_no_invented_values(
    analytics_client: AnalyticsClient,
) -> None:
    client, factory, _engine = analytics_client
    empty = client.get("/api/analytics")
    assert empty.status_code == 200
    assert empty.json()["empty"] is True
    assert empty.json()["profile"] is None
    assert all(not groups for groups in empty.json()["accuracy"].values())
    assert empty.json()["rating_trend"] == []

    with factory() as session:
        seed_hand_check_dataset(session)
    one_game = client.get(
        "/api/analytics",
        params={"engine_version": "19", "depth": 16, "colour": "black"},
    ).json()
    assert one_game["empty"] is False
    assert _group(one_game["accuracy"]["phase"], "opening")["sample_games"] == 1
    assert _group(one_game["accuracy"]["phase"], "opening")["average_accuracy"] == 100

    no_match = client.get(
        "/api/analytics",
        params={
            "engine_version": "19",
            "depth": 16,
            "start_date": "2030-01-01",
            "end_date": "2030-01-31",
        },
    ).json()
    assert no_match["empty"] is True
    assert all(not groups for groups in no_match["accuracy"].values())
    assert no_match["rating_trend"] == []


def test_rating_trend_is_separate_per_platform_and_time_control(
    analytics_client: AnalyticsClient,
) -> None:
    client, factory, _engine = analytics_client
    with factory() as session:
        seed_hand_check_dataset(session)
    data = client.get("/api/analytics", params={"engine_version": "19", "depth": 16}).json()
    series = {(row["platform"], row["time_control"]): row for row in data["rating_trend"]}
    assert series[("lichess", "300+0")]["points"][0]["average_rating"] == 1480
    assert series[("lichess", "600+0")]["points"][0]["average_rating"] == 1500
    assert series[("chesscom", "300+0")]["points"][0]["average_rating"] == 1530


def test_user_timezone_setting_is_used_when_request_does_not_override_it(
    analytics_client: AnalyticsClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _factory, _engine = analytics_client
    monkeypatch.setattr(
        "chess_tracker.analytics_api.get_settings",
        lambda: SimpleNamespace(user_timezone="America/Los_Angeles"),
    )
    response = client.get("/api/analytics")
    assert response.status_code == 200
    assert response.json()["filters"]["timezone"] == "America/Los_Angeles"


def test_game_timestamp_is_saved_as_utc_and_filter_indexes_exist(
    analytics_client: AnalyticsClient,
) -> None:
    _client, factory, db_engine = analytics_client
    parsed = ParsedGame(
        external_id="utc-import",
        raw_pgn='[Result "1-0"]\n\n1. e4 1-0',
        result="1-0",
        date="2026.11.03",
        utc_time="00:30:00",
        white="alice",
        black="opponent",
        white_rating=1520,
        black_rating=1480,
        time_control="300+0",
        opening="Italian Game",
        moves_san=("e4",),
        clocks_seconds=(300.0,),
    )
    with factory() as session:
        assert save_games(session, "lichess", "alice", [parsed]) == 1
        session.commit()
        imported = session.scalar(select(Game).where(Game.external_id == "utc-import"))
        assert imported is not None
        assert imported.played_at_utc == datetime(2026, 11, 3, 0, 30)
        assert imported.played_at_utc.tzinfo is None  # SQLite strips tz metadata; the value is UTC.
    indexes = {index["name"] for index in inspect(db_engine).get_indexes("games")}
    assert {
        "ix_games_played_at_utc",
        "ix_games_platform_played_at_utc",
        "ix_games_time_control_played_at_utc",
        "ix_games_user_color_played_at_utc",
        "ix_games_opening",
    } <= indexes


def _group(groups: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return next(row for row in groups if row["key"] == key)
