from pathlib import Path
from unittest.mock import Mock

import chess
import chess.engine
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from chess_tracker.models import MoveAnalysis, MoveVerification
from chess_tracker.move_verification import POLICY_VERSION, Candidate, verify_candidate
from chess_tracker.verify_moves import pending_candidates, save_verification
from test_coach_api import coach_db as coach_db_fixture

verification_db = coach_db_fixture


def candidate(*, played: str = "e2e4", saved_after: int = -190) -> Candidate:
    return Candidate(1, chess.STARTING_FEN, "d2d4", played, 20, saved_after)


def engine(*scores: chess.engine.Score) -> Mock:
    stockfish = Mock(spec=chess.engine.SimpleEngine)
    replies = iter(scores)

    def analyse(
        *args: object, root_moves: list[chess.Move], **kwargs: object
    ) -> chess.engine.InfoDict:
        return {"score": chess.engine.PovScore(next(replies), chess.WHITE), "pv": root_moves}

    stockfish.analyse.side_effect = analyse
    return stockfish


def test_clears_hash_for_each_candidate_and_uses_existing_flag_boundary() -> None:
    stockfish = engine(chess.engine.Cp(31), chess.engine.Cp(-70))
    result = verify_candidate(stockfish, candidate(), 20)
    assert result.status == "confirmed"
    assert result.checks[0].depth == 22 and result.checks[0].gap_cp == 101
    assert stockfish.configure.call_args_list == [(({"Clear Hash": None},), {})] * 2
    assert [call.kwargs["root_moves"][0].uci() for call in stockfish.analyse.call_args_list] == [
        "d2d4",
        "e2e4",
    ]


def test_repeats_at_second_depth_and_keeps_disagreement_unstable() -> None:
    stockfish = engine(*map(chess.engine.Cp, (31, -69, 25, -83)))
    result = verify_candidate(stockfish, candidate(), 20)
    assert result.status == "unstable" and result.reason == "search_disagreement"
    assert [(check.depth, check.gap_cp) for check in result.checks] == [(22, 100), (24, 108)]
    assert stockfish.configure.call_count == 4


def test_rechecks_mate_disagreement_and_same_root_is_unstable() -> None:
    stockfish = engine(
        chess.engine.Cp(30), chess.engine.Mate(-4), chess.engine.Cp(25), chess.engine.Mate(-5)
    )
    result = verify_candidate(stockfish, candidate(), 20)
    assert result.status == "unstable" and result.reason == "mate_changed"
    assert result.checks[1].played_mate == -5

    same = engine(chess.engine.Cp(20))
    result = verify_candidate(same, candidate(played="d2d4"), 20)
    assert result.status == "unstable" and result.reason == "same_move"
    assert result.checks[0].gap_cp == 0 and same.analyse.call_count == 1


def test_verification_is_resumable_and_preserves_saved_fields(
    verification_db: tuple[str, int],
) -> None:
    database = create_engine(verification_db[0])
    identity = ("Stockfish 19", "19")
    with Session(database) as session:
        initial = pending_candidates(session, identity, 20)
        assert len(initial) == 2
        move = initial[0]
        original = session.get(MoveAnalysis, move.id)
        assert original is not None
        snapshot = (original.eval_before_cp, original.eval_after_cp, original.classification)
        result = verify_candidate(engine(chess.engine.Cp(200), chess.engine.Cp(0)), move, 20)
        assert save_verification(session, move, identity, result)
        assert not save_verification(session, move, identity, result)
        assert pending_candidates(session, identity, 20) == initial[1:]
        assert (
            original.eval_before_cp,
            original.eval_after_cp,
            original.classification,
        ) == snapshot
        saved = session.get(MoveVerification, (move.id, POLICY_VERSION))
        assert saved is not None and saved.status == "confirmed"
        assert saved.checks[0]["depth"] == 22 and saved.checks[0]["preferred_cp"] == 200
    database.dispose()


def test_migration_adds_and_removes_only_the_verification_table(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'verification.db').as_posix()}"
    database = create_engine(url)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "0007_groq_coach")
    old_tables = set(inspect(database).get_table_names())
    command.upgrade(config, "head")
    assert set(inspect(database).get_table_names()) == old_tables | {"move_verifications"}
    command.downgrade(config, "0007_groq_coach")
    assert set(inspect(database).get_table_names()) == old_tables
    database.dispose()
