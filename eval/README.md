# Manual labeling template (M4 / M9)

This directory holds the template for hand-labeling mistakes from your own analyzed games. No real games, invented labels, or precision/recall numbers are committed here.

## Generate your sheet

After importing and analyzing your games (at a single engine version and depth), run:

```powershell
uv run python -m chess_tracker.label_sheet --output eval/label_sheet.csv --limit 100 --seed 42
```

Use `--engine-version` and `--depth` together if you want a profile other than the most recently completed one.

## Columns

- `assigned_tags`: semicolon-separated pattern IDs produced by the rule-based tagger, or `No pattern found` when none matched.
- `tag_reasons`: short evidence strings describing why each rule triggered.
- `my_label`: **empty on purpose** — fill this with your own judgment using one or more pattern IDs separated by `;`, or `no_pattern`:
  - `missed_fork`
  - `hanging_piece`
  - `missed_mate`
  - `missed_tactic`
  - `endgame_conversion`
  - `king_safety`
  - `bad_trade`
  - `no_pattern`
- `notes`: optional comments for false positives, false negatives, or edge cases.

Keep your filled `eval/label_sheet.csv` private if it contains games you do not want committed.
