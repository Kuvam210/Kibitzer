"""Conservative board observations from moves in a verified engine line."""

from dataclasses import dataclass

import chess

PIECE_VALUE = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}


@dataclass(frozen=True)
class Observation:
    tag: str
    text: str


def _square(square: chess.Square) -> str:
    return chess.square_name(square)


def _name(board: chess.Board, square: chess.Square) -> str:
    piece = board.piece_at(square)
    if piece is None:
        raise ValueError("Observation target must contain a piece")
    return f"{chess.piece_name(piece.piece_type)} on {_square(square)}"


def _pawns(board: chess.Board, move: chess.Move, mover: chess.Color) -> list[Observation]:
    square = move.to_square
    file = chess.square_file(square)
    rank = chess.square_rank(square)
    if board.piece_type_at(square) != chess.PAWN or rank in {0, 7}:
        return []
    observations: list[Observation] = []
    my_pawns = board.pieces(chess.PAWN, mover)
    if not any(abs(chess.square_file(pawn) - file) == 1 for pawn in my_pawns):
        observations.append(
            Observation(
                "isolated_pawn",
                f"The pawn on {_square(square)} has no friendly pawn on a neighboring file.",
            )
        )
    opposing_pawns = board.pieces(chess.PAWN, not mover)
    if not any(
        abs(chess.square_file(pawn) - file) <= 1
        and (chess.square_rank(pawn) - rank) * (1 if mover else -1) > 0
        for pawn in opposing_pawns
    ):
        observations.append(
            Observation(
                "passed_pawn",
                f"The pawn on {_square(square)} has no enemy pawn ahead "
                "on its file or a neighboring file.",
            )
        )
    return observations


def _king_ending(board: chess.Board, mover: chess.Color) -> Observation | None:
    if any(
        board.pieces(pt, color)
        for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
        for color in chess.COLORS
    ):
        return None
    mine, other = board.king(mover), board.king(not mover)
    if mine is None or other is None:
        return None
    files = abs(chess.square_file(mine) - chess.square_file(other))
    ranks = abs(chess.square_rank(mine) - chess.square_rank(other))
    if (files, ranks) in {(0, 2), (2, 0)}:
        return Observation(
            "opposition",
            f"The kings on {_square(mine)} and {_square(other)} face each other "
            "with one square between them.",
        )
    return None


def _skewer(
    board: chess.Board, attack: chess.Move, reply: chess.Move, capture: chess.Move
) -> Observation | None:
    """Recognize a stronger front target moving away before a capture on the same ray."""
    front = reply.from_square
    rear = capture.to_square
    attacker = attack.to_square
    upper = board.piece_type_at(front)
    lower = board.piece_type_at(rear)
    if (
        board.piece_type_at(attacker) not in {chess.BISHOP, chess.ROOK, chess.QUEEN}
        or capture.from_square != attacker
        or upper is None
        or lower is None
        or PIECE_VALUE[upper] <= PIECE_VALUE[lower]
        or board.color_at(front) != board.turn
        or board.color_at(rear) != board.turn
        or front not in board.attacks(attacker)
        or not chess.between(attacker, rear) & chess.BB_SQUARES[front]
    ):
        return None
    return Observation(
        "skewer",
        f"The {_name(board, front)} moves out of the line, "
        f"and the attacker then takes the {_name(board, rear)}.",
    )


def detect_observations(
    board: chess.Board, line: tuple[chess.Move, ...]
) -> tuple[Observation, ...]:
    """Return at most one observation per motif, linked to the supplied continuation."""
    found: dict[str, Observation] = {}
    for i, move in enumerate(line):
        mover, san = board.turn, board.san(move)
        piece = board.piece_type_at(move.from_square)
        target = board.piece_type_at(move.to_square)
        observations: list[Observation] = []
        if (
            target in {chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN}
            and board.is_capture(move)
            and not board.attackers(not mover, move.to_square)
        ):
            observations.append(
                Observation(
                    "hanging_piece", f"{san} takes an undefended {_name(board, move.to_square)}."
                )
            )
        board.push(move)
        square = move.to_square
        threatened = [
            target_square
            for target_square in board.attacks(square)
            if board.color_at(target_square) == board.turn
            and (
                board.piece_type_at(target_square) in {chess.QUEEN, chess.ROOK, chess.KING}
                or (
                    i + 2 < len(line)
                    and line[i + 2].from_square == square
                    and line[i + 2].to_square == target_square
                )
            )
        ]
        if len(threatened) >= 2:
            targets = " and ".join(_name(board, target_square) for target_square in threatened[:2])
            observations.append(
                Observation(
                    "fork", f"After {san}, the {_name(board, square)} attacks the {targets}."
                )
            )
        for pinned in board.attacks(square):
            if (
                piece not in {chess.BISHOP, chess.ROOK, chess.QUEEN}
                or board.color_at(pinned) != board.turn
                or not board.is_pinned(board.turn, pinned)
            ):
                continue
            king = board.king(board.turn)
            if king is not None and chess.between(square, king) & chess.BB_SQUARES[pinned]:
                observations.append(
                    Observation(
                        "pin",
                        f"After {san}, the {_name(board, pinned)} is pinned to its king "
                        f"by the {_name(board, square)}.",
                    )
                )
                break
        if i + 2 < len(line) and (skewer := _skewer(board, move, line[i + 1], line[i + 2])):
            observations.append(skewer)
        king = board.king(board.turn)
        if (
            king is not None
            and piece in {chess.ROOK, chess.QUEEN}
            and chess.square_rank(king) == (0 if board.turn else 7)
            and board.is_checkmate()
            and any(
                board.color_at(s) == board.turn and chess.square_rank(s) != chess.square_rank(king)
                for s in chess.SquareSet(chess.BB_KING_ATTACKS[king])
            )
        ):
            observations.append(
                Observation("back_rank_mate", f"{san} mates the king on its home rank.")
            )
        if piece == chess.PAWN:
            observations.extend(_pawns(board, move, mover))
        if piece == chess.KING and (opposition := _king_ending(board, mover)):
            observations.append(opposition)
        for observation in observations:
            found.setdefault(observation.tag, observation)
    return tuple(found.values())
