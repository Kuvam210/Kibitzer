import chess
import pytest

from chess_tracker.synthetic_puzzle_benchmark import mapped_target, puzzle_position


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
