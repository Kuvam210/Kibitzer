# Project plan

Each item has an acceptance check. Status is `todo`, `doing`, `done`, or `blocked`.

## M0 — Setup
- [x] `done` Repository structure and Git workflow — M0/M1 commits were merged into `main` without squashing; M1 is tagged `v0.1.0`, and M2 is on `feature/m2-analysis`.
- [x] `done` Reproducible Python environment — fresh setup runs with pinned Python, `pyproject.toml`, and a committed lockfile.
- [x] `done` Configuration and safe local defaults — `.env.example` documents settings; secrets, databases, caches, game data, and engine binaries are ignored.
- [x] `done` Quality tooling — pre-commit, Ruff, type checking, tests, coverage reporting, and Linux Make targets work; Windows uv equivalents are documented.
- [x] `done` CI and contribution workflow — GitHub Actions installs Stockfish and runs lint, types, tests, and dependency audit on pushes and pull requests; PR template and changelog exist.
- [x] `done` Stockfish setup — local engine is installed or its absence is clearly documented; executable location and choice recorded.
- [x] `done` Documentation — architecture, decisions, learning notes, human actions, and README workflow are written.
- [x] `done` M0 gate — locked setup and local checks pass; CI workflow is committed. A GitHub run requires pushing the branch.

## M1 — Import
- [x] `done` Chess.com importer — serial monthly archive requests, conditional caching, completed-game parsing, and fixture/database checks pass. Live username smoke check awaits a real contact value in `.env`.
- [x] `done` Lichess importer — recorded fixture tests and live username smoke check; parses PGN and metadata/clocks.
- [x] `done` Storage, cleaning, and incremental sync — duplicates and unfinished/malformed games are handled; second sync fetches no old games.
- [x] `done` Rate limits and API terms — identifying User-Agent, backoff, and published-terms behavior for both services are documented in `DECISIONS.md`.
- [ ] `blocked` M1 gate — fixture and incremental/idempotent sync checks pass and `v0.1.0` is tagged; the Chess.com live smoke check awaits real contact info.

## M2 — Analysis
- [x] `done` Stockfish move evaluation — every ply stores fixed-depth before/after scores, best move/PV, and mover-relative centipawn loss; verified on a real completed game.
- [x] `done` Classification and accuracy — documented deterministic thresholds and per-side accuracy formula pass hand-checked examples.
- [x] `done` Phases and critical moments — each ply has a phase, and moves losing at least 100 cp are marked critical.
- [x] `done` Jobs and caching — worker processes games serially; completed analysis is unique by game, engine name, engine version, and depth.
- [x] `done` M2 gate — 100 completed public games analyzed in a temporary database, hand checks passed at default depth, and a second pass reused cached results. M2 merged through PR #1 and tagged `v0.2.0`.

## M3 — Dashboard
- [x] `done` Aggregation tests — hand-computable seeded cases cover all requested metrics and filters, engine/depth selection, timezone/day boundaries, sparse and empty data.
- [x] `done` Analytics API and migration — UTC game timestamps and indexes support the documented filters; benchmark recorded for 3,000 games.
- [x] `done` Dashboard UI — responsive plain HTML/JS uses local pinned Chart.js and shows sample counts and empty states without sample statistics.
- [x] `done` M3 gate — seeded cases and a real depth-16 analyzed game pass locally; M3 merged through PR #2 (`8db3e4f`) and tagged `v0.3.0`.

## M4 — Weakness detection
- [x] `done` Rule-based tags — listed tactical/strategic categories have tests and use engine evidence.
- [x] `done` Ranked weakness report — evaluation lost ranking and own-game example positions are returned.
- [x] `done` M4 gate — merged through PR #5 and tagged `v0.4.1` after hardening.

## M4b — Detector v2
- [x] `done` Pin-aware SEE helper — shared helper and hand-built tests cover pinned defenders, x-rays, and multi-attacker exchanges.
- [x] `done` Deeper refutation data — schema v2 stores the existing full best line plus up to 10 plies for three deeper MultiPV lines and the best reply after the played move; cached by engine/version/depth and schema version.
- [x] `done` Synthetic puzzle benchmark — 10 synthesized mistakes per mapped theme at Stockfish 19 depth 16; the result is labeled synthetic and is not real-game accuracy.
- [ ] `blocked` First rule rewrites — wait for the owner's held-out labels. No `eval/label_sheet.csv` or human-labeled held-out data exists, so the rewrite acceptance condition cannot be measured.
- [ ] `blocked` Real-game rate and cost — not measured because the configured personal database contains zero games and zero completed analyses.

## M5 — LLM coach
- [ ] `todo` Licensed concept knowledge base — do not ingest copyrighted books; before using any candidate source, verify and record its license and attribution requirements in `DECISIONS.md`. Candidates are Lichess puzzle theme data and opening database, Wikipedia/Wikibooks chess articles, and public-domain classics. Write one short sourced concept note per motif or principle (including forks, pins, skewers, hanging pieces, back-rank mates, passed/isolated pawns, king safety, opposition, and similar concepts). No sources or notes are to be built before M5.
- [ ] `todo` Grounded provider interface — coach input combines Stockfish evidence (evaluation before/after and best line), features detected by project code using python-chess, and only concept notes retrieved using those detected motif tags; provider and mock are configurable.
- [ ] `todo` Evidence-bound explanations — test that each move-specific claim traces to an engine line or detected feature; concept notes explain terms only. If no motif is detected, explain from engine evidence alone and say less. Never present a general principle as the reason for a move unless the engine line supports it. Test one regeneration for unsupported claims, then template fallback; log guard triggers.
- [ ] `todo` Summaries and usage controls — whole-game summaries use engine records; API usage is capped/logged.
- [ ] `todo` Human coach evaluation — run at least 30 positions with and without retrieved notes, produce a review sheet for the owner to mark errors, then report only the returned human counts/results; do not invent labels or scores.
- [ ] `todo` M5 gate — license/attribution review, grounding tests, 30-position human review, and real provider check where credentials exist; tag only after acceptance.

## M6 — Extra features
- [ ] `todo` Opening repertoire — theory departure, line stats, and poor-position reporting from stored analysis.
- [ ] `todo` Time management — clock usage, time trouble, time losses, phase timing, and fast/slow blunder flags.
- [ ] `todo` Personalized puzzles — own blunders grouped by weakness and solved/failed tracking.
- [ ] `todo` Progress and forecast — rating/weakness trends and basic forecast.
- [ ] `todo` M6 gate — each feature exercised on imported/analyzed games; tag milestone.

## M7 — Analysis board
- [ ] `todo` Position editor and navigation — setup, FEN/PGN import, controls, variations, undo, and exports work.
- [ ] `todo` Live analysis and coach — Stockfish candidate lines and grounded explanation work.
- [ ] `todo` Load analyzed game position — board can open a stored position.
- [ ] `todo` M7 gate — complete board flow verified; tag milestone.

## M8 — Study library
- [ ] `todo` Licensed endgame collection — source/license recorded and games ingested without unclear-license data.
- [ ] `todo` Opening and middlegame collections — filters and engine evaluation shown alongside games.
- [ ] `todo` Grounded guide and retrieval — questions/explanations cite actual game moves and engine output.
- [ ] `todo` Personal links — library connects to the user's openings and tagged weaknesses.
- [ ] `todo` M8 gate — licensed-source provenance and library flows verified; tag milestone.

## M9 — Evaluation and polish
- [ ] `todo` Label sheet — generate ~100 randomly sampled mistakes with empty human-label field; request user labeling.
- [ ] `todo` Tagging evaluation — after labels return, calculate per-tag precision/recall and failures.
- [ ] `todo` Coach evaluation — report guard triggers and factual error rate from sampled explanations.
- [ ] `todo` README and evaluation report — real measured values/failure cases, all README claims match shipped behavior.
- [ ] `todo` M9 gate — evaluation is reproducible and documented; tag milestone.

## M10 — Deploy
- [ ] `todo` Container and environment config — deployable app includes Stockfish and validated environment settings.
- [ ] `todo` Plain-language deployment guide — steps, hosting choice, and constraints documented without invented credentials.
- [ ] `todo` Live demo — deploy only if available credentials/hosting permit; otherwise document exact human steps.
- [ ] `todo` M10 gate — deployed app smoke-tested, or external blocker recorded; final project report added to PROGRESS.md.
