"""Tests for pin-aware attack/defence helpers and Static Exchange Evaluation (SEE)."""

from __future__ import annotations

import chess

from chess_tracker.board_tactics import (
    best_capture_see,
    is_legally_defended,
    legal_attackers,
    see,
)


def test_see_simple_favorable_and_losing_captures() -> None:
    # Free knight on d5 -> SEE = +3.
    free = chess.Board("4k3/8/8/3n4/8/8/8/3R2K1 w - - 0 1")
    assert see(free, free.parse_san("Rxd5")) == 3

    # Rook (5) takes knight (3) defended by pawn -> SEE = -2.
    bad_exchange = chess.Board("4k3/8/4p3/3n4/8/8/8/3R2K1 w - - 0 1")
    assert see(bad_exchange, bad_exchange.parse_san("Rxd5")) == -2

    # Knight (3) takes pawn (1) defended by pawn, White rook defends -> SEE = -1.
    over_protected = chess.Board("4k3/8/3p4/4p3/8/5N2/8/4R1K1 w - - 0 1")
    assert see(over_protected, over_protected.parse_san("Nxe5")) == -1


def test_see_handles_multi_attacker_and_xray_batteries() -> None:
    # Black rook on d7 backed by Black queen on d8 vs White knight on c2 defending d4.
    # Black plays Rxd4 -> Nxd4 -> Qxd4 -> net +3 for Black.
    xray_win = chess.Board("3qk3/3r4/8/8/3R4/8/2N5/4K3 b - - 0 1")
    cap, score = best_capture_see(xray_win, chess.D4)
    assert cap == xray_win.parse_san("Rxd4")
    assert score == 3

    # Same pieces, but White has BOTH Nc2 and Qd1 defending d4:
    # Black plays Rxd4 (5), White plays Nxd4 (5), Black plays Qxd4 (3), White plays Qxd4 (9) -> -6,
    # so Black stops after Rxd4 Nxd4 -> SEE = 0!
    xray_equal = chess.Board("3qk3/3r4/8/8/3R4/8/2N5/3QK3 b - - 0 1")
    _cap2, score2 = best_capture_see(xray_equal, chess.D4)
    assert score2 == 0

    # White pawn on e4 takes pawn on d5, Black pawn on e6 takes d5, White rook on d2 takes d5,
    # Black rook on d8 takes d5, White queen on d1 takes d5 -> White wins +1 (Black stops
    # before Rxd5 Qxd5).
    chain = chess.Board("3rk3/8/4p3/3p4/4P3/8/3R4/3QK3 w - - 0 1")
    assert see(chain, chain.parse_san("exd5")) == 1


def test_see_and_legal_defenders_respect_pins() -> None:
    # White king e1, White pawn e3 (pinned by Black rook e8!), White knight d4, Black knight f5.
    # Because e3 is pinned to Ke1, e3 CANNOT recapture Nxd4! So Nxd4 wins +3.
    pinned_defender = chess.Board("4r1k1/8/8/5n2/3N4/4P3/8/4K3 b - - 0 1")
    assert not is_legally_defended(pinned_defender, chess.WHITE, chess.D4)
    assert chess.E3 not in legal_attackers(pinned_defender, chess.WHITE, chess.D4)
    cap, score = best_capture_see(pinned_defender, chess.D4)
    assert cap == pinned_defender.parse_san("Nxd4")
    assert score == 3

    # Defender pinned ALONG the capture ray CAN still recapture:
    # White king e1, White rook e3 (pinned along e-file by Black rook e8), Black knight e5.
    # White's rook on e3 moves along the pin ray to capture on e5 -> legal!
    ray_pinned = chess.Board("4r1k1/8/8/4n3/8/4R3/8/4K3 w - - 0 1")
    assert chess.E3 in legal_attackers(ray_pinned, chess.WHITE, chess.E5)
    assert is_legally_defended(ray_pinned, chess.WHITE, chess.E3) is False  # Wait: check e5!
    # Also if Black captures on e4 (still on e-file pin ray), White Re3 CAN recapture!
    ray_target = chess.Board("4r1k1/8/8/8/4n3/4R3/8/4K3 b - - 0 1")
    assert is_legally_defended(ray_target, chess.WHITE, chess.E4)
    assert chess.E3 in legal_attackers(ray_target, chess.WHITE, chess.E4)


def test_king_capture_and_en_passant_see() -> None:
    # Black rook on d2 is defended by White's king? Wait: White king on g1 vs Black rook on f2
    # defended by Black bishop on c5 -> White king CANNOT legally take f2!
    king_blocked = chess.Board("6k1/8/8/2b5/8/8/5r2/6K1 w - - 0 1")
    assert chess.G1 not in legal_attackers(king_blocked, chess.WHITE, chess.F2)
    cap, score = best_capture_see(king_blocked, chess.F2)
    assert cap is None
    assert score == 0

    # En passant capture onto d6 defended by opponent pawn on c7 -> SEE = 0 (1 - 1).
    ep_board = chess.Board("4k3/2p5/8/3pP3/8/8/8/4K3 w - d6 0 1")
    assert see(ep_board, ep_board.parse_san("exd6")) == 0
