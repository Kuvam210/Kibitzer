"""Recheck flagged moves without modifying their saved analysis or labels."""

from dataclasses import dataclass
from typing import Literal

import chess
import chess.engine

from chess_tracker.analysis import DEEP_PASS_EXTRA_DEPTH
from chess_tracker.thresholds import MATE_SCORE_CP, MATE_THRESHOLD_CP, MIN_MISTAKE_LOSS_CP

POLICY_VERSION = 1
HASH_MB = 32
THREADS = 1
FLAGGED = ("mistake", "blunder")


@dataclass(frozen=True, slots=True)
class Candidate:
    id: int
    fen: str
    preferred_uci: str | None
    played_uci: str
    saved_before: int
    saved_after: int


@dataclass(frozen=True, slots=True)
class ScorePair:
    depth: int
    preferred_cp: int
    played_cp: int
    preferred_mate: int | None
    played_mate: int | None

    @property
    def gap_cp(self) -> int:
        return self.preferred_cp - self.played_cp


@dataclass(frozen=True, slots=True)
class Verification:
    status: Literal["confirmed", "unstable"]
    reason: str
    checks: tuple[ScorePair, ...]


def _mate_direction(cp: int) -> int:
    if cp >= MATE_THRESHOLD_CP:
        return 1
    if cp <= -MATE_THRESHOLD_CP:
        return -1
    return 0


def _verdict(pair: ScorePair, move: Candidate) -> str:
    if tuple(map(_mate_direction, (pair.preferred_cp, pair.played_cp))) != tuple(
        map(_mate_direction, (move.saved_before, move.saved_after))
    ):
        return "mate_changed"
    if pair.gap_cp < 0:
        return "reversed"
    if pair.gap_cp < MIN_MISTAKE_LOSS_CP:
        return "below_threshold"
    return "confirmed"


def verify_candidate(
    engine: chess.engine.SimpleEngine, move: Candidate, base_depth: int
) -> Verification:
    """Use independently cold forced-root searches and repeat a disputed flag."""
    board = chess.Board(move.fen)
    if not board.is_valid():
        raise ValueError("Stored flag has an invalid chess position")
    if not move.preferred_uci:
        return Verification("unstable", "missing_preferred_move", ())
    preferred = board.parse_uci(move.preferred_uci)
    played = board.parse_uci(move.played_uci)
    depth = base_depth + DEEP_PASS_EXTRA_DEPTH

    def search(root: chess.Move, depth: int) -> tuple[int, int | None]:
        engine.configure({"Clear Hash": None})
        info = engine.analyse(
            board, chess.engine.Limit(depth=depth), root_moves=[root], game=object()
        )
        pv = info.get("pv")
        if not pv or pv[0] != root:
            raise ValueError("Stockfish did not return the requested candidate")
        score = info["score"].pov(board.turn)
        value = score.score(mate_score=MATE_SCORE_CP)
        if value is None:
            raise ValueError("Stockfish did not return a verification score")
        return value, score.mate()

    def pair(depth: int) -> ScorePair:
        best, best_mate = search(preferred, depth)
        actual, actual_mate = (best, best_mate) if preferred == played else search(played, depth)
        return ScorePair(depth, best, actual, best_mate, actual_mate)

    first = pair(depth)
    if preferred == played:
        return Verification("unstable", "same_move", (first,))
    verdict = _verdict(first, move)
    if verdict == "confirmed":
        return Verification("confirmed", verdict, (first,))
    second = pair(depth + DEEP_PASS_EXTRA_DEPTH)
    reason = verdict if verdict == _verdict(second, move) else "search_disagreement"
    return Verification("unstable", reason, (first, second))
