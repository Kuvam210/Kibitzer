"""Deterministic rule-based weakness pattern tagging from Stockfish evidence."""

from __future__ import annotations

from dataclasses import dataclass

import chess

from chess_tracker.thresholds import (
    ENDGAME_DROPPED_AFTER_CP,
    ENDGAME_WINNING_BEFORE_CP,
    EQUAL_TRADE_MIN_LOSS_CP,
    KING_SAFETY_CHECK_MIN_LOSS_CP,
    KING_SAFETY_SHIELD_MIN_LOSS_CP,
    TACTIC_MIN_LOSS_CP,
)
from chess_tracker.thresholds import (
    MATE_THRESHOLD_CP as MATE_THRESHOLD_CP,
)
from chess_tracker.thresholds import (
    MIN_MISTAKE_LOSS_CP as MIN_MISTAKE_LOSS_CP,
)

MISSED_MATE = "missed_mate"
MISSED_FORK = "missed_fork"
HANGING_PIECE = "hanging_piece"
MISSED_TACTIC = "missed_tactic"
ENDGAME_CONVERSION = "endgame_conversion"
KING_SAFETY = "king_safety"
BAD_TRADE = "bad_trade"

NO_PATTERN_LABEL = "No pattern found"

PATTERN_LABELS: dict[str, str] = {
    MISSED_MATE: "Missed mate",
    MISSED_FORK: "Missed fork",
    HANGING_PIECE: "Hanging piece",
    MISSED_TACTIC: "Missed tactic",
    ENDGAME_CONVERSION: "Endgame conversion failure",
    KING_SAFETY: "King safety lapse",
    BAD_TRADE: "Bad trade",
}

PIECE_VALUES: dict[chess.PieceType, int] = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}

MAX_PV_PLIES = 6


@dataclass(frozen=True)
class MoveEvidence:
    """Stored Stockfish evidence for one played move."""

    fen: str
    uci: str
    best_move_uci: str | None
    best_line_uci: tuple[str, ...]
    eval_before_cp: int
    eval_after_cp: int
    centipawn_loss: int
    classification: str
    phase: str


@dataclass(frozen=True)
class PatternMatch:
    """One deterministic pattern tag with its firing rule ID and evidence reason."""

    pattern: str
    rule: str
    reason: str


def _parse_move(board: chess.Board, uci: str | None) -> chess.Move | None:
    if not uci:
        return None
    try:
        move = chess.Move.from_uci(uci)
    except ValueError:
        return None
    return move if move in board.legal_moves else None


def _parse_pv(board: chess.Board, pv_uci: tuple[str, ...]) -> list[chess.Move]:
    replay = board.copy(stack=False)
    moves: list[chess.Move] = []
    for uci in pv_uci[:MAX_PV_PLIES]:
        move = _parse_move(replay, uci)
        if move is None:
            break
        moves.append(move)
        replay.push(move)
    return moves


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    total = 0
    for piece_type, value in PIECE_VALUES.items():
        if piece_type == chess.KING:
            continue
        total += len(board.pieces(piece_type, color)) * value
        total -= len(board.pieces(piece_type, not color)) * value
    return total


def _captured_value(board: chess.Board, move: chess.Move) -> int:
    if not board.is_capture(move):
        return 0
    if board.is_en_passant(move):
        return PIECE_VALUES[chess.PAWN]
    piece = board.piece_at(move.to_square)
    return PIECE_VALUES[piece.piece_type] if piece is not None else 0


def _fork_targets(board_after_move: chess.Board, move: chess.Move, mover: chess.Color) -> list[str]:
    """Return enemy pieces forked by the moved piece if the landing square is safe enough."""
    attacker = board_after_move.piece_at(move.to_square)
    if attacker is None or attacker.color != mover:
        return []
    attacker_value = PIECE_VALUES[attacker.piece_type]
    opponent = not mover
    is_defended = board_after_move.is_attacked_by(mover, move.to_square)
    for reply in board_after_move.legal_moves:
        if reply.to_square != move.to_square:
            continue
        capturer = board_after_move.piece_at(reply.from_square)
        capturer_value = PIECE_VALUES[capturer.piece_type] if capturer is not None else 0
        if not is_defended or capturer_value < attacker_value:
            return []

    targets: list[str] = []
    for sq in board_after_move.attacks(move.to_square):
        target = board_after_move.piece_at(sq)
        if target is None or target.color != opponent:
            continue
        if target.piece_type == chess.KING:
            targets.append(f"K@{chess.square_name(sq)}")
            continue
        target_value = PIECE_VALUES[target.piece_type]
        if target_value < 3:
            continue
        target_defended = board_after_move.is_attacked_by(opponent, sq)
        if not target_defended or target_value > attacker_value:
            targets.append(f"{target.symbol().upper()}@{chess.square_name(sq)}")
    return targets


def _hanging_squares(
    board_after_move: chess.Board, mover: chess.Color
) -> dict[chess.Square, tuple[chess.PieceType, str]]:
    """Find friendly minor/major pieces left undefended or attacked by a cheaper piece."""
    hanging: dict[chess.Square, tuple[chess.PieceType, str]] = {}
    legal_captures_by_target: dict[chess.Square, list[chess.Move]] = {}
    for reply in board_after_move.legal_moves:
        if board_after_move.is_capture(reply):
            legal_captures_by_target.setdefault(reply.to_square, []).append(reply)

    for sq, captures in legal_captures_by_target.items():
        piece = board_after_move.piece_at(sq)
        if piece is None or piece.color != mover:
            continue
        piece_value = PIECE_VALUES[piece.piece_type]
        if piece_value < 3 or piece.piece_type == chess.KING:
            continue
        defended = board_after_move.is_attacked_by(mover, sq)
        cheaper_attacker = any(
            (attacker := board_after_move.piece_at(cap.from_square)) is not None
            and PIECE_VALUES[attacker.piece_type] < piece_value
            for cap in captures
        )
        if not defended:
            hanging[sq] = (
                piece.piece_type,
                f"hanging_piece:undefended|{piece.symbol().upper()} on {chess.square_name(sq)} "
                "undefended",
            )
        elif cheaper_attacker:
            hanging[sq] = (
                piece.piece_type,
                f"hanging_piece:cheaper_attacker|{piece.symbol().upper()} on "
                f"{chess.square_name(sq)} attacked by lower-value piece",
            )
    return hanging


def _king_zone(king_sq: chess.Square) -> set[chess.Square]:
    file_idx = chess.square_file(king_sq)
    rank_idx = chess.square_rank(king_sq)
    zone: set[chess.Square] = set()
    for df in (-1, 0, 1):
        for dr in (-1, 0, 1):
            nf, nr = file_idx + df, rank_idx + dr
            if 0 <= nf < 8 and 0 <= nr < 8:
                zone.add(chess.square(nf, nr))
    return zone


def _king_zone_attackers(board: chess.Board, defender: chess.Color) -> int:
    king_sq = board.king(defender)
    if king_sq is None:
        return 0
    opponent = not defender
    zone = _king_zone(king_sq)
    attackers: set[chess.Square] = set()
    for sq in zone:
        for attacker_sq in board.attackers(opponent, sq):
            piece = board.piece_at(attacker_sq)
            if piece is not None and piece.piece_type != chess.PAWN:
                attackers.add(attacker_sq)
    return len(attackers)


def _is_king_shield_move(board_before: chess.Board, move: chess.Move, mover: chess.Color) -> bool:
    king_sq = board_before.king(mover)
    piece = board_before.piece_at(move.from_square)
    if king_sq is None or piece is None:
        return False
    if piece.piece_type == chess.KING:
        return not board_before.is_castling(move)
    if piece.piece_type != chess.PAWN:
        return False
    kf, kr = chess.square_file(king_sq), chess.square_rank(king_sq)
    pf, pr = chess.square_file(move.from_square), chess.square_rank(move.from_square)
    forward = 1 if mover == chess.WHITE else -1
    return abs(pf - kf) <= 1 and (pr - kr) * forward in {1, 2}


def _check_missed_mate(evidence: MoveEvidence) -> PatternMatch | None:
    if evidence.eval_before_cp >= MATE_THRESHOLD_CP and evidence.eval_after_cp < MATE_THRESHOLD_CP:
        return PatternMatch(
            MISSED_MATE,
            "missed_mate:dropped_forced_mate",
            f"forced mate dropped ({evidence.eval_before_cp} to {evidence.eval_after_cp} cp)",
        )
    return None


def _check_missed_fork(
    board: chess.Board, played: chess.Move, best: chess.Move | None, mover: chess.Color
) -> PatternMatch | None:
    if best is None or played == best:
        return None
    after_best = board.copy(stack=False)
    after_best.push(best)
    best_targets = _fork_targets(after_best, best, mover)
    if len(best_targets) < 2:
        return None
    after_played = board.copy(stack=False)
    after_played.push(played)
    played_targets = _fork_targets(after_played, played, mover)
    if len(played_targets) >= 2:
        return None
    return PatternMatch(
        MISSED_FORK,
        "missed_fork:best_move_fork",
        f"best move {best.uci()} forks {', '.join(best_targets)}",
    )


def _check_hanging_piece(
    board: chess.Board, played: chess.Move, best: chess.Move | None, mover: chess.Color
) -> PatternMatch | None:
    after_played = board.copy(stack=False)
    after_played.push(played)
    played_hanging = _hanging_squares(after_played, mover)
    if not played_hanging:
        return None
    if best is not None:
        after_best = board.copy(stack=False)
        after_best.push(best)
        best_hanging = _hanging_squares(after_best, mover)
    else:
        best_hanging = {}
    new_hanging = [
        reason
        for sq, (piece_type, reason) in sorted(played_hanging.items())
        if best_hanging.get(sq, (None, ""))[0] != piece_type
    ]
    if not new_hanging:
        return None
    rule_id, reason = new_hanging[0].split("|", 1)
    return PatternMatch(HANGING_PIECE, rule_id, reason)


def _check_missed_tactic(
    board: chess.Board, evidence: MoveEvidence, mover: chess.Color
) -> PatternMatch | None:
    if evidence.centipawn_loss < TACTIC_MIN_LOSS_CP:
        return None
    pv_source = evidence.best_line_uci or (
        (evidence.best_move_uci,) if evidence.best_move_uci else ()
    )
    pv_moves = _parse_pv(board, pv_source)
    if not pv_moves:
        return None
    if len(pv_moves) == 1:
        only_move = pv_moves[0]
        captured = _captured_value(board, only_move)
        if captured < 2:
            return None
        after_only = board.copy(stack=False)
        after_only.push(only_move)
        if after_only.is_attacked_by(not mover, only_move.to_square):
            return None
        return PatternMatch(
            MISSED_TACTIC,
            "missed_tactic:single_ply_undefended_capture",
            f"best move {only_move.uci()} wins undefended material (+{captured})",
        )

    baseline = _material_balance(board, mover)
    replay = board.copy(stack=False)
    for move in pv_moves:
        replay.push(move)
    gain = _material_balance(replay, mover) - baseline
    if len(pv_moves) % 2 == 1:
        last_move = pv_moves[-1]
        last_piece = replay.piece_at(last_move.to_square)
        if last_piece is not None and any(
            reply.to_square == last_move.to_square for reply in replay.legal_moves
        ):
            gain -= PIECE_VALUES[last_piece.piece_type]
    if gain < 2:
        return None
    return PatternMatch(
        MISSED_TACTIC,
        "missed_tactic:pv_material_gain",
        f"engine PV {' '.join(m.uci() for m in pv_moves)} gains +{gain} material",
    )


def _check_endgame_conversion(evidence: MoveEvidence) -> PatternMatch | None:
    if (
        evidence.phase == "endgame"
        and evidence.eval_before_cp >= ENDGAME_WINNING_BEFORE_CP
        and evidence.eval_after_cp < ENDGAME_DROPPED_AFTER_CP
    ):
        return PatternMatch(
            ENDGAME_CONVERSION,
            "endgame_conversion:winning_to_unclear",
            f"winning endgame dropped from {evidence.eval_before_cp} to "
            f"{evidence.eval_after_cp} cp",
        )
    return None


def _allows_check(board_after_move: chess.Board) -> bool:
    for reply in board_after_move.legal_moves:
        if board_after_move.gives_check(reply):
            return True
    return False


def _check_king_safety(
    board: chess.Board,
    played: chess.Move,
    best: chess.Move | None,
    evidence: MoveEvidence,
    mover: chess.Color,
) -> PatternMatch | None:
    if (
        evidence.eval_before_cp > -MATE_THRESHOLD_CP
        and evidence.eval_after_cp <= -MATE_THRESHOLD_CP
    ):
        return PatternMatch(
            KING_SAFETY,
            "king_safety:signal_A",
            f"walked into forced mate ({evidence.eval_after_cp} cp)",
        )
    if evidence.phase == "endgame":
        return None
    after_played = board.copy(stack=False)
    after_played.push(played)
    attackers_after = _king_zone_attackers(after_played, mover)
    if best is not None:
        after_best = board.copy(stack=False)
        after_best.push(best)
        baseline_attackers = _king_zone_attackers(after_best, mover)
        best_allows_check = _allows_check(after_best)
    else:
        baseline_attackers = _king_zone_attackers(board, mover)
        best_allows_check = False

    if (
        evidence.centipawn_loss >= KING_SAFETY_SHIELD_MIN_LOSS_CP
        and evidence.eval_after_cp <= -KING_SAFETY_SHIELD_MIN_LOSS_CP
        and _is_king_shield_move(board, played, mover)
        and attackers_after >= 2
        and attackers_after >= baseline_attackers
    ):
        return PatternMatch(
            KING_SAFETY,
            "king_safety:signal_B",
            f"king shield/king move exposed king to {attackers_after} attacking pieces",
        )
    if (
        evidence.centipawn_loss >= KING_SAFETY_CHECK_MIN_LOSS_CP
        and evidence.eval_after_cp <= -KING_SAFETY_CHECK_MIN_LOSS_CP
        and _allows_check(after_played)
        and (not best_allows_check or attackers_after > baseline_attackers)
    ):
        return PatternMatch(
            KING_SAFETY,
            "king_safety:signal_C",
            f"allowed check with {attackers_after} pieces attacking the king zone",
        )
    return None


def _check_bad_trade(
    board: chess.Board,
    played: chess.Move,
    best: chess.Move | None,
    evidence: MoveEvidence,
) -> PatternMatch | None:
    if not board.is_capture(played):
        return None
    mover_piece = board.piece_at(played.from_square)
    if mover_piece is None:
        return None
    captured_val = _captured_value(board, played)
    mover_val = PIECE_VALUES[mover_piece.piece_type]
    after_played = board.copy(stack=False)
    after_played.push(played)
    recapturable = any(reply.to_square == played.to_square for reply in after_played.legal_moves)
    if not recapturable:
        return None
    if mover_val > captured_val:
        return PatternMatch(
            BAD_TRADE,
            "bad_trade:unfavorable_exchange",
            f"captured value {captured_val} with value {mover_val} piece, allowing recapture",
        )
    if (
        mover_val == captured_val
        and evidence.centipawn_loss >= EQUAL_TRADE_MIN_LOSS_CP
        and played != best
    ):
        return PatternMatch(
            BAD_TRADE,
            "bad_trade:equal_value",
            f"equal trade (value {mover_val}) lost {evidence.centipawn_loss} cp",
        )
    return None


def tag_move(evidence: MoveEvidence) -> tuple[PatternMatch, ...]:
    """Return zero, one, or several deterministic weakness tags for a mistake."""
    if evidence.classification not in {"mistake", "blunder"}:
        return ()
    if evidence.centipawn_loss < MIN_MISTAKE_LOSS_CP:
        return ()
    board = chess.Board(evidence.fen)
    played = _parse_move(board, evidence.uci)
    if played is None:
        return ()
    mover = board.turn
    best_source = evidence.best_move_uci or (
        evidence.best_line_uci[0] if evidence.best_line_uci else None
    )
    best = _parse_move(board, best_source)

    checks = (
        _check_missed_mate(evidence),
        _check_missed_fork(board, played, best, mover),
        _check_hanging_piece(board, played, best, mover),
        _check_missed_tactic(board, evidence, mover),
        _check_endgame_conversion(evidence),
        _check_king_safety(board, played, best, evidence, mover),
        _check_bad_trade(board, played, best, evidence),
    )
    return tuple(match for match in checks if match is not None)
