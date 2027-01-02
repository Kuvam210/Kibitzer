# Decisions

## 2027-01-02 — Re-verify saved flags as a separate analysis pass

`verify_moves` checks every saved mistake and blunder, including either side of a completed game. It searches the recorded preferred and played moves at the saved depth plus two from the same starting position. Each candidate gets a cleared hash and the same engine identity, 32 MB hash and one thread. A rank reversal, gap below the existing mistake cutoff, or a different mate direction triggers another cold pair two plies deeper. If the first search disputed the flag, the flag is marked unstable even when the second search restores it. A flagged choice where the recorded preferred move is the played move cannot establish a difference and is also unstable.

The separate versioned table preserves each score pair and its search settings. It allows an interrupted batch to resume and supports a future policy without replacing this result. This is an explicit follow-up command so normal analysis can still finish independently. The weakness report counts decided-position exclusions first and unstable exclusions second. Coach summaries exclude unstable moves and show the count. The exact private tune-replay command still reproduces its designated sample. The original classifier, thresholds, labels and label-sheet generator keep their existing behavior.

## 2027-01-02 — Verify coach evidence on the original tune sample

The private review can replay the exact ordered cases from the prior sheet. It checks that every position is still in the tune split and matches the original stored Stockfish lines and scores before starting any new search. The normal coach and background analysis keep their existing entry points. The new review runs one-thread Stockfish at the saved depth plus two, with a fresh hash for each forced root move. It uses a separate CSV so the two sets of answers can be compared directly.

The eight-ply display extends only for a late promotion with a verified counterpart in the other line or an unfinished capture sequence at the cutoff. Count a completed local exchange separately from a board-wide settled material gap. The reply probe checks for a legal capture or short mating threat after a hypothetical pass and compares it with the preferred branch. It skips positions in check and describes the actual response from the played line. If the deeper comparison fails to reproduce a gap of at least 75 cp, or the played and preferred moves coincide, the coach labels the evaluation unstable and omits explanatory consequences. The saved score and classification remain the source of the review sample.

The tune review led to the independent flagged-move verification pass described above. The original move label remains available for evaluation on human-labeled data before considering any automatic relabeling.

## 2027-01-02 — Review one Groq answer per tune position

Only 2 of 50 usable tune positions have a glossary note supported by a difference between the lines. The other 48 would give the with-notes and without-notes arms identical inputs. Drop the A/B experiment and use a fixed-seed sample of 30 distinct tune positions from the owner's games. The private sheet contains one accepted answer from the configured Groq model per position. The owner marks factual error, usefulness and comments. Report fallbacks, claim-guard and rate-limit retries, and how often the verified lines leave the reason unclear. Human ratings remain pending until the sheet is marked.

The coach now names the opponent's first reply in words and names the piece and square for every opponent capture shown in that continuation. It derives the capture square by replaying the move, including the pawn's actual square for en passant.

## 2027-01-02 — Require the coach to compare the actual continuations

The first live Groq answer for `Qxf4` passed the guard while leaving out both continuations and mentioning unrelated pawns. The guard now requires the played move and mover-relative evaluation, the preferred line, the reply line, and one approved consequence when the score drops. Python renders the accepted facts in board order using SAN. The template uses the same lines and evidence. When the played move ends the game, the coach states that there is no reply. For an older nonterminal position, the API can use the matching next stored position or ask the same Stockfish version at the recorded depth for the missing reply.

The coach shows up to eight plies from the original position in each variation. It replays every shown move to record captures, checks, checkmate, mate-in-one replies to the first move, and ending material from the mover's side. A material comparison needs equal-length lines that ended with two quiet plies or reached a terminal position. The pawn comparison requires a new isolation or passed-pawn difference caused by the first move that is still visible at the end of the two lines. A glossary definition can accompany a selected consequence of the same kind. If the score drops and the available evidence supplies no supported reason, the answer says so.

## 2027-01-02 — Use Groq's free plan for the live coach review

Groq exposes an OpenAI-compatible Chat Completions endpoint. I chose `openai/gpt-oss-20b` as the configurable `LLM_MODEL` default because it is a production model on the free plan with JSON Object Mode. I verified the model, endpoint and free-plan table on 2027-01-02. The published limits for this model are 10 requests per minute, 100 per day, 8,000 tokens per minute and 200,000 per day. Account-specific limits may be lower. When changing models, check JSON mode support and the account limits first, set `LLM_MODEL`, and lower the `GROQ_*` limits as needed. [Model documentation](https://console.groq.com/docs/model/openai/gpt-oss-20b) · [Compatibility](https://console.groq.com/docs/openai) · [Rate limits](https://console.groq.com/docs/rate-limits)

Groq uses rolling local request and token limits even when the USD budget is zero. SQLite reserves each HTTP attempt before sending it and records actual token usage when returned. On HTTP 429, a `Retry-After` delay is saved across restarts, with exponential delay when the header is absent. The review exits on a longer cooldown and can resume after it. The cache stores only proposals that pass the same claim guard, scoped to the model and complete prompt. The private review records the model and exports only accepted answers. Template fallbacks are counted even when they prevent export.

## 2027-01-02 — Ground coach output in approved evidence

The coach will send structured Stockfish records and board observations to a provider. The provider chooses and orders evidence IDs and may request definitions for the observations it selected. Kibitzer renders those choices itself. This keeps every stated move, score, and board claim tied to the evidence and gives unsupported output a clear rejection path.

The terminology notes use the text of [Glossary of chess by Wikipedia contributors](https://en.wikipedia.org/wiki/Glossary_of_chess), verified on 2027-01-02. Its article footer and the [Wikimedia reuse terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use#7._Licensing_of_Content) identify [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and require attribution, a license link, change disclosure, and the same license for adapted text. The app and review sheet carry that attribution for the rewritten notes. I use only the relevant glossary definitions, with no books, article images, or puzzle records in this knowledge base.

For an optional live provider I use OpenAI Chat Completions with GPT-5.6 Luna, with [API support and text rates verified in the official model documentation](https://developers.openai.com/api/docs/models/gpt-5.6-luna). For a paid call, SQLite reserves an estimated upper cost before sending text evidence. I reserve against the UTC day, including retries and timeouts, so the local cap survives restarts and charges whose outcome is unknown remain covered. The estimate uses input bytes, a framing allowance, the cache-write input rate, and the full allowed output at the documented rate. If rates or model change, review those constants together. The paid configuration needs a local key and a positive cap. The mock keeps the default workflow offline.

## 2027-01-01 — Focus weakness review on positions where the result can still shift

I exclude a flagged move from the weakness report and label-sheet sample when both evaluations exceed +5.00 or both fall below −5.00 from the mover's perspective. In the depth-20 audit, 190 of 596 flagged moves met that condition. This filter focuses review on costly moves in positions where there is more to learn about changes in the balance of the game. A move that crosses the threshold or flips the advantage stays eligible. The report shows the excluded count, and both entry points have an opt-in for the full set. Move labels, stored analysis, and tactical rules stay the same.

The default seed and unfiltered sampling order recreate the original tune split before applying the filter. Position identity includes the board, side to move, castling rights, and en passant square. Repeated positions stay in one split. A private prior tune CSV can protect the original positions if the game pool grows or the engine profile changes. The requested tune fraction can grow when keeping those positions together.

## 2026-12-26 — Use multi-label rule-based weakness tags and capped evaluation-loss ranking

- **Context:** M4 needs deterministic weakness detection from Stockfish evidence before any LLM coach or ML clustering is considered.
- **Options:** Single forced label per mistake; multi-label deterministic rules with `"No pattern found"` allowed; ML clustering upfront.
- **Choice:** Implement seven deterministic `python-chess` + Stockfish rules (`missed_mate`, `missed_fork`, `hanging_piece`, `missed_tactic`, `endgame_conversion`, `king_safety`, `bad_trade`) documented in `docs/PATTERNS.md`. A mistake may match multiple patterns or none (`"No pattern found"`). Rank patterns by `(-total_cp_lost, -mistake_count, pattern)` where each move's loss is capped at `1,000` cp for ranking (with the raw sum also reported), keep every report strictly on one completed `(engine_name, engine_version, depth)` profile, and flag patterns with fewer than `5` mistakes as `low_sample`.
- **Consequences:** One missed forced mate (`~100,000` cp) cannot bury every other weakness in the ranking. Overlapping totals are documented alongside unique mistake totals. No ML clustering is added yet because M9 human labeling will establish whether the rules need adjustment or help.

## 2026-12-23 — Keep fictional dashboard data in a separate database

- **Context:** A dashboard preview needs charts before someone imports and analyzes personal games.
- **Options:** Add example rows to the personal database, serve hardcoded charts, or use a separate SQLite database through the existing analytics API.
- **Choice:** Seed a fixed, marked SQLite file under `data/demo` and serve it through a separate read-only app with a visible Demo data banner. The normal database connection rejects marked demo files, including copies. The seed command refuses existing unmarked files and leaves existing demo rows intact.
- **Consequences:** Screenshots exercise the same charts and aggregation code. The fictional scores and profile are labeled as fixtures and do not represent engine analysis. The demo needs no external account or engine.

## 2026-12-03 — Defer a sourced, evidence-bound coach knowledge base to M5

- **Context:** The M5 coach may use short chess concept notes to explain terminology, but notes must not become unsupported explanations of why a move was played or why it is good or bad.
- **Options:** Ingest chess books broadly; rely on model knowledge alone; use only verified openly licensed or public-domain sources and retrieve short notes through motifs detected by project code.
- **Choice:** Defer all knowledge-base collection and coach implementation until M5. Do not ingest copyrighted books. Candidate source families are Lichess puzzle theme data and opening database, Wikipedia/Wikibooks chess articles, and public-domain classics; each specific source must have its license and attribution requirements verified and recorded here before use. Create one short note per motif/principle, each with source attribution. Coach input will combine engine evaluation before/after and best line, features detected by our own code with python-chess, and only notes retrieved by those detected tags.
- **Grounding rule:** Engine lines and detected features are the only support for move-specific claims. Notes define terms only. If no feature is detected, explain from engine evidence alone and keep the answer narrower. Do not use a general chess principle as the reason for a move unless the engine line supports it.
- **Original evaluation plan:** Compare answers with and without retrieved notes on at least 30 positions. The 2027-01-02 single-answer decision supersedes this experiment. Report human evaluation results after the owner has marked the review sheet.
- **Consequences:** The candidate sources are not yet approved for ingestion, and no coach code or note corpus is part of the current milestones. License review and the human evaluation are explicit M5 acceptance work.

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

## 2026-12-03 — Pin official Stockfish 19 for local and CI analysis

- **Context:** The engine is a native executable and must be present on the machine that performs analysis.
- **Options:** Commit the binary, install it as a Python package, or install the official engine separately.
- **Choice:** Use the official `sf_19` release locally and in CI; CI downloads the Linux universal archive and verifies SHA-256 `9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f`. The matching Windows universal ZIP has SHA-256 `3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7`. Keep the executable out of Git and point `STOCKFISH_PATH` at it.
- **Reference:** [Official Stockfish 19 release](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19).
- **Bumping the pin:** Select an official release, update the CI download tag and SHA-256, update the Windows release/checksum here and in README, then run the full hand-checked suite and record any changed evaluations before committing.
- **Consequences:** The local executable reports UCI `Stockfish 19`; the old apt-based CI job did not log its UCI ID and its logs were inaccessible, so its exact binary version cannot be recovered. CI and the local test output now expose the UCI ID; both are pinned to version 19 going forward.

## 2026-12-03 — Store UTC game times and use the configured local timezone for analytics

- **Context:** Hour-of-day, weekday, and local-date filters must agree even when a game crosses UTC midnight. Windows also lacks the IANA timezone database used by Python's `zoneinfo`.
- **Options:** Store only the original PGN strings and group at request time; store a normalized UTC timestamp and convert it for each requested timezone.
- **Choice:** Add nullable `played_at_utc`, backfill only rows with a valid date and time, and parse future imports into UTC. `USER_TIMEZONE` defaults to UTC; each analytics request can override it. Date-range boundaries are local calendar days converted to UTC.
- **Consequences:** Invalid or incomplete PGN times remain null rather than guessed. They remain eligible for non-temporal analytics but not date filters, local-hour/weekday groups, or rating trend. The `tzdata` dependency supplies IANA zones on Windows.

## 2026-12-03 — Keep analytics on one completed engine profile

- **Context:** Move accuracy from different engine versions or search depths cannot be combined as if it were measured the same way.
- **Options:** Mix every completed analysis; require a profile choice; select the newest profile and return it with the response.
- **Choice:** Select one exact engine name/version/depth profile, most recently completed by default. An API caller can request an older version/depth pair. The dashboard displays the selected profile and each chart reports distinct games and user moves.
- **Consequences:** A newly analyzed game may appear under the newest profile while older games remain under their previous profile until reanalyzed. Charts never mix those results.

## 2026-12-03 — Use indexed SQLite filters and local Chart.js 4.5.1

- **Context:** The analytics page needs date, platform, time-control, and colour filters plus several small charts, without a frontend build or remote runtime assets.
- **Options:** Add a frontend framework and bundler; draw every chart manually; use a pinned chart library served from the application.
- **Choice:** Keep responsive static HTML/CSS/JavaScript and vendor Chart.js 4.5.1's UMD build and MIT license. Add indexes for `played_at_utc`, platform, time control, user colour, their common date-filter pairs, and opening.
- **Reference:** [Chart.js v4.5.1 release](https://github.com/chartjs/Chart.js/releases/tag/v4.5.1).
- **Consequences:** No CDN is needed to render the page. The local bundle SHA-256 is `48444a82d4edcb5bec0f1965faacdde18d9c17db3063d042abada2f705c9f54a`. A local synthetic 3,000-game/120,000-user-move request took 1.465 seconds; much larger archives may need SQL-side aggregation or pagination.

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

## 2026-12-26 — Keep Win% as an isolated derived helper

- **Context:** Detector v2 work included a Win% loss value. It can be derived from the existing before/after centipawn evaluations and has no current query or aggregation consumer.
- **Options:** Store a Win% loss column; keep a pure conversion helper; remove the calculation.
- **Choice:** Keep only pure `win_probability` and `win_probability_loss` functions in `win_probability.py`. Do not persist the value or use it in a rule, classification, threshold, or report.
- **Source:** Lichess, [Accuracy metric](https://lichess.org/page/accuracy), retrieved 2026-12-26. The page documents `Win% = 50 + 50 * (2 / (1 + exp(-0.00368208 * centipawns)) - 1)`. Tests check known values at 0, ±100, 200, and 400 cp. The helper returns the same value normalized to 0–1.
- **Consequences:** The value stays reproducible from stored centipawn evaluations, and adding a stored column can wait until a concrete query needs it.

## 2026-12-26 — Use Lichess puzzle exports for a transient synthetic benchmark

- **Context:** Detector v2 needs a tactical benchmark. Puzzle labels describe available tactics, not player mistakes, so each benchmark case is synthesized from a puzzle by choosing a losing legal move and confirming at least 150 cp loss with pinned Stockfish.
- **License and attribution:** The Lichess open database page states its exports, including the puzzle CSV, are CC0 and may be modified and redistributed without asking permission. CC0 has no attribution requirement; I will still cite Lichess as the source. Retrieved 2026-12-26: [Lichess open database, puzzle format and license](https://database.lichess.org/#puzzles). Theme names are referenced from [Lichess's puzzle theme list](https://github.com/lichess-org/lila/blob/master/translation/source/puzzleTheme.xml).
- **Exact synthetic-mistake selection:** Reservoir-sample up to six times the requested number of puzzle rows for each mapped theme from the full export using the fixed seed. Apply the puzzle's first setup move. Analyze the resulting solver-to-move position at the configured depth. Shuffle its legal moves with the seeded RNG, then consider at most the first eight moves that differ from both Stockfish's top move and the puzzle's annotated solution. For each candidate, apply it and analyze the resulting position at the same depth. Accept the first candidate whose mover-relative evaluation loss is at least 150 cp. A terminal position uses its terminal outcome as the after-score. Skip rows without a legal setup/solution, usable engine PV, or qualifying candidate. Keep accepting puzzles until the requested count for that mapped theme is reached or its reservoir is exhausted. Theme mapping precedence is fork, then mate, then the defined tactical theme set.
- **Biases:** This is a recall-only synthetic stress set, not representative game play. Puzzle positions are curated tactical positions, and the mapping groups diverse motifs into three broad detector labels. Selecting an alternative move that clears 150 cp enriches for obvious engine-detected tactical losses and excludes subtle/quiet mistakes; the eight-candidate cap can miss a qualifying move that appears later in the shuffle. Excluding the best move and annotated solution avoids labeling a correct tactic as a synthetic mistake, but can discard puzzles where another legal move is also a sound solution. At fixed depth, horizon effects and engine-version changes affect eligibility. Candidates are not independent examples of real players, and no precision or real-game accuracy follows from these recall figures.
- **Choice:** Map only fork → `missed_fork`, mate themes → `missed_mate`, and other mapped tactical themes (including `hangingPiece`) → `missed_tactic`. Keep only aggregate benchmark counts; never commit puzzle rows or their downloaded database.
- **2026-12-27 rerun:** Used the cached export without downloading it, Stockfish 19 at depth 16, seed `20261226`, and 100 accepted synthetic mistakes per mapped theme. Runtime was 116.47 seconds. Results and Wilson 95% intervals are in `eval/synthetic_puzzle_benchmark.json`: `missed_fork` 61/100 (0.61; 0.5120–0.6998), `missed_mate` 100/100 (1.00; 0.9630–1.0000), and `missed_tactic` 64/100 (0.64; 0.5424–0.7273). Every figure is **synthetic, not real-game accuracy**.
- **Consequences:** Results measure synthetic mapped-theme recall only. They are not real-game accuracy and cannot justify rule rewrites without the separate held-out human-labeled split.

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
- **Caching:** Key each completed analysis by game, exact UCI engine name, parsed engine version, and depth. Store source PGN separately and never modify it as analysis evolves.
- **Consequences:** Repeated worker runs reuse completed records only if engine name, version, and depth all match; changing any produces a new analysis. The accuracy number is a project-defined summary and not an official platform rating. The material phase heuristic and thresholds remain starting rules, not human-calibrated measures.
- **CI root cause and case replacements:** CI previously installed an unpinned Ubuntu package, while local development used Stockfish 19. The failing `start d4` (10 cp, at the best/good boundary) was replaced with `1.e4 e5 2.Bc4`, safely inside `good`; `1.d4 d5 2.g4` (193 cp, only 8 cp below the mistake/blunder boundary) was replaced with a clear queen-hanging rook move. The three unreliable queen-escape tests against bare kings (the first at the original position and the variants with the black king on h8 and a8) depended on long forced mates. They were replaced with Fool's Mate in one after `1.f3 e5 2.g4`, `1.f4 e5 2.g4`, and `1.f3 e6 2.g4`. Each replacement retains a default-depth mate-score assertion, and Stockfish 19 finds mate in one. The separate `1.f3` tactical comparison still checks the depth-2 versus depth-16 label difference. Threshold boundary behavior is covered separately by fixed-centipawn pure-function tests, with no engine involved. The exact historical CI engine version is unavailable because the previous test output did not print the UCI ID.
- **Default-depth hand-check outcome:** The revised 18 engine-backed positions pass 18/18 on local Stockfish 19 at depth 16. `1.Nf3` at 10 cp and the other classification boundary values are tested directly in the pure classifier test; engine-backed choices avoid threshold-adjacent scores. The Fool's Mate position has a mate in one after the played move and is found by Stockfish at depth 16. The default remains depth 16.
- **Depth-2 batch scope:** The 100-game depth-2 run was a throughput/cache smoke test only. It is not evidence of analysis quality, and no accuracy figures from it should be quoted.
