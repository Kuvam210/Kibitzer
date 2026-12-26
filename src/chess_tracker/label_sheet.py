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
from chess_tracker.weaknesses import NO_PATTERN_LABEL, MoveEvidence, tag_move

LABEL_SHEET_COLUMNS: tuple[str, ...] = (
    "sample_id",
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
    "assigned_tags",
    "tag_reasons",
    "my_label",
    "notes",
)


def generate_label_sheet(
    session: Session,
    output_path: Path,
    *,
    limit: int = 100,
    seed: int = 42,
    engine_version: str | None = None,
    depth: int | None = None,
) -> int:
    """Sample analyzed user mistakes from one engine profile and leave my_label empty."""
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

    rng = random.Random(seed)
    if len(candidates) > limit:
        selected = rng.sample(candidates, limit)
        selected.sort(key=lambda pair: (pair[0].id, pair[1].ply))
    else:
        selected = candidates

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LABEL_SHEET_COLUMNS)
        writer.writeheader()
        for sample_id, (game, move) in enumerate(selected, start=1):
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
            reasons = " | ".join(f"{match.pattern}: {match.reason}" for match in matches)
            writer.writerow(
                {
                    "sample_id": sample_id,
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
                    "assigned_tags": assigned,
                    "tag_reasons": reasons,
                    "my_label": "",
                    "notes": "",
                }
            )
    return len(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("eval/label_sheet.csv"))
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--engine-version", default=None)
    parser.add_argument("--depth", type=int, default=None)
    args = parser.parse_args()

    engine = make_engine(get_settings().database_url)
    try:
        with Session(engine) as session:
            count = generate_label_sheet(
                session,
                args.output,
                limit=args.limit,
                seed=args.seed,
                engine_version=args.engine_version,
                depth=args.depth,
            )
        print(f"Wrote {count} unlabeled mistakes to {args.output}.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
