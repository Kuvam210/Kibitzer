# Manual labeling template (M4 / M9)

This directory holds the template for hand-labeling mistakes from your own analyzed games. No real games, invented labels, or precision/recall numbers are committed here.

## Generate your sheet

After importing and analyzing your games (at a single engine version and depth), run:

```powershell
uv run python -m chess_tracker.label_sheet --output eval/label_sheet.csv --limit 100 --seed 42 --tune-fraction 0.5
```

Use `--engine-version` and `--depth` together if you want a profile other than the most recently completed one.

The sample skips mistakes and blunders if both evaluations are above +5.00 or both are below −5.00 from the player's perspective. Add `--include-decided` to sample from all flagged moves.

The command writes two files.

1. `eval/label_sheet.csv` — the **blind** sheet for you to label. It includes `split` (`tune` or `heldout`) and leaves `my_label` and `notes` empty. It never exposes `assigned_tags`, `rules`, or `tag_reasons`.
2. `eval/label_sheet.provenance.csv` — the **hidden join file** keyed by `sample_id`, storing `split`, `assigned_tags`, `rules`, and `tag_reasons` so precision/recall and per-rule errors can be computed after labeling.

## Evaluation split rule

- Thresholds and rules may only be tuned on rows where `split == "tune"`.
- Reported precision and recall numbers must be computed only on rows where `split == "heldout"`.
- The original default tune split is reconstructed before filtering. Positions with the same board, side to move, castling rights, and en passant square stay in one split even when their move clocks differ.
- To protect previous tune rows if the game pool or engine profile changes, pass `--prior-tune-sheet path/to/earlier-sheet.csv`. It reads only rows marked `tune` and may be repeated for multiple sheets. The tune fraction is a target and can be exceeded to keep reviewed positions together.

## `my_label` values

Fill `my_label` with one or more pattern IDs separated by `;`, or `no_pattern`:

- `missed_fork`
- `hanging_piece`
- `missed_mate`
- `missed_tactic`
- `endgame_conversion`
- `king_safety`
- `bad_trade`
- `no_pattern`

Keep your filled `eval/label_sheet.csv` and `eval/label_sheet.provenance.csv` private if they contain games you do not want committed.

## M5 coach review

The review uses a fixed seed to sample 30 distinct tune positions from the tracked player's completed games. It saves one accepted Groq answer and the Stockfish evidence for each position in a private CSV. If a position is also listed as held out, it is excluded.

Run `uv run alembic upgrade head` and configure `LLM_PROVIDER=groq`, a local Groq key, and `LLM_DAILY_BUDGET_USD=0` in your private `.env` for the free plan.

```powershell
uv run python -m chess_tracker.coach_eval --tune-sheet data/raw/label_sheet.prior-tune.csv --engine-version 19 --depth 20 --limit 30 --seed 42 --output data/raw/coach_review.groq.csv
```

Keep the sheet and its checkpoint under `data/raw/` and run one review at a time. In `factual_error`, enter `yes` if any factual claim is wrong or `no` if you checked the answer and found none. In `useful`, enter `yes`, `partly`, or `no` based on whether the answer helps you understand the mistake. Use `comment` to explain any errors or gaps.

Run the same command again if interrupted or after a cooldown ends. The checkpoint ties accepted answers to the sample and Groq model. The completed CSV appears once every position has an answer from that model. The run reports template fallbacks, claim-guard retries, HTTP 429 retries, total HTTP requests, and the fraction of accepted explanations where the lines show no clear reason. These counts describe the run. The human marks are needed to measure factual correctness and usefulness.

To compare verified evidence against the original answers, supply the original sheet and a different output name. This checks the same ordered cases against the tune snapshot before running the local Stockfish verification. The verified sheet reports unstable evaluations separately from stable evaluations whose lines still lack a clear explanation.

```powershell
uv run python -m chess_tracker.coach_eval --tune-sheet data/raw/label_sheet.prior-tune.csv --replay-review data/raw/coach_review.groq.csv --engine-version 19 --depth 20 --limit 30 --output data/raw/coach_review.groq.verified.csv
```
