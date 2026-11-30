"""Database tables for immutable imported games and incremental cursors."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Shared SQLAlchemy metadata used by Alembic migrations."""


class Game(Base):
    """One imported game, with its original PGN kept as source data."""

    __tablename__ = "games"
    __table_args__ = (
        UniqueConstraint("platform", "external_id", name="uq_games_platform_external_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    external_id: Mapped[str] = mapped_column(String(100), nullable=False)
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    raw_pgn: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    user_color: Mapped[str] = mapped_column(String(10), nullable=False)
    played_date: Mapped[str | None] = mapped_column(String(10))
    utc_time: Mapped[str | None] = mapped_column(String(8))
    white: Mapped[str] = mapped_column(String(100), nullable=False)
    black: Mapped[str] = mapped_column(String(100), nullable=False)
    white_rating: Mapped[int | None] = mapped_column(Integer)
    black_rating: Mapped[int | None] = mapped_column(Integer)
    time_control: Mapped[str | None] = mapped_column(String(40))
    opening: Mapped[str | None] = mapped_column(String(200))
    moves_san: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    clocks_seconds: Mapped[list[float | None]] = mapped_column(JSON, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ImportCursor(Base):
    """The last successful synchronization point for one platform account."""

    __tablename__ = "import_cursors"
    __table_args__ = (
        UniqueConstraint("platform", "username", name="uq_import_cursors_platform_username"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ArchiveState(Base):
    """Conditional-request metadata for one Chess.com monthly archive."""

    __tablename__ = "archive_states"
    __table_args__ = (
        UniqueConstraint(
            "platform", "username", "archive_url", name="uq_archive_states_account_archive"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    archive_url: Mapped[str] = mapped_column(String(300), nullable=False)
    etag: Mapped[str | None] = mapped_column(String(200))
    last_modified: Mapped[str | None] = mapped_column(String(100))
