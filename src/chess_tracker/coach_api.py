"""Coach API for completed local engine analyses."""

from typing import Annotated

import chess
import chess.engine
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from chess_tracker.analysis_jobs import engine_identity
from chess_tracker.analytics_api import get_session
from chess_tracker.coach import Coach, CoachResult, build_prompt
from chess_tracker.coach_provider import coach_provider
from chess_tracker.config import get_settings
from chess_tracker.models import GameAnalysis, MoveAnalysis

router = APIRouter(prefix="/api/coach")
DbSession = Annotated[Session, Depends(get_session)]
Depth = Annotated[int | None, Query(ge=1, le=40)]


def _search_reply(
    board: chess.Board, analysis: GameAnalysis, stockfish_path: str
) -> tuple[str, ...]:
    try:
        with chess.engine.SimpleEngine.popen_uci(stockfish_path) as engine:
            if engine_identity(engine) != (analysis.engine_name, analysis.engine_version):
                raise HTTPException(409, "A missing reply requires the same Stockfish version")
            engine.configure({"Threads": 1})
            result = engine.analyse(board, chess.engine.Limit(depth=analysis.depth))
    except (OSError, chess.engine.EngineError, TimeoutError) as error:
        raise HTTPException(503, "Stockfish could not fill the missing reply line") from error
    return tuple(move.uci() for move in result.get("pv", ()))


def _completed(
    session: Session, game_id: int, engine_version: str | None, depth: int | None
) -> GameAnalysis:
    if (engine_version is None) != (depth is None):
        raise HTTPException(422, "Select engine_version and depth together")
    query = select(GameAnalysis).where(
        GameAnalysis.game_id == game_id, GameAnalysis.status == "complete"
    )
    if engine_version is not None:
        query = query.where(
            GameAnalysis.engine_version == engine_version, GameAnalysis.depth == depth
        )
    analysis = session.scalar(
        query.order_by(
            func.coalesce(GameAnalysis.completed_at, GameAnalysis.created_at).desc(),
            GameAnalysis.id.desc(),
        ).limit(1)
    )
    if analysis is None:
        raise HTTPException(404, "No completed engine analysis for this game and profile")
    return analysis


def _explain(
    session: Session,
    analysis: GameAnalysis,
    moves: list[MoveAnalysis],
    include_notes: bool,
    *,
    summary: bool = False,
) -> CoachResult:
    settings = get_settings()
    try:
        prompt = build_prompt(
            analysis,
            moves,
            include_notes=include_notes,
            summary=summary,
            search_reply=lambda board: _search_reply(board, analysis, settings.stockfish_path),
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    bind = session.get_bind()
    if not isinstance(bind, Engine):
        bind = bind.engine
    try:
        provider = coach_provider(settings, bind)
    except ValueError as error:
        raise HTTPException(503, str(error)) from error
    return Coach(provider).explain(prompt)


@router.post("/games/{game_id}/moves/{ply}")
def explain_move(
    game_id: int,
    ply: int,
    session: DbSession,
    include_notes: bool = True,
    engine_version: str | None = None,
    depth: Depth = None,
) -> CoachResult:
    analysis = _completed(session, game_id, engine_version, depth)
    move = session.scalar(
        select(MoveAnalysis).where(
            MoveAnalysis.analysis_id == analysis.id,
            MoveAnalysis.ply == ply,
        )
    )
    if move is None:
        raise HTTPException(404, "This move has no stored engine analysis")
    return _explain(session, analysis, [move], include_notes)


@router.post("/games/{game_id}/summary")
def summarize_game(
    game_id: int,
    session: DbSession,
    include_notes: bool = True,
    engine_version: str | None = None,
    depth: Depth = None,
) -> CoachResult:
    analysis = _completed(session, game_id, engine_version, depth)
    color = analysis.game.user_color
    if color not in {"white", "black"}:
        raise HTTPException(409, "This game has no tracked player color")
    moves = [move for move in analysis.moves if (move.ply % 2 == 1) == (color == "white")]
    return _explain(session, analysis, moves, include_notes, summary=True)
