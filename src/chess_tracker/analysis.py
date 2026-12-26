"""Fixed-depth Stockfish evaluation and derived move labels."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Any

import chess
import chess.engine
import chess.pgn

from chess_tracker.thresholds import (
    BEST_MAX_LOSS_CP,
    ENDGAME_MAX_NON_PAWN_MATERIAL,
    GOOD_MAX_LOSS_CP,
    INACCURACY_MAX_LOSS_CP,
    MISTAKE_MAX_LOSS_CP,
    OPENING_MAX_PLY,
)
from chess_tracker.thresholds import (
    CRITICAL_LOSS_CP as CRITICAL_LOSS_CP,
)
from chess_tracker.thresholds import (
    MATE_SCORE_CP as MATE_SCORE_CP,
)

ANALYSIS_SCHEMA_VERSION = 2
DEEP_PASS_EXTRA_DEPTH = 2
DEEP_PASS_MULTIPV = 3
DEEP_PASS_MAX_PV_PLIES = 10


@dataclass(frozen=True)
class MoveEvaluation:
    """Engine evidence and deterministic labels for one played move."""

    ply: int
    fen: str
    san: str
    uci: str
    best_move_uci: str | None
    best_line_uci: tuple[str, ...]
    eval_before_cp: int
    eval_after_cp: int
    centipawn_loss: int
    classification: str
    phase: str
    critical: bool
    mate_before: int | None = None
    mate_after: int | None = None
    multipv_lines: tuple[dict[str, Any], ...] = ()
    refutation_line_uci: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeepMistakeDetail:
    """Deeper pass MultiPV and refutation line evidence for a mistake or blunder."""

    multipv_lines: tuple[dict[str, Any], ...]
    refutation_line_uci: tuple[str, ...]
    mate_before: int | None
    mate_after: int | None


@dataclass(frozen=True)
class GameEvaluation:
    """All move evaluations and per-side accuracy for one finished game."""

    moves: tuple[MoveEvaluation, ...]
    white_accuracy: float
    black_accuracy: float


def classify_loss(centipawn_loss: int) -> str:
    """Map centipawn loss to stable labels, with thresholds in centipawns."""
    if centipawn_loss <= BEST_MAX_LOSS_CP:
        return "best"
    if centipawn_loss <= GOOD_MAX_LOSS_CP:
        return "good"
    if centipawn_loss <= INACCURACY_MAX_LOSS_CP:
        return "inaccuracy"
    if centipawn_loss <= MISTAKE_MAX_LOSS_CP:
        return "mistake"
    return "blunder"


def move_accuracy(centipawn_loss: int) -> float:
    """Return a bounded 0–100 score using the documented logistic mapping."""
    exponent = 0.00368208 * max(0, centipawn_loss)
    if exponent > 700:
        return 0.0
    return 200.0 / (1.0 + math.exp(exponent))


def _phase(board: chess.Board, ply: int) -> str:
    """Use a simple material threshold after the move, with an opening cap."""
    non_pawn_material = sum(
        len(board.pieces(piece_type, color)) * value
        for piece_type, value in (
            (chess.QUEEN, 9),
            (chess.ROOK, 5),
            (chess.BISHOP, 3),
            (chess.KNIGHT, 3),
        )
        for color in chess.COLORS
    )
    if non_pawn_material <= ENDGAME_MAX_NON_PAWN_MATERIAL:
        return "endgame"
    if ply <= OPENING_MAX_PLY:
        return "opening"
    return "middlegame"


def _score_cp(info: chess.engine.InfoDict, pov: chess.Color) -> int:
    score = info["score"].pov(pov).score(mate_score=MATE_SCORE_CP)
    if score is None:
        raise ValueError("Stockfish returned no score for a non-terminal position")
    return score


def _mate_distance(info: chess.engine.InfoDict, pov: chess.Color) -> int | None:
    return info["score"].pov(pov).mate()


def evaluate_mistake_detail(
    fen: str,
    played_uci: str,
    engine: chess.engine.SimpleEngine,
    deep_depth: int,
    *,
    multipv: int = DEEP_PASS_MULTIPV,
    max_pv_plies: int = DEEP_PASS_MAX_PV_PLIES,
) -> DeepMistakeDetail:
    """Run a deeper MultiPV pass before the move and find the refutation line after it."""
    board = chess.Board(fen)
    mover = board.turn
    raw_multi = engine.analyse(board, chess.engine.Limit(depth=deep_depth), multipv=multipv)
    infos = raw_multi if isinstance(raw_multi, list) else [raw_multi]
    lines: list[dict[str, Any]] = []
    mate_before: int | None = None
    for idx, info in enumerate(infos, start=1):
        line_mate = _mate_distance(info, mover)
        if idx == 1:
            mate_before = line_mate
        lines.append(
            {
                "rank": idx,
                "score_cp": _score_cp(info, mover),
                "mate": line_mate,
                "pv": [move.uci() for move in info.get("pv", [])[:max_pv_plies]],
            }
        )

    after_board = board.copy(stack=False)
    after_board.push(chess.Move.from_uci(played_uci))
    outcome = after_board.outcome(claim_draw=False)
    if outcome is not None:
        mate_after: int | None = 0 if outcome.winner == mover else None
        refutation: tuple[str, ...] = ()
    else:
        ref_info = engine.analyse(after_board, chess.engine.Limit(depth=deep_depth))
        mate_after = _mate_distance(ref_info, mover)
        refutation = tuple(move.uci() for move in ref_info.get("pv", [])[:max_pv_plies])

    return DeepMistakeDetail(
        multipv_lines=tuple(lines),
        refutation_line_uci=refutation,
        mate_before=mate_before,
        mate_after=mate_after,
    )


def evaluate_game(raw_pgn: str, engine: chess.engine.SimpleEngine, depth: int) -> GameEvaluation:
    """Evaluate each move at one fixed depth, reusing each position's score/PV."""
    if depth < 1:
        raise ValueError("analysis depth must be positive")
    if "Clear Hash" in engine.options:
        engine.configure({"Clear Hash": None})
    game = chess.pgn.read_game(io.StringIO(raw_pgn))
    if game is None or game.errors:
        raise ValueError("stored PGN is malformed")
    board = game.board()
    before_info = engine.analyse(board, chess.engine.Limit(depth=depth))
    evaluations: list[MoveEvaluation] = []
    accuracy_by_color: dict[chess.Color, list[float]] = {chess.WHITE: [], chess.BLACK: []}
    final_ply = game.end().ply()

    for ply, move in enumerate(game.mainline(), start=1):
        mover = board.turn
        before_cp = _score_cp(before_info, mover)
        mate_before = _mate_distance(before_info, mover)
        fen = board.fen()
        san = board.san(move.move)
        pv = tuple(item.uci() for item in before_info.get("pv", []))
        best_move = pv[0] if pv else None
        board.push(move.move)
        after_info: chess.engine.InfoDict | None = None

        outcome = board.outcome(claim_draw=False)
        if outcome is not None:
            if outcome.winner is None:
                after_cp = 0
                mate_after: int | None = None
            else:
                after_cp = MATE_SCORE_CP if outcome.winner == mover else -MATE_SCORE_CP
                mate_after = 0 if outcome.winner == mover else None
        else:
            after_info = engine.analyse(board, chess.engine.Limit(depth=depth))
            after_cp = _score_cp(after_info, mover)
            mate_after = _mate_distance(after_info, mover)

        loss = max(0, before_cp - after_cp)
        accuracy_by_color[mover].append(move_accuracy(loss))
        evaluations.append(
            MoveEvaluation(
                ply=ply,
                fen=fen,
                san=san,
                uci=move.move.uci(),
                best_move_uci=best_move,
                best_line_uci=pv,
                eval_before_cp=before_cp,
                eval_after_cp=after_cp,
                centipawn_loss=loss,
                classification=classify_loss(loss),
                phase=_phase(board, ply),
                critical=loss >= CRITICAL_LOSS_CP,
                mate_before=mate_before,
                mate_after=mate_after,
            )
        )
        if ply < final_ply:
            if after_info is None:
                raise ValueError("stored PGN continues after a terminal position")
            before_info = after_info

    def side_accuracy(color: chess.Color) -> float:
        scores = accuracy_by_color[color]
        return round(sum(scores) / len(scores), 2) if scores else 100.0

    return GameEvaluation(
        moves=tuple(evaluations),
        white_accuracy=side_accuracy(chess.WHITE),
        black_accuracy=side_accuracy(chess.BLACK),
    )
