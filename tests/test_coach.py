import json

import chess
import pytest

from chess_tracker.coach import Coach, MockCoachProvider, build_prompt
from chess_tracker.coach_features import detect_observations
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
    bad = json.dumps({"facts": ["p1-eval"], "definitions": ["fork"]})
    corrected = json.dumps({"facts": ["p1-eval", "p1-best"], "definitions": []})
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
    move.refutation_line_uci = []
    move.eval_before_cp = 20
    move.eval_after_cp = 15
    prompt = build_prompt(profile(), [move])
    assert prompt.notes == ()
    result = Coach(MockCoachProvider()).explain(prompt)
    assert result.definitions == ()
    assert set(result.evidence_ids) == {"p1-eval", "p1-best"}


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
    move.refutation_line_uci = []
    prompt = build_prompt(profile(), [move])
    fact = next(fact for fact in prompt.facts if fact.motif == "back_rank_mate")
    assert "Ra8# mates" in fact.text
