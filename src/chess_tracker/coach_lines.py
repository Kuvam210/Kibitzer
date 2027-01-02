"""Compare consequences of two legal Stockfish variations from the same board."""

from collections import Counter
from dataclasses import dataclass

import chess

from chess_tracker.coach_features import PIECE_VALUE, detect_observations


@dataclass(frozen=True)
class Capture:
    san: str
    mover: str
    piece: str
    value: int
    square: str
    line_ply: int


@dataclass(frozen=True)
class LineConsequences:
    san: tuple[str, ...]
    captures: tuple[Capture, ...]
    checks: tuple[str, ...]
    immediate_mates: tuple[str, ...]
    checkmated: str | None
    material_balance: int
    settled: bool


@dataclass(frozen=True)
class LineReason:
    kind: str
    text: str
    motif: str | None = None
    moves: tuple[str, ...] = ()


def _immediate_mates(board: chess.Board) -> tuple[str, ...]:
    mates = []
    for move in list(board.legal_moves):
        if not board.gives_check(move):
            continue
        san = board.san(move)
        if san.endswith("#"):
            mates.append(san)
    return tuple(mates)


def line_consequences(
    start: chess.Board, line: tuple[chess.Move, ...]
) -> tuple[LineConsequences, chess.Board]:
    """Replay the line, recording its ending material in points from the mover's side."""
    board = start.copy(stack=False)
    sans, captures, quiet = [], [], []
    immediate_mates: tuple[str, ...] = ()
    for index, move in enumerate(line):
        san = board.san(move)
        sans.append(san)
        is_capture = board.is_capture(move)
        if is_capture:
            square = move.to_square
            if board.is_en_passant(move):
                square += -8 if board.turn else 8
            piece = board.piece_type_at(square)
            assert piece is not None
            captures.append(
                Capture(
                    san,
                    chess.COLOR_NAMES[board.turn],
                    chess.piece_name(piece),
                    PIECE_VALUE[piece],
                    chess.square_name(square),
                    index + 1,
                )
            )
        quiet.append(not (is_capture or san.endswith(("+", "#")) or move.promotion))
        board.push(move)
        if index == 0:
            immediate_mates = _immediate_mates(board)
    material = sum(
        value * (len(board.pieces(piece, start.turn)) - len(board.pieces(piece, not start.turn)))
        for piece, value in PIECE_VALUE.items()
        if piece != chess.KING
    )
    mate = chess.COLOR_NAMES[board.turn] if board.is_checkmate() else None
    # A capture, check or promotion near the end can leave a pending exchange.
    # This only describes the shown line, not whether the position is tactically quiet.
    settled = board.is_game_over() or quiet[-2:] == [True, True]
    return LineConsequences(
        tuple(sans),
        tuple(captures),
        tuple(s for s in sans if s.endswith(("+", "#"))),
        immediate_mates,
        mate,
        material,
        settled,
    ), board


def describe_reply(opponent: str, line: LineConsequences) -> str:
    """Describe the opponent's immediate reply and their later captures in this line."""
    if len(line.san) == 1:
        return "The game ends on the played move, so there is no reply."
    captures = [c for c in line.captures if c.mover == opponent]
    first = next((c for c in captures if c.line_ply == 2), None)
    description = (
        f"{opponent.title()} takes the {first.square} {first.piece} with {first.san}."
        if first
        else f"{opponent.title()} replies with {line.san[1]}."
    )
    later = [f"the {c.square} {c.piece} with {c.san}" for c in captures if c is not first]
    if later:
        targets = later[0] if len(later) == 1 else ", ".join(later[:-1]) + " and " + later[-1]
        description += f" Later, {opponent.title()} takes {targets}."
    return description


def _pawn_files(board: chess.Board, color: chess.Color, tag: str) -> set[int]:
    own = board.pieces(chess.PAWN, color)
    other = board.pieces(chess.PAWN, not color)
    files = {chess.square_file(square) for square in own}
    if tag == "isolated_pawn":
        return {file for file in files if file - 1 not in files and file + 1 not in files}
    sign = 1 if color else -1
    return {
        chess.square_file(pawn)
        for pawn in own
        if not any(
            abs(chess.square_file(pawn) - chess.square_file(enemy)) <= 1
            and sign * (chess.square_rank(enemy) - chess.square_rank(pawn)) > 0
            for enemy in other
        )
    }


def _positional_reason(
    start: chess.Board,
    best_move: chess.Move,
    played_move: chess.Move,
    best_end: chess.Board,
    played_end: chess.Board,
) -> LineReason | None:
    best_first = start.copy(stack=False)
    best_first.push(best_move)
    played_first = start.copy(stack=False)
    played_first.push(played_move)
    for tag, adjective in (("passed_pawn", "a passed"), ("isolated_pawn", "an isolated")):
        for color in (start.turn, not start.turn):
            # Favour a mover's passed pawn or an opponent's isolated pawn in the preferred line.
            in_best = (color == start.turn) == (tag == "passed_pawn")
            first, alternative = (
                (best_first, played_first) if in_best else (played_first, best_first)
            )
            end, other_end = (best_end, played_end) if in_best else (played_end, best_end)
            new_files = (
                (_pawn_files(first, color, tag) & _pawn_files(end, color, tag))
                - _pawn_files(start, color, tag)
                - _pawn_files(alternative, color, tag)
                - _pawn_files(other_end, color, tag)
            )
            if new_files:
                file = chess.FILE_NAMES[min(new_files)]
                source = start.san(best_move if in_best else played_move)
                comparison = start.san(played_move if in_best else best_move)
                name = chess.COLOR_NAMES[color].title()
                return LineReason(
                    "position",
                    f"With {source}, {name}'s {file}-pawn becomes {adjective} pawn and is still "
                    f"one at the end of that line. The line after {comparison} ends without it.",
                    tag,
                )
    return None


def _fork_reason(start: chess.Board, moves: tuple[chess.Move, ...]) -> LineReason | None:
    if len(moves) < 3 or moves[0].to_square != moves[2].from_square:
        return None
    fork = next((f for f in detect_observations(start.copy(), moves[:1]) if f.tag == "fork"), None)
    board = start.copy(stack=False)
    board.push(moves[0])
    target = moves[2].to_square
    if board.color_at(target) != board.turn or target not in board.attacks(moves[0].to_square):
        return None
    board.push(moves[1])
    victim = board.piece_type_at(target)
    if fork is None or victim is None or not board.is_capture(moves[2]) or victim == chess.PAWN:
        return None
    return LineReason(
        "fork", f"{fork.text} The fork leads to {board.san(moves[2])} in that line.", "fork"
    )


def compare_lines(
    board: chess.Board,
    best_moves: tuple[chess.Move, ...],
    played_moves: tuple[chess.Move, ...],
    best: LineConsequences,
    played: LineConsequences,
    best_end: chess.Board,
    played_end: chess.Board,
    newly_mated: bool,
    *,
    include_material: bool = True,
) -> list[LineReason]:
    """Offer only consequences that distinguish the candidates in the mover's favour."""
    if best_moves[0] == played_moves[0]:
        return []
    mover = chess.COLOR_NAMES[board.turn].title()
    if played.checkmated == mover.lower() and best.checkmated != played.checkmated:
        return [
            LineReason(
                "mate", f"{played.san[-1]} checkmates {mover} in the reply line.", "king_safety"
            )
        ]
    if played.immediate_mates and not best.immediate_mates:
        return [
            LineReason(
                "mate",
                f"After {played.san[0]}, the opponent can mate immediately with "
                f"{played.immediate_mates[0]}.",
                "king_safety",
            )
        ]
    if newly_mated:
        return [
            LineReason(
                "mate",
                f"Stockfish finds a forced mate against {mover} after {played.san[0]}.",
                "king_safety",
            )
        ]

    if (
        best.checkmated == chess.COLOR_NAMES[not board.turn]
        and played.checkmated != best.checkmated
    ):
        back_rank = next(
            (o for o in detect_observations(board.copy(), best_moves) if o.tag == "back_rank_mate"),
            None,
        )
        if back_rank is not None:
            return [
                LineReason(
                    "mate", f"{back_rank.text} The played line misses that mate.", back_rank.tag
                )
            ]
        return [LineReason("mate", f"The preferred line ends in mate with {best.san[-1]}.")]

    reasons = []
    fork = _fork_reason(board, best_moves)
    if fork and not _fork_reason(board, played_moves):
        reasons.append(fork)
    if include_material and len(best.san) == len(played.san) and best.settled and played.settled:
        gap = best.material_balance - played.material_balance
        if gap > 0:
            preferred_captures = Counter((c.mover, c.piece) for c in best.captures)
            played_captures = Counter((c.mover, c.piece) for c in played.captures)
            losses = [
                c
                for c in played.captures
                if c.mover != mover.lower()
                and played_captures[c.mover, c.piece] > preferred_captures[c.mover, c.piece]
            ]
            gains = [
                c
                for c in best.captures
                if c.mover == mover.lower()
                and preferred_captures[c.mover, c.piece] > played_captures[c.mover, c.piece]
            ]
            text = ""
            if not losses and gains:
                gain = max(gains, key=lambda c: c.value)
                text = f"{gain.san} takes the opponent's {gain.piece} in the preferred line. "
            units = "point" if gap == 1 else "points"
            reasons.append(
                LineReason(
                    "material",
                    f"{text}{mover} ends the shown reply line with {gap} {units} less "
                    "material relative to the opponent than in the preferred line.",
                )
            )
    if len(best.san) == len(played.san) and (
        position := _positional_reason(board, best_moves[0], played_moves[0], best_end, played_end)
    ):
        reasons.append(position)
    return reasons
