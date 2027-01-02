import json

import chess
import pytest

from chess_tracker.coach import Coach, MockCoachProvider, build_prompt
from chess_tracker.coach_features import detect_observations
from chess_tracker.coach_lines import line_consequences
from chess_tracker.models import GameAnalysis, MoveAnalysis


def profile(status: str = "complete") -> GameAnalysis:
    return GameAnalysis(engine_name="Stockfish 19", engine_version="19", depth=20, status=status)


def fork_position() -> MoveAnalysis:
    return MoveAnalysis(
        ply=1,
        fen="r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1",
        san="Ke2",
        uci="e1e2",
        eval_before_cp=500,
        eval_after_cp=50,
        best_line_uci=["d5c7", "e8d7", "c7a8"],
        refutation_line_uci=["a8a2"],
        classification="blunder",
        phase="endgame",
        centipawn_loss=450,
        critical=True,
    )


@pytest.mark.parametrize("proposed", [["p32-eval"], ["p32-eval", "p32-best", "p32-material"]])
def test_qxf4_requires_both_san_lines_and_explains_the_material_loss(proposed: list[str]) -> None:
    # A constructed Qxf4 stand-in for the private live case. Qh5 keeps the queen.
    # After Qxf4 exf4 the queen is gone, and the quiet king moves finish the comparison.
    move = fork_position()
    move.ply = 32
    move.fen = "6k1/8/7q/8/5P2/4P3/6P1/6K1 b - - 0 16"
    move.uci = "h6f4"
    move.eval_before_cp, move.eval_after_cp = 600, -200
    move.best_line_uci = ["h6h5", "g2g3", "h5h3", "g1f2"]
    move.refutation_line_uci = ["e3f4", "g8g7", "g1f2"]
    prompt = build_prompt(profile(), [move])
    old_live_shape = json.dumps({"facts": proposed, "definitions": []})
    result = Coach(MockCoachProvider([old_live_shape, old_live_shape])).explain(prompt)
    assert result.provider == "template" and result.guard_rejections == 2
    for required in ("Qxf4", "Qh5", "g3", "Qh3", "Kf2", "exf4", "Kg7", "+6.00", "-2.00"):
        assert required in result.explanation
    assert "8 points less material" in result.explanation
    assert "White takes the f4 queen with exf4." in result.explanation
    assert "passed pawn" not in result.explanation.lower()
    assert "at ply 32" not in result.explanation.lower()
    assert result.definitions == ()
    position = prompt.positions[0]
    assert position.preferred.material_balance == 6 and position.played_line.material_balance == -2
    assert [capture.san for capture in position.played_line.captures] == ["Qxf4", "exf4"]


def test_reply_mate_is_evidence_of_king_danger() -> None:
    move = fork_position()
    move.fen = "6k1/r7/8/8/8/8/1P3PPP/6K1 w - - 0 1"
    move.uci = "b2b3"
    move.best_line_uci = ["h2h3", "a7a1", "g1h2"]
    move.refutation_line_uci = ["a7a1"]
    move.eval_after_cp = -99_999
    prompt = build_prompt(profile(), [move])
    assert prompt.positions[0].played_line.checks == ("Ra1#",)
    assert prompt.positions[0].played_line.immediate_mates == ("Ra1#",)
    result = Coach(MockCoachProvider()).explain(prompt)
    assert "Ra1# checkmates White" in result.explanation
    assert {note.tag for note in result.definitions} == {"king_safety"}


def test_positional_note_needs_a_branch_difference_caused_by_the_first_move() -> None:
    move = fork_position()
    move.fen = "6k1/8/3p4/4P3/8/8/8/6K1 w - - 0 1"
    move.uci = "g1f2"
    move.best_line_uci = ["e5e6", "g8f8"]
    move.refutation_line_uci = ["g8f8"]
    result = Coach(MockCoachProvider()).explain(build_prompt(profile(), [move]))
    assert "e-pawn becomes a passed pawn" in result.explanation
    assert {note.tag for note in result.definitions} == {"passed_pawn"}

    # Both candidates leave the existing isolation of the e-pawn intact.
    move.best_line_uci = ["g1h2", "g8f8"]
    result = Coach(MockCoachProvider()).explain(build_prompt(profile(), [move]))
    assert "do not show a clear reason for the lower evaluation" in result.explanation
    assert result.definitions == ()


def test_positional_example_names_the_opponents_reply_capture() -> None:
    # Constructed Stockfish 19 depth-20 example used in the live smoke check.
    move = fork_position()
    move.fen = "8/8/3p2K1/2k1P3/8/8/8/8 w - - 0 1"
    move.uci = "g6f6"
    move.eval_before_cp, move.eval_after_cp = 669, 0
    move.best_line_uci = ["e5e6", "d6d5", "g6f6", "c5d6", "e6e7", "d6d7", "f6f7", "d7c6"]
    move.refutation_line_uci = ["d6e5", "f6e5", "c5c4", "e5e4", "c4c3", "e4e3", "c3b2"]
    result = Coach(MockCoachProvider()).explain(build_prompt(profile(), [move]))
    assert "Black takes the e5 pawn with dxe5." in result.explanation
    assert "1...dxe5 2. Kxe5 Kc4" in result.explanation
    assert "White's e-pawn becomes a passed pawn" in result.explanation


def test_mock_gets_engine_data_and_only_detected_definitions() -> None:
    provider = MockCoachProvider()
    coach = Coach(provider)
    prompt = build_prompt(profile(), [fork_position()])
    result = coach.explain(prompt)
    assert provider.requests == [prompt]
    assert prompt.engine_name == "Stockfish 19"
    assert prompt.depth == 20
    assert prompt.positions[0].eval_before_cp == 500
    assert prompt.positions[0].eval_after_cp == 50
    assert prompt.positions[0].best_line[0] == "d5c7"
    assert "fork" in {note.tag for note in result.definitions}
    assert "opposition" not in {note.tag for note in prompt.notes}
    assert "Nc7+" in result.explanation
    assert "opposition" not in result.explanation.lower()


@pytest.mark.parametrize("bad_profile", [False, True])
def test_missing_or_unusable_engine_evidence_blocks_provider(bad_profile: bool) -> None:
    provider = MockCoachProvider()
    move = fork_position()
    if not bad_profile:
        move.best_line_uci = ["a1a8"]
    with pytest.raises(ValueError, match="Stockfish|engine"):
        Coach(provider).explain(
            build_prompt(profile("queued" if bad_profile else "complete"), [move])
        )
    assert provider.requests == []


def test_coach_refuses_a_result_from_another_engine() -> None:
    analysis = profile()
    analysis.engine_name = "Custom Engine"
    provider = MockCoachProvider()
    with pytest.raises(ValueError, match="Stockfish"):
        Coach(provider).explain(build_prompt(analysis, [fork_position()]))
    assert provider.requests == []


def test_guard_retries_once_and_uses_engine_template_on_invalid_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        "chess_tracker.coach.logger.warning", lambda message, *args: warnings.append(message)
    )
    bad = json.dumps({"facts": ["p1-eval"], "definitions": [], "move": "Qh7#"})
    provider = MockCoachProvider([bad, bad])
    result = Coach(provider).explain(build_prompt(profile(), [fork_position()]))
    assert len(provider.requests) == 2
    assert result.provider == "template"
    assert result.guard_rejections == 2
    assert "Qh7#" not in result.explanation
    assert "Nc7+" in result.explanation
    assert sum(message.startswith("coach_guard_rejected") for message in warnings) == 2


def test_guard_accepts_one_corrected_response_and_requires_detected_feature_for_note() -> None:
    required = ["p1-eval", "p1-best", "p1-reply", "p1-fork"]
    bad = json.dumps({"facts": required, "definitions": ["opposition"]})
    corrected = json.dumps({"facts": required, "definitions": []})
    provider = MockCoachProvider([bad, corrected])
    result = Coach(provider).explain(build_prompt(profile(), [fork_position()]))
    assert result.provider == "mock"
    assert result.attempts == 2 and result.guard_rejections == 1
    assert result.definitions == ()


def test_no_motif_keeps_explanation_engine_only() -> None:
    move = fork_position()
    move.fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    move.uci = "e2e4"
    move.best_line_uci = ["d2d4", "d7d5"]
    move.refutation_line_uci = ["e7e5"]
    move.eval_before_cp = 20
    move.eval_after_cp = 15
    prompt = build_prompt(profile(), [move])
    assert prompt.notes == ()
    result = Coach(MockCoachProvider()).explain(prompt)
    assert result.definitions == ()
    assert set(result.evidence_ids) == {"p1-eval", "p1-best", "p1-reply", "p1-uncertain"}
    assert "do not show a clear reason" in result.explanation


def test_missing_reply_uses_next_stored_board_or_matching_engine_search() -> None:
    move = fork_position()
    move.refutation_line_uci = []
    after = chess.Board(move.fen)
    after.push_uci(move.uci)
    following = MoveAnalysis(ply=2, fen=after.fen(), best_line_uci=["a8a2"])
    analysis = profile()
    analysis.moves = [move, following]
    assert "Ra2+" in Coach(MockCoachProvider()).explain(build_prompt(analysis, [move])).explanation

    following.fen = chess.STARTING_FEN
    with pytest.raises(ValueError, match="Missing Stockfish reply line"):
        build_prompt(analysis, [move])

    def search(board: chess.Board) -> list[str]:
        assert board.fen() == after.fen()
        return ["a8a2"]

    prompt = build_prompt(analysis, [move], search_reply=search)
    assert prompt.positions[0].played_line.checks == ("Ra2+",)


def test_checkmating_move_has_no_reply_and_needs_no_provider_inference() -> None:
    move = fork_position()
    move.fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
    move.uci = "a1a8"
    move.best_line_uci = [move.uci]
    move.refutation_line_uci = []
    move.eval_before_cp = move.eval_after_cp = 100_000
    result = Coach(MockCoachProvider()).explain(build_prompt(profile(), [move]))
    assert "White played Ra8#" in result.explanation
    assert "Stockfish preferred 1. Ra8#" in result.explanation
    assert "there is no reply" in result.explanation


def test_material_ledger_handles_en_passant_and_promotion() -> None:
    board = chess.Board("1r2k3/P7/8/3pP3/8/8/8/4K3 w - d6 0 1")
    moves = tuple(chess.Move.from_uci(uci) for uci in ("e5d6", "e8f7", "a7b8q"))
    evidence, _ = line_consequences(board, moves)
    assert [(move.san, move.piece) for move in evidence.captures] == [
        ("exd6", "pawn"),
        ("axb8=Q", "rook"),
    ]
    assert evidence.material_balance == 10
    assert [move.square for move in evidence.captures] == ["d5", "b8"]
    assert not evidence.settled


def test_summary_uses_whole_game_counts_and_limits_featured_positions() -> None:
    moves = [fork_position() for _ in range(6)]
    for index, move in enumerate(moves, start=1):
        move.ply = index
        move.eval_before_cp += index
    prompt = build_prompt(profile(), moves, summary=True, include_notes=False)
    assert prompt.notes == ()
    assert prompt.stats is not None
    assert prompt.stats.moves == 6 and prompt.stats.blunders == 6
    assert [pos.ply for pos in prompt.positions] == [4, 5, 6]
    assert "6 moves" in Coach(MockCoachProvider()).explain(prompt).explanation


@pytest.mark.parametrize(
    ("fen", "line", "expected"),
    [
        ("4k3/4n3/8/8/8/8/8/R5K1 w - - 0 1", ("a1e1",), {"pin"}),
        ("4q3/4k3/8/8/8/8/8/R5K1 w - - 0 1", ("a1e1", "e7d6", "e1e8"), {"skewer"}),
        ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", ("a1a8",), {"back_rank_mate"}),
        ("4k3/8/8/8/8/8/4r3/4K2R w - - 0 1", ("e1e2",), {"hanging_piece"}),
        ("4k3/8/8/8/8/4P3/8/4K3 w - - 0 1", ("e3e4",), {"isolated_pawn", "passed_pawn"}),
        ("8/8/4k3/8/8/4K3/8/8 w - - 0 1", ("e3e4",), {"opposition"}),
    ],
)
def test_positional_and_tactical_features_are_backed_by_line_geometry(
    fen: str,
    line: tuple[str, ...],
    expected: set[str],
) -> None:
    board = chess.Board(fen)
    moves = tuple(chess.Move.from_uci(move) for move in line)
    assert expected <= {feature.tag for feature in detect_observations(board, moves)}


def test_coach_keeps_san_intact_in_features() -> None:
    move = fork_position()
    move.fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
    move.uci = "a1b1"
    move.best_line_uci = ["a1a8"]
    move.refutation_line_uci = ["h7h6"]
    prompt = build_prompt(profile(), [move])
    fact = next(fact for fact in prompt.facts if fact.motif == "back_rank_mate")
    assert "Ra8# mates" in fact.text
