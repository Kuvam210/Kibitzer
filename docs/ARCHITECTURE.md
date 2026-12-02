# Architecture

The first version is a Python package with a FastAPI HTTP entry point and an import CLI. The Lichess and Chess.com importers fetch completed public games, `python-chess` cleans PGN and extracts metadata, and SQLite stores accepted source PGNs as immutable records. Derived move analysis will be stored separately so it can be rebuilt. Stockfish is the only component allowed to decide move quality. A future LLM coach will receive structured engine records and explain those records without inventing chess facts.

SQLite is the initial database, accessed through SQLAlchemy. Schema edits will be migrations managed by Alembic. The API and future worker share validated environment settings. The frontend will be plain HTML and JavaScript as the README requests.

The FastAPI health endpoint is the only HTTP route so far. Importers run through `python -m chess_tracker.import_cli` after the Alembic migration. Lichess incremental sync uses a successful-sync timestamp. Chess.com performs serial monthly archive requests and saves ETag validators so later syncs check only the latest known month and any new month. The Chess.com live check needs a real contact value in `.env`.

`python -m chess_tracker.worker` processes games without a completed analysis for the configured Stockfish identity and depth. Each analysis stores per-ply before/after scores, best move and principal variation, centipawn loss, move label, phase, and critical-moment flag. The engine runs serially, and a unique engine/depth key prevents completed results from being repeated. Dashboard, coach, and board components are still planned.
