# What I learned while building this

## Weakness detection (M4)

I kept M4 purely deterministic using `python-chess` and stored Stockfish evidence (`fen`, `uci`, `best_move_uci`, `best_line_uci`, `eval_before_cp`, `eval_after_cp`, `centipawn_loss`, and `phase`). Every rule is documented in `docs/PATTERNS.md` along with its known blind spots. Allowing multiple tags and `"No pattern found"` avoids forcing misleading labels onto quiet positional mistakes.

For ranking, I capped each move's centipawn contribution at `1,000` cp (while still exposing `raw_total_cp_lost`) so a single missed forced mate does not dwarf every other mistake type, and I broke ties deterministically by mistake count and pattern ID. When reporting the share of lost evaluation covered by the top N weaknesses, I aggregate over **unique mistakes** (mistakes carrying at least one of the top N tags) rather than summing overlapping per-pattern totals, which could otherwise exceed 100%. Patterns with fewer than 5 mistakes are marked `low_sample` so small samples are not presented as confirmed weaknesses.

All shared centipawn, mate, and phase cutoffs live in `src/chess_tracker/thresholds.py` so the move classifier and tagger cannot drift apart. Each tag also carries a `rule` provenance ID (for example `king_safety:signal_B` or `bad_trade:equal_value`) surfaced in the API and stored in a hidden join file (`eval/label_sheet.provenance.csv`) alongside the blind labeling sheet (`eval/label_sheet.csv`). The labeling sheet includes a seeded `split` column (`tune` or `heldout`): thresholds may only be tuned on the `tune` split, and reported precision and recall must come from the `heldout` split so evaluation stays honest.

## Demo dashboard

I use a separate SQLite file and a distinct application ID so the normal database connection can reject demo files, including copies. The demo app opens the marked file with SQLite query-only mode. The seed command checks the marker before writing and inserts only missing fictional games. This keeps screenshots repeatable and protects personal records from the seed workflow.

## Project setup

I use `pyproject.toml` to declare runtime and development tools, and `uv.lock` to record exact dependency versions. The Python version file tells local tools and CI to use the same interpreter. I pin Python 3.12 because 3.10 is out of support as of this project start. Companies do this because small version differences can change behavior, and a lockfile makes installs repeatable.

I keep a Makefile as a short front door for Linux jobs such as setup, running the API, testing, and checking types. On Windows I use the direct `uv` commands documented in the README because GNU Make is not installed: `uv python install 3.12`, `uv sync --locked --all-groups`, `uv run pre-commit install`; checks use the listed `uv run` commands, tests use `uv run pytest`, the API uses `uv run uvicorn chess_tracker.app:app --reload --app-dir src`, and the worker uses `uv run python -m chess_tracker.worker`. Setup first installs the pinned Python if needed, then syncs the lockfile and hook configuration.

I use Ruff for fast Python linting and formatting, mypy for checking type hints, pytest for behavior checks, and pre-commit for checks before a commit is created. CI repeats those checks on pushes and pull requests because local hooks can be skipped and a shared gate keeps broken changes from being merged.

The repository's pre-commit configuration includes the gitleaks secret scanner. In this Codex sandbox, gitleaks once failed because injected `GIT_CONFIG_*` environment variables included an empty value, which made its Git subprocess reject the config. Clearing those variables for the pre-commit command worked around the sandbox issue. This workaround is only for this sandbox; the repository hook remains enabled and ordinary local use should run it normally. Companies keep the scanner in the shared hook config so secrets are checked consistently before commits.

## Application shell

The FastAPI module exposes a health route so a process monitor can tell whether the server is responding. This route says nothing about whether Stockfish is installed or whether analysis data exists; those checks belong to the features that need them.

## Configuration

I keep environment parsing in one settings module. That gives the importer, API, and worker one consistent source for paths and service settings. Defaults make local startup approachable, while constrained fields reject invalid values early. Secrets belong in `.env`, which Git ignores.

## Storage choice

I chose SQLite because it is a file and does not need a separate server for a single-user local tool. SQLAlchemy gives the code a database abstraction and Alembic will own schema changes. SQLite is simple but can become a bottleneck with many simultaneous writers, so I may switch the database URL to PostgreSQL if hosted use requires it.

## PGN parsing

I use `python-chess` to parse each PGN because it understands legal move notation, board state, and per-move comments such as clock annotations. The parser keeps finished legal games and skips abandoned or malformed games. Parsed fields are separate from `raw_pgn`, so I can build later analysis from the source text. The tradeoff is that a game which the parser rejects is not yet part of the clean game table; I log the accepted records and keep the original text of every accepted PGN unchanged.

## Lichess importer

I request the public user games endpoint with a descriptive User-Agent and ask for clocks and opening metadata. Lichess returns newest games first, so I request bounded pages and move the `until` boundary backward to reach older games. Later syncs start at the last successful timestamp. I keep requests serial and wait a full minute after HTTP 429 because that is Lichess's published guidance. Serial calls are slower than parallel downloads, but they reduce the chance of being blocked. Companies do this so integrations follow each service's limits instead of overloading it.

## Chess.com archive importer and CLI

I use the public archive index to find a player's monthly game archives. I make each request serially and use the `ETag` or `Last-Modified` value on the latest month so an unchanged archive returns no game data. On the first import I fetch every listed month; later imports check only the latest known month and any new month. The endpoint contains completed archive games, and the shared PGN parser drops unfinished results. I require a contact-bearing User-Agent from `.env` and reject the sample placeholder before any request. The command-line module connects these importers to the configured database after the Alembic migration is applied. Companies use cache validators and explicit user agents to reduce repeated downloads and identify integrations.

I keep the Windows run path on `uv` rather than installing GNU Make globally. That means a Windows developer can run setup, checks, tests, the server, and the worker with the same tools used in CI, while the Makefile stays a small Linux convenience layer.

## Import migrations and idempotency

I define game and sync-cursor tables in SQLAlchemy and create them only through Alembic migrations. A unique platform/game identifier prevents duplicate rows when a page overlaps with an earlier import. A SQLite trigger rejects edits to stored raw PGN text. The trigger makes the immutability rule visible to the database itself, though it is SQLite-specific and would need a corresponding migration if I move to a different database.

## Stockfish analysis and caching

The analysis module scores the position before and after each move at the configured fixed depth. Scores are recorded from the mover's perspective, and the engine's principal variation is saved as UCI moves so the evidence can be replayed from the saved FEN. Each stored result includes the exact UCI engine name, parsed engine version, and depth. Results are reused only when all three match. Local and CI analysis use the official Stockfish 19 release; the CI archive is checksum-verified and hand-check test output prints the UCI `id name` (`Stockfish 19` locally). When bumping the version, update the release and checksum in the workflow and README, then rerun the hand-checked positions. Deterministic centipawn-loss thresholds produce move labels. The per-side accuracy score is the mean of `200 / (1 + exp(0.00368208 * loss_cp))` for that side's moves. This is a project-defined comparison score, not an external rating. The opening lasts through ply 20 unless remaining non-pawn material is at most 14 points, which marks the endgame; other later positions are middlegame. A loss of at least 100 cp is marked critical.

The dashboard uses each user's own moves as the denominator for move-accuracy averages. Each group reports both distinct games and included moves, so a small group cannot look like a large sample. A completed engine profile is selected once per response (most recently completed by default); the name, version, and depth are returned and shown above every chart. UTC date/time is stored on each imported game. `USER_TIMEZONE` supplies the default IANA timezone, and a request or dashboard control can override it. Local dates define the inclusive date filters, while the hourly and weekday groups are calculated in that same timezone. I use the `tzdata` package because Windows does not ship the IANA timezone database that Python's `zoneinfo` needs. A game without both a valid UTC date and time keeps its other analytics but is omitted from date filters, hourly/weekday groups, and rating trend.

I store timestamps in UTC because the same game can be viewed from different timezone settings without rewriting imported data. I convert selected local date bounds to UTC before applying indexed database filters, then convert matching timestamps back to the chosen timezone for hour, weekday, and rating-date groups. A seeded boundary test moves a game across midnight in Los Angeles and checks its local day. The indexes avoid scanning unrelated rows for common platform/time-control/colour/date filters. I keep aggregation in one in-memory pass for a few thousand games because it is easy to verify against hand calculations; the benchmark documents when SQL-side grouping or pagination may become worthwhile.

The API filters the indexed game columns first, then reads only the selected profile's per-move losses and groups them in one pass. A local synthetic benchmark of 3,000 games with 80 stored plies each (120,000 moves belonging to the analyzed player) returned the complete API response in **1.465 seconds** on this Windows machine. It is a performance check only; those generated rows are temporary and are not displayed as game statistics. For a few thousand games, the indexes keep date/platform/time-control/colour selection local and the Python pass remains small. The route holds the selected game rows and aggregate counters in memory, so much larger archives may need SQL-side grouping or pagination.

I use Chart.js 4.5.1 from a vendored UMD file and keep its MIT license beside it. That pins browser behavior and avoids a runtime CDN dependency. The dashboard is static HTML, CSS, and JavaScript with no build step.

The worker processes games one at a time with one Stockfish process. A unique `(game, engine name, engine version, depth)` key caches completed analysis; a different version or depth creates a separate result. Companies keep raw inputs and derived results in separate tables so analysis can be rerun when scoring rules or engine settings change without altering source records.

Before each game, I clear Stockfish's transposition hash so a previous game's positions cannot affect this game's fixed-depth result. I keep the hash during one game because its adjacent positions can reuse work. This reduces dependence on which game the worker analyzed immediately beforehand.

## Default-depth benchmark

On this Windows machine, Stockfish 19 at depth 16 with one thread analyzed five completed public games containing 80, 31, 48, 112, and 41 plies. Analysis averaged **8.794 seconds per game**, ranging from **5.672 to 18.606 seconds**. At that sample mean, 500 games estimate to **4,397 seconds, or about 1.22 hours**. This times parsing and engine analysis, excludes the network fetch and database persistence, and is a small sample, so the estimate is approximate. Depth 16 is practical for a background first pass over 500 games; it remains the default. Repeat runs skip cached completed analyses.

The revised default-depth hand-check suite passed **18/18 positions locally with Stockfish 19**, including a mate-in-one check and a fixed-centipawn pure classifier boundary check. The earlier 100-game depth-2 run was only a throughput/cache smoke test. It does not validate move labels or accuracy, and no accuracy figures from that run should be quoted.

For detector v2, a public puzzle label means a tactic is available, not that a player missed it. I synthesize a mistake by choosing a different legal move and checking with Stockfish that it loses at least 150 cp. This gives a repeatable check of mapped motifs, but it cannot replace human-labeled held-out games. I used 10 synthetic mistakes per theme; the small samples and synthetic construction mean the reported recall is only a narrow benchmark. The rule rewrites stay blocked until the held-out labels exist.

## Coach and review

I let the provider select from evidence IDs I can check. Each one points at a Stockfish score, a replayed legal line, or a board observation from that line. The app produces the finished sentences and attaches definitions separately. This contract limits how freely the provider can write, but it makes unsupported chess claims rejectable before the response reaches the user.

Paid requests reserve their estimated maximum local cost before sending anything. A single SQLite write checks the total for the UTC day and reserves the next request, so simultaneous requests share the same allowance. A network timeout may still be charged, so it keeps its reservation. The mock lets me exercise the same coach behavior without an account. Human review judges factual correctness separately from usefulness because a grounded explanation can still leave the key question unanswered.

For Groq, a free request still consumes a limited daily quota. The provider reserves requests and tokens in SQLite before sending them, then records the actual token count if Groq returns it. A private checkpoint keeps completed answers and run counts so restarting a review can skip work it already did. Binding that checkpoint to the model and the sampled prompts keeps a resumed run comparable.

The claim guard checks for missing evidence as well as invented claims. Replaying both variations from the same board gives the saved UCI moves readable SAN and lets the coach compare their consequences. Material is counted from the same player's side at equivalent points in the lines. Two quiet moves are a practical check for a settled exchange within a short variation. The position can still contain other tactics. A change in evaluation can be real even when the short lines leave the reason unclear.

The verified tune review separates two questions. A same-depth search of each forced root move checks whether the reported drop reproduces. A separate replay checks what actually happened to the pieces. Stockfish's transposition table stores positions it already searched, so reusing it and changing the search order can change a finite-depth result. A hypothetical pass can reveal what an opponent was threatening, but it changes whose move it is. I use it only to identify a legal threat that Stockfish actually found, compare it with the preferred line, and check how the real continuation responds.

The flagged-move verifier records confidence in the original flag separately from the original analysis. A difference between searches is useful evidence about whether the weakness report should count that move. Making it a versioned row preserves the original result and the conditions of the recheck. The batch can run independent Stockfish processes, while a single database writer commits each result as it finishes. This keeps a partial run usable and makes restarting it inexpensive.
