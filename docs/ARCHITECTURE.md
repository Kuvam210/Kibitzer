# Architecture

The first version is a Python package with a FastAPI HTTP entry point and an import CLI. The Lichess and Chess.com importers fetch completed public games, `python-chess` cleans PGN and extracts metadata, and SQLite stores accepted source PGNs as immutable records. Derived move analysis is stored separately so it can be rebuilt. Stockfish is the only component allowed to decide move quality.

SQLite is the initial database, accessed through SQLAlchemy. Schema edits are migrations managed by Alembic. The API and worker share validated environment settings. The frontend is plain HTML, CSS, and JavaScript as the README requests.

FastAPI serves a health endpoint, the analytics API, and the static dashboard. Importers run through `python -m chess_tracker.import_cli` after the Alembic migration. Lichess incremental sync uses a successful-sync timestamp. Chess.com performs serial monthly archive requests and saves ETag validators so later syncs check only the latest known month and any new month. The Chess.com live check needs a real contact value in `.env`.

`python -m chess_tracker.worker` processes games without a completed analysis for the configured Stockfish name, version, and depth. Each analysis stores per-ply before/after scores, best move and principal variation, centipawn loss, move label, phase, and critical-moment flag. The engine runs serially, and a unique engine/version/depth key prevents completed results from being repeated.

The dashboard API aggregates only one completed engine profile at a time, defaulting to the most recently completed profile. It groups move accuracy by phase, opening, time control, local hour, weekday, and the user's colour; rating points are grouped by platform and time control. `played_at_utc` is stored in UTC. The requested timezone controls local calendar filters and time-of-day groups. The plain HTML/JavaScript page loads the pinned Chart.js 4.5.1 UMD file from the package's local static directory.

The coach reads completed analysis from the personal database and validates the stored lines against the board. It derives observations from the line and retrieves glossary definitions by motif. The provider returns evidence and definition IDs. The app checks each ID against the request and renders the explanation from the chosen facts. A rejected answer gets one retry and then an engine template. The default provider is local. The paid adapter reserves each request against a UTC daily budget in SQLite and sends only the structured chess context.
