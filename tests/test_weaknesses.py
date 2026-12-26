"""Tests for deterministic multi-label weakness pattern detection."""

from __future__ import annotations

import chess

from chess_tracker.weaknesses import (
    BAD_TRADE,
    ENDGAME_CONVERSION,
    HANGING_PIECE,
    KING_SAFETY,
    MISSED_FORK,
    MISSED_MATE,
    MISSED_TACTIC,
    MoveEvidence,
    tag_move,
)


def _evidence(
    fen: str,
    played_san: str,
    *,
    best_line_san: tuple[str, ...] = (),
    eval_before_cp: int = 0,
    eval_after_cp: int = -250,
    classification: str = "blunder",
    phase: str = "middlegame",
    centipawn_loss: int | None = None,
) -> MoveEvidence:
    board = chess.Board(fen)
    played = board.parse_san(played_san)
    pv_board = board.copy()
    pv_uci: list[str] = []
    for san in best_line_san:
        move = pv_board.parse_san(san)
        pv_uci.append(move.uci())
        pv_board.push(move)
    loss = max(0, eval_before_cp - eval_after_cp) if centipawn_loss is None else centipawn_loss
    return MoveEvidence(
        fen=fen,
        uci=played.uci(),
        best_move_uci=pv_uci[0] if pv_uci else None,
        best_line_uci=tuple(pv_uci),
        eval_before_cp=eval_before_cp,
        eval_after_cp=eval_after_cp,
        centipawn_loss=loss,
        classification=classification,
        phase=phase,
    )


def _tag_ids(evidence: MoveEvidence) -> set[str]:
    return {match.pattern for match in tag_move(evidence)}


# --- missed_mate ---


def test_missed_mate_triggers_when_forced_mate_is_dropped() -> None:
    # White has 1. Qh7# (mate in 1) but plays 1. a3 instead.
    ev = _evidence(
        "6k1/5ppp/8/8/8/8/P4QPP/6K1 w - - 0 1",
        "a3",
        best_line_san=("Qe2",),
        eval_before_cp=99_999,
        eval_after_cp=0,
        phase="endgame",
    )
    assert MISSED_MATE in _tag_ids(ev)


def test_missed_mate_does_not_trigger_when_getting_mated_or_only_winning() -> None:
    # Walking into opponent's mate is NOT a missed mate (it's king safety).
    getting_mated = _evidence(
        "3r2k1/5ppp/8/8/8/8/P4PPP/6K1 w - - 0 1",
        "a3",
        best_line_san=("g3",),
        eval_before_cp=0,
        eval_after_cp=-99_999,
        phase="endgame",
    )
    # Dropping a +800 advantage (not a forced mate) must not trigger missed_mate.
    winning_not_mate = _evidence(
        "6k1/5ppp/8/8/8/8/P4QPP/6K1 w - - 0 1",
        "a3",
        best_line_san=("Qe2",),
        eval_before_cp=800,
        eval_after_cp=150,
        phase="endgame",
    )
    assert MISSED_MATE not in _tag_ids(getting_mated)
    assert MISSED_MATE not in _tag_ids(winning_not_mate)


# --- missed_fork ---


def test_missed_fork_triggers_for_safe_knight_fork_on_king_and_queen() -> None:
    # White knight on e5 can fork black king on g8 and queen on d6 via Nf7? No: g8/d6 -> f7?
    # Better: White knight on d5 plays Nc7+ forking King on e8 and Rook on a8 (safe square).
    ev = _evidence(
        "r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1",
        "Ke2",
        best_line_san=("Nc7+", "Kd7", "Nxa8"),
        eval_before_cp=500,
        eval_after_cp=50,
        phase="endgame",
    )
    tags = _tag_ids(ev)
    assert MISSED_FORK in tags
    assert MISSED_TACTIC in tags  # Multi-label: fork also wins the rook in the PV!


def test_missed_fork_does_not_trigger_for_undefended_suicide_fork_or_played_fork() -> None:
    # Looks like a knight fork on e8 and a8, but Black bishop on d6 covers c7 and knight is
    # undefended.
    suicide_fork = _evidence(
        "r3k3/8/3b4/3N4/8/8/8/4K3 w - - 0 1",
        "Ke2",
        best_line_san=("Nc7+", "Bxc7"),
        eval_before_cp=0,
        eval_after_cp=-200,
        phase="endgame",
    )
    assert MISSED_FORK not in _tag_ids(suicide_fork)

    # White actually played Nc7+ (did not miss it).
    played_fork = _evidence(
        "r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1",
        "Nc7+",
        best_line_san=("Nc7+", "Kd7", "Nxa8"),
        eval_before_cp=500,
        eval_after_cp=350,
        classification="mistake",
        phase="endgame",
    )
    assert MISSED_FORK not in _tag_ids(played_fork)


# --- hanging_piece ---


def test_hanging_piece_triggers_when_moving_piece_onto_undefended_attacked_square() -> None:
    # White plays Ra6? Better: White moves knight from d4 to f5 where Black's g6 pawn takes it.
    ev = _evidence(
        "4k3/8/6p1/8/3N4/8/8/4K3 w - - 0 1",
        "Nf5",
        best_line_san=("Ke2",),
        eval_before_cp=300,
        eval_after_cp=0,
        phase="endgame",
    )
    assert HANGING_PIECE in _tag_ids(ev)


def test_hanging_piece_ignores_defended_equal_piece_and_pinned_attacker() -> None:
    # White knight on d4 defended by e3 pawn, attacked by Black knight on f5 -> NOT hanging.
    defended = _evidence(
        "4k3/8/8/5n2/3N4/4P3/8/4K3 w - - 0 1",
        "Kd2",
        best_line_san=("Ke2",),
        eval_before_cp=0,
        eval_after_cp=-150,
        classification="mistake",
        phase="endgame",
    )
    assert HANGING_PIECE not in _tag_ids(defended)

    # Black rook on e7 is pinned to the king on e8 by White rook on e1, so White knight on d7
    # cannot legally be captured by e7 -> NOT hanging.
    pinned_knight = _evidence(
        "4k3/3Nr3/8/8/8/8/8/4R1K1 w - - 0 1",
        "Kf2",
        best_line_san=("Kg2",),
        eval_before_cp=300,
        eval_after_cp=150,
        classification="mistake",
        phase="endgame",
    )
    assert HANGING_PIECE not in _tag_ids(pinned_knight)


# --- missed_tactic ---


def test_missed_tactic_triggers_when_pv_wins_clean_material() -> None:
    # White rook skewers/wins undefended Black bishop via best line (not a fork).
    ev = _evidence(
        "4k3/8/8/8/8/8/4b3/3R2K1 w - - 0 1",
        "Kg2",
        best_line_san=("Re1", "Kd7", "Rxe2"),
        eval_before_cp=500,
        eval_after_cp=150,
        phase="endgame",
    )
    assert MISSED_TACTIC in _tag_ids(ev)


def test_missed_tactic_does_not_trigger_for_equal_trade_or_truncated_defended_capture() -> None:
    # Equal trade in best line (Nxe5 dxe5 -> material delta 0).
    equal_trade = _evidence(
        "4k3/8/3p4/4n3/8/5N2/8/4K3 w - - 0 1",
        "Ke2",
        best_line_san=("Nxe5", "dxe5"),
        eval_before_cp=0,
        eval_after_cp=-200,
        phase="endgame",
    )
    # 1-ply PV captures a defended bishop (Black pawn on f6 defends e5).
    truncated_defended = _evidence(
        "4k3/8/5p2/4b3/8/8/8/4R1K1 w - - 0 1",
        "Kg2",
        best_line_san=("Rxe5",),
        eval_before_cp=0,
        eval_after_cp=-200,
        phase="endgame",
    )
    assert MISSED_TACTIC not in _tag_ids(equal_trade)
    assert MISSED_TACTIC not in _tag_ids(truncated_defended)


def test_missed_tactic_handles_short_and_empty_pv_lines() -> None:
    # Empty PV returns no missed_tactic tag rather than crashing.
    empty_pv = _evidence(
        "4k3/8/8/8/8/8/4b3/3R2K1 w - - 0 1",
        "Kg2",
        best_line_san=(),
        eval_before_cp=500,
        eval_after_cp=150,
        phase="endgame",
    )
    assert MISSED_TACTIC not in _tag_ids(empty_pv)

    # 1-ply undefended capture (+3) triggers single_ply_undefended_capture rule.
    one_ply = _evidence(
        "4k3/8/8/8/8/8/4b3/4R1K1 w - - 0 1",
        "Kg2",
        best_line_san=("Rxe2+",),
        eval_before_cp=500,
        eval_after_cp=150,
        phase="endgame",
    )
    one_ply_matches = {m.pattern: m.rule for m in tag_move(one_ply)}
    assert one_ply_matches[MISSED_TACTIC] == "missed_tactic:single_ply_undefended_capture"

    # 2-ply PV capturing a bishop where opponent makes a quiet move (+3).
    two_ply = _evidence(
        "4k3/8/8/8/8/8/4b3/4R1K1 w - - 0 1",
        "Kg2",
        best_line_san=("Rxe2+", "Kd7"),
        eval_before_cp=500,
        eval_after_cp=150,
        phase="endgame",
    )
    two_ply_matches = {m.pattern: m.rule for m in tag_move(two_ply)}
    assert two_ply_matches[MISSED_TACTIC] == "missed_tactic:pv_material_gain"

    # 3-ply PV ending on a recapture-able square subtracts the moved piece value.
    three_ply_recaptured = _evidence(
        "4k3/8/3p4/4n3/8/5N2/8/4K3 w - - 0 1",
        "Ke2",
        best_line_san=("Kd2", "Kd7", "Nxe5"),
        eval_before_cp=0,
        eval_after_cp=-200,
        phase="endgame",
    )
    assert MISSED_TACTIC not in _tag_ids(three_ply_recaptured)


def test_tag_matches_record_firing_rule_ids() -> None:
    shield_lapse = _evidence(
        "r4rk1/pp3ppp/8/2b5/7q/8/PP3PPP/R2Q1RK1 w - - 0 1",
        "g3",
        best_line_san=("Qf3",),
        eval_before_cp=0,
        eval_after_cp=-300,
        phase="middlegame",
    )
    assert {m.pattern: m.rule for m in tag_move(shield_lapse)}[KING_SAFETY] == (
        "king_safety:signal_B"
    )
    costly_equal = _evidence(
        "3rk3/8/8/8/8/8/8/3Q2K1 w - - 0 1",
        "Qxd8+",
        best_line_san=("Qd5",),
        eval_before_cp=200,
        eval_after_cp=0,
        phase="endgame",
    )
    # Use a queen on d8 so it's an equal-value trade.
    costly_equal_queen = _evidence(
        "3qk3/8/8/8/8/8/8/3Q2K1 w - - 0 1",
        "Qxd8+",
        best_line_san=("Qd5",),
        eval_before_cp=200,
        eval_after_cp=0,
        phase="endgame",
    )
    assert {m.pattern: m.rule for m in tag_move(costly_equal)}[BAD_TRADE] == (
        "bad_trade:unfavorable_exchange"
    )
    assert {m.pattern: m.rule for m in tag_move(costly_equal_queen)}[BAD_TRADE] == (
        "bad_trade:equal_value"
    )


# --- endgame_conversion ---


def test_endgame_conversion_triggers_when_winning_endgame_is_thrown() -> None:
    ev = _evidence(
        "4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
        "Kf5",
        best_line_san=("Kd5",),
        eval_before_cp=450,
        eval_after_cp=0,
        phase="endgame",
    )
    assert ENDGAME_CONVERSION in _tag_ids(ev)


def test_endgame_conversion_does_not_trigger_in_middlegame_or_equal_endgame() -> None:
    middlegame = _evidence(
        "4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
        "Kf5",
        eval_before_cp=450,
        eval_after_cp=0,
        phase="middlegame",
    )
    equal_endgame = _evidence(
        "4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
        "Kf5",
        eval_before_cp=0,
        eval_after_cp=-300,
        phase="endgame",
    )
    still_winning = _evidence(
        "4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
        "Kf5",
        eval_before_cp=600,
        eval_after_cp=350,
        phase="endgame",
    )
    assert ENDGAME_CONVERSION not in _tag_ids(middlegame)
    assert ENDGAME_CONVERSION not in _tag_ids(equal_endgame)
    assert ENDGAME_CONVERSION not in _tag_ids(still_winning)


# --- king_safety ---


def test_king_safety_triggers_for_allowed_mate_and_weakening_king_shield() -> None:
    # Signal A: allows opponent forced mate (a3 allows Rd1#).
    allowed_mate = _evidence(
        "3r2k1/5ppp/8/8/8/8/P4PPP/6K1 w - - 0 1",
        "a3",
        best_line_san=("g3",),
        eval_before_cp=0,
        eval_after_cp=-99_999,
        phase="endgame",
    )
    assert KING_SAFETY in _tag_ids(allowed_mate)

    # Signal B: middlegame pawn shield push exposes castled king to >=2 enemy non-pawn attackers.
    shield_lapse = _evidence(
        "r4rk1/pp3ppp/8/2b5/7q/8/PP3PPP/R2Q1RK1 w - - 0 1",
        "g3",
        best_line_san=("Qf3",),
        eval_before_cp=0,
        eval_after_cp=-300,
        phase="middlegame",
    )
    assert KING_SAFETY in _tag_ids(shield_lapse)

    # Signal C: leaving f2 undefended (Re1) allows Bxf2+ while Qxg4 removes the attack.
    allowed_check = _evidence(
        "4rrk1/pp3ppp/8/2b5/6q1/8/PP3PPP/R2Q1RK1 w - - 0 1",
        "Re1",
        best_line_san=("Qxg4",),
        eval_before_cp=400,
        eval_after_cp=-250,
        phase="middlegame",
    )
    assert KING_SAFETY in _tag_ids(allowed_check)


def test_king_safety_does_not_trigger_for_safe_king_center_blunder() -> None:
    # White blunders knight on a5 while castled king behind intact pawns has no attackers.
    center_blunder = _evidence(
        "r1b2rk1/pppp1ppp/2n5/8/8/5N2/PPPP1PPP/R1B2RK1 w - - 0 1",
        "Ne5",
        best_line_san=("d4",),
        eval_before_cp=0,
        eval_after_cp=-250,
        phase="middlegame",
    )
    assert KING_SAFETY not in _tag_ids(center_blunder)


# --- bad_trade ---


def test_bad_trade_triggers_on_unfavorable_exchange_and_en_passant_mistake() -> None:
    # White rook captures defended Black knight (5 for 3, bad exchange).
    bad_exchange = _evidence(
        "4k3/8/4p3/3n4/8/8/8/3R2K1 w - - 0 1",
        "Rxd5",
        best_line_san=("Kg2",),
        eval_before_cp=100,
        eval_after_cp=-200,
        phase="endgame",
    )
    assert BAD_TRADE in _tag_ids(bad_exchange)

    # Costly equal trade (Qxd8 Rxd8 loses >= 150 cp vs better move).
    costly_equal = _evidence(
        "3rk3/8/8/8/8/8/8/3Q2K1 w - - 0 1",
        "Qxd8+",
        best_line_san=("Qd5",),
        eval_before_cp=200,
        eval_after_cp=0,
        phase="endgame",
    )
    assert BAD_TRADE in _tag_ids(costly_equal)

    # En passant equal trade losing >= 150 cp must be handled cleanly without crashing.
    ep_bad_trade = _evidence(
        "4k3/4p3/8/3pP3/8/8/8/4K3 w - d6 0 1",
        "exd6",
        best_line_san=("Kd2",),
        eval_before_cp=200,
        eval_after_cp=0,
        phase="endgame",
    )
    assert BAD_TRADE in _tag_ids(ep_bad_trade)


def test_bad_trade_does_not_trigger_for_free_capture_non_capture_or_small_loss() -> None:
    # Free capture (no legal recapture on d5).
    free_capture = _evidence(
        "4k3/8/8/3n4/8/8/8/3R2K1 w - - 0 1",
        "Rxd5",
        best_line_san=("Kg2",),
        eval_before_cp=500,
        eval_after_cp=300,
        phase="endgame",
    )
    # Non-capture hanging queen (not a trade).
    non_capture = _evidence(
        "4k3/8/4p3/8/8/8/8/3Q2K1 w - - 0 1",
        "Qd5",
        best_line_san=("Kg2",),
        eval_before_cp=500,
        eval_after_cp=-300,
        phase="endgame",
    )
    # Equal trade (Qxd8+ Kxd8) with small loss (< 150 cp).
    small_loss = _evidence(
        "3qk3/8/8/8/8/8/8/3Q2K1 w - - 0 1",
        "Qxd8+",
        best_line_san=("Qd5",),
        eval_before_cp=120,
        eval_after_cp=0,
        classification="mistake",
        phase="endgame",
    )
    assert BAD_TRADE not in _tag_ids(free_capture)
    assert BAD_TRADE not in _tag_ids(non_capture)
    assert BAD_TRADE not in _tag_ids(small_loss)


def test_no_pattern_found_and_non_mistakes_return_empty() -> None:
    # Quiet positional mistake with no tactical/king/trade/endgame pattern.
    quiet_mistake = _evidence(
        "r1b2rk1/pppp1ppp/2n5/8/8/5N2/PPPP1PPP/R1B2RK1 w - - 0 1",
        "b3",
        best_line_san=("d4",),
        eval_before_cp=50,
        eval_after_cp=-80,
        classification="mistake",
        phase="middlegame",
    )
    good_move = _evidence(
        "6k1/5ppp/8/8/8/8/P4QPP/6K1 w - - 0 1",
        "a3",
        best_line_san=("Qe2",),
        eval_before_cp=99_999,
        eval_after_cp=99_998,
        classification="best",
        phase="endgame",
    )
    inaccuracy = _evidence(
        "4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
        "Kf5",
        eval_before_cp=450,
        eval_after_cp=360,
        classification="inaccuracy",
        phase="endgame",
    )
    assert tag_move(quiet_mistake) == ()
    assert tag_move(good_move) == ()
    assert tag_move(inaccuracy) == ()
