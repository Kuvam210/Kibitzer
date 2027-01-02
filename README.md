KIBITZER

[![CI](https://github.com/Kuvam210/Kibitzer/actions/workflows/ci.yml/badge.svg)](https://github.com/Kuvam210/Kibitzer/actions/workflows/ci.yml)

A tool that pulls your games from Chess.com and Lichess, analyzes every move with Stockfish, and tells you where you actually lose points, in plain English and with real numbers.

I'm building this because I play chess and want a clearer answer to *what should I fix?* Chess.com and Lichess already show your blunders per game, and tools like Aimchess and Lichess Insights cover parts of this. What I want is one place that combines both platforms, finds the patterns across hundreds of games, explains them in plain language, and turns them into training. This project tries to answer one question: **what is the most useful thing I can work on to get better?**

> **Status:** setup, SQLite storage, public archive importers, fixed-depth Stockfish analysis, the analytics dashboard, and the coach API are implemented. The mock coach runs offline. Coach review and training features are still in progress.

This is an independent project and is not affiliated with Chess.com or Lichess.

## Run locally

I use Python 3.12 and [uv](https://docs.astral.sh/uv/) to install the pinned dependencies. The Makefile gives Linux users short commands. On Windows I run the same jobs directly with `uv`:

```sh
uv python install 3.12
uv sync --locked --all-groups
uv run pre-commit install
```

In PowerShell I create `.env` with `Copy-Item .env.example .env`, then set `STOCKFISH_PATH`, `USER_TIMEZONE`, and `IMPORT_USER_AGENT` there.

Install the official Stockfish **19** release and set `STOCKFISH_PATH` in `.env` to its executable. CI downloads the Linux release archive and checks its SHA-256 before use. For the matching Windows build, use [the Stockfish 19 release](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19); its Windows universal ZIP SHA-256 is `3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7`. The executable is not committed. The pinned version and bump procedure are recorded in `DECISIONS.md`.

| Linux Make target | Windows command |
|---|---|
| `make setup` | `uv python install 3.12`, `uv sync --locked --all-groups`, then `uv run pre-commit install` |
| `make check` | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run pytest`, and `uv run pip-audit --skip-editable` in that order. Stop if a command fails. |
| `make test` | `uv run pytest` |
| `make run` | `uv run uvicorn chess_tracker.app:app --reload --app-dir src` |
| `make worker` | `uv run python -m chess_tracker.worker` |

The worker analyzes imported games that do not yet have a completed result for the configured Stockfish name, version, and depth. It processes games serially and skips cached results only when all three match.

After setup, I start the API with `make run` on Linux or the `uv run uvicorn ...` command in the table on Windows. Then I can check `http://127.0.0.1:8000/health`. The endpoint only confirms that the API process is responding; it does not mean analysis features are ready.

After importing games and running the worker, I open `http://127.0.0.1:8000/` for the dashboard. It shows accuracy by phase, opening, time control, local hour, weekday, and colour, plus rating history by platform and time control. Date filters use calendar days in the selected timezone. `USER_TIMEZONE` sets the default; the dashboard can override it. The API chooses the most recently completed engine name/version/depth profile and returns that profile in its response, so the charts never combine results from different analysis settings. Each average shows its game and move sample counts. No sample statistics are bundled with the page.

The dashboard API is `GET /api/analytics`. It accepts `start_date`, `end_date`, `platform`, `time_control`, `colour`, `timezone`, and an optional paired `engine_version` plus `depth`. Chart.js 4.5.1 is served from a local vendored copy; no chart assets load from a CDN and the page has no build step.

The weakness report at `GET /api/weaknesses` excludes flagged moves when both evaluations are above +5.00 or both are below −5.00 from the player's perspective. It returns `excluded_decided_mistakes` and, among the remaining moves, `excluded_unstable_mistakes`. Use `?include_decided=true` and `?include_unstable=true` to include either group. The label-sheet generator uses the decided-position cutoff and accepts `--include-decided`. See [the labeling guide](eval/README.md) for how to preserve earlier tune rows.

Common Linux jobs are `make setup`, `make run`, `make worker`, `make test`, `make lint`, and `make check`. On Windows, the table above gives their equivalents.

### Import and analyze your games on Windows

Run these PowerShell commands from the project root after setup. Set `STOCKFISH_PATH` and a real contact address in `IMPORT_USER_AGENT` in `.env` first. Replace the literal username placeholders with your account names.

```powershell
uv run alembic upgrade head
$LichessUser = '<MY LICHESS USERNAME>'
$ChessComUser = '<MY CHESS.COM USERNAME>'
uv run python -m chess_tracker.import_cli --platform lichess --username $LichessUser --max-games 100
if ($LASTEXITCODE -ne 0) { throw 'Lichess import failed' }
uv run python -m chess_tracker.import_cli --platform chesscom --username $ChessComUser --max-games 100
if ($LASTEXITCODE -ne 0) { throw 'Chess.com import failed' }
do {
    $result = uv run python -m chess_tracker.worker
    if ($LASTEXITCODE -ne 0) { throw "Analysis worker failed" }
    $result
} until ($result -match '^Analyzed 0 pending game')
uv run python -m chess_tracker.label_sheet --output eval/label_sheet.csv --limit 100 --seed 42 --tune-fraction 0.5
if ($LASTEXITCODE -ne 0) { throw 'Label sheet generation failed' }
uv run uvicorn chess_tracker.app:app --reload --app-dir src
```

`--max-games 100` imports at most the 100 newest completed games from each platform. The flag is optional; without it, imports keep their existing full/incremental behavior. Lichess stops its newest-first export at the cap without advancing the incremental cursor. Chess.com fetches monthly archives newest-first and stops once it has enough games; a partial month is left uncached so a later unrestricted import can still fetch its older completed games. Requests remain serial. Each worker run processes all pending games it finds and prints the count completed in that batch. The loop repeats until a run reports zero pending games; those batch counts are the available progress output (there is no separate queue-status command). The label sheet includes up to 100 analyzed mistakes and leaves `my_label` blank. It also creates `eval/label_sheet.provenance.csv`; keep both files private if they contain games you do not want committed. Open `http://127.0.0.1:8000/` after the server starts. The importers keep completed games and the dashboard reads the database configured by `DATABASE_URL`.

The earlier local depth-16 benchmark averaged 8.794 seconds per game across five public games. That suggests roughly 15 minutes for 100 games on that machine, but game length and position complexity vary, so treat it as a rough planning figure rather than a guarantee. The deeper pass runs on mistakes and blunders, so its extra time depends on how many such moves your games contain.

### Fictional demo dashboard

To explore the charts without importing games or running Stockfish, run these commands in PowerShell from the project root.

```powershell
uv run python -m chess_tracker.seed_demo
uv run uvicorn chess_tracker.demo_app:app --port 8001 --app-dir src
```

Open `http://127.0.0.1:8001/`. The **Demo data** banner identifies the fictional games and scores. The seed command writes only to `data/demo/chess_tracker_demo.db` and can be run repeatedly. The demo dashboard reads that marked database in read-only mode. Normal imports and the worker reject demo databases. Your `DATABASE_URL` is unused by the demo workflow.

The screenshots below use this fictional dataset. The scores are invented for the charts and have no Stockfish analysis behind them.

![Desktop dashboard with a Demo data banner and fictional charts](docs/screenshots/demo-dashboard.png)

<details>
<summary>Mobile dashboard screenshot</summary>

![Mobile dashboard with a Demo data banner](docs/screenshots/demo-mobile.png)

</details>

To regenerate the screenshots with an installed Chromium browser, run `uv run --with playwright==1.66.1 python scripts/capture_demo.py --browser-path "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"`. Omit `--browser-path` if Playwright's Chromium is installed.

### Import games

After setup, I apply the database migration and import a public username:

```sh
uv run alembic upgrade head
uv run python -m chess_tracker.import_cli --platform lichess --username YOUR_USERNAME
uv run python -m chess_tracker.import_cli --platform chesscom --username YOUR_USERNAME
```

For a Chess.com import, I first replace the placeholder `IMPORT_USER_AGENT` in `.env` with a real contact email. The importer reads that value, requests monthly archives serially, uses conditional requests for incremental sync, and ignores unfinished games. It never requests a live game.

I keep raw imported PGNs immutable and store derived evaluations separately. After imports, I run `uv run python -m chess_tracker.worker`; the worker stores each move's fixed-depth evaluation, best line, centipawn loss, classification, phase, critical-moment flag, and per-side game accuracy. `ANALYSIS_DEPTH` defaults to 16 and `STOCKFISH_PATH` selects the engine executable. Re-running the worker skips a game already analyzed with the same engine name, version, and depth. Importing through the CLI stores games in the database configured by `DATABASE_URL`.

### Re-verify flagged moves

After analyzing games, recheck the `mistake` and `blunder` rows at their saved engine profile. The commands below use depth 20 as the saved depth and 12 independent one-thread engines. Use the saved depth for your games and choose a worker count your machine can run comfortably.

```powershell
uv run alembic upgrade head
uv run python -m chess_tracker.verify_moves --depth 20 --workers 12 --sample 32
uv run python -m chess_tracker.verify_moves --depth 20 --workers 12
```

The sample saves its results and estimates the remaining runtime. The full command resumes from the remaining flagged moves. Each candidate starts from a cleared Stockfish hash and uses the saved depth plus two. A disputed flag gets another comparison two plies deeper. The verifier writes the scores, search settings, and confirmed or unstable status to a separate table. Original scores, labels and label sheets stay intact. Untested flags remain eligible until the verifier records an unstable status.

---

## The idea in short

1. Enter your Chess.com and/or Lichess username.
2. The app imports your games automatically.
3. Stockfish evaluates every move and flags blunders, mistakes, and inaccuracies.
4. A dashboard shows where and when you play well or badly.
5. A weakness detector finds recurring mistake patterns.
6. An LLM coach explains positions in plain language, using the engine's output as its source of truth.
7. Training puzzles are generated from your own mistakes.
8. An analysis board lets you set up any position and analyze it with the engine and the coach.
9. A study library of top-player games, split into openings, middlegame, and endgame, comes with an AI guide and is linked to your weak spots.

---

## Design principle: the engine is the source of truth

LLMs are bad at chess. They invent moves and give confident but wrong explanations. So in this project:

- **Stockfish** decides what is good or bad (evaluation, best line, eval swing).
- **The LLM only explains** that output. It receives the engine data as context (position, eval before and after, best move, the tactic or motif involved) and turns it into readable feedback.
- The LLM never judges a move on its own.

This keeps the explanations grounded and cuts down hallucination. I also plan to measure how well it works (see [Evaluation](#evaluation)).

---

## Features

### 1. Game import
- Import games by username from **Chess.com** and **Lichess** using their public APIs (no login or password needed)
- Support for both platforms in one account view
- Incremental sync, so only new games are fetched after the first import
- Handles all time controls (bullet, blitz, rapid, classical)
- Stores games in PGN format plus parsed metadata (result, colour, opening, ratings, time control, date, clocks)
- Cleaning step for duplicates, abandoned games, and malformed PGNs

### 2. Move analysis (Stockfish)
- The worker evaluates every move at the fixed `ANALYSIS_DEPTH` (default 16) with Stockfish
- Each move stores its best move/line, before/after evaluation, and centipawn loss
- Moves are classified as best (≤10 cp lost), good (≤50), inaccuracy (≤100), mistake (≤200), or blunder (>200)
- Each side gets an accuracy summary from its average move quality
- Every move is tagged opening, middlegame, or endgame; losses of at least 100 cp are marked critical
- Completed results are cached by game, engine name, engine version, and depth; rerunning the worker skips them only when all match

### 3. Analytics dashboard
A combined view of performance across imported platforms:
- **Accuracy by phase:** opening vs middlegame vs endgame
- **Accuracy by opening:** which openings you play well and badly
- **Results by time control**
- **Performance by time of day and day of week**
- **Rating trend** over time, per platform and per time control
- **Colour split:** White vs Black results and accuracy
- Filters for date range, platform, time control, and colour
- The current engine profile and sample counts are shown with the results

### 4. Weakness detection
- Each mistake is tagged with a pattern, for example: missed fork, hanging piece, missed mate, missed tactic, endgame conversion failure, king safety lapse, bad trade
- Recurring patterns are ranked by how many points they cost you
- Output looks like: *"Your top 3 recurring weaknesses are X, Y, Z, and they account for N% of your lost evaluation."*
- Shows example positions from your own games for each pattern

### 5. LLM coach

The coach API explains stored moves and summarizes the tracked player's full game. Each explanation shows the played move, Stockfish's evaluation change and preferred move, and both continuations in SAN whenever a reply is possible. Kibitzer compares captures, checks, mating threats, material, and directly related pawn-structure changes. A short definition can accompany a supported finding. If the lines do not show why the move is worse, the coach says so. Trying alternatives on an analysis board is planned for M7.

Coach summaries omit unstable evaluations and report `excluded_unstable_moves`. A direct request for an unstable move returns the exclusion count without calling the coach provider. Use `?include_unstable=true` to request the stored lines and an instability notice for that move.

Start the server with the normal Windows or Linux command above. Substitute a stored game ID and ply in these PowerShell examples.

```powershell
Invoke-RestMethod -Method Post 'http://127.0.0.1:8000/api/coach/games/1/moves/1'
Invoke-RestMethod -Method Post 'http://127.0.0.1:8000/api/coach/games/1/summary'
```

The API uses the latest completed analysis for the game by default. Pass `engine_version` and `depth` together to choose another profile. Use `include_notes=false` for the explanation without glossary definitions. The response includes the engine profile, evidence used, and any guard rejections.

`LLM_PROVIDER=mock` is the offline default. For Groq's free plan, run `uv run alembic upgrade head`, then set `LLM_PROVIDER=groq`, your Groq `LLM_API_KEY`, and `LLM_DAILY_BUDGET_USD=0` in your private `.env`. `LLM_MODEL` defaults to `openai/gpt-oss-20b`. The default local limits are 10 requests per minute, 100 per day, 8,000 tokens per minute and 200,000 per day. Use the `GROQ_*` values in `.env.example` to lower them to match your account. [Groq free plan limits](https://console.groq.com/docs/rate-limits)

Live providers receive the relevant chess positions and engine evidence. Kibitzer checks their responses and uses an engine template when it cannot get a valid answer. Groq requests are serial within a process. A local SQLite ledger tracks usage and cooldowns across restarts, and a cache keeps accepted answers available for an interrupted review. The optional OpenAI provider uses `LLM_PROVIDER=openai`, a separate key and a positive daily USD budget. [Private single-answer review workflow](eval/README.md#m5-coach-review)

### 6. Opening repertoire report
- Shows where you leave known theory in each opening
- Win rate and accuracy per opening and per line
- Flags openings where you consistently get bad positions
- Most-played lines vs best-performing lines

### 7. Time-management analysis
- Clock usage per move compared with mistakes made
- Detects time trouble: how often you blunder with low clock
- Games lost on time vs lost on the board
- Average time spent in the opening vs middlegame vs endgame
- Flags positions where you spent a long time and still blundered, and moves you played too fast

### 8. Personalized training puzzles
- Puzzles are generated from **your own blunders**, with the position set up just before you went wrong
- You find the move you missed
- Puzzles are grouped by weakness pattern so you can drill your worst areas
- Tracks which puzzles you've solved and failed

### 9. Progress tracking
- Rating progress over time
- Weakness trends: whether your most common mistake types go down over time
- Basic rating forecast based on recent trend
- Before-and-after comparison once you've trained on a weakness

### 10. Analysis board
- An empty board where you can set up any position yourself: drag pieces, load a FEN, or paste a PGN
- Set side to move and castling rights
- Live Stockfish evaluation and top candidate lines for whatever is on the board
- Plain-English explanation of the position from the LLM coach, grounded in the engine output
- Step through variations and undo moves
- Export positions as FEN or PGN
- Load a position straight from one of your own analyzed games

### 11. Study library (openings, middlegame, endgame)
- A library of games played by top players (super GMs), organized into three sections: **openings**, **middlegame**, and **endgame**
- Hundreds of games per section, from openly licensed sources
- Filter by opening, player, result, or theme
- Step through each game with the engine evaluation shown alongside
- **AI guide:** explains the key moments of a game the way an annotated chess book would, using the engine data and the actual moves as its source. You can also ask questions about a game
- **Linked to your games:** if you play an opening a lot, it shows how strong players handle it
- **Linked to your weaknesses:** the weakness report recommends games that fit your problem areas (for example, rook endgame games if you keep failing to convert endgames)

---

## Evaluation

I want to be able to say how well this works, not just that it runs.

- **Mistake tagging accuracy:** compare automatic pattern tags against a manually labeled sample (target: ~100 mistakes labeled by hand) and report precision and recall
- **Explanation quality:** manually check a sample of LLM explanations for factual errors against the engine output, and report the error rate
- **Pipeline checks:** import counts and duplicate handling verified against the source platforms
- Results and known failure cases will be written up here once measured

---

## Planned tech stack

*Subject to change as I build.*

| Layer | Plan |
|---|---|
| Language | Python |
| Chess logic | python-chess |
| Engine | Stockfish |
| Data sources | Chess.com public API, Lichess public API |
| Storage | MongoDB or PostgreSQL (to be decided) |
| Analysis / ML | pandas, scikit-learn (pattern tagging and clustering) |
| LLM layer | LLM API, prompted with structured engine output |
| Retrieval (study library) | Embeddings + vector store (FAISS or Pinecone) for asking questions about games |
| Game data (study library) | Openly licensed PGN sources, e.g. the Lichess open database |
| Backend | FastAPI |
| Frontend | HTML/JavaScript with a chart library and a chessboard component |

---

## Architecture (planned)

```
Chess.com API ─┐
               ├─> Import + clean ─> Game storage ─> Stockfish analysis
Lichess API  ──┘                                            │
                                                            v
                         Move classification + phase + pattern tagging
                                                            │
                          ┌─────────────────┬───────────────┴──────────┐
                          v                 v                          v
                     Dashboard        Weakness report           LLM coach
                                                                 (explains engine output)
                                                                       │
                                                                       v
                                                        Personalized puzzles
```

---

## What I'm intentionally not building

- **No custom chess engine.** Stockfish already does that job better than I could.
- **No LLM judging moves on its own.** All move quality comes from the engine.

---

## Known limitations and open questions

- **Compute cost:** running Stockfish on thousands of games is slow. I'll need a fixed analysis depth, a background job queue, and caching so games are only analyzed once.
- **API limits:** both platforms rate-limit requests, so imports need throttling and retries.
- **Pattern tagging is hard:** tagging a mistake as a "missed fork" or "hanging piece" will start rule-based and won't be perfect. The evaluation section above is how I'll measure it.
- **Engine eval isn't the whole story:** a move can be objectively best but unplayable at your level. I'll only treat eval swing as the signal for now.
- **Data privacy:** only public game data is used, and nothing is shared between users.
- **Study library sourcing:** the game collection has to come from openly licensed sources, and sorting hundreds of games into openings, middlegame, and endgame themes takes real curation work. Many databases of top-player games have restrictive licenses, so I'll check each source before using it.
- **Library explanations:** the AI guide only explains from engine output and the game's own moves. It won't invent annotations or claim a GM's intent.

---

## Roadmap

1. Game import and storage for both platforms
2. Stockfish analysis and move classification
3. Dashboard
4. Weakness detection
5. LLM coach
6. Opening, time-management, puzzle, and progress features
7. Analysis board
8. Study library and AI guide
9. Evaluation write-up and deployment

---

## Feedback

I'd like to hear from you if you play chess, work with data, or build with LLMs. Things I'm most curious about:

- Which analytics would you actually look at?
- What mistake patterns should be tagged that I haven't listed?
- Does the LLM coach explain things the way you'd want?

---

## Author

Kuvam
GitHub: [github.com/Kuvam210](https://github.com/Kuvam210)
LinkedIn: [linkedin.com/in/kuvam-sharma-65aa86338](https://linkedin.com/in/kuvam-sharma-65aa86338)
