import chess

from chess_tracker.coach import Coach, MockCoachProvider, build_prompt
from chess_tracker.coach_verification import (
    SearchLine,
    VerifiedEvidence,
    extended_lines,
    reply_threat,
    settled_material,
)
from test_coach import fork_position, profile


def line(board: chess.Board, san: str) -> tuple[chess.Move, ...]:
    replay = board.copy()
    moves = []
    for token in san.split():
        move = replay.parse_san(token)
        moves.append(move)
        replay.push(move)
    return tuple(moves)


def test_only_promotions_or_unfinished_exchanges_extend_the_display() -> None:
    board = chess.Board("8/8/7p/8/Pk6/8/8/6K1 w - - 0 1")
    preferred = line(board, "a5 Kb3 Kh2 Kb2 a6 Kb1 a7 Kc2 a8=Q Kd2")
    played = line(board, "Kh2 Kxa4 Kg3 Kb4 Kf4 Kc4 Ke5 Kd3 Kf6 Kd4")
    best, reply, promotion = extended_lines(board, preferred, played)
    assert len(best) == len(reply) == 10
    assert promotion is not None and "a8=Q" in promotion.text and "Kxa4" in promotion.text

    best, reply, promotion = extended_lines(board, played, played)
    assert len(best) == len(reply) == 8 and promotion is None


def test_tracks_a_completed_local_exchange_during_other_tactics() -> None:
    board = chess.Board("6k1/8/2r5/3p4/8/4Q3/5B2/4K3 w - - 0 1")
    preferred = line(board, "Qb3 Kf7 Kd2 Kg6 Ke3")
    played = line(board, "Qc5 Rxc5 Bxc5 Kf7 Kd2")
    reason = settled_material(board, preferred, played)
    assert reason is not None
    assert "Rxc5 takes White's queen" in reason.text
    assert "Bxc5" in reason.text and "4 material points" in reason.text


def test_finishes_an_exchange_that_is_mid_recap_at_the_normal_cutoff() -> None:
    board = chess.Board("6k1/8/2r5/3p4/8/4Q3/5B2/4K3 w - - 0 1")
    preferred = line(board, "Kf1 Kf7 Ke1 Kg8 Kf1 Kf7 Ke1 Kg8 Kf1 Kf7 Ke1 Kg8")
    played = line(board, "Kd2 Kf7 Ke1 Kg8 Kd2 Kf7 Qc5 Rxc5 Bxc5 Kg8 Ke1 Kf7")
    best, reply, promotion = extended_lines(board, preferred, played)
    assert promotion is None and len(best) == len(reply) == 12
    reason = settled_material(board, best, reply)
    assert reason is not None and "4 points less material" in reason.text


def test_verified_threat_names_the_capture_and_actual_defense() -> None:
    board = chess.Board("6k1/8/3n4/Q7/8/8/7P/6K1 w - - 0 1")
    preferred = line(board, "Qa6 Nc4 Kf2")
    played = line(board, "Qb6 Nc4 Qc5")

    def search(position: chess.Board) -> SearchLine:
        if position.turn == chess.BLACK and position.piece_at(chess.B6):
            return SearchLine(-800, None, line(position, "Nxb6 Kf2 Kf7 Kg3 Kg6 h4"))
        return SearchLine(0, None, ())

    threat = reply_threat(board, preferred, played, search)
    assert threat is not None
    assert "Black threatens Nxb6" in threat.text and "b6 queen" in threat.text
    assert "White moves the queen with Qc5" in threat.text
    assert threat.moves == ("c4b6",)

    def illegal_search(position: chess.Board) -> SearchLine:
        if position.turn == chess.BLACK:
            return SearchLine(-800, None, (chess.Move.from_uci("c4b4"),))
        return SearchLine(0, None, ())

    assert reply_threat(board, preferred, played, illegal_search) is None


def test_threat_probe_skips_a_position_in_check() -> None:
    board = chess.Board("6k1/8/8/8/8/8/r7/4K3 w - - 0 1")
    preferred = line(board, "Kf1 Ra1+ Kg2")
    played = line(board, "Kd1 Ra1+ Kc2")

    def search(position: chess.Board) -> SearchLine:
        raise AssertionError("An illegal pass must not reach Stockfish")

    assert reply_threat(board, preferred, played, search) is None


def test_unstable_score_replaces_a_tactical_explanation_for_both_providers() -> None:
    move = fork_position()
    verified = VerifiedEvidence(22, 49, 43, (), (), True)
    prompt = build_prompt(profile(), [move], verified=verified)
    result = Coach(MockCoachProvider()).explain(prompt)
    assert "evaluation is unstable" in result.explanation
    assert "+0.49" in result.explanation and "+0.43" in result.explanation
    assert "Nc7+" in result.explanation and "Ra2+" in result.explanation
    assert "fork" not in result.explanation.lower() and result.definitions == ()

    fallback = Coach(MockCoachProvider(["{}", "{}"])).explain(prompt)
    assert fallback.provider == "template" and "evaluation is unstable" in fallback.explanation
