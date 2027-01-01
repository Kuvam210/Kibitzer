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
