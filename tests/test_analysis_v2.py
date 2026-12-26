"""Tests for analysis schema v2: MultiPV 3, refutation lines, and mate scores."""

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

from chess_tracker.analysis import ANALYSIS_SCHEMA_VERSION
from chess_tracker.analysis_jobs import analyze_game_record, run_pending_analyses
from chess_tracker.database import save_games
from chess_tracker.importers.pgn import parse_pgn_text
from chess_tracker.models import Game, GameAnalysis

BLUNDER_PGN = """[Event "Schema v2 test"]
[Site "local:v2-test"]
[Date "2026.12.26"]
[White "player_a"]
[Black "player_b"]
[Result "0-1"]

1. f3 e5 2. g4 Qh4# 0-1
"""

TEN_PLY_PGN = """[Event "Long PV test"]
[Site "local:v2-long-pv"]
[Date "2026.12.26"]
[White "player_a"]
[Black "player_b"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0
"""


class MultiPvFakeEngine:
    """Fake UCI engine that supports single-PV and MultiPV 3 queries."""

    id = {"name": "Fake Stockfish 19"}
    options: dict[str, object] = {}

    def __init__(self) -> None:
        self.single_calls: list[int] = []
        self.multipv_calls: list[tuple[int, int]] = []

    def configure(self, _options: dict[str, object]) -> None:
        return None

    def analyse(
        self,
        board: chess.Board,
        limit: chess.engine.Limit,
        *,
        multipv: int = 1,
    ) -> chess.engine.InfoDict | list[chess.engine.InfoDict]:
        depth = limit.depth or 0
        moves = list(board.legal_moves)

        # Build a legal line of up to 10 plies from `board`.
        def _long_pv(first: chess.Move) -> list[chess.Move]:
            sim = board.copy(stack=False)
            line = [first]
            sim.push(first)
            for _ in range(9):
                if sim.is_game_over():
                    break
                nxt = next(iter(sim.legal_moves))
                line.append(nxt)
                sim.push(nxt)
            return line

        if multipv > 1:
            self.multipv_calls.append((depth, multipv))
            results: list[chess.engine.InfoDict] = []
            for idx, mv in enumerate(moves[:multipv]):
                results.append(
                    {
                        "multipv": idx + 1,
                        "score": chess.engine.PovScore(
                            chess.engine.Cp(200 - idx * 40), chess.WHITE
                        ),
                        "pv": _long_pv(mv),
                    }
                )
            return results

        self.single_calls.append(depth)
        # Make White's 2nd move (g4? -> ply 3) a huge blunder while earlier moves are fine.
        if board.fullmove_number == 2 and board.turn == chess.WHITE:
            score: chess.engine.Score = chess.engine.Cp(0)
            pv = _long_pv(moves[0])
        elif board.fullmove_number == 2 and board.turn == chess.BLACK:
            # After 2. g4, Black has mate in 1 (Qh4#).
            score = chess.engine.Mate(-1)
            pv = [board.parse_san("Qh4")]
        else:
            score = chess.engine.Cp(20)
            pv = _long_pv(moves[0])
        return {
            "score": chess.engine.PovScore(score, chess.WHITE),
            "pv": pv,
        }


def test_v2_pass_stores_multipv3_long_pv_refutation_and_schema_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ANALYSIS_SCHEMA_VERSION == 2
    db_path = tmp_path / "v2.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(config, "head")
    db_engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    fake = MultiPvFakeEngine()

    class Ctx:
        def __enter__(self) -> MultiPvFakeEngine:
            return fake

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(
        "chess_tracker.analysis_jobs.chess.engine.SimpleEngine.popen_uci",
        lambda _path: Ctx(),
    )

    with Session(db_engine, expire_on_commit=False) as session:
        save_games(session, "fixture", "player_a", [parse_pgn_text(BLUNDER_PGN)[0]])
        session.commit()
        processed = run_pending_analyses(session, "unused", 16)
        assert processed == 1
        # Cached on second run when schema_version == 2.
        assert run_pending_analyses(session, "unused", 16) == 0

        analysis = session.scalar(select(GameAnalysis))
        assert analysis is not None
        assert analysis.schema_version == 2
        assert analysis.depth == 16

        # MultiPV 3 ran only on mistakes/blunders (ply 3: g4), NOT on good/best moves.
        assert fake.multipv_calls == [(18, 3)]

        # Ply 1 (f3, good) has no multipv lines; ply 3 (g4, blunder) has 3 lines up to 10 plies.
        by_ply = {move.ply: move for move in analysis.moves}
        assert by_ply[1].multipv_lines == []
        assert by_ply[1].refutation_line_uci == []
        blunder = by_ply[3]
        assert blunder.classification == "blunder"
        assert len(blunder.multipv_lines) == 3
        assert len(blunder.multipv_lines[0]["pv"]) >= 8
        assert blunder.mate_after == -1
        assert blunder.refutation_line_uci[0] == "d8h4"
        assert by_ply[4].mate_after == 0

        # Changing depth still creates a new cached record (engine/version/depth rules preserved).
        game = session.scalar(select(Game))
        assert game is not None
        shallow = analyze_game_record(session, game, cast(chess.engine.SimpleEngine, fake), 10)
        assert shallow.id != analysis.id
        assert shallow.depth == 10
        assert shallow.schema_version == 2
    db_engine.dispose()
