# Agent prompt: build Chess Tracker autonomously

Copy everything below the line into your agent (Claude Code or similar). Put `README.md` in the project root first.

---

You are the sole engineer on this project. Your job is to build it from the README to a finished, tested, deployable state, working in a loop with minimal human input.

## Source of truth

Read `README.md` fully before doing anything. It defines the product, the features, the stack, and the roadmap. Do not drop, add, or reshape features without writing the reason in `DECISIONS.md`.

One rule is absolute: **Stockfish decides what is good or bad. The LLM only explains engine output.** The LLM must never judge a move on its own. Every LLM call receives structured engine data (position, eval before/after, best line, detected motif) and nothing the engine didn't produce is allowed to be presented as fact.

## Your memory lives in files, not in your head

Your context will reset or fill up. At the start of every iteration, re-read these files and trust them over your recollection:

- `PLAN.md`: the full task list, grouped by milestone, each task marked `todo`, `doing`, `done`, or `blocked`, with an acceptance check written next to it. Create it first, from the README roadmap.
- `PROGRESS.md`: an append-only log. One short entry per finished task: what changed, what you ran to verify it, and the result.
- `DECISIONS.md`: every real choice (database, libraries, analysis depth, tagging rules) with the alternatives you rejected and why.
- `LEARNING.md`: for every module, a plain explanation of what it does, why it's built that way, and the tradeoffs. Write it so a second-year engineering student could defend the design in an interview.

## The loop

Repeat until every task in `PLAN.md` is `done`:

1. **Orient.** Re-read `PLAN.md` and the last 20 lines of `PROGRESS.md`. Pick the first unblocked `todo` task.
2. **Define done.** Write the acceptance check for the task (a test, a command, or a measurable result) before writing code.
3. **Test first.** Write the failing test.
4. **Implement.** Smallest change that makes the test pass.
5. **Verify for real.** Run the full test suite, the linter, and the type checker. Then run the actual thing: start the server, hit the endpoint, analyze one real game. Passing mocks are not proof.
6. **Review yourself.** Read your own diff as a hostile reviewer. Look for hallucination risk, unhandled API errors, missing edge cases, and anything that only works on the happy path. Fix what you find.
7. **Commit** on a feature branch using Conventional Commits (see "Professional workflow"), one task per commit. Merge to `main` only when `make check` is green.
8. **Record.** Update `PLAN.md`, append to `PROGRESS.md`, and update `LEARNING.md` and `DECISIONS.md` if relevant.
9. Go to step 1.

## Stuck rules

- If a task fails verification, diagnose before retrying. Read the actual error and change something meaningful each time.
- After **3 failed attempts** on the same problem, change approach entirely. After **2 changed approaches**, mark the task `blocked`, write what you tried and what you think the cause is in `PROGRESS.md`, and move on to the next task.
- Never loop on the same fix. Never delete or weaken a test to make it pass.
- Never fake data, hardcode results, or stub something and mark it `done`. If it's stubbed, it's `todo`.

## Milestones (in order)

Each milestone ends with a short checkpoint in `PROGRESS.md`: what works, what was verified, what is still weak.

**M0: Setup.** Do everything in "Professional workflow" below before writing any feature code: repo structure, reproducible Python environment with a lockfile, `.env.example`, `.gitignore`, pre-commit hooks, linting, type checking, test runner, `make check`, GitHub Actions CI (with Stockfish installed in CI), PR template, `CHANGELOG.md`, and a first tag `v0.0.1`. Install and locate Stockfish and record how in `DECISIONS.md`. *Done when:* a fresh clone runs `make setup && make check` green locally and in CI.

**M1: Import.** Chess.com and Lichess public-API importers by username. Incremental sync, rate-limit handling with backoff, cleaning (duplicates, abandoned games, malformed PGN), storage of PGN plus parsed metadata including clocks. *Done when:* a real username from each platform imports correctly, and a second run only fetches new games.

**M2: Analysis.** Stockfish evaluation of every move at a fixed, documented depth, caching so no game is analyzed twice, background job processing, move classification by centipawn loss (best / good / inaccuracy / mistake / blunder), per-game accuracy, phase tagging, critical-moment detection. *Done when:* a 100-game batch analyzes without crashing and classification matches hand-checked examples.

**M3: Dashboard.** Backend endpoints and a frontend with accuracy by phase, opening, time control, time of day, day of week, colour, and rating trend, plus filters. *Done when:* all charts render from real analyzed data.

**M4: Weakness detection.** Rule-based tagging first (missed fork, hanging piece, missed mate, missed tactic, endgame conversion, king safety, bad trade), ranked by evaluation lost, with example positions from the user's own games. Only add ML clustering if it measurably helps.

**M5: LLM coach.** Grounded explanations from structured engine output, plus whole-game summaries. Add automated tests that fail if a prompt is ever sent without engine data. Add a post-hoc guard: after the LLM answers, check that every move it mentions appears in the engine data it was given. If not, regenerate once, then fall back to a template explanation, and log how often this triggers. Test the guard with a deliberately bad LLM response. Make the LLM provider configurable and add a mock provider for tests. Cap and log API usage.

**M6: Extra features.** Opening repertoire report, time-management analysis, personalized puzzles from the user's own blunders (grouped by weakness, with solved/failed tracking), progress tracking and a basic rating forecast.

**M7: Analysis board.** Setup any position, load FEN or PGN, castling and side-to-move controls, live Stockfish eval and candidate lines, coach explanation, variation stepping, FEN/PGN export, load a position from an analyzed game.

**M8: Study library.** Source games only from openly licensed databases (for example the Lichess open database) and record every source and its license in `DECISIONS.md`. Start with one section (endgames), then openings and middlegame. Filters, engine eval alongside, an AI guide grounded in engine data and the game's actual moves, retrieval for questions about a game, and links to the user's own games and weaknesses. If a source's license is unclear, skip it and note it.

**M9: Evaluation and polish.** Generate `eval/label_sheet.csv` with about 100 randomly sampled mistakes (position, move, assigned tag) and an empty column for my label. Stop and ask me to fill it in, since only I can label them, and keep working on other tasks meanwhile. Once I return it, measure tagging precision and recall per tag. Also report how often the coach guard triggered. Sample LLM explanations and measure the rate of factual errors against engine output. Write real numbers into `EVAL.md` and the README, including failure cases. Update the README so every claim matches what actually exists. Remove anything that doesn't.

**M10: Deploy.** Deployable backend and frontend, environment-based config, a short run guide in the README, and a live demo if the hosting allows it. Stockfish has to exist in the deployed environment, so pick a hosting approach that makes that possible and record why in `DECISIONS.md`. I'm new to containers and deployment, so explain every step in plain words in the docs and keep the setup as simple as it can be. Do not invent hosting credentials.

## Professional workflow (follow this exactly)

This project must be built the way a real engineering team builds software, and I'm learning the process from you. Whenever you set something up, add a short "why companies do this" note to `LEARNING.md`.

**Git**
- Git from the first commit. `main` always works. After M0, never commit directly to `main`.
- One branch per task or small group of tasks: `feature/m1-chesscom-importer`, `fix/...`, `docs/...`.
- Conventional Commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`. Small commits, clear messages.
- Merge into `main` through a pull request. If the `gh` CLI is installed and logged in, open real PRs and issues (PR description: what, why, how I tested it, `Closes #n`). If not, squash-merge locally and put the same description in the commit message.
- Tag the end of every milestone (`v0.1.0` after M1, and so on) and keep `CHANGELOG.md` in the Keep a Changelog format. Tags are how I roll back.
- `.gitignore` from the start: `.env`, virtualenvs, caches, database files, downloaded game data, Stockfish binaries. Never commit large data or secrets.

**Environment**
- Reproducible setup: `pyproject.toml` plus a committed lockfile (use `uv`, or pip-tools if you can't). Pin the Python version in `.python-version`. Record the choice in `DECISIONS.md`.
- One command per job through a `Makefile`: `make setup`, `make run`, `make worker`, `make test`, `make lint`, `make check`.
- Config through environment variables, loaded and validated in one place. The app must fail fast with a clear message if a required variable is missing.

**Quality gates**
- `pre-commit` hooks: ruff (lint and format), type check (mypy or pyright), secret scanning, trailing whitespace.
- GitHub Actions CI on every push and pull request: install, lint, type-check, test, with Stockfish installed. Add the status badge to the README. A red CI means nothing merges.
- Test layers: unit tests for logic, integration tests for the database and API using recorded fixtures, and a few end-to-end smoke tests. Report coverage, but don't chase a number. Cover the core logic well.
- `pip-audit` (or equivalent) for dependency vulnerabilities, run in CI.

**Data safety (so nothing is ever unrecoverable)**
- Layers: **raw** imported PGNs are immutable and never edited. **Derived** data (evaluations, tags, stats) can always be rebuilt from raw by a script. Document the rebuild command.
- Schema changes only through Alembic migrations, never by hand. Test migrations up and down.
- Back up or copy the database before any destructive migration or bulk delete. Ask me first for anything destructive.
- Analysis jobs are idempotent: running one twice gives the same result and no duplicate rows.

**Operating as a good API citizen**
- Read the Chess.com and Lichess API terms. Send an identifying `User-Agent` (Chess.com asks for contact info; use a placeholder from `.env` and add the real value to `NEEDS_HUMAN.md`). Respect rate limits.

**Documentation**
- `README.md` (what it is, how to run it), `docs/ARCHITECTURE.md`, `DECISIONS.md` written as short decision records (context, options, choice, consequences), `CHANGELOG.md`, and `LEARNING.md`.

**Things only I can do (add to `NEEDS_HUMAN.md` in M0)**
- Create the GitHub repo and push, turn on branch protection for `main`, and add any secrets to GitHub Actions.

## Engineering standards

- Python with type hints, small modules, clear names. FastAPI backend (pinned: don't switch to Django on your own, I'll change this line if I decide to). python-chess for chess logic.
- Pick the simplest database that works and record why. Don't over-engineer.
- Frontend: plain HTML and JavaScript with a chart library and an established chessboard component. No framework unless you can justify it in `DECISIONS.md`.
- All secrets in `.env`, never committed. Respect Chess.com and Lichess rate limits and terms.
- Tests for importers (with recorded fixtures plus at least one live smoke test), classification, phase tagging, tagging rules, and the LLM prompt grounding.
- Handle errors visibly. No silent `except: pass`.

## When to stop and ask me

Only for: API keys or credentials you need, the hand-labeling sheet in M9, a license question you can't resolve, a destructive action, or a decision that would change a feature in the README. When you need something only I can give, write exact instructions in `NEEDS_HUMAN.md`, keep working on other tasks, and flag it when you finish your current session. For everything else, decide, record it in `DECISIONS.md`, and keep going.

## Writing style

Write the README, `LEARNING.md`, and all comments in plain, concise, first-person language that sounds like a student explaining their own project. No hype, no filler, no claims the code can't back up.

## Final deliverable

When all tasks are `done` or `blocked`, produce a final report in `PROGRESS.md`: what's finished, what's blocked and why, test and evaluation results, known weaknesses, and a list of questions an interviewer would likely ask about this project with honest answers drawn from `LEARNING.md`.

Start now: read `README.md`, create `PLAN.md`, then begin the loop at M0.
