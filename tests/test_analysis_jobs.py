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

from chess_tracker.analysis_jobs import run_pending_analyses
from chess_tracker.database import save_games
from chess_tracker.importers.pgn import parse_pgn_text
from chess_tracker.models import GameAnalysis

SAMPLE_PGN = """[Event "Jobs smoke test"]
[Site "local:jobs"]
[Date "2026.12.01"]
[White "player_a"]
[Black "player_b"]
[Result "1/2-1/2"]

1. e4 e5 2. Nf3 1/2-1/2
"""


class FakeEngine:
    id = {"name": "Fake Stockfish 1.2"}
    options: dict[str, object] = {}

    def __init__(self) -> None:
        self.calls = 0

    def configure(self, _options: dict[str, object]) -> None:
        return None

    def analyse(self, board: chess.Board, limit: chess.engine.Limit) -> chess.engine.InfoDict:
        del limit
        self.calls += 1
        return {
            "score": chess.engine.PovScore(chess.engine.Cp(100 - self.calls), chess.WHITE),
            "pv": [next(iter(board.legal_moves))],
        }


def test_analysis_job_loop_processes_then_skips_cached_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "jobs.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    db_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    fake = FakeEngine()

    class EngineContext:
        def __enter__(self) -> FakeEngine:
            return fake

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(
        "chess_tracker.analysis_jobs.chess.engine.SimpleEngine.popen_uci",
        lambda _path: EngineContext(),
    )
    with Session(db_engine, expire_on_commit=False) as session:
        save_games(session, "fixture", "player_a", [parse_pgn_text(SAMPLE_PGN)[0]])
        session.commit()
        assert run_pending_analyses(session, "unused", 12) == 1
        assert run_pending_analyses(session, "unused", 12) == 0
        stored = session.scalar(select(GameAnalysis))
        assert stored is not None
        assert stored.status == "complete"
        assert stored.engine_name == "Fake Stockfish 1.2"
        assert stored.engine_version == "1.2"
        assert stored.depth == 12
        assert fake.calls == 4
    db_engine.dispose()


def test_engine_identity_falls_back_to_unknown_version() -> None:
    from chess_tracker.analysis_jobs import engine_identity

    engine = FakeEngine()
    engine.id = {"name": "Custom Analysis Engine"}
    assert engine_identity(cast(chess.engine.SimpleEngine, engine)) == (
        "Custom Analysis Engine",
        "unknown",
    )
