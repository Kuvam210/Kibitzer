# Decisions

## 2026-12-01 — Use SQLite for the first local version

- **Context:** I need durable game and analysis storage without asking a new user to run a database server.
- **Options:** SQLite, PostgreSQL, MongoDB.
- **Choice:** SQLite through SQLAlchemy and Alembic. I can move to PostgreSQL later if concurrent jobs or multi-user hosting make SQLite insufficient.
- **Consequences:** Local setup is simple; concurrent writes will need care and a hosted multi-user deployment may require PostgreSQL.

## 2026-12-01 — Pin Python 3.12 and use uv

- **Context:** The project needs repeatable installs. Python 3.10 reached end of support on 2026-10-01, and the safe filelock release required by the dependency audit needs Python 3.11 or newer.
- **Options:** pip-tools, Poetry, uv.
- **Choice:** uv, with Python 3.12 pinned in `.python-version` and exact transitive versions in `uv.lock`.
- **Consequences:** Setup uses uv commands. Contributors need uv and the pinned interpreter. Python 3.12 is within its security support window through October 2028.
- **Reference:** [Python version support schedule](https://devguide.python.org/versions/).

## 2026-12-01 — Keep the frontend framework-free

- **Context:** The README asks for a small dashboard and analysis board without a framework by default.
- **Options:** React/Vue, plain HTML and JavaScript.
- **Choice:** Plain HTML and JavaScript with established chart and chessboard libraries when those features are implemented.
- **Consequences:** Less build tooling, but I will need to keep browser code modular as screens grow.

## 2026-12-01 — Stockfish is the only move judge

- **Context:** Chess explanations can hallucinate and the README requires engine-grounded judgments.
- **Options:** Let the LLM evaluate, use Stockfish, or combine both as judges.
- **Choice:** Stockfish produces all evaluations and classifications; an LLM may only explain structured engine output.
- **Consequences:** If engine data is missing, the app cannot claim that a move was good or bad.

## 2026-12-01 — Install Stockfish as a system tool

- **Context:** The engine is a native executable and must be present on the machine that performs analysis.
- **Options:** Commit the binary, install it as a Python package, or install the official engine separately.
- **Choice:** Install Stockfish 19 through winget on Windows; CI uses Ubuntu's `stockfish` package. Keep the executable out of Git and point `STOCKFISH_PATH` at it.
- **Consequences:** A fresh machine must install the engine once. This machine's executable is `C:\Users\LOQ\AppData\Local\Microsoft\WinGet\Packages\Stockfish.Stockfish_Microsoft.Winget.Source_8wekyb3d8bbwe\stockfish\stockfish-windows-x86-64-universal.exe`. The app can use a different path through `.env`.

## 2026-12-01 — Hold Chess.com automated imports pending permission (superseded)

- **Context:** The project brief asks me to import games through the public API. Chess.com's PubAPI guidance says the published API is available to standalone apps, but its User Agreement also restricts downloading or derivative use of user game activity except where expressly permitted and has a broad restriction on automated/AI use to build educational tools. The API help page and agreement do not make clear whether this personal study tool's automated imports and engine/LLM analysis are permitted.
- **Options:** Implement and use the API based on the help article alone; seek written clarification; remove the feature.
- **Choice:** Keep the README feature intact but do not make automated Chess.com requests until the owner obtains written guidance/authorization. Continue with Lichess and local PGN support.
- **Consequences:** The Chess.com importer acceptance check is blocked. The feature is not removed or reshaped; this is a temporary use restriction pending a license decision.
- **Sources checked:** [Chess.com PubAPI guidance](https://support.chess.com/en/articles/9650547-what-is-the-pubapi-and-how-do-i-use-it), [Chess.com User Agreement](https://www.chess.com/legal/user-agreement).

## 2026-12-01 — Use Chess.com's Published-Data API under its published terms

- **Context:** Chess.com's published PubAPI guidance describes read-only published player/game data and permits API use by standalone apps, while requiring non-abusive access and a clear non-affiliation statement. It also says serial requests are supported, parallel requests may be rate-limited, and requests should identify the client with a contact-bearing User-Agent. The published API supports ETag and Last-Modified conditional requests. This project uses the monthly published archive endpoint and does not access live games.
- **Terms relied on:** [What is the PubAPI and how do I use it?](https://support.chess.com/en/articles/9650547-what-is-the-pubapi-and-how-do-i-use-it) and Chess.com's [User Agreement](https://www.chess.com/legal/user-agreement). The PubAPI guidance is the operational basis for this integration: published data, serial access, request identification, caching, and non-affiliation. The User Agreement remains applicable to project use.
- **Options:** Keep the importer paused; use the published archive API subject to the published terms; use a different source.
- **Choice:** Build and use the public archive API. Make serial requests and await each response; import completed archive games only; never use a live-game endpoint; read the identifying User-Agent from `.env`; and keep Chess.com/Lichess names and visual branding out of the product name and UI. The README states that this project is not affiliated with either service.
- **Consequences:** The prior hold is superseded. A live Chess.com smoke test still needs the real contact value in `.env`; until then verification relies on recorded fixtures and the Lichess live test.

## 2026-12-01 — Use uv commands directly on Windows

- **Context:** GNU Make is not installed on the owner's Windows machine.
- **Options:** Install GNU Make; add a separate task-runner dependency; document equivalent commands already provided by uv.
- **Choice:** Keep the Makefile for Linux and document the direct uv equivalents for setup, checks, tests, server, and worker in the README and LEARNING.md. I will not require a global Windows installation.
- **Consequences:** Windows users run the documented `uv` commands individually; CI can continue using Make or direct commands.

## 2026-12-01 — Keep milestone work on feature branches and split commits

- **Context:** The initial commit contains only the supplied README and agent prompt. Current work is on `feature/m0-setup`, not `main`, but the setup and import changes are not committed yet.
- **Options:** Put all current work in one commit; commit all milestones together; separate M0 setup and M1 import into focused Conventional Commits.
- **Choice:** Keep M0 on `feature/m0-setup`, then create an M1 feature branch after the M0 commit. Split setup, Lichess import, and Chess.com import into small commits with `chore:` and `feat:` messages.
- **Consequences:** The branch history will show each reviewable change. The Git metadata is read-only in the current sandbox, so I will request access only after the changes and checks are ready.

## 2026-12-01 — Require CI on pushes and pull requests

- **Context:** M0 needs a shared quality gate that installs Stockfish and checks source, types, tests, and dependency advisories.
- **Options:** Local checks only; CI on pushes only; CI on pushes and pull requests.
- **Choice:** Use GitHub Actions on every push and pull request, install Stockfish, run Ruff, mypy, pytest, and pip-audit, and link the workflow badge from the README.
- **Consequences:** The workflow is ready in the repository, but GitHub cannot report a run until the branch is pushed.

## 2026-12-01 — Write an M0/M1 checkpoint before M2

- **Context:** The owner asked for a concise checkpoint before analysis work begins.
- **Options:** Continue without a pause record; write a checkpoint only after all milestones; record M0/M1 status and remaining owner action before M2.
- **Choice:** Append the checkpoint to `PROGRESS.md` after M0/M1 verification, then continue to M2.
- **Consequences:** The project log will distinguish verified work from items waiting on the owner.

## 2026-12-01 — Follow Lichess API request limits

- **Context:** Lichess serves public game exports through its HTTP API and documents rate-limit behavior.
- **Options:** Parallel requests with generic retries; serial requests with a one-minute pause after HTTP 429.
- **Choice:** Make one request at a time and wait a full minute after 429 before retrying.
- **Consequences:** A large import can take longer, but it follows the published API guidance and is less likely to burden the service.
- **Sources checked:** [Lichess API tips](https://lichess.org/page/api-tips), [Lichess Terms of Service](https://lichess.org/terms-of-service).
- The importer uses the documented reverse chronological order, `since`/`until` millisecond cursors, a page limit of 300, and clock/opening fields from the [Lichess user games endpoint](https://github.com/lichess-org/api/blob/master/doc/specs/tags/games/api-games-user-username.yaml).

## 2026-12-01 — Use fixed-depth Stockfish analysis with cached per-move evidence

- **Context:** M2 needs reproducible move judgments, stored evidence, and a worker that can be safely rerun.
- **Options:** Let an LLM judge moves; evaluate positions at variable time limits; use a fixed depth and preserve engine output.
- **Choice:** Stockfish is the only move judge. Analyze at `ANALYSIS_DEPTH` (default 16), with one engine thread and serial jobs. For each ply, save the pre-move score and best line, the post-move score, and centipawn loss from the mover's perspective. Label loss `best` (≤10 cp), `good` (≤50), `inaccuracy` (≤100), `mistake` (≤200), or `blunder` (>200). Mark a move critical at ≥100 cp loss. Phase is endgame at ≤14 points of remaining non-pawn material, opening through ply 20 otherwise, and middlegame after that. Side accuracy is the mean of `200 / (1 + exp(0.00368208 × loss_cp))` across that side's moves.
- **Caching:** Key each completed analysis by game, Stockfish-reported engine name, and depth. Store source PGN separately and never modify it as analysis evolves.
- **Consequences:** Repeated worker runs reuse completed records; changing engine name or depth triggers a distinct analysis. The accuracy number is a project-defined summary and not an official platform rating. The material phase heuristic and thresholds remain starting rules, not human-calibrated measures.
- **Default-depth hand-check outcome:** The first 16-case run passed 11 and failed 5. Scores changed with test order because the engine reused its transposition hash across unrelated games; `evaluate_game` now clears the hash at the start of each game while retaining it across that game's plies. That first run scored `1.Nf3` at 10 cp loss (`best`, per the ≤10 rule) and `1.Nh3` at 105 cp (`mistake`); after the hash reset those expectations were stable. One remaining test failure was a bad shallow-search assumption: Stockfish at depth 2 also classifies `1.g4` as a mistake, so it was removed as evidence that depth 2 misses a tactic. Three forced-mate cases replaced it. Final result: 18/18 hand-checked positions passed at the default depth 16, including three cases where depth 2 did not see the forced mate. The thresholds and default depth were retained; no classification mismatch remained.
- **Depth-2 batch scope:** The 100-game depth-2 run was a throughput/cache smoke test only. It is not evidence of analysis quality, and no accuracy figures from it should be quoted.
