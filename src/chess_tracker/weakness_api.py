"""HTTP endpoint for rule-based weakness detection reports."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from chess_tracker import analytics_api
from chess_tracker.weakness_report import build_weakness_report

router = APIRouter()


@router.get("/api/weaknesses")
def weaknesses(
    session: Annotated[Session, Depends(analytics_api.get_session)],
    start_date: date | None = None,
    end_date: date | None = None,
    platform: str | None = None,
    time_control: str | None = None,
    colour: str | None = Query(default=None, pattern="^(white|black)$"),
    timezone: str | None = None,
    engine_version: str | None = None,
    depth: int | None = Query(default=None, ge=1, le=40),
    include_decided: bool = False,
    include_unstable: bool = False,
) -> dict[str, Any]:
    """Return ranked weakness patterns for one completed engine profile at a time."""
    timezone_name = timezone or analytics_api.get_settings().user_timezone
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(
            status_code=422, detail="timezone must be a valid IANA timezone"
        ) from None
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must be on or before end_date")
    return build_weakness_report(
        session,
        start_date=start_date,
        end_date=end_date,
        platform=platform,
        time_control=time_control,
        colour=colour,
        timezone_name=timezone_name,
        engine_version=engine_version,
        depth=depth,
        include_decided=include_decided,
        include_unstable=include_unstable,
    )
