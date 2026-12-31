"""Command-line interface for importing a public player archive."""

from __future__ import annotations

import argparse

from chess_tracker.config import get_settings
from chess_tracker.database import make_engine, make_session_factory
from chess_tracker.importers.chesscom import (
    ChessComImporter,
    ChessComSyncResult,
    sync_chesscom_user,
)
from chess_tracker.importers.lichess import LichessImporter, SyncResult, sync_lichess_user


def main() -> None:
    parser = argparse.ArgumentParser(description="Import finished games from a public archive")
    parser.add_argument("--platform", choices=("chesscom", "lichess"), required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument(
        "--max-games", type=int, default=None, help="Import only the N newest completed games"
    )
    args = parser.parse_args()
    if args.max_games is not None and args.max_games < 1:
        parser.error("--max-games must be at least 1")

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    result: ChessComSyncResult | SyncResult
    try:
        with sessions() as session:
            if args.platform == "chesscom":
                chesscom_importer = ChessComImporter.from_environment()
                try:
                    result = sync_chesscom_user(
                        args.username, session, chesscom_importer, max_games=args.max_games
                    )
                finally:
                    chesscom_importer.close()
            else:
                lichess_importer = LichessImporter(
                    settings.import_user_agent, max_total_games=args.max_games
                )
                try:
                    result = sync_lichess_user(
                        args.username, session, lichess_importer, max_games=args.max_games
                    )
                finally:
                    lichess_importer.close()
        print(
            f"Fetched {result.fetched_games} finished games; "
            f"inserted {result.inserted_games} new games."
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
