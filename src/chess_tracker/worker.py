"""Serial background worker for pending Stockfish analyses."""

from chess_tracker.analysis_jobs import run_pending_analyses
from chess_tracker.config import get_settings
from chess_tracker.database import make_engine, make_session_factory


def main() -> None:
    """Analyze uncached games with the configured Stockfish binary and depth."""
    settings = get_settings()
    database_engine = make_engine(settings.database_url)
    session_factory = make_session_factory(database_engine)
    try:
        with session_factory() as session:
            count = run_pending_analyses(
                session,
                settings.stockfish_path,
                settings.analysis_depth,
            )
        print(f"Analyzed {count} pending game(s) at depth {settings.analysis_depth}.")
    finally:
        database_engine.dispose()


if __name__ == "__main__":
    main()
