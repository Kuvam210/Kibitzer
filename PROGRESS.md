# Progress log

## 2027-01-01 — Repair Chess.com game identity

- Live archive inspection found distinct completed games sharing a PGN-derived ID. The importer uses the per-game archive URL for identity and can correct a legacy ID while leaving the raw PGN and saved analysis intact.
- Regression tests cover duplicate PGN headers/unique archive URLs and stable raw-PGN ID repair. Full suite: 127 passed, 5 skipped; Ruff, format, mypy, pip-audit, and pre-commit passed.

## 2026-12-27 — Follow Chess.com username redirects

- Fixed the Chess.com importer to follow the API's canonical lowercase username redirect. Added a recorded-archive fixture test that verifies the redirect is followed serially.
- Verified the full suite: 125 passed, 5 skipped. Ruff, format, mypy, and pre-commit passed; pip-audit had passed earlier on this unchanged dependency set.

## 2026-12-27 — Synthetic benchmark and import instructions

- On `chore/benchmark-and-import`, added Wilson 95% intervals and runtime to the transient benchmark output, with unit tests for known intervals and invalid counts.
- Re-ran from the existing cached Lichess export (no export download), Stockfish 19 depth 16, seed `20261226`: 100 synthetic mistakes per mapped theme, completed in 116.47 seconds. Recall: missed_fork 61/100 (0.61; Wilson 95% 0.5120–0.6998), missed_mate 100/100 (1.00; 0.9630–1.0000), missed_tactic 64/100 (0.64; 0.5424–0.7273). These are **synthetic, not real-game accuracy**.
- Added exact candidate selection and bias notes to `DECISIONS.md` and `docs/PATTERNS.md`; added existing PowerShell import, worker-loop progress, and label-sheet commands to README. Existing five-game default-depth timing implies roughly 15 minutes for 100 games on this machine; deeper-pass overhead on personal games remains unmeasured.
- Full tests passed (120 passed, 5 skipped); Ruff, format, mypy, pip-audit, and pre-commit passed. Real-game mistake fraction and deeper-pass cost remain unmeasured until personal games are imported and analyzed.

## 2026-12-01 — M0 acceptance checks defined
- Created a milestone checklist from the README roadmap in `PLAN.md`.
- Acceptance check: each item states a measurable test, command, or result.
- Result: checklist created before feature implementation.

## 2026-12-01 — M0 test-first check
- Added a failing health endpoint test before creating the application module.
- Ran `uv run ... pytest tests/test_health.py -q`.
- Result: collection failed because the `chess_tracker` package did not exist yet, as expected for the test-first step.

## 2026-12-01 — M0 scaffold and quality checks
- Added a Python 3.10 package, `uv.lock`, configuration, SQLite/Alembic dependencies, Make targets, pre-commit configuration, CI, and project documentation. The FastAPI health route now passes the test written first.
- Ran locked setup and `pytest`: 1 passed. Ruff lint and format checks passed after formatting the test; mypy passed.
- `pip-audit` could not reach PyPI in the sandbox. The local Windows shell has no GNU Make, so I could not run the exact `make check` acceptance command here. CI runs the commands on Linux but has not yet run because the branch is not pushed.
- Installed Stockfish 19.0 with winget. Executable: `C:\Users\LOQ\AppData\Local\Microsoft\WinGet\Packages\Stockfish.Stockfish_Microsoft.Winget.Source_8wekyb3d8bbwe\stockfish\stockfish-windows-x86-64-universal.exe`.
- Reviewed the current Chess.com and Lichess API terms. Chess.com guidance and its User Agreement leave permission for this automated study workflow unclear, so I recorded the question and paused that importer; Lichess documents sequential calls and a one-minute wait after 429.
- `pip-audit` found known issues in the initially resolved `filelock` and pytest versions. I checked the Python support schedule and moved the pin to 3.12, then changed the dev dependency constraints to allow fixed versions instead of suppressing advisories.
- Checkpoint: the installable API shell and static checks work. CI, the live health request, pre-commit installation, vulnerability audit, and `make check` remain unverified. No game import or analysis exists yet.

## 2026-12-01 — M1 PGN cleaning and Lichess import
- Added a PGN parser that retains finished legal games, parses ratings/time controls/opening/clocks, and rejects abandoned or malformed games. Added SQLite game/cursor tables and an Alembic migration with duplicate protection and an immutable-PGN trigger.
- Added a serial Lichess public API importer with User-Agent, bounded reverse-chronological paging, since/until cursors, retry/backoff on transport/5xx failures, and the documented 60-second pause after 429. Sync only advances its cursor after a successful fetch.
- Test-first: `tests/test_pgn.py` failed on missing package; after implementation, parser, mocked import, retry, pagination, database idempotency, raw immutability, and migration up/down tests pass.
- Verification: 11 unit/integration tests passed on Python 3.12; the opt-in live test imported one real `DrNykterstein` Lichess game into a temporary migrated database, and its second sync fetched/inserted zero games. `mypy` passed. `pip-audit --skip-editable` reported no known vulnerabilities after dependency updates.
- The Chess.com importer remains blocked pending written permission. The live request test uses a public Lichess account only and does not save that player's PGN into the repository.
- Checkpoint: Lichess imports, cleans, stores metadata/clocks, and incremental sync work on the live path. Chess.com access is unresolved. The exact Makefile command, Git hooks, CI run, and Git commits still need workspace/GitHub access.

## 2026-12-01 — M0/M1 checkpoint before M2
- **Works:** M0 setup, health endpoint, quality workflow, and Windows `uv` equivalents are in place. M1 stores immutable PGN and parsed metadata, imports completed games through serial Lichess and Chess.com archive requests, and performs incremental/idempotent sync. The Chess.com decision in `DECISIONS.md` is based on Chess.com's published PubAPI guidance and User Agreement, not owner authorization.
- **Verified:** Python 3.12 locked setup; full suite previously reported 16 passed and 2 opt-in live checks skipped; Ruff lint/format and mypy pass; pip-audit reported no known vulnerabilities; the full pre-commit suite passed. Lichess live sync previously imported one real public game and then fetched/inserted none. Chess.com fixture/database tests cover finished-game filtering, serial requests, validators, and repeat sync.
- **Weak:** The GitHub workflow has not run remotely because the feature branch is not pushed. The Chess.com live smoke test is intentionally pending a real contact-bearing User-Agent. Existing health endpoint is the only HTTP route; move analysis and dashboard are not built.
- **Needed from owner:** Put a real contact email in local `.env` before the Chess.com live check; push the branch or provide repository access if a remote CI result is required.
- **Git:** Work is on `feature/m1-import`, not `main`. M0 and M1 are split into the setup/CI, storage, Lichess, Chess.com, and documentation commits shown in the Git history.

## 2026-12-01 — M2 Stockfish analysis
- Added the `game_analyses` and `move_analyses` tables and migration. The worker now evaluates moves serially at fixed depth, saving before/after scores, best line, centipawn loss, label, phase, critical flag, and per-side accuracy. Completed results are cached by game, Stockfish name, and depth.
- Hand-checked thresholds, accuracy curve, endgame phase, critical blunder, persistence, and cache reuse in unit tests. `ruff check`, format check, and `mypy` pass; the full suite reports 23 passed and 3 opt-in live checks skipped.
- Real verification: Stockfish 19 analyzed one completed public game at depth 8. The opt-in 100-game live batch fetched public games serially, analyzed all 100 at depth 2 in a temporary database (400 move records), and the second run processed zero games. No game data was added to the repository.
- **Weak:** The 100-game throughput run used depth 2, while the default is depth 16. The phase heuristic and accuracy formula are project-defined starting rules, not calibrated against human labels. The Windows worker needs `STOCKFISH_PATH` set to the installed executable in `.env`; remote GitHub Actions have not run because the branch is not pushed.
- **Needed from owner:** Set the local Stockfish path before running the worker normally; add a real contact email before the Chess.com live check; push `main`/the feature branch if a remote CI run is wanted.
- **Git:** M1 was merged into `main` with its individual commits preserved and tagged `v0.1.0`. M2 is on `feature/m2-analysis`.

## 2026-12-01 — M2 default-depth validation and benchmark
- Added 18 hand-checked positions covering good moves, inaccuracies, mistakes, blunders, and three forced-mate tactics. All 18 passed against Stockfish 19 at the default depth of 16. The tactical comparisons confirmed depth 2 did not see the forced mates in those three positions.
- Investigated the initial failures: engine hash reuse made position scores depend on earlier test games; a depth-2 expectation for `1.g4` was also wrong because depth 2 already labeled it a mistake. The evaluator now clears the hash per game. No thresholds or default depth needed changing; see `DECISIONS.md`.
- Benchmarked five completed games at depth 16/one thread: **8.794 s/game mean**, **5.672–18.606 s range**, estimate **4,397 s (~1.22 h) for 500 games**. Depth 16 is practical for a background batch; see `LEARNING.md`.
- Clarification: the previously recorded 100-game depth-2 run was a throughput/cache smoke test only. It must not be used as analysis-quality evidence, and no accuracy figures from it should be quoted. Its only result was that the batch completed and the second pass reused cached analyses.
- M2 remains unmerged and untagged until the owner confirms that GitHub CI is green.
- **Remote CI correction:** the feature branch had previously been pushed, but the three latest default-depth verification commits are local and ahead of `origin/feature/m2-analysis`. Current GitHub CI status has not been confirmed. No M2 merge or tag was made.

## 2026-12-03 — M2 release confirmed and hand-check review
- `main` was clean and up to date after `git switch main` and `git pull`; merge commit `2cd8086` includes the M2 commits, and tag `v0.2.0` exists. The v0.2.0 changelog entry had been missing and is being added on `feature/m3-dashboard`.
- Compared `tests/test_handchecked_positions.py` from the original M2 hand-check commit `d1d9895` through v0.2.0. Classification thresholds and expected labels did not change. The positions at the `best/good` boundary and just below the `mistake/blunder` boundary were replaced, along with three brittle long-mate positions. I found that two long-mate score assertions had been removed; I am restoring equivalent depth-16 mate assertions using mates Stockfish 19 finds in one move.
- Local Stockfish 19 passed 18/18 hand-checked positions after the replacements. The branch review also adds release metadata and proceeds with the M3 test-first work.

## 2026-12-03 — M3 analytics dashboard checkpoint
- **Works:** Added a version/depth-isolated analytics API and responsive no-build dashboard. It groups accuracy by phase, opening, time control, local hour, weekday, and colour; rating history is split by platform and time control. Date, platform, time control, and colour filters are supported. Stored game timestamps are UTC, and `USER_TIMEZONE` or the dashboard control sets the local calendar for date/hour/day views. Empty states show no fabricated averages; every visible average includes game and move counts. Chart.js 4.5.1 is pinned, vendored locally, and licensed beside its asset.
- **Verified:** Hand-computable seeded tests document expected calculations and cover filters, empty/one/no-match results, engine/depth profile isolation, and a timezone boundary across local midnight. Full suite: **67 passed, 5 opt-in live checks skipped**. Ruff lint/format and mypy pass. The full pre-commit suite passed, including gitleaks. `pip-audit` found no known vulnerabilities. A real public completed game was imported to a temporary database, analyzed with local Stockfish 19 at depth 16, and returned populated analytics groups plus a rating trend through the API. A synthetic 3,000-game/120,000-player-move benchmark returned the full response in **1.465 seconds** on this machine; generated rows were temporary and are not demo data.
- **Weak:** The benchmark is one synthetic run, not a capacity guarantee. The API holds selected game rows and aggregate counters in memory, so much larger datasets may need SQL aggregation or pagination. The dashboard is checked through API and static-asset tests; browser rendering and remote CI still need review. Records missing valid date/time cannot appear in hourly, weekday, date-filtered, or rating-trend views.
- **Needed from owner:** Review `feature/m3-dashboard` and confirm green GitHub Actions before merging or tagging. Set a real contact address in `.env` before the optional live Chess.com check.
- **Git:** M3 remains on `feature/m3-dashboard`; no merge or tag is made here.

## 2026-12-23 — Isolated dashboard demo

- Added a fictional seed command and a read-only demo dashboard with a visible banner. The normal database connection rejects marked demo files.
- Verified repeat seeding, isolation, read-only access, and banner behavior in tests. The full suite passed with 72 passed and 5 opt-in live tests skipped. Ruff and mypy passed.
- Captured and inspected desktop and mobile screenshots from the running demo app using Brave and Playwright. The scores are fictional and have no Stockfish analysis behind them.

## 2026-12-26 — Demo isolation hardening and review

- Audited the demo implementation, database guard, analytics API, and command documentation on `feature/m3-demo-mode`.
- Fixed `demo_database.sqlite_path()` to normalize SQLite `file:` URIs (including percent-encoded paths and Windows drive letters) so URI-form URLs cannot bypass the demo-database guard.
- Updated `database.make_engine()` to call `demo_database.demo_database_path()` dynamically (instead of importing it by value) and to create parent directories from the parsed path only when `allow_demo=False`.
- Updated `get_demo_session()` to open the marked demo database with SQLite `mode=ro&uri=true` (alongside `PRAGMA query_only = ON`) and to return HTTP 503 when required demo tables are missing.
- Updated `README.md` to match the engine name, version, and depth cache key.
- Expanded `tests/test_demo_mode.py` to cover reserved-path rejection before file creation, SQLite `file:` URI bypass rejection, unmigrated marked demo DB 503 handling, URI path parsing, read-only enforcement even after `PRAGMA query_only = OFF`, and personal app isolation against `DATABASE_URL`.
- Verified locally: two `seed_demo` runs added 0 games on the already-seeded local demo DB; `ruff check .`, `ruff format --check .`, `mypy`, and `pytest` passed (**75 passed, 5 opt-in live checks skipped**, 88% coverage). `feature/m3-demo-mode` has no upstream yet, so remote GitHub CI has not run for this branch.

## 2026-12-26 — M3 release confirmed and docs refreshed

- Confirmed via `git fetch --tags` that `feature/m3-dashboard` is merged into `origin/main` via PR #2 (`8db3e4f`) and tagged `v0.3.0`; `feature/m3-demo-mode` remains based on `e4b09c7`.
- Refreshed `NEEDS_HUMAN.md` (branch protection on `main` is already enabled) and marked the M3 gate `done` in `PLAN.md`.
- Verified `docs/screenshots/demo-dashboard.png` and `docs/screenshots/demo-mobile.png` display only fictional demo data and the `Demo data` banner, and confirmed `playwright` is absent from `pyproject.toml` and `uv.lock`.

## 2026-12-26 — M4 rule-based weakness detection

- Branched `feature/m4-weakness-detection` from `main` at `v0.3.1` (`cd17478`).
- Documented all seven weakness patterns, their exact rules, conventions, and known failure modes in `docs/PATTERNS.md`.
- Test-first: wrote `tests/test_weaknesses.py` (positive + lookalike negative cases for all 7 patterns, multi-label, `"No pattern found"`, and non-mistake skipping) and `tests/test_weakness_report.py` (deterministic ranking, capped mate loss, profile isolation, opponent-move exclusion, low-sample guard, API filters, empty DB, demo isolation, and M9 label sheet generation).
- Implemented `src/chess_tracker/weaknesses.py`, `src/chess_tracker/weakness_report.py`, `src/chess_tracker/weakness_api.py` (`GET /api/weaknesses`), wired it into `src/chess_tracker/app.py`, and re-exported `get_settings` in `analytics_api.py`.
- Prepared the empty M9 human-labeling template (`eval/label_sheet.template.csv`, `eval/README.md`) and CLI generator (`src/chess_tracker/label_sheet.py`). No labels or precision/recall numbers were fabricated.
- Fixed the odd-length PV check in `_check_missed_tactic` so 3-ply winning tactics (like `Nc7+ Kd7 Nxa8`) count when the final square cannot be recaptured.
- Updated `PLAN.md`, `DECISIONS.md`, and `LEARNING.md`.
- Verified locally: `ruff check .`, `ruff format --check .`, `mypy`, and `pytest` passed (**94 passed, 5 opt-in live checks skipped**, 88% coverage). Remote GitHub CI has not run yet for `feature/m4-weakness-detection`.

## 2026-12-26 — M4 hardening (`chore/m4-hardening`)

- Confirmed M4 merged via PR #4 (`9d54e91`) and tagged `v0.4.0`.
- Centralized shared centipawn, mate, and phase cutoffs in `src/chess_tracker/thresholds.py` imported by both `analysis.py` and `weaknesses.py`, with `tests/test_thresholds.py` checking alignment.
- Fixed `weakness_report.py` (`top_n_coverage`) to compute the top-N evaluation-loss share over unique mistakes rather than summing overlapping per-pattern totals.
- Added `rule` provenance IDs on `PatternMatch`, exposed `rule_counts` and `rule` in `/api/weaknesses`, and moved `assigned_tags`, `rules`, and `tag_reasons` into a companion hidden join file (`eval/label_sheet.provenance.csv`) separate from the blind label sheet (`eval/label_sheet.csv`).
- Added a seeded `split` (`tune` / `heldout`) column to the label sheet and documented in `docs/PATTERNS.md`, `eval/README.md`, and `LEARNING.md` that thresholds may only be tuned on `tune` while precision/recall are reported on `heldout`.
- Verified `analysis.py` stores Stockfish's full PV with no truncation and tested `missed_tactic` on 0–3 ply PVs.
- Verified locally: `ruff check .`, `ruff format --check .`, `mypy`, and `pytest` passed (**97 passed, 5 opt-in live checks skipped**, 88% coverage).

## 2026-12-26 — M4b detector v2 checkpoint

- Confirmed `v0.4.1` is on `main`; continued on `feature/m4b-detector-v2`.
- Fixed Windows SQLite file-URI parsing and closed the unmarked-URI guard bypass. The demo API now checks required columns and returns 503 with a reseed instruction for old schemas. Ran the demo seed command against the local generated database; it migrated the database and added 0 duplicate demo games.
- Kept the pin-aware SEE helper. Schema v2 now stores engine output after a deeper pass on mistakes/blunders: the original full best line remains in `best_line_uci`; `multipv_lines` stores three ranked lines capped at 10 plies; `refutation_line_uci` stores the best reply line after the move, capped at 10 plies. `mate_before` and `mate_after` are retained. The deeper pass is depth +2, and cached results include the schema version.
- Win% is a separate pure helper only. Lichess's documented curve was verified and its source/retrieval date are in `DECISIONS.md`; tests cover known values. No column is stored, and no rule, classifier, threshold, or report uses it.
- Ran the synthetic puzzle benchmark over the Lichess CC0 export at Stockfish 19 depth 16 (seed `20261226`). It generated 10 synthetic mistakes for each mapped theme: `missed_fork` 6/10 recall, `missed_mate` 10/10, `missed_tactic` 6/10. These figures are synthetic, not real-game accuracy. Aggregate output is in `eval/synthetic_puzzle_benchmark.json`; puzzle rows are not included in the repository.
- Full local checks: Ruff passed, format check passed, mypy passed, pip-audit reported no known vulnerabilities, pre-commit passed, and pytest passed (**118 passed, 5 skipped**, 81% coverage). Migration tests cover upgrade and downgrade.
- **Still weak:** the synthetic sample is only 10 cases per theme and cannot validate precision or real-game recall. No rule rewrites were attempted because the required held-out human labels are absent. The configured personal database has 0 games and 0 completed analyses, so real-game mistake fraction and deeper-pass cost are **not measured**.
- **Needed from owner:** import and analyze personal games for real-game rate/cost measurements; provide the held-out labels before accepting any rule rewrite. M5 remains deferred. Push this feature branch and wait for owner-confirmed green GitHub CI; do not merge or tag.

## 2027-01-02 — M5 coach checkpoint

- Started `feature/m5-coach` from `49caaea`, the PR #8 merge on main. The stash holds the parallel worker and depth-20 checkpoint edits. Its base also includes three importer commits absent from main. I reviewed the stash without applying it.
- The personal API explains a stored move and summarizes the tracked player's game. It verifies Stockfish lines, detects board features, and retrieves nine attributed glossary definitions. Provider proposals can only select supplied facts and relevant definitions. The guard logs rejections, retries once, and uses an engine template if needed. The optional paid adapter reserves each request against a persistent UTC cap.
- Verified both endpoints by running the server locally and calling them with the mock against stored depth-20 Stockfish analyses. The test suite had 143 passes and 5 skips. Ruff lint/format, mypy, and pip-audit passed. The migration tests cover up/down and concurrent paid reservations.
- Generated 30 paired tune positions and 60 mock answers in `data/raw/coach_review.m5.csv`. All 30 had at least one retrieved definition available. The sheet and its key stay local. The human review is pending, and the paid provider needs an owner-supplied local API key and budget if we run a live check.

## 2027-01-02 — Groq free-plan coach

- Branched from the PR #10 merge on `main`. Added a Groq adapter with a configurable model, a durable request and token ledger, and a cache of accepted responses. The coach retains the same claim guard and template fallback.
- The private A/B reviewer can resume with the same sample and model. It publishes the blinded sheet and separate key after every answer passes the guard, and reports the fallback rate across resumes.
- The local offline suite passed with 156 tests and 5 opt-in live checks skipped. Mocked Groq responses exercised throttling, claim validation, model identity, and resuming an interrupted review. The owner requested one live explanation for approval before running the 30-position review.

## 2027-01-02 — Coach continuation and consequence checks

- Required both legal SAN continuations and the mover's evaluation change in each result. The coach compares consequences from the two lines and explicitly reports when the short variations cannot explain the score drop. The template uses the same evidence.
- Added a synthetic `Qxf4` regression and repeated the rejection check against the original local position. Tests also cover material accounting, mate, a comparative pawn feature, missing replies, and a terminal move.
- Local validation finished with 163 tests passed and 5 opt-in checks skipped. Ruff, mypy, pip-audit, and pre-commit passed. In the three live Groq examples, one answer needed a guard retry and all three were accepted with zero template fallbacks. Two cases came from the private tune set and one was a constructed pawn ending evaluated by Stockfish 19 at depth 20.
- With the stricter evidence, 2 of the 50 usable private tune positions currently offer a grounded glossary definition. Cases without a definition cannot measure the effect of notes in the planned review.

## 2027-01-02 — Verify the coach on the same tune positions

- Started from the PR #11 merge. The private review can verify the original ordered sample with Stockfish before asking Groq for an explanation. It compares settled trades, extends when a promotion or unfinished exchange needs more plies, and checks reply threats against the actual continuation.
- Ran depth, hash-size and warm-order controls on the four tune positions where the drop was uncertain. The review labels evaluations with an unconfirmed drop as unstable. The proposal to re-verify flagged scores in the analysis worker is recorded in DECISIONS.md.

## 2027-01-02 — Persist independent flag verification

- Added a resumable verification command with cold, equal-depth searches for saved flagged moves. Scores and settings are saved separately. The weakness report and coach count and omit unstable moves by default.
- Verified the migration in both directions and exercised the persistence, dispute handling and reporting with fixtures. Timed a fixed-seed sample before starting the full local batch. Personal measurements and the existing label sheets stay local.
