"""Generate an M9 human-labeling sheet from analyzed mistakes without inventing labels."""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from chess_tracker.analytics_api import _profile
from chess_tracker.config import get_settings
from chess_tracker.database import make_engine
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis
from chess_tracker.review_scope import is_already_decided
from chess_tracker.weaknesses import NO_PATTERN_LABEL, MoveEvidence, tag_move

# Visible to the human labeler — intentionally excludes assigned_tags, rule, and tag_reasons.
LABEL_SHEET_COLUMNS: tuple[str, ...] = (
    "sample_id",
    "split",
    "game_id",
    "platform",
    "ply",
    "fen",
    "played_san",
    "played_uci",
    "best_move_uci",
    "best_line_uci",
    "eval_before_cp",
    "eval_after_cp",
    "centipawn_loss",
    "classification",
    "phase",
    "my_label",
    "notes",
)

# Stored in a separate hidden join file so labels stay blind to rule provenance.
PROVENANCE_COLUMNS: tuple[str, ...] = (
    "sample_id",
    "split",
    "assigned_tags",
    "rules",
    "tag_reasons",
)

DEFAULT_LIMIT = 100
DEFAULT_SEED = 42
DEFAULT_TUNE_FRACTION = 0.5


def default_provenance_path(output_path: Path) -> Path:
    """Return the companion hidden join-file path next to the label sheet."""
    return output_path.with_name(f"{output_path.stem}.provenance.csv")


def _sample_moves(
    candidates: list[tuple[Game, MoveAnalysis]], limit: int, rng: random.Random
) -> list[tuple[Game, MoveAnalysis]]:
    if len(candidates) <= limit:
        return candidates
    return sorted(rng.sample(candidates, limit), key=lambda pair: (pair[0].id, pair[1].ply))


def _tune_size(total: int, fraction: float) -> int:
    rounded = round(total * fraction)
    return max(1, min(total - 1, rounded)) if total >= 2 else rounded


def _position_key(fen: str) -> str:
    """Identify the same position even if its halfmove or fullmove clock differs."""
    return " ".join(fen.split()[:4])


def _protected_tune_positions(
    candidates: list[tuple[Game, MoveAnalysis]], prior_tune_sheets: tuple[Path, ...]
) -> set[str]:
    # Reconstruct the original default draw from this profile before filtering.
    rng = random.Random(DEFAULT_SEED)
    legacy = _sample_moves(candidates, DEFAULT_LIMIT, rng)
    indices = list(range(len(legacy)))
    rng.shuffle(indices)
    protected = {
        _position_key(legacy[i][1].fen)
        for i in indices[: _tune_size(len(indices), DEFAULT_TUNE_FRACTION)]
    }
    for path in prior_tune_sheets:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not {"split", "fen"}.issubset(reader.fieldnames or ()):
                raise ValueError(f"Prior tune sheet must have split and fen columns: {path}")
            protected.update(_position_key(row["fen"]) for row in reader if row["split"] == "tune")
    return protected


def generate_label_sheet(
    session: Session,
    output_path: Path,
    *,
    limit: int = DEFAULT_LIMIT,
    seed: int = DEFAULT_SEED,
    tune_fraction: float = DEFAULT_TUNE_FRACTION,
    provenance_path: Path | None = None,
    engine_version: str | None = None,
    depth: int | None = None,
    include_decided: bool = False,
    prior_tune_sheets: tuple[Path, ...] = (),
) -> int:
    """Sample analyzed user mistakes from one engine profile and leave my_label empty."""
    if not 0.0 < tune_fraction < 1.0:
        raise ValueError("tune_fraction must be strictly between 0 and 1")
    profile = _profile(session, engine_version, depth)
    if profile is None:
        raise ValueError("No completed analysis profile found")
    query = (
        select(Game, MoveAnalysis)
        .join(GameAnalysis, GameAnalysis.game_id == Game.id)
        .join(MoveAnalysis, MoveAnalysis.analysis_id == GameAnalysis.id)
        .where(
            GameAnalysis.status == "complete",
            GameAnalysis.engine_name == profile.engine_name,
            GameAnalysis.engine_version == profile.engine_version,
            GameAnalysis.depth == profile.depth,
            MoveAnalysis.classification.in_(("mistake", "blunder")),
        )
        .order_by(Game.id, MoveAnalysis.ply)
    )
    candidates: list[tuple[Game, MoveAnalysis]] = []
    for game, move in session.execute(query).all():
        is_white_move = move.ply % 2 == 1
        if game.user_color == "white" and not is_white_move:
            continue
        if game.user_color == "black" and is_white_move:
            continue
        if game.user_color not in {"white", "black"}:
            continue
        candidates.append((game, move))

    tune_positions = _protected_tune_positions(candidates, prior_tune_sheets)
    eligible = [
        (game, move)
        for game, move in candidates
        if include_decided or not is_already_decided(move.eval_before_cp, move.eval_after_cp)
    ]
    rng = random.Random(seed)
    selected = _sample_moves(eligible, limit, rng)

    # Keep reviewed positions and all repeats together, even if the tune share grows.
    position_keys = [_position_key(move.fen) for _, move in selected]
    position_counts: dict[str, int] = {}
    for key in position_keys:
        position_counts[key] = position_counts.get(key, 0) + 1
    tune_count = sum(position_counts.get(key, 0) for key in tune_positions)
    target_tune_count = _tune_size(len(selected), tune_fraction)
    indices = list(range(len(selected)))
    rng.shuffle(indices)
    for index in indices:
        if tune_count >= target_tune_count:
            break
        key = position_keys[index]
        if key not in tune_positions:
            tune_positions.add(key)
            tune_count += position_counts[key]

    join_path = provenance_path or default_provenance_path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    join_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        output_path.open("w", encoding="utf-8", newline="") as label_handle,
        join_path.open("w", encoding="utf-8", newline="") as prov_handle,
    ):
        label_writer = csv.DictWriter(label_handle, fieldnames=LABEL_SHEET_COLUMNS)
        prov_writer = csv.DictWriter(prov_handle, fieldnames=PROVENANCE_COLUMNS)
        label_writer.writeheader()
        prov_writer.writeheader()
        for sample_id, (game, move) in enumerate(selected, start=1):
            split = "tune" if position_keys[sample_id - 1] in tune_positions else "heldout"
            evidence = MoveEvidence(
                fen=move.fen,
                uci=move.uci,
                best_move_uci=move.best_move_uci,
                best_line_uci=tuple(move.best_line_uci or ()),
                eval_before_cp=move.eval_before_cp,
                eval_after_cp=move.eval_after_cp,
                centipawn_loss=move.centipawn_loss,
                classification=move.classification,
                phase=move.phase,
            )
            matches = tag_move(evidence)
            assigned = ";".join(match.pattern for match in matches) if matches else NO_PATTERN_LABEL
            rules = ";".join(match.rule for match in matches) if matches else "no_pattern"
            reasons = " | ".join(f"{match.rule}: {match.reason}" for match in matches)
            label_writer.writerow(
                {
                    "sample_id": sample_id,
                    "split": split,
                    "game_id": game.id,
                    "platform": game.platform,
                    "ply": move.ply,
                    "fen": move.fen,
                    "played_san": move.san,
                    "played_uci": move.uci,
                    "best_move_uci": move.best_move_uci or "",
                    "best_line_uci": " ".join(move.best_line_uci or ()),
                    "eval_before_cp": move.eval_before_cp,
                    "eval_after_cp": move.eval_after_cp,
                    "centipawn_loss": move.centipawn_loss,
                    "classification": move.classification,
                    "phase": move.phase,
                    "my_label": "",
                    "notes": "",
                }
            )
            prov_writer.writerow(
                {
                    "sample_id": sample_id,
                    "split": split,
                    "assigned_tags": assigned,
                    "rules": rules,
                    "tag_reasons": reasons,
                }
            )
    return len(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("eval/label_sheet.csv"))
    parser.add_argument("--provenance-output", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--tune-fraction", type=float, default=DEFAULT_TUNE_FRACTION)
    parser.add_argument("--engine-version", default=None)
    parser.add_argument("--depth", type=int, default=None)
    parser.add_argument(
        "--include-decided", action="store_true", help="Keep mistakes in already-decided positions"
    )
    parser.add_argument(
        "--prior-tune-sheet",
        type=Path,
        action="append",
        default=[],
        help="Keep tune positions from an earlier CSV out of held-out (repeatable)",
    )
    args = parser.parse_args()

    engine = make_engine(get_settings().database_url)
    try:
        with Session(engine) as session:
            count = generate_label_sheet(
                session,
                args.output,
                limit=args.limit,
                seed=args.seed,
                tune_fraction=args.tune_fraction,
                provenance_path=args.provenance_output,
                engine_version=args.engine_version,
                depth=args.depth,
                include_decided=args.include_decided,
                prior_tune_sheets=tuple(args.prior_tune_sheet),
            )
        prov_path = args.provenance_output or default_provenance_path(args.output)
        print(f"Wrote {count} unlabeled mistakes to {args.output} (provenance: {prov_path}).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
