"""Known values for the standalone, currently unused Win% conversion."""

import pytest

from chess_tracker.win_probability import win_probability, win_probability_loss


@pytest.mark.parametrize(
    ("eval_cp", "expected"),
    [
        (0, 0.5),
        (100, 0.5910258972),
        (200, 0.6762116375),
        (400, 0.8134874545),
        (-100, 0.4089741028),
    ],
)
def test_win_probability_matches_lichess_documented_curve(eval_cp: int, expected: float) -> None:
    assert win_probability(eval_cp) == pytest.approx(expected, abs=1e-9)


def test_win_probability_loss_is_mover_relative_and_non_negative() -> None:
    assert win_probability_loss(200, -200) == pytest.approx(0.352423, abs=1e-6)
    assert win_probability_loss(-100, 100) == 0.0
