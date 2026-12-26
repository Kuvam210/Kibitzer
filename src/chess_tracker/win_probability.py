"""Pure conversion from centipawn evaluations to Lichess-style Win% values."""

from __future__ import annotations

import math

LICHESS_WIN_PROBABILITY_K = 0.00368208


def win_probability(eval_cp: int) -> float:
    """Return expected win probability in [0, 1] for a centipawn score."""
    # This algebraically simplifies Lichess's documented 0–100 Win% formula.
    exponent = -LICHESS_WIN_PROBABILITY_K * eval_cp
    if exponent > 700:
        return 0.0
    if exponent < -700:
        return 1.0
    return 1.0 / (1.0 + math.exp(exponent))


def win_probability_loss(eval_before_cp: int, eval_after_cp: int) -> float:
    """Return the non-negative mover-relative drop as a fraction from 0 to 1."""
    before = win_probability(eval_before_cp)
    after = win_probability(eval_after_cp)
    return round(max(0.0, before - after), 6)
