"""Verify additional evidence from local Stockfish for a private tune review."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import chess
import chess.engine

from chess_tracker.analysis import DEEP_PASS_EXTRA_DEPTH
from chess_tracker.analysis_jobs import engine_identity
from chess_tracker.coach_lines import LineReason, line_consequences
from chess_tracker.models import GameAnalysis, MoveAnalysis
from chess_tracker.thresholds import MATE_SCORE_CP

BASE_PLIES = 8
PROMOTION_PLIES = 12
EXCHANGE_PLIES = 16
MIN_VERIFIED_GAP_CP = 75

Variation = tuple[chess.Move, ...]


@dataclass(frozen=True)
class SearchLine:
    score: int
    mate: int | None
    moves: Variation


@dataclass(frozen=True)
class VerifiedEvidence:
    depth: int
    before: int | None
    after: int | None
    preferred: Variation
    played: Variation
    unstable: bool
    reasons: tuple[LineReason, ...] = ()
    threat: LineReason | None = None


def _after(board: chess.Board, moves: Sequence[chess.Move]) -> chess.Board:
    current = board.copy(stack=False)
    for move in moves:
        if move not in current.legal_moves:
            raise ValueError("The engine continuation includes an illegal move")
        current.push(move)
    return current


def _start_square(square: chess.Square, moves: Variation) -> chess.Square:
    for move in reversed(moves):
        if move.to_square == square:
            square = move.from_square
    return square


def _promoted_pawn(
    board: chess.Board, preferred: Variation, played: Variation
) -> LineReason | None:
    end = min(PROMOTION_PLIES, len(preferred), len(played))
    for favored, other, side, label in (
        (preferred, played, board.turn, "preferred"),
        (played, preferred, not board.turn, "played"),
    ):
        for index in range(BASE_PLIES, end - 1):
            move = favored[index]
            position = _after(board, favored[:index])
            if position.turn != side or move.promotion != chess.QUEEN:
                continue
            favored_end, other_end = _after(board, favored[:end]), _after(board, other[:end])
            if len(favored_end.pieces(chess.QUEEN, side)) <= len(
                other_end.pieces(chess.QUEEN, side)
            ):
                continue
            if not any(
                _start_square(square, favored[index + 1 : end]) == move.to_square
                for square in favored_end.pieces(chess.QUEEN, side)
            ):
                continue
            if any(
                m.promotion and (i % 2 == 0) == (side == board.turn)
                for i, m in enumerate(other[:end])
            ):
                continue
            other_line, _ = line_consequences(board, other[:end])
            opposite = "played" if label == "preferred" else "preferred"
            origin = _start_square(move.from_square, favored[:index])
            for capture in other_line.captures:
                if (
                    capture.piece == "pawn"
                    and capture.mover == chess.COLOR_NAMES[not side]
                    and _start_square(
                        chess.parse_square(capture.square), other[: capture.line_ply - 1]
                    )
                    == origin
                ):
                    return LineReason(
                        "promotion",
                        f"In the {label} line, {position.san(move)} promotes a pawn. "
                        f"In the {opposite} line, {capture.san} takes that pawn "
                        f"on {capture.square}.",
                    )
    return None


def extended_lines(
    board: chess.Board, preferred: Variation, played: Variation
) -> tuple[Variation, Variation, LineReason | None]:
    """Keep the usual eight plies unless a promotion or unfinished exchange needs more."""
    best_short, played_short = preferred[:BASE_PLIES], played[:BASE_PLIES]
    if promotion := _promoted_pawn(board, preferred, played):
        end = min(PROMOTION_PLIES, len(preferred), len(played))
        return preferred[:end], played[:end], promotion
    short = [line_consequences(board, branch)[0] for branch in (best_short, played_short)]
    if any(
        not line.settled and any(c.line_ply >= BASE_PLIES - 1 for c in line.captures)
        for line in short
    ):
        for end in range(BASE_PLIES + 2, min(EXCHANGE_PLIES, len(preferred), len(played)) + 1, 2):
            if all(
                line_consequences(board, branch[:end])[0].settled for branch in (preferred, played)
            ):
                return preferred[:end], played[:end], None
    return best_short, played_short, None


def settled_material(
    board: chess.Board, preferred: Variation, played: Variation
) -> LineReason | None:
    """Compare finished exchanges from the same mover's perspective in both branches."""
    limit = min(len(preferred), len(played))
    if limit < 4:
        return None
    outcomes = {
        ply: tuple(line_consequences(board, line[:ply])[0] for line in (preferred, played))
        for ply in range(2, limit + 1)
    }
    mover = chess.COLOR_NAMES[board.turn]
    for branch, color, label in (
        (played, not board.turn, "played"),
        (preferred, board.turn, "preferred"),
    ):
        captures = line_consequences(board, branch[:limit])[0].captures
        for take, take_back in zip(captures, captures[1:], strict=False):
            ply = take.line_ply
            net = take.value - take_back.value
            if (
                take.mover != chess.COLOR_NAMES[color]
                or ply > min(4, limit - 3)
                or take_back.line_ply != ply + 1
                or take.square != take_back.square
                or net < 2
                or any(
                    c.square == take.square and ply + 1 < c.line_ply <= ply + 3 for c in captures
                )
                or any(
                    outcomes[i][0].material_balance - outcomes[i][1].material_balance < net
                    for i in (ply + 1, ply + 3)
                )
            ):
                continue
            gain = "gains" if label == "preferred" else "loses"
            return LineReason(
                "exchange",
                f"In the {label} line, {take.san} takes "
                f"{chess.COLOR_NAMES[not color].title()}'s {take.piece} and "
                f"{take_back.san} takes the {take_back.piece} back. "
                f"{mover.title()} {gain} {net} material points in the exchange.",
            )
    for ply in range(4, limit + 1, 2):
        best, reply = outcomes[ply]
        gap = best.material_balance - reply.material_balance
        if (
            gap <= 0
            or not best.settled
            or not reply.settled
            or best.checkmated
            or reply.checkmated
            or any(
                outcomes[i][0].material_balance - outcomes[i][1].material_balance < gap
                for i in range(ply + 2, limit + 1, 2)
            )
        ):
            continue
        unit = "point" if gap == 1 else "points"
        return LineReason(
            "material",
            f"After the exchanges at ply {ply} of each line, {mover.title()} has "
            f"{gap} {unit} less material relative to the opponent in the played line.",
        )
    return None


@dataclass(frozen=True)
class _Threat:
    move: chess.Move
    san: str
    victim: chess.Piece | None
    square: chess.Square
    mate: int | None


def _next_threat(board: chess.Board, result: SearchLine) -> _Threat | None:
    if not result.moves or result.moves[0] not in board.legal_moves:
        return None
    move = result.moves[0]
    if result.mate in (-1, -2):
        if result.mate == -1 and not _after(board, (move,)).is_checkmate():
            return None
        return _Threat(move, board.san(move), None, move.to_square, result.mate)
    if not board.is_capture(move) or len(result.moves) < 6:
        return None
    square = move.to_square
    if board.is_en_passant(move):
        square += -8 if board.turn else 8
    for cut in (4, 6):
        evidence, _ = line_consequences(board, result.moves[:cut])
        starting = line_consequences(board, ())[0].material_balance
        if evidence.material_balance <= starting:
            return None
    return _Threat(move, board.san(move), board.piece_at(square), square, None)


def reply_threat(
    board: chess.Board,
    preferred: Variation,
    played: Variation,
    search: Callable[[chess.Board], SearchLine],
) -> LineReason | None:
    """Report a branch-specific threat verified by Stockfish after a hypothetical pass."""
    if min(len(preferred), len(played)) < 3:
        return None
    after_best, after_played = (_after(board, line[:2]) for line in (preferred, played))
    if any(
        position.is_check() or position.is_game_over() for position in (after_best, after_played)
    ):
        return None
    probes = []
    for position in (after_best, after_played):
        normal = search(position)
        position = position.copy(stack=False)
        position.push(chess.Move.null())
        passed = search(position.copy(stack=False))
        probes.append((normal, passed, _next_threat(position, passed)))
    (best, best_pass, alternative), (normal, passed, threat) = probes
    penalty = normal.score - passed.score
    if (
        threat is None
        or penalty < MIN_VERIFIED_GAP_CP
        or (penalty - (best.score - best_pass.score) < MIN_VERIFIED_GAP_CP)
    ):
        return None
    opponent, mover = (chess.COLOR_NAMES[c].title() for c in (not board.turn, board.turn))
    reply = _after(board, played[:1]).san(played[1])
    defense = played[2]
    response = after_played.san(defense)
    after_defense = _after(after_played, (defense,))
    if threat.mate is not None:
        if normal.mate in (-1, -2) or (alternative and alternative.mate is not None):
            return None
        if (
            threat.mate == -1
            and threat.move in after_defense.legal_moves
            and (_after(after_defense, (threat.move,)).is_checkmate())
        ):
            return None
        if threat.mate == -2 and search(after_defense).mate in (-1, -2):
            return None
        return LineReason(
            "threat",
            f"After {reply}, {opponent} threatens mate with {threat.san}. "
            f"{mover} plays {response} to stop that mating threat.",
            moves=(threat.move.uci(),),
        )
    if threat.victim is None or (
        alternative
        and (
            alternative.mate is not None
            or (alternative.square, alternative.victim) == (threat.square, threat.victim)
        )
    ):
        return None
    target = chess.piece_name(threat.victim.piece_type)
    square = chess.square_name(threat.square)
    description = f"After {reply}, {opponent} threatens {threat.san}, taking the {square} {target}."
    captures = line_consequences(board, played)[0].captures
    realized = next(
        (
            c
            for c in captures
            if c.line_ply >= 4
            and c.mover == opponent.lower()
            and c.piece == target
            and _start_square(chess.parse_square(c.square), played[2 : c.line_ply - 1])
            == threat.square
        ),
        None,
    )
    if defense.from_square == threat.square:
        consequence = f"{mover} moves the {target} with {response}."
    elif realized is not None:
        consequence = (
            f"The continuation plays {response} and later gives up the {target} to {realized.san}."
        )
    elif threat.move not in after_defense.legal_moves:
        consequence = f"{mover} plays {response}, preventing that capture."
    else:
        return None
    return LineReason("threat", f"{description} {consequence}", moves=(threat.move.uci(),))


def verify_evidence(
    engine: chess.engine.SimpleEngine, analysis: GameAnalysis, move: MoveAnalysis
) -> VerifiedEvidence:
    """Search each stored candidate independently, without changing the stored analysis."""
    if engine_identity(engine) != (analysis.engine_name, analysis.engine_version):
        raise ValueError("Verification requires the same Stockfish name and version")
    board = chess.Board(move.fen)
    mover = board.turn
    if not move.best_line_uci:
        raise ValueError("Verification requires a preferred move")
    best = board.parse_uci(move.best_line_uci[0])
    played = board.parse_uci(move.uci)
    depth = analysis.depth + DEEP_PASS_EXTRA_DEPTH
    if best == played:
        return VerifiedEvidence(depth, None, None, (), (), True)

    def search(position: chess.Board, at_depth: int, root: chess.Move | None = None) -> SearchLine:
        info = engine.analyse(
            position,
            chess.engine.Limit(depth=at_depth),
            game=object(),
            root_moves=[root] if root is not None else None,
        )
        score = info["score"].pov(mover)
        value = score.score(mate_score=MATE_SCORE_CP)
        if value is None:
            raise ValueError("Stockfish did not return a verification score")
        moves = tuple(info.get("pv", ()))
        _after(position, moves)
        if root is not None and (not moves or moves[0] != root):
            raise ValueError("Stockfish did not verify the requested root move")
        return SearchLine(value, score.mate(), moves)

    first, second = search(board, depth, best), search(board, depth, played)
    if first.score - second.score < MIN_VERIFIED_GAP_CP or (
        first.mate is not None and second.mate is not None and (first.mate > 0) == (second.mate > 0)
    ):
        return VerifiedEvidence(depth, first.score, second.score, (), (), True)
    preferred, actual, promotion = extended_lines(board, first.moves, second.moves)
    material = settled_material(board, preferred, actual)
    threat = reply_threat(
        board, preferred, actual, lambda position: search(position, min(16, depth))
    )
    reasons = tuple(x for x in (promotion, material) if x is not None)
    return VerifiedEvidence(
        depth, first.score, second.score, preferred, actual, False, reasons, threat
    )
