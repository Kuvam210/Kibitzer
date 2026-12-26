"""Pin-aware attack/defence checks and Static Exchange Evaluation (SEE)."""

from __future__ import annotations

import chess

PIECE_VALUES: dict[chess.PieceType, int] = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}


def captured_value(board: chess.Board, move: chess.Move) -> int:
    """Return the material value captured by a legal move (including en passant)."""
    if not board.is_capture(move):
        return 0
    if board.is_en_passant(move):
        return PIECE_VALUES[chess.PAWN]
    target = board.piece_at(move.to_square)
    return PIECE_VALUES[target.piece_type] if target is not None else 0


def legal_attackers(
    board: chess.Board, color: chess.Color, target_sq: chess.Square
) -> list[chess.Square]:
    """Return squares of `color` pieces that can legally attack/defend `target_sq`."""
    if color == board.turn:
        squares: set[chess.Square] = set()
        for move in board.legal_moves:
            if move.to_square == target_sq:
                squares.add(move.from_square)
        # Include squares where a friendly piece sits on `target_sq`? If `target_sq` is occupied
        # by `color` itself, legal_moves won't capture it, so check pin-aware pseudo-attackers too.
        occupant = board.piece_at(target_sq)
        if occupant is not None and occupant.color == color:
            return _pin_aware_attackers(board, color, target_sq)
        return sorted(squares)
    return _pin_aware_attackers(board, color, target_sq)


def _pin_aware_attackers(
    board: chess.Board, color: chess.Color, target_sq: chess.Square
) -> list[chess.Square]:
    attackers: list[chess.Square] = []
    for sq in board.attackers(color, target_sq):
        piece = board.piece_at(sq)
        if piece is None:
            continue
        if piece.piece_type == chess.KING:
            if not board.is_attacked_by(not color, target_sq):
                attackers.append(sq)
            continue
        if board.is_pinned(color, sq) and target_sq not in board.pin(color, sq):
            continue
        attackers.append(sq)
    return sorted(attackers)


def is_legally_defended(board: chess.Board, color: chess.Color, target_sq: chess.Square) -> bool:
    """Return True if at least one `color` piece legally covers `target_sq`."""
    return bool(_pin_aware_attackers(board, color, target_sq))


def _least_valuable_capture(board: chess.Board, target_sq: chess.Square) -> chess.Move | None:
    best_move: chess.Move | None = None
    best_key: tuple[int, int] | None = None
    for move in board.legal_moves:
        if move.to_square != target_sq or not board.is_capture(move):
            continue
        attacker = board.piece_at(move.from_square)
        if attacker is None:
            continue
        # Prefer least valuable attacker; for pawn promotions, prefer queen promotion first.
        promo_rank = 0 if move.promotion in (None, chess.QUEEN) else 1
        key = (PIECE_VALUES[attacker.piece_type], promo_rank)
        if best_key is None or key < best_key:
            best_key = key
            best_move = move
    return best_move


def see(board: chess.Board, move: chess.Move) -> int:
    """Compute Static Exchange Evaluation net material gain for `board.turn` on `move`."""
    if move not in board.legal_moves:
        raise ValueError(f"Illegal move for SEE: {move.uci()}")
    mover_piece = board.piece_at(move.from_square)
    if mover_piece is None:
        return 0
    initial_gain = captured_value(board, move)
    if move.promotion is not None:
        initial_gain += PIECE_VALUES[move.promotion] - PIECE_VALUES[mover_piece.piece_type]
        piece_on_sq_value = PIECE_VALUES[move.promotion]
    else:
        piece_on_sq_value = PIECE_VALUES[mover_piece.piece_type]

    target_sq = move.to_square
    sim = board.copy(stack=False)
    sim.push(move)

    gains: list[int] = [initial_gain]
    while True:
        recapture = _least_valuable_capture(sim, target_sq)
        if recapture is None:
            break
        recapturer = sim.piece_at(recapture.from_square)
        if recapturer is None:
            break
        next_gain = piece_on_sq_value - gains[-1]
        if recapture.promotion is not None:
            next_gain += PIECE_VALUES[recapture.promotion] - PIECE_VALUES[recapturer.piece_type]
            piece_on_sq_value = PIECE_VALUES[recapture.promotion]
        else:
            piece_on_sq_value = PIECE_VALUES[recapturer.piece_type]
        gains.append(next_gain)
        sim.push(recapture)

    for index in range(len(gains) - 1, 0, -1):
        gains[index - 1] = -max(-gains[index - 1], gains[index])
    return gains[0]


def best_capture_see(board: chess.Board, target_sq: chess.Square) -> tuple[chess.Move | None, int]:
    """Return `(move, score)` with the highest SEE among legal captures onto `target_sq`."""
    best_move: chess.Move | None = None
    best_score = 0
    for move in board.legal_moves:
        if move.to_square != target_sq or not board.is_capture(move):
            continue
        score = see(board, move)
        if best_move is None or score > best_score:
            best_move = move
            best_score = score
    return best_move, best_score
