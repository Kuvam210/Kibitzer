"""Database tables for immutable imported games and incremental cursors."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Shared SQLAlchemy metadata used by Alembic migrations."""


class Game(Base):
    """One imported game, with its original PGN kept as source data."""

    __tablename__ = "games"
    __table_args__ = (
        UniqueConstraint("platform", "external_id", name="uq_games_platform_external_id"),
        Index("ix_games_played_at_utc", "played_at_utc"),
        Index("ix_games_platform", "platform"),
        Index("ix_games_time_control", "time_control"),
        Index("ix_games_user_color", "user_color"),
        Index("ix_games_platform_played_at_utc", "platform", "played_at_utc"),
        Index("ix_games_time_control_played_at_utc", "time_control", "played_at_utc"),
        Index("ix_games_user_color_played_at_utc", "user_color", "played_at_utc"),
        Index("ix_games_opening", "opening"),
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
    played_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    analyses: Mapped[list["GameAnalysis"]] = relationship(
        back_populates="game", cascade="all, delete-orphan"
    )


class GameAnalysis(Base):
    """One cached fixed-depth analysis for a game and engine identity."""

    __tablename__ = "game_analyses"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "engine_name",
            "engine_version",
            "depth",
            name="uq_analysis_game_engine_version_depth",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    engine_name: Mapped[str] = mapped_column(String(100), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(50), nullable=False, default="unknown")
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    white_accuracy: Mapped[float | None]
    black_accuracy: Mapped[float | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    game: Mapped[Game] = relationship(back_populates="analyses")
    moves: Mapped[list["MoveAnalysis"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="MoveAnalysis.ply"
    )


class MoveAnalysis(Base):
    """Stockfish evidence and deterministic move annotations."""

    __tablename__ = "move_analyses"
    __table_args__ = (UniqueConstraint("analysis_id", "ply", name="uq_move_analysis_ply"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("game_analyses.id", ondelete="CASCADE"), nullable=False
    )
    ply: Mapped[int] = mapped_column(Integer, nullable=False)
    fen: Mapped[str] = mapped_column(Text, nullable=False)
    san: Mapped[str] = mapped_column(String(20), nullable=False)
    uci: Mapped[str] = mapped_column(String(10), nullable=False)
    best_move_uci: Mapped[str | None] = mapped_column(String(10))
    best_line_uci: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    eval_before_cp: Mapped[int] = mapped_column(Integer, nullable=False)
    eval_after_cp: Mapped[int] = mapped_column(Integer, nullable=False)
    centipawn_loss: Mapped[int] = mapped_column(Integer, nullable=False)
    classification: Mapped[str] = mapped_column(String(20), nullable=False)
    phase: Mapped[str] = mapped_column(String(20), nullable=False)
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    multipv_lines: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    refutation_line_uci: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    mate_before: Mapped[int | None] = mapped_column(Integer)
    mate_after: Mapped[int | None] = mapped_column(Integer)
    analysis: Mapped[GameAnalysis] = relationship(back_populates="moves")
    verifications: Mapped[list["MoveVerification"]] = relationship(cascade="all, delete-orphan")


class MoveVerification(Base):
    """Independent root-search evidence for a saved flag, versioned by verification policy."""

    __tablename__ = "move_verifications"
    __table_args__ = (
        CheckConstraint("status IN ('confirmed', 'unstable')", name="ck_move_verification_status"),
        Index("ix_move_verifications_policy_status", "policy_version", "status"),
    )

    move_id: Mapped[int] = mapped_column(
        ForeignKey("move_analyses.id", ondelete="CASCADE"), primary_key=True
    )
    policy_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    engine_name: Mapped[str] = mapped_column(String(100), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(50), nullable=False)
    hash_mb: Mapped[int] = mapped_column(Integer, nullable=False)
    threads: Mapped[int] = mapped_column(Integer, nullable=False)
    preferred_uci: Mapped[str | None] = mapped_column(String(10))
    played_uci: Mapped[str] = mapped_column(String(10), nullable=False)
    checks: Mapped[list[dict[str, int | None]]] = mapped_column(JSON, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CoachUsage(Base):
    """One paid request reservation, including retries and ambiguous failures."""

    __tablename__ = "coach_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    reserved_microusd: Mapped[int] = mapped_column(Integer, nullable=False)


class GroqRequest(Base):
    """One reserved Groq HTTP attempt and its token usage."""

    __tablename__ = "coach_groq_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cooldown_until_ms: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )


class GroqAnswer(Base):
    """An accepted Groq proposal for a specific model and complete prompt."""

    __tablename__ = "coach_groq_answers"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal: Mapped[str] = mapped_column(Text, nullable=False)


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
