"""Database engine and game persistence helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from chess_tracker import demo_database
from chess_tracker.importers.pgn import ParsedGame
from chess_tracker.models import ArchiveState, Game, ImportCursor


def make_engine(database_url: str, *, allow_demo: bool = False) -> Engine:
    """Create an engine and make the parent directory for local SQLite files."""
    url = make_url(database_url)
    path = demo_database.sqlite_path(database_url)
    is_file_uri = url.get_backend_name() == "sqlite" and bool(
        url.database and url.database.startswith("file:") and url.database != "file::memory:"
    )
    if allow_demo:
        if path is None or not demo_database.is_demo_database(path):
            raise ValueError("Expected a marked demo database")
    elif is_file_uri:
        raise ValueError("SQLite file URIs are reserved for the marked demo database")
    elif path is not None and (
        path == demo_database.demo_database_path().resolve() or demo_database.is_demo_database(path)
    ):
        raise ValueError("Cannot use a demo database for real games")
    if path is not None and not allow_demo:
        path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(database_url, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create explicit sessions so callers control transaction boundaries."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def save_games(session: Session, platform: str, username: str, games: list[ParsedGame]) -> int:
    """Insert unseen games only; never update an existing raw PGN."""
    inserted = 0
    existing_ids = (
        set(
            session.scalars(
                select(Game.external_id).where(
                    Game.platform == platform,
                    Game.external_id.in_([game.external_id for game in games]),
                )
            )
        )
        if games
        else set()
    )
    legacy_ids = sorted(
        {game.legacy_external_id for game in games if game.legacy_external_id is not None}
    )
    existing_legacy_rows: dict[str, Game] = {}
    for offset in range(0, len(legacy_ids), 500):
        ids = legacy_ids[offset : offset + 500]
        existing_legacy_rows.update(
            {
                game.external_id: game
                for game in session.scalars(
                    select(Game).where(Game.platform == platform, Game.external_id.in_(ids))
                )
            }
        )
    for game in games:
        if game.external_id in existing_ids:
            continue
        legacy_id = game.legacy_external_id
        legacy = existing_legacy_rows.get(legacy_id) if legacy_id is not None else None
        if legacy_id is not None and legacy is not None and legacy.raw_pgn == game.raw_pgn:
            legacy.external_id = game.external_id
            del existing_legacy_rows[legacy_id]
            existing_ids.discard(legacy_id)
            existing_ids.add(game.external_id)
            continue
        session.add(
            Game(
                platform=platform,
                external_id=game.external_id,
                username=username,
                raw_pgn=game.raw_pgn,
                result=game.result,
                user_color=(
                    "white"
                    if game.white.casefold() == username.casefold()
                    else "black"
                    if game.black.casefold() == username.casefold()
                    else "unknown"
                ),
                played_date=game.date,
                utc_time=game.utc_time,
                played_at_utc=_played_at_utc(game.date, game.utc_time),
                white=game.white,
                black=game.black,
                white_rating=game.white_rating,
                black_rating=game.black_rating,
                time_control=game.time_control,
                opening=game.opening,
                moves_san=list(game.moves_san),
                clocks_seconds=list(game.clocks_seconds),
            )
        )
        existing_ids.add(game.external_id)
        inserted += 1
    session.flush()
    return inserted


def _played_at_utc(date_value: str | None, time_value: str | None) -> datetime | None:
    """Parse PGN UTC date/time without guessing when either value is missing or invalid."""
    if not date_value or not time_value:
        return None
    try:
        timestamp = datetime.fromisoformat(f"{date_value.replace('.', '-')}T{time_value}")
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def get_cursor(session: Session, platform: str, username: str) -> datetime | None:
    """Return the previous UTC sync time for one account, if it exists."""
    cursor = session.scalar(
        select(ImportCursor).where(
            ImportCursor.platform == platform,
            ImportCursor.username == username.casefold(),
        )
    )
    return cursor.last_synced_at if cursor else None


def save_cursor(session: Session, platform: str, username: str, when: datetime) -> None:
    """Record a successful sync time in UTC."""
    normalized = username.casefold()
    cursor = session.scalar(
        select(ImportCursor).where(
            ImportCursor.platform == platform,
            ImportCursor.username == normalized,
        )
    )
    if cursor is None:
        cursor = ImportCursor(platform=platform, username=normalized, last_synced_at=when)
        session.add(cursor)
    else:
        cursor.last_synced_at = when
    session.flush()


def get_archive_states(session: Session, platform: str, username: str) -> dict[str, ArchiveState]:
    """Load known archive validators for one account."""
    rows = session.scalars(
        select(ArchiveState).where(
            ArchiveState.platform == platform,
            ArchiveState.username == username.casefold(),
        )
    )
    return {row.archive_url: row for row in rows}


def save_archive_state(
    session: Session,
    platform: str,
    username: str,
    archive_url: str,
    etag: str | None,
    last_modified: str | None,
) -> None:
    """Store a monthly archive's validators for the next conditional request."""
    account_name = username.casefold()
    state = session.scalar(
        select(ArchiveState).where(
            ArchiveState.platform == platform,
            ArchiveState.username == account_name,
            ArchiveState.archive_url == archive_url,
        )
    )
    if state is None:
        state = ArchiveState(
            platform=platform,
            username=account_name,
            archive_url=archive_url,
            etag=etag,
            last_modified=last_modified,
        )
        session.add(state)
    else:
        state.etag = etag
        state.last_modified = last_modified
    session.flush()


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp for sync cursors."""
    return datetime.now(UTC)
