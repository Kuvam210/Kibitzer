"""Seed a separate database with explicitly fictional dashboard examples."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import chess
import chess.pgn
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from chess_tracker.analysis import _phase, classify_loss, move_accuracy
from chess_tracker.database import make_engine, save_games
from chess_tracker.demo_database import demo_database_url, prepare_demo_database
from chess_tracker.importers.pgn import parse_pgn_text
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis

# These are invented games and invented scores for demonstrating the interface only.
_OPENINGS = (
    (
        "Ruy Lopez",
        "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Nb8 d4 Nbd7 c4 c6 Nc3 Qc7",
    ),
    (
        "Italian Game",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O Re1 a6 Bb3 Ba7 Nbd2 h6 Nf1 Re8 Ng3 Be6 Bc2 d5",
    ),
    (
        "Queen's Gambit",
        "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 h6 Bh4 b6 cxd5 exd5 "
        "Bxf6 Bxf6 Rc1 c6 Bd3 Bb7 O-O Nd7",
    ),
    (
        "English Opening",
        "c4 e5 Nc3 Nf6 g3 d5 cxd5 Nxd5 Bg2 Nb6 Nf3 Nc6 O-O Be7 d3 "
        "O-O Be3 Be6 Rc1 f5 Na4 Nxa4 Qxa4 Bd5",
    ),
)


def _fictional_pgn(index: int) -> str:
    opening, moves = _OPENINGS[index % len(_OPENINGS)]
    game = chess.pgn.Game()
    game.headers.update(
        {
            "Event": "Fictional demo",
            "Site": f"demo-{index + 1}",
            "UTCDate": f"2026.11.{index + 10:02d}",
            "UTCTime": f"{(index * 3 + 8) % 24:02d}:30:00",
            "White": "DemoPlayer" if index % 2 == 0 else "SampleOpponent",
            "Black": "SampleOpponent" if index % 2 == 0 else "DemoPlayer",
            "WhiteElo": str(1320 + index * 12),
            "BlackElo": str(1300 + index * 10),
            "TimeControl": "300+0" if index % 3 else "600+0",
            "Opening": opening,
            "Result": "1-0" if index % 2 == 0 else "0-1",
        }
    )
    board = game.board()
    node: chess.pgn.GameNode = game
    for san in moves.split():
        move = board.parse_san(san)
        node = node.add_variation(move)
        board.push(move)
    return game.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=False))


def _add_fictional_analysis(session: Session, game: Game, index: int) -> None:
    parsed = chess.pgn.read_game(io.StringIO(game.raw_pgn))
    if parsed is None or parsed.errors:
        raise ValueError("Invalid fictional demo PGN")
    board = parsed.board()
    analysis = GameAnalysis(
        game_id=game.id,
        engine_name="Demo fixture",
        engine_version="1",
        depth=1,
        status="complete",
        completed_at=datetime(2026, 11, 20, tzinfo=UTC),
    )
    scores: dict[chess.Color, list[float]] = {chess.WHITE: [], chess.BLACK: []}
    losses = (0, 12, 35, 70, 140, 25, 0, 210)
    for ply, node in enumerate(parsed.mainline(), 1):
        loss = losses[(ply + index * 2) % len(losses)]
        scores[board.turn].append(move_accuracy(loss))
        fen, san, uci = board.fen(), board.san(node.move), node.move.uci()
        board.push(node.move)
        analysis.moves.append(
            MoveAnalysis(
                ply=ply,
                fen=fen,
                san=san,
                uci=uci,
                best_move_uci=None,
                best_line_uci=[],
                eval_before_cp=0,
                eval_after_cp=-loss,
                centipawn_loss=loss,
                classification=classify_loss(loss),
                phase=_phase(board, ply),
                critical=loss >= 100,
            )
        )
    analysis.white_accuracy = round(sum(scores[chess.WHITE]) / len(scores[chess.WHITE]), 2)
    analysis.black_accuracy = round(sum(scores[chess.BLACK]) / len(scores[chess.BLACK]), 2)
    session.add(analysis)


def seed_demo() -> int:
    """Migrate and populate the marked demo database, preserving existing rows."""
    prepare_demo_database()
    url = demo_database_url()
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["allow_demo"] = True
    command.upgrade(config, "head")
    engine = make_engine(url, allow_demo=True)
    try:
        with Session(engine) as session:
            for game in session.scalars(select(Game)):
                if game.username != "DemoPlayer" or not game.external_id.startswith("demo-"):
                    raise ValueError("Unexpected game in demo database; refusing to add data")
            inserted = 0
            for index in range(6):
                games = parse_pgn_text(_fictional_pgn(index))
                if len(games) != 1:
                    raise ValueError("Invalid fictional demo PGN")
                platform = "lichess" if index % 3 else "chesscom"
                if save_games(session, platform, "DemoPlayer", games):
                    inserted_game = session.scalar(
                        select(Game).where(
                            Game.platform == platform, Game.external_id == games[0].external_id
                        )
                    )
                    assert inserted_game is not None
                    _add_fictional_analysis(session, inserted_game, index)
                    inserted += 1
            session.commit()
            return inserted
    finally:
        engine.dispose()


def main() -> None:
    count = seed_demo()
    print(f"Added {count} fictional games to {demo_database_url()}.")
    print("Run uv run uvicorn chess_tracker.demo_app:app --port 8001 --app-dir src")


if __name__ == "__main__":
    main()
