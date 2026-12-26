"""Shared centipawn, mate, and phase cutoffs for analysis classification and weakness tagging."""

# Stockfish mate encoding and mate-detection band.
MATE_SCORE_CP = 100_000
MATE_THRESHOLD_CP = 90_000

# Move classification thresholds (centipawn loss, inclusive upper bounds).
BEST_MAX_LOSS_CP = 10
GOOD_MAX_LOSS_CP = 50
INACCURACY_MAX_LOSS_CP = 100
MISTAKE_MAX_LOSS_CP = 200

# Critical-move and mistake-tagger entry cutoffs.
CRITICAL_LOSS_CP = INACCURACY_MAX_LOSS_CP
MIN_MISTAKE_LOSS_CP = INACCURACY_MAX_LOSS_CP + 1

# Pattern-specific centipawn cutoffs.
TACTIC_MIN_LOSS_CP = 150
KING_SAFETY_SHIELD_MIN_LOSS_CP = 150
KING_SAFETY_CHECK_MIN_LOSS_CP = MISTAKE_MAX_LOSS_CP
EQUAL_TRADE_MIN_LOSS_CP = 150
ENDGAME_WINNING_BEFORE_CP = MISTAKE_MAX_LOSS_CP
ENDGAME_DROPPED_AFTER_CP = INACCURACY_MAX_LOSS_CP

# Phase classification thresholds.
ENDGAME_MAX_NON_PAWN_MATERIAL = 14
OPENING_MAX_PLY = 20
