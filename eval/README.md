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

Use a prior tune snapshot or a generated label sheet as input. The coach review selects distinct tune positions and prepares two answers to the same position in a randomized order. One arm has access to definitions for detected motifs. The other sees the same engine data and board observations. The mock runs locally by default.

```powershell
uv run python -m chess_tracker.coach_eval --tune-sheet data/raw/label_sheet.prior-tune.csv --engine-version 19 --depth 20 --limit 30 --output data/raw/coach_review.csv
```

Keep the review CSV and the companion `.key.csv` under `data/raw/`. In the review, enter the number of factual errors in `errors_a` and `errors_b`, including zero for an answer you checked and found correct. Mark a preference if one answer is clearer, and explain any ambiguous calls in `notes`. Open the key after marking to see which answer could use definitions. The review is only complete after a person marks the sheet.

The generator needs at least the requested number of usable tune positions. For the real Groq review, run `uv run alembic upgrade head` and configure the Groq key and model in your local `.env` as described in the README. Set `LLM_DAILY_BUDGET_USD=0` for the free plan. One 30-position review needs 60 accepted answers, plus any retry requests. Run one review at a time.

```powershell
uv run python -m chess_tracker.coach_eval --tune-sheet data/raw/label_sheet.prior-tune.csv --engine-version 19 --depth 20 --limit 30 --seed 42 --output data/raw/coach_review.groq.csv --use-configured-provider
```

Both answers for every position must pass the claim guard and come from the configured model before the sheet and private key are written. The key records the model and provider for each answer. If the program is interrupted, throttled beyond its wait window, or has to fall back to a template, run the same command again after the limit resets or the issue is resolved. Keep the same database, tune sheet, seed, output path and model so the run can reuse its saved progress and accepted answers. Use a fresh output path for a different model or sample. The reported fallback rate is the number of template results divided by answer attempts, including failed attempts across restarts and excluding already-recorded answers reused from cache. It is separate from the human factual-error rate.

The key also records `notes_available`. A position with zero available notes receives the same evidence in both arms and cannot measure the effect of glossary notes.
