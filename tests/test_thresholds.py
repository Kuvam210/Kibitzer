"""Tests ensuring move classification and weakness tagging share one threshold source."""

from __future__ import annotations

from chess_tracker import analysis, thresholds, weaknesses


def test_analysis_and_weaknesses_share_threshold_constants() -> None:
    assert analysis.MATE_SCORE_CP == thresholds.MATE_SCORE_CP
    assert analysis.CRITICAL_LOSS_CP == thresholds.CRITICAL_LOSS_CP
    assert analysis.CRITICAL_LOSS_CP == thresholds.INACCURACY_MAX_LOSS_CP
    assert weaknesses.MATE_THRESHOLD_CP == thresholds.MATE_THRESHOLD_CP
    assert weaknesses.MIN_MISTAKE_LOSS_CP == thresholds.MIN_MISTAKE_LOSS_CP
    # The tagger's minimum loss must begin strictly above the inaccuracy ceiling.
    assert thresholds.MIN_MISTAKE_LOSS_CP == thresholds.INACCURACY_MAX_LOSS_CP + 1
    assert analysis.classify_loss(thresholds.INACCURACY_MAX_LOSS_CP) == "inaccuracy"
    assert analysis.classify_loss(thresholds.MIN_MISTAKE_LOSS_CP) == "mistake"
    assert analysis.classify_loss(thresholds.MISTAKE_MAX_LOSS_CP) == "mistake"
    assert analysis.classify_loss(thresholds.MISTAKE_MAX_LOSS_CP + 1) == "blunder"
    # Shared 100 / 150 / 200 cutoffs must stay aligned.
    assert thresholds.ENDGAME_DROPPED_AFTER_CP == thresholds.INACCURACY_MAX_LOSS_CP
    assert thresholds.ENDGAME_WINNING_BEFORE_CP == thresholds.MISTAKE_MAX_LOSS_CP
    assert thresholds.KING_SAFETY_CHECK_MIN_LOSS_CP == thresholds.MISTAKE_MAX_LOSS_CP
    assert thresholds.TACTIC_MIN_LOSS_CP == thresholds.KING_SAFETY_SHIELD_MIN_LOSS_CP
    assert thresholds.TACTIC_MIN_LOSS_CP == thresholds.EQUAL_TRADE_MIN_LOSS_CP
