"""Filtered analytics API for the dashboard."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Generator, Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from chess_tracker import demo_database
from chess_tracker.analysis import move_accuracy
from chess_tracker.config import get_settings as get_settings
from chess_tracker.database import make_engine
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis, MoveVerification

router = APIRouter()


def get_session() -> Iterator[Session]:
    """Open a short-lived session using the configured database."""
    engine = make_engine(get_settings().database_url)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


_REQUIRED_DEMO_TABLES = frozenset({"games", "game_analyses", "move_analyses", "move_verifications"})
_REQUIRED_DEMO_COLUMNS = {
    GameAnalysis.__tablename__: frozenset(GameAnalysis.__table__.columns.keys()),
    MoveAnalysis.__tablename__: frozenset(MoveAnalysis.__table__.columns.keys()),
    MoveVerification.__tablename__: frozenset({"move_id", "policy_version", "status"}),
}


def get_demo_session() -> Generator[Session, None, None]:
    """Read only the marked demo database, without consulting the personal database URL."""
    if not demo_database.is_demo_database(demo_database.demo_database_path()):
        raise HTTPException(status_code=503, detail="Run the demo seed command first")
    engine = make_engine(demo_database.demo_database_ro_url(), allow_demo=True)
    try:
        with Session(engine) as session:
            tables = set(inspect(session.connection()).get_table_names())
            if not _REQUIRED_DEMO_TABLES.issubset(tables):
                raise HTTPException(
                    status_code=503,
                    detail="Demo database is out of date; re-run the demo seed command",
                )
            inspector = inspect(session.connection())
            for table_name, required_columns in _REQUIRED_DEMO_COLUMNS.items():
                present_columns = {column["name"] for column in inspector.get_columns(table_name)}
                if not required_columns.issubset(present_columns):
                    raise HTTPException(
                        status_code=503,
                        detail="Demo database is out of date; re-run the demo seed command",
                    )
            session.connection().exec_driver_sql("PRAGMA query_only = ON")
            yield session
    finally:
        engine.dispose()


def _utc(value: datetime) -> datetime:
    """Treat SQLite's timezone-naive UTC values as UTC and normalize aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _profile(
    session: Session, engine_version: str | None, depth: int | None
) -> GameAnalysis | None:
    if (engine_version is None) != (depth is None):
        raise HTTPException(
            status_code=422, detail="engine_version and depth must be selected together"
        )
    query = select(GameAnalysis).where(GameAnalysis.status == "complete")
    if engine_version is not None:
        query = query.where(
            GameAnalysis.engine_version == engine_version,
            GameAnalysis.depth == depth,
        )
    return session.scalar(
        query.order_by(
            func.coalesce(GameAnalysis.completed_at, GameAnalysis.created_at).desc(),
            GameAnalysis.id.desc(),
        ).limit(1)
    )


def _group_rows(
    totals: dict[Any, dict[str, Any]],
    key: Any,
    game_id: int,
    accuracy: float,
) -> None:
    row = totals.setdefault(key, {"accuracy_sum": 0.0, "game_ids": set(), "moves": 0})
    row["accuracy_sum"] += accuracy
    row["game_ids"].add(game_id)
    row["moves"] += 1


def _serialize_groups(totals: dict[Any, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = [
        {
            "key": key,
            "average_accuracy": round(value["accuracy_sum"] / value["moves"], 2),
            "sample_games": len(value["game_ids"]),
            "sample_moves": value["moves"],
        }
        for key, value in sorted(totals.items(), key=lambda item: str(item[0]))
    ]
    return rows


@router.get("/api/analytics")
def analytics(
    session: Annotated[Session, Depends(get_session)],
    start_date: date | None = None,
    end_date: date | None = None,
    platform: str | None = None,
    time_control: str | None = None,
    colour: str | None = Query(default=None, pattern="^(white|black)$"),
    timezone: str | None = None,
    engine_version: str | None = None,
    depth: int | None = Query(default=None, ge=1, le=40),
) -> dict[str, Any]:
    """Return comparable, filtered summaries for one engine profile at a time."""
    settings = get_settings()
    timezone_name = timezone or settings.user_timezone
    try:
        user_zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(
            status_code=422, detail="timezone must be a valid IANA timezone"
        ) from None
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")

    profile = _profile(session, engine_version, depth)
    empty_accuracy: dict[str, list[dict[str, Any]]] = {
        "phase": [],
        "opening": [],
        "time_control": [],
        "time_of_day": [],
        "day_of_week": [],
        "colour": [],
    }
    filters = {
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "platform": platform,
        "time_control": time_control,
        "colour": colour,
        "timezone": timezone_name,
    }
    profile_data = (
        {
            "engine_name": profile.engine_name,
            "engine_version": profile.engine_version,
            "depth": profile.depth,
        }
        if profile is not None
        else None
    )
    if profile is None:
        return {
            "profile": None,
            "filters": filters,
            "empty": True,
            "accuracy": empty_accuracy,
            "rating_trend": [],
        }

    query = (
        select(Game, GameAnalysis)
        .join(GameAnalysis, GameAnalysis.game_id == Game.id)
        .where(
            GameAnalysis.status == "complete",
            GameAnalysis.engine_name == profile.engine_name,
            GameAnalysis.engine_version == profile.engine_version,
            GameAnalysis.depth == profile.depth,
        )
    )
    if platform:
        query = query.where(Game.platform == platform)
    if time_control:
        query = query.where(Game.time_control == time_control)
    if colour:
        query = query.where(Game.user_color == colour)
    if start_date:
        start_utc = datetime.combine(start_date, time.min, tzinfo=user_zone).astimezone(UTC)
        query = query.where(Game.played_at_utc >= start_utc)
    if end_date:
        after_end_utc = datetime.combine(
            end_date + timedelta(days=1), time.min, tzinfo=user_zone
        ).astimezone(UTC)
        query = query.where(Game.played_at_utc < after_end_utc)

    selected = session.execute(query.order_by(Game.played_at_utc, Game.id)).all()
    if not selected:
        return {
            "profile": profile_data,
            "filters": filters,
            "empty": True,
            "accuracy": empty_accuracy,
            "rating_trend": [],
        }

    games = {game.id: game for game, _analysis in selected}
    analyses = {analysis.id: analysis for _game, analysis in selected}
    accuracy_totals: dict[str, dict[Any, dict[str, Any]]] = {
        name: defaultdict(dict) for name in empty_accuracy
    }
    move_query = select(
        MoveAnalysis.analysis_id,
        MoveAnalysis.ply,
        MoveAnalysis.phase,
        MoveAnalysis.centipawn_loss,
    ).where(MoveAnalysis.analysis_id.in_(analyses))
    for move in session.execute(move_query).yield_per(1000):
        analysis = analyses[move.analysis_id]
        game = games[analysis.game_id]
        is_white_move = move.ply % 2 == 1
        if game.user_color == "white" and not is_white_move:
            continue
        if game.user_color == "black" and is_white_move:
            continue
        if game.user_color not in {"white", "black"}:
            continue
        accuracy = move_accuracy(move.centipawn_loss)
        for metric, key in (
            ("phase", move.phase),
            ("opening", game.opening or "Unknown"),
            ("time_control", game.time_control or "Unknown"),
            ("colour", game.user_color),
        ):
            _group_rows(accuracy_totals[metric], key, game.id, accuracy)
        if game.played_at_utc is not None:
            local_time = _utc(game.played_at_utc).astimezone(user_zone)
            _group_rows(accuracy_totals["time_of_day"], local_time.hour, game.id, accuracy)
            _group_rows(
                accuracy_totals["day_of_week"], local_time.strftime("%A"), game.id, accuracy
            )

    accuracy_data = {name: _serialize_groups(totals) for name, totals in accuracy_totals.items()}
    phase_order = {"opening": 0, "middlegame": 1, "endgame": 2}
    accuracy_data["phase"].sort(key=lambda row: phase_order.get(row["key"], 3))
    colour_order = {"white": 0, "black": 1}
    accuracy_data["colour"].sort(key=lambda row: colour_order.get(row["key"], 2))
    accuracy_data["time_of_day"] = [
        {"hour": row.pop("key"), **row}
        for row in sorted(accuracy_data["time_of_day"], key=lambda item: item["key"])
    ]
    weekday_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    accuracy_data["day_of_week"].sort(key=lambda row: weekday_order.index(row["key"]))

    rating_data: dict[tuple[str, str], dict[str, dict[str, Any]]] = defaultdict(dict)
    for game in games.values():
        rating = game.white_rating if game.user_color == "white" else game.black_rating
        if (
            rating is None
            or game.user_color not in {"white", "black"}
            or game.played_at_utc is None
        ):
            continue
        local_date = _utc(game.played_at_utc).astimezone(user_zone).date().isoformat()
        group_key = (game.platform, game.time_control or "Unknown")
        point = rating_data[group_key].setdefault(local_date, {"rating_sum": 0, "sample_games": 0})
        point["rating_sum"] += rating
        point["sample_games"] += 1
    rating_trend = [
        {
            "platform": group_key[0],
            "time_control": group_key[1],
            "points": [
                {
                    "date": day,
                    "average_rating": round(point["rating_sum"] / point["sample_games"], 2),
                    "sample_games": point["sample_games"],
                }
                for day, point in sorted(points.items())
            ],
        }
        for group_key, points in sorted(rating_data.items())
    ]
    return {
        "profile": profile_data,
        "filters": filters,
        "empty": False,
        "accuracy": accuracy_data,
        "rating_trend": rating_trend,
    }
