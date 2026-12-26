"""Persistent, serial Stockfish analysis jobs with depth-specific caching."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import chess.engine
from sqlalchemy import select
from sqlalchemy.orm import Session

from chess_tracker.analysis import (
    ANALYSIS_SCHEMA_VERSION,
    DEEP_PASS_EXTRA_DEPTH,
    evaluate_game,
    evaluate_mistake_detail,
)
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis


def engine_identity(engine: chess.engine.SimpleEngine) -> tuple[str, str]:
    """Return the UCI engine name and a version string for cache provenance."""
    identity = engine.id
    name = str(identity.get("name") or identity.get("author") or "unknown-engine")
    version_match = re.search(r"(?:^|\s)(?:v)?(\d+(?:\.\d+)*)$", name)
    version = version_match.group(1) if version_match else str(identity.get("version") or "unknown")
    return name, version


def _apply_deep_pass(
    moves: list[MoveAnalysis],
    engine: chess.engine.SimpleEngine,
    deep_depth: int,
) -> None:
    """Enrich mistakes and blunders with MultiPV 3, longer PVs, and refutation lines."""
    for move in moves:
        if move.classification not in {"mistake", "blunder"}:
            continue
        detail = evaluate_mistake_detail(
            move.fen,
            move.uci,
            engine,
            deep_depth,
        )
        move.multipv_lines = list(detail.multipv_lines)
        move.refutation_line_uci = list(detail.refutation_line_uci)
        move.mate_before = detail.mate_before
        move.mate_after = detail.mate_after


def analyze_game_record(
    session: Session,
    game: Game,
    engine: chess.engine.SimpleEngine,
    depth: int,
    *,
    engine_id: str | None = None,
    engine_version: str | None = None,
) -> GameAnalysis:
    """Analyze one stored game or return/upgrade its completed cached analysis."""
    if depth < 1:
        raise ValueError("analysis depth must be positive")
    identity, detected_version = engine_identity(engine)
    identity = engine_id or identity
    version = engine_version or detected_version
    deep_depth = depth + DEEP_PASS_EXTRA_DEPTH
    analysis = session.scalar(
        select(GameAnalysis).where(
            GameAnalysis.game_id == game.id,
            GameAnalysis.engine_name == identity,
            GameAnalysis.engine_version == version,
            GameAnalysis.depth == depth,
        )
    )
    if analysis is not None and analysis.status == "complete":
        if analysis.schema_version >= ANALYSIS_SCHEMA_VERSION:
            return analysis
        # Upgrade existing v1 completed rows in place via pass 2 on mistakes/blunders only.
        _apply_deep_pass(analysis.moves, engine, deep_depth)
        analysis.schema_version = ANALYSIS_SCHEMA_VERSION
        analysis.completed_at = datetime.now(UTC)
        session.commit()
        return analysis

    if analysis is None:
        analysis = GameAnalysis(
            game_id=game.id,
            engine_name=identity,
            engine_version=version,
            depth=depth,
            schema_version=ANALYSIS_SCHEMA_VERSION,
            status="queued",
        )
        session.add(analysis)
        session.flush()
    else:
        analysis.moves.clear()
        analysis.schema_version = ANALYSIS_SCHEMA_VERSION
    analysis.status = "running"
    analysis.error = None
    session.commit()

    try:
        result = evaluate_game(game.raw_pgn, engine, depth)
        analysis.white_accuracy = result.white_accuracy
        analysis.black_accuracy = result.black_accuracy
        move_models = [
            MoveAnalysis(
                ply=move.ply,
                fen=move.fen,
                san=move.san,
                uci=move.uci,
                best_move_uci=move.best_move_uci,
                best_line_uci=list(move.best_line_uci),
                eval_before_cp=move.eval_before_cp,
                eval_after_cp=move.eval_after_cp,
                centipawn_loss=move.centipawn_loss,
                classification=move.classification,
                phase=move.phase,
                critical=move.critical,
                mate_before=move.mate_before,
                mate_after=move.mate_after,
            )
            for move in result.moves
        ]
        _apply_deep_pass(move_models, engine, deep_depth)
        analysis.moves.extend(move_models)
        analysis.status = "complete"
        analysis.completed_at = datetime.now(UTC)
        session.commit()
        return analysis
    except Exception as exc:
        session.rollback()
        failed = session.scalar(
            select(GameAnalysis).where(
                GameAnalysis.game_id == game.id,
                GameAnalysis.engine_name == identity,
                GameAnalysis.engine_version == version,
                GameAnalysis.depth == depth,
            )
        )
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:2000]
            session.commit()
        raise


def run_pending_analyses(
    session: Session,
    stockfish_path: str,
    depth: int,
    *,
    limit: int | None = None,
) -> int:
    """Process uncached or pre-v2 games serially, using one Stockfish process per batch."""
    if depth < 1:
        raise ValueError("analysis depth must be positive")
    # The engine identity is only known after startup; inspect once, then select the queue.
    with chess.engine.SimpleEngine.popen_uci(stockfish_path) as engine:
        engine.configure({"Threads": 1})
        identity, version = engine_identity(engine)
        completed_ids = select(GameAnalysis.game_id).where(
            GameAnalysis.engine_name == identity,
            GameAnalysis.engine_version == version,
            GameAnalysis.depth == depth,
            GameAnalysis.status == "complete",
            GameAnalysis.schema_version >= ANALYSIS_SCHEMA_VERSION,
        )
        query = select(Game).where(~Game.id.in_(completed_ids)).order_by(Game.id)
        if limit is not None:
            query = query.limit(limit)
        games = list(session.scalars(query))
        for game in games:
            analyze_game_record(
                session, game, engine, depth, engine_id=identity, engine_version=version
            )
        return len(games)
