from __future__ import annotations

from pathlib import Path
from typing import cast

import chess
import chess.engine
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from chess_tracker.analysis import (
    _phase,
    classify_loss,
    evaluate_game,
    move_accuracy,
)
from chess_tracker.analysis_jobs import analyze_game_record
from chess_tracker.database import save_games
from chess_tracker.importers.pgn import parse_pgn_text
from chess_tracker.models import Game, GameAnalysis

SAMPLE_PGN = """[Event "Analysis test"]
[Site "local:test-game"]
[Date "2026.12.01"]
[White "player_a"]
[Black "player_b"]
[Result "1/2-1/2"]

1. e4 e5 2. Nf3 1/2-1/2
"""


class FakeEngine:
    """Return controlled white-perspective scores and legal PV moves."""

    id = {"name": "Fake Stockfish 1.2"}
    options: dict[str, object] = {}

    def __init__(self, scores: list[int]) -> None:
        self._scores = iter(scores)
        self.calls = 0

    def configure(self, _options: dict[str, object]) -> None:
        return None

    def analyse(self, board: chess.Board, limit: chess.engine.Limit) -> chess.engine.InfoDict:
        del limit
        score = next(self._scores)
        self.calls += 1
        return {
            "score": chess.engine.PovScore(chess.engine.Cp(score), chess.WHITE),
            "pv": [next(iter(board.legal_moves))],
        }


@pytest.mark.parametrize(
    ("loss_cp", "expected"),
    [
        (10, "best"),
        (11, "good"),
        (50, "good"),
        (51, "inaccuracy"),
        (100, "inaccuracy"),
        (101, "mistake"),
        (200, "mistake"),
        (201, "blunder"),
    ],
)
def test_loss_classification_boundaries(loss_cp: int, expected: str) -> None:
    assert classify_loss(loss_cp) == expected


def test_loss_classification_negative_loss_is_best() -> None:
    assert classify_loss(0) == "best"
    assert move_accuracy(0) == 100
    assert move_accuracy(200) < move_accuracy(100)
    assert move_accuracy(-10) == 100
    assert move_accuracy(200_000) == 0


def test_game_evaluation_tracks_perspective_best_line_and_phases() -> None:
    engine = FakeEngine([100, 70, 110, 90])

    result = evaluate_game(SAMPLE_PGN, cast(chess.engine.SimpleEngine, engine), depth=12)

    assert [move.centipawn_loss for move in result.moves] == [30, 40, 20]
    assert [move.classification for move in result.moves] == ["good", "good", "good"]
    assert [move.san for move in result.moves] == ["e4", "e5", "Nf3"]
    assert all(move.best_move_uci for move in result.moves)
    assert [move.phase for move in result.moves] == ["opening"] * 3
    assert not any(move.critical for move in result.moves)
    assert engine.calls == 4
    assert result.white_accuracy < 100
    assert result.black_accuracy < 100


def test_large_loss_is_a_critical_blunder() -> None:
    one_move_pgn = SAMPLE_PGN.replace("1. e4 e5 2. Nf3", "1. e4")
    engine = FakeEngine([300, -10])

    result = evaluate_game(one_move_pgn, cast(chess.engine.SimpleEngine, engine), depth=8)

    assert result.moves[0].centipawn_loss == 310
    assert result.moves[0].classification == "blunder"
    assert result.moves[0].critical


def test_phase_heuristic_uses_remaining_material_and_ply() -> None:
    starting_board = chess.Board()
    endgame_board = chess.Board("7k/8/8/8/8/8/4P3/K7 w - - 0 1")

    assert _phase(starting_board, 4) == "opening"
    assert _phase(starting_board, 22) == "middlegame"
    assert _phase(endgame_board, 4) == "endgame"


def test_analysis_is_persisted_and_cached_by_engine_and_depth(tmp_path: Path) -> None:
    database_path = tmp_path / "analysis.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    engine_db = create_engine(f"sqlite:///{database_path.as_posix()}")
    fake_engine = FakeEngine([100, 70, 110, 90])
    game_data = parse_pgn_text(SAMPLE_PGN)[0]

    with Session(engine_db, expire_on_commit=False) as session:
        assert save_games(session, "fixture", "player_a", [game_data]) == 1
        session.commit()
        game = session.scalar(select(Game))
        assert game is not None

        first = analyze_game_record(session, game, cast(chess.engine.SimpleEngine, fake_engine), 12)
        second = analyze_game_record(
            session, game, cast(chess.engine.SimpleEngine, fake_engine), 12
        )

        assert first.status == "complete"
        assert first.engine_name == "Fake Stockfish 1.2"
        assert first.engine_version == "1.2"
        assert first.depth == 12
        assert first.id == second.id
        assert len(first.moves) == 3
        assert session.scalar(select(GameAnalysis).where(GameAnalysis.depth == 12)) is not None
        assert fake_engine.calls == 4

        fake_engine.id = {"name": "Fake Stockfish 2.0"}
        fake_engine._scores = iter([100, 70, 110, 90] * 2)
        changed_engine = analyze_game_record(
            session, game, cast(chess.engine.SimpleEngine, fake_engine), 12
        )
        changed_depth = analyze_game_record(
            session, game, cast(chess.engine.SimpleEngine, fake_engine), 10
        )
        assert changed_engine.id != first.id
        assert changed_engine.engine_version == "2.0"
        assert changed_depth.depth == 10
        assert fake_engine.calls == 12
    engine_db.dispose()


@pytest.mark.parametrize("depth", [0, -1])
def test_non_positive_depth_is_rejected(depth: int) -> None:
    with pytest.raises(ValueError, match="depth must be positive"):
        evaluate_game(SAMPLE_PGN, cast(chess.engine.SimpleEngine, FakeEngine([])), depth)
