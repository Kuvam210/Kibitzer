"""Default-depth position checks; depth-2 comparisons test tactics only, not accuracy."""

from __future__ import annotations

from collections.abc import Generator

import chess
import chess.engine
import chess.pgn
import pytest

from chess_tracker.analysis import evaluate_game
from chess_tracker.config import DEFAULT_ANALYSIS_DEPTH, get_settings


class HandCheck:
    def __init__(
        self,
        name: str,
        moves_before: tuple[str, ...],
        played_move: str,
        expected: str,
        *,
        tactical: bool = False,
        fen: str = chess.STARTING_FEN,
    ) -> None:
        self.name = name
        self.moves_before = moves_before
        self.played_move = played_move
        self.expected = expected
        self.tactical = tactical
        self.fen = fen

    def pgn(self) -> str:
        board = chess.Board(self.fen)
        for uci in self.moves_before:
            board.push_uci(uci)
        game = chess.pgn.Game()
        game.setup(board)
        game.headers["Result"] = "*"
        move = chess.Move.from_uci(self.played_move)
        assert move in board.legal_moves
        game.add_variation(move)
        return game.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=False))


HAND_CHECKS = (
    HandCheck("start e4", (), "e2e4", "best"),
    HandCheck("after e4 e5 Bc4", ("e2e4", "e7e5"), "f1c4", "good"),
    HandCheck("start Nf3", (), "g1f3", "good"),
    HandCheck("start c4", (), "c2c4", "good"),
    HandCheck("start h4", (), "h2h4", "inaccuracy"),
    HandCheck("start b4", (), "b2b4", "inaccuracy"),
    HandCheck("start Nh3", (), "g1h3", "inaccuracy"),
    HandCheck("after e4 e5 Qh5", ("e2e4", "e7e5"), "d1h5", "inaccuracy"),
    HandCheck("after d4 d5 f3", ("d2d4", "d7d5"), "f2f3", "inaccuracy"),
    HandCheck("start g4", (), "g2g4", "mistake"),
    HandCheck("start f3", (), "f2f3", "mistake", tactical=True),
    HandCheck("after e4 f6", ("e2e4",), "f7f6", "mistake"),
    HandCheck(
        "after e4 e5 Nf3 f6",
        ("e2e4", "e7e5", "g1f3"),
        "f7f6",
        "mistake",
    ),
    HandCheck(
        "move rook and lose hanging queen",
        (),
        "a1b1",
        "blunder",
        fen="q6k/8/8/8/8/8/8/R5K1 w - - 0 1",
    ),
    HandCheck(
        "move rook and lose attacked queen on b8",
        (),
        "b1b2",
        "blunder",
        fen="1q5k/8/8/8/8/8/8/1R5K w - - 0 1",
    ),
    HandCheck(
        "fool's mate blunder allows mate in one",
        ("f2f3", "e7e5"),
        "g2g4",
        "blunder",
        tactical=True,
    ),
    HandCheck(
        "fool's mate after f4 allows mate in one",
        ("f2f4", "e7e5"),
        "g2g4",
        "blunder",
        tactical=True,
    ),
    HandCheck(
        "fool's mate after f3 e6 allows mate in one",
        ("f2f3", "e7e6"),
        "g2g4",
        "blunder",
        tactical=True,
    ),
)


@pytest.fixture(scope="module")
def stockfish() -> Generator[chess.engine.SimpleEngine, None, None]:
    settings = get_settings()
    engine = chess.engine.SimpleEngine.popen_uci(settings.stockfish_path)
    engine.configure({"Threads": 1})
    print(f"Stockfish UCI id name: {engine.id.get('name', 'unknown')}", flush=True)
    yield engine
    engine.quit()


@pytest.mark.parametrize("case", HAND_CHECKS, ids=lambda case: case.name)
def test_handchecked_position_classification_at_default_depth(
    case: HandCheck, stockfish: chess.engine.SimpleEngine
) -> None:
    depth = DEFAULT_ANALYSIS_DEPTH
    assert depth == 16, "the hand-checked suite expects the configured default depth"

    actual = evaluate_game(case.pgn(), stockfish, depth).moves[0]

    assert actual.classification == case.expected, (
        f"{case.name}: expected {case.expected}, got {actual.classification} "
        f"at depth {depth} with {actual.centipawn_loss} cp lost"
    )
    if case.tactical:
        shallow = evaluate_game(case.pgn(), stockfish, depth=2).moves[0]
        if case.name == "start f3":
            assert shallow.classification == "inaccuracy"
            assert actual.classification == "mistake"
        elif case.name in {
            "fool's mate blunder allows mate in one",
            "fool's mate after f4 allows mate in one",
            "scholar's mate blunder allows mate in one",
        }:
            assert abs(actual.eval_after_cp) >= 90_000
