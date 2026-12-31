# Weakness detection patterns

## Synthetic puzzle benchmark method

The benchmark reports **synthetic, not real-game accuracy**. It reservoir-samples puzzle rows from the cached Lichess puzzle export with a fixed seed, applying the puzzle's setup move before analysis. For each puzzle, it shuffles legal moves with the seeded RNG and considers at most eight candidates other than Stockfish's best move and the annotated puzzle solution. It applies each candidate and uses Stockfish at the same depth to measure the mover-relative loss. The first candidate losing at least 150 cp becomes the synthetic mistake. Invalid rows and rows with no qualifying candidate are skipped. Per-theme recall is detector hits divided by accepted synthetic mistakes; Wilson 95% intervals quantify binomial sampling uncertainty only.

This construction favors curated tactical positions and clear engine-verified losses. The 150 cp floor excludes subtle errors, the eight-candidate cap can skip later qualifying moves, and excluding the best move and puzzle solution can omit alternate valid solutions. Puzzle-theme mapping also compresses different motifs into broad detector categories. These figures do not estimate precision, real-game recall, or player behavior.

M4 tags mistakes and blunders (`centipawn_loss > 100`, matching `classification` values `mistake` and `blunder`) using deterministic rules built on `python-chess` board geometry and stored Stockfish evidence (`fen`, `uci`, `best_move_uci`, `best_line_uci`, `eval_before_cp`, `eval_after_cp`, `centipawn_loss`, and `phase`).

Every rule is multi-label and non-exhaustive:

- A single mistake may match **multiple** patterns (for example, a missed fork that also wins a rook in the principal variation triggers both `missed_fork` and `missed_tactic`).
- A mistake may match **zero** patterns. **"No pattern found"** is a valid output; the tagger never forces a label.
- `best`, `good`, and `inaccuracy` moves (`centipawn_loss <= 100`) are skipped by default and return no weakness tags.
- Stockfish remains the only source of move quality. Rules only describe geometric/tactical features supported by the board state and engine output.

## Shared conventions

- **Shared thresholds module:** All centipawn, mate, and phase cutoffs live in `src/chess_tracker/thresholds.py` and are imported by both `src/chess_tracker/analysis.py` (move classifier) and `src/chess_tracker/weaknesses.py` (tagger). `tests/test_thresholds.py` fails if they diverge.
- Piece values: pawn = 1, knight = 3, bishop = 3, rook = 5, queen = 9.
- Forced-mate threshold: `|eval_cp| >= MATE_THRESHOLD_CP` (`90_000`; Stockfish mate scores in `analysis.py` use `MATE_SCORE_CP = 100_000`).
- **Evaluation-loss ranking:** Patterns are ranked deterministically by `(-total_cp_lost, -mistake_count, pattern)`. Each move's contribution to `total_cp_lost` is capped at **`1_000` cp** (10 pawns) so one missed forced mate (scored near `100_000` cp) does not bury every other weakness in the ranking. The un-capped sum is still reported as `raw_total_cp_lost`.
- **Unique top-N share:** Because a mistake can carry more than one tag, the sum of `total_cp_lost` across patterns can exceed the total loss across unique mistakes. The API's `top_n_coverage` field and summary sentence compute the share of `total_mistake_cp_lost` covered by **unique mistakes** carrying at least one of the top N tags — never by summing overlapping per-pattern totals.
- **Per-rule provenance:** Every `PatternMatch` records both its `pattern` and the specific `rule` ID that fired. The API exposes `rule_counts` per pattern and `rule` on each example record. For M9 human labeling, `rule`, `assigned_tags`, and `tag_reasons` are written only to the hidden join file (`eval/label_sheet.provenance.csv`), never to the blind sheet (`eval/label_sheet.csv`).
- **Stored PV length:** M2 (`analysis.py`) stores the **entire** `pv` returned by Stockfish in `best_line_uci` with no artificial truncation (not capped below 6 plies). When Stockfish itself returns a shorter line (0–3 plies), `missed_tactic` handles each length explicitly without crashing.
- **Tune / heldout split:** The label sheet assigns every sampled mistake to `split = "tune"` or `split = "heldout"` via a seeded random shuffle (`--seed`, `--tune-fraction`). Thresholds and rules may **only** be tuned on the `tune` split. Reported precision and recall must come from the `heldout` split.
- **Sample-size guard:** Patterns with fewer than **`5` mistakes** (`MIN_SAMPLE_FOR_SUMMARY = 5`) are flagged `low_sample: true`. The report summary never claims a pattern is a weakness when its sample is below that threshold.
- **Single engine profile:** Aggregations and example positions come strictly from one completed `(engine_name, engine_version, depth)` profile at a time (most recently completed by default), using only the analyzed player's own moves.

---

## 1. `missed_mate` — Missed mate

- **Rule ID:** `missed_mate:dropped_forced_mate`

- **Definition:** The player had a forced checkmate available according to Stockfish before the move and played a move that no longer keeps a forced mate.
- **Detection rule:**
  - `eval_before_cp >= 90_000` and `eval_after_cp < 90_000`.
- **What this rule gets wrong:**
  - Depends on the configured search depth (default 16); longer forced mates beyond the horizon are missed.
  - Treats dropping mate-in-3 to `+12.00` (still winning) the same as dropping mate-in-1 to `-5.00`.
  - Deliberately does **not** tag walking into an opponent's forced mate (that belongs under `king_safety` when it happens).

## 2. `missed_fork` — Missed fork

- **Rule ID:** `missed_fork:best_move_fork`

- **Definition:** The engine's best move lands a piece on a square that simultaneously attacks two or more high-value or undefended enemy targets, and the player did not play a fork.
- **Detection rule:**
  - Parse `best_move` (from `best_move_uci` or `best_line_uci[0]`) legally on the pre-move board.
  - After `best_move`, inspect squares attacked by the moved piece on `best_move.to_square`.
  - Count enemy targets that are either the enemy king (check) or an enemy piece of value `>= 3` (`N/B/R/Q`) that is undefended by the opponent or strictly more valuable than the attacking piece.
  - Require `>= 2` such targets.
  - Reject if the opponent has a legal capture on `best_move.to_square` where either the attacker square is undefended by the mover or the capturing piece has value `<` the attacking piece's value (prevents flagging a suicide attack as a fork).
  - Reject if the played move already achieves at least 2 qualifying targets on its landing square (the player did not miss it).
- **What this rule gets wrong:**
  - Only inspects the immediate `best_move`, not forks appearing on ply 2+ of the PV, nor discovered/double attacks made by two different friendly pieces.
  - Uses static pseudo-attack checks (`is_attacked_by`) for defender checks, so a **pinned** defender can look real (false negative) or a tactical *zwischenzug* can make an apparently attacked square safe (false negative).
  - A move attacking two equal-value undefended pieces can still fail if one target escapes with check or captures the other piece.

## 3. `hanging_piece` — Hanging piece

- **Rule IDs:** `hanging_piece:undefended`, `hanging_piece:cheaper_attacker`

- **Definition:** After the player's move, a friendly minor or major piece (`N`, `B`, `R`, `Q`) is left undefended and legally capturable, or legally capturable by a strictly lower-value opponent piece — and the engine's `best_move` did not leave that same piece equally hanging.
- **Detection rule:**
  - After pushing the played move, check every friendly piece of value `>= 3` (`N/B/R/Q`).
  - Find all legal opponent captures targeting that square (ignores pinned enemy attackers).
  - Mark a square hanging if either `not board.is_attacked_by(mover, sq)` (undefended) or some legal capturer has `value < target_value`.
  - Compare against the board after `best_move` (when available): trigger only if at least one square that is hanging after the played move was **not** already hanging (same piece type) after `best_move`.
- **What this rule gets wrong:**
  - Excludes pawns so gambit pawns and minor pawn blunders are not mislabeled as hanging pieces.
  - Uses static `is_attacked_by` for friendly defenders, so a pinned friendly defender hides a hanging piece (false negative).
  - Does not count attackers vs defenders on equal-value pieces (for example, a knight attacked twice and defended once is missed).
  - Avoidable vs unavoidable threats can still blur if `best_move` sacrifices a *different* piece instead.

## 4. `missed_tactic` — Missed tactic

- **Rule IDs:** `missed_tactic:single_ply_undefended_capture`, `missed_tactic:pv_material_gain`

- **Definition:** The engine's principal variation wins significant material (at least 2 points) that the player missed.
- **Detection rule:**
  - Require `centipawn_loss >= 150`.
  - Replay `best_line_uci` legally from the pre-move board (up to 6 plies).
  - If the replayed PV has length `1`: require the move to be a capture on a square **undefended** by the opponent, with captured value `>= 2`.
  - If the replayed PV has length `>= 2`: compute the mover's net material change at the end of the PV; if the PV length is odd and the opponent has a legal recapture on the final move's landing square, subtract the value of that moved piece so a truncated capture does not look like free material.
  - Require `material_gain >= 2`.
- **What this rule gets wrong:**
  - Long or delayed recaptures past the end of the PV (or beyond 6 plies) can inflate apparent material gain (false positive).
  - Quiet positional/zugzwang tactics or winning attacks whose material payoff happens after ply 6 are missed (false negative).
  - Intentionally overlaps with `missed_fork` and `endgame_conversion` when the same move exhibits both patterns.

## 5. `endgame_conversion` — Endgame conversion failure

- **Rule ID:** `endgame_conversion:winning_to_unclear`

- **Definition:** In a winning endgame, the player throws away a clear advantage down to an unclear, drawn, or losing position.
- **Detection rule:**
  - `phase == "endgame"` (from `analysis.py`: remaining non-pawn material `<= 14` points after the move).
  - `eval_before_cp >= 200` (at least `+2.00` before the move).
  - `eval_after_cp < 100` (drops below `+1.00` after the move).
- **What this rule gets wrong:**
  - Inherits the simple material-count phase threshold (`<= 14`), so queenless middlegames near the boundary can be labeled endgame and rook+minor endgames slightly above 14 are excluded.
  - The `+200` / `< +100` thresholds are fixed heuristics: theoretically drawn positions evaluated near `+2.10` can trigger falsely, while blowing a `+1.80` technical win is missed.
  - Does not distinguish between throwing a win to a draw vs throwing a win to a loss.

## 6. `king_safety` — King safety lapse

- **Rule IDs:** `king_safety:signal_A`, `king_safety:signal_B`, `king_safety:signal_C`

- **Definition:** The player's move walks into forced checkmate or seriously weakens their own king position in a non-endgame, giving the opponent immediate king-zone pressure or a punishing check.
- **Detection rule** (any one of these three signals):
  - **Signal A (allowed mate):** `eval_before_cp > -90_000` and `eval_after_cp <= -90_000`.
  - **Signal B (weakened shield / exposed king):** `phase != "endgame"`, `centipawn_loss >= 150`, `eval_after_cp <= -150`, the played move moved either a friendly pawn directly shielding the king (within 1 file and 1–2 ranks forward of the king) or the king itself (excluding castling), AND after the move at least `2` distinct enemy non-pawn pieces attack the mover's king zone (the king square and adjacent squares), strictly more than after `best_move` (or more than before if `best_move` is unavailable).
  - **Signal C (allowed dangerous check):** `phase != "endgame"`, `centipawn_loss >= 200`, `eval_after_cp <= -200`, the played move allows at least one legal enemy check on the next move, and `best_move` either does not allow any legal enemy check or allows strictly fewer enemy non-pawn attackers in the king zone.
- **What this rule gets wrong:**
  - Misses slow positional king-safety mistakes (such as trading off a fianchettoed defender) where enemy attackers arrive several moves later.
  - Signal C can occasionally overlap with tactical blunders that happen to deliver check (such as a queen fork with check).
  - Does not capture endgame mating nets when `phase == "endgame"` (unless Signal A triggers via a forced mate score).

## 7. `bad_trade` — Bad trade

- **Rule IDs:** `bad_trade:unfavorable_exchange`, `bad_trade:equal_value`

- **Definition:** The player initiates a capture that the opponent can legally recapture, resulting in either losing material on the exchange or suffering a large evaluation drop from an equal-value trade.
- **Detection rule:**
  - The played move must be a legal capture (`board.is_capture(played_move)`), including en passant (captured value = 1).
  - The opponent must have at least one legal recapture on `played_move.to_square`.
  - Trigger if either:
    - **Unfavorable material exchange:** `mover_piece_value > captured_piece_value` (with `centipawn_loss > 100`), OR
    - **Costly equal trade:** `mover_piece_value == captured_piece_value`, `centipawn_loss >= 150`, and `played_move != best_move`.
- **What this rule gets wrong:**
  - Does not run full Static Exchange Evaluation (SEE) across multiple recaptures on the same square; it relies on Stockfish's `centipawn_loss` to confirm that the exchange actually lost value.
  - Trading a cheaper piece for a more expensive one that still loses `> 100` cp because of a deeper tactic (for example, opening a mating line) is not flagged.
  - An equal trade that loses `>= 150` cp solely because it passed up a winning tactic elsewhere can overlap with `missed_tactic`.
