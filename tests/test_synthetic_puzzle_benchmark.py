import chess
import pytest

from chess_tracker.synthetic_puzzle_benchmark import mapped_target, puzzle_position, wilson_interval


@pytest.mark.parametrize(
    ("themes", "expected"),
    [
        ("fork middlegame short", "missed_fork"),
        ("mateIn2 middlegame", "missed_mate"),
        ("backRankMate veryLong", "missed_mate"),
        ("hangingPiece middlegame", "missed_tactic"),
        ("capturingDefender short", "missed_tactic"),
        ("middlegame short", None),
    ],
)
def test_puzzle_theme_mapping_is_narrow_and_explicit(themes: str, expected: str | None) -> None:
    assert mapped_target(themes) == expected


def test_puzzle_position_applies_opponent_setup_before_solution() -> None:
    position = puzzle_position(chess.STARTING_FEN, "e2e4 e7e5 g1f3")
    assert position is not None
    board, solution = position
    assert board.turn == chess.BLACK
    assert board.piece_at(chess.E4) == chess.Piece(chess.PAWN, chess.WHITE)
    assert solution == chess.Move.from_uci("e7e5")


def test_wilson_interval_known_recall_value() -> None:
    lower, upper = wilson_interval(6, 10)
    assert lower == pytest.approx(0.3127, abs=0.0001)
    assert upper == pytest.approx(0.8318, abs=0.0001)


def test_wilson_interval_handles_all_successes_and_rejects_invalid_counts() -> None:
    lower, upper = wilson_interval(10, 10)
    assert lower == pytest.approx(0.7225, abs=0.0001)
    assert upper == pytest.approx(1.0)
    with pytest.raises(ValueError):
        wilson_interval(11, 10)
