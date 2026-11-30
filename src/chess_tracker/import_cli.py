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
    args = parser.parse_args()

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    result: ChessComSyncResult | SyncResult
    try:
        with sessions() as session:
            if args.platform == "chesscom":
                chesscom_importer = ChessComImporter.from_environment()
                try:
                    result = sync_chesscom_user(args.username, session, chesscom_importer)
                finally:
                    chesscom_importer.close()
            else:
                lichess_importer = LichessImporter(settings.import_user_agent)
                try:
                    result = sync_lichess_user(args.username, session, lichess_importer)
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
