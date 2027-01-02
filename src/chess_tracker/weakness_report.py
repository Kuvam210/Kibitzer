"""Aggregate weakness tags deterministically for one completed engine profile."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from chess_tracker.analytics_api import _profile, _utc
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis, MoveVerification
from chess_tracker.review_scope import is_already_decided, unstable_verification
from chess_tracker.weaknesses import (
    NO_PATTERN_LABEL,
    PATTERN_LABELS,
    MoveEvidence,
    tag_move,
)

RANKING_LOSS_CAP_CP = 1_000
MIN_SAMPLE_FOR_SUMMARY = 5
MAX_EXAMPLES_PER_PATTERN = 5


def _capped_loss(loss_cp: int) -> int:
    return min(max(0, loss_cp), RANKING_LOSS_CAP_CP)


def _example_record(game: Game, move: MoveAnalysis, rule: str, reason: str) -> dict[str, Any]:
    return {
        "game_id": game.id,
        "platform": game.platform,
        "external_id": game.external_id,
        "opening": game.opening,
        "time_control": game.time_control,
        "user_color": game.user_color,
        "played_at_utc": _utc(game.played_at_utc).isoformat() if game.played_at_utc else None,
        "ply": move.ply,
        "fen": move.fen,
        "san": move.san,
        "uci": move.uci,
        "best_move_uci": move.best_move_uci,
        "best_line_uci": list(move.best_line_uci),
        "eval_before_cp": move.eval_before_cp,
        "eval_after_cp": move.eval_after_cp,
        "centipawn_loss": move.centipawn_loss,
        "capped_cp_loss": _capped_loss(move.centipawn_loss),
        "classification": move.classification,
        "phase": move.phase,
        "rule": rule,
        "reason": reason,
    }


def _top_n_unique_coverage(
    mistake_records: list[tuple[int, set[str]]],
    ranked_patterns: list[dict[str, Any]],
    total_capped: int,
    n: int = 3,
) -> dict[str, Any]:
    """Compute share of unique mistake loss covered by at least one of the top N tags."""
    top_patterns = [row["pattern"] for row in ranked_patterns[:n]]
    top_set = set(top_patterns)
    covered_loss = sum(capped for capped, tags in mistake_records if tags & top_set)
    covered_mistakes = sum(1 for _capped, tags in mistake_records if tags & top_set)
    return {
        "n": len(top_patterns),
        "patterns": top_patterns,
        "mistake_count": covered_mistakes,
        "total_cp_lost": covered_loss,
        "share_of_total_cp_lost": round(covered_loss / total_capped, 4) if total_capped else 0.0,
    }


def _build_summary(
    patterns: list[dict[str, Any]],
    total_mistakes: int,
    top_coverage: dict[str, Any],
) -> str:
    eligible = [row for row in patterns if not row["low_sample"]]
    if total_mistakes == 0:
        return "No mistakes or blunders match the selected filters."
    if not eligible:
        return (
            f"Not enough mistakes per pattern yet to claim a recurring weakness "
            f"(minimum {MIN_SAMPLE_FOR_SUMMARY} mistakes per pattern; small sample)."
        )
    top = eligible[:3]
    parts = [f"{row['label']} ({row['mistake_count']} mistakes)" for row in top]
    pct = round(top_coverage["share_of_total_cp_lost"] * 100, 1)
    return (
        f"Top {top_coverage['n']} patterns with at least {MIN_SAMPLE_FOR_SUMMARY} mistakes "
        f"account for {pct}% of capped lost evaluation across unique mistakes: "
        f"{', '.join(parts)}."
    )


def build_weakness_report(
    session: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    platform: str | None = None,
    time_control: str | None = None,
    colour: str | None = None,
    timezone_name: str = "UTC",
    engine_version: str | None = None,
    depth: int | None = None,
    include_decided: bool = False,
    include_unstable: bool = False,
) -> dict[str, Any]:
    """Return a ranked weakness report for a single completed engine profile."""
    user_zone = ZoneInfo(timezone_name)
    profile = _profile(session, engine_version, depth)
    filters = {
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "platform": platform,
        "time_control": time_control,
        "colour": colour,
        "timezone": timezone_name,
        "include_decided": include_decided,
        "include_unstable": include_unstable,
    }
    untagged_empty: dict[str, Any] = {
        "label": NO_PATTERN_LABEL,
        "mistake_count": 0,
        "game_count": 0,
        "total_cp_lost": 0,
        "raw_total_cp_lost": 0,
        "examples": [],
    }
    if profile is None:
        return {
            "profile": None,
            "filters": filters,
            "empty": True,
            "ranking_loss_cap_cp": RANKING_LOSS_CAP_CP,
            "min_sample_for_summary": MIN_SAMPLE_FOR_SUMMARY,
            "total_mistakes": 0,
            "excluded_decided_mistakes": 0,
            "excluded_unstable_mistakes": 0,
            "total_mistake_cp_lost": 0,
            "raw_total_mistake_cp_lost": 0,
            "top_n_coverage": {
                "n": 0,
                "patterns": [],
                "mistake_count": 0,
                "total_cp_lost": 0,
                "share_of_total_cp_lost": 0.0,
            },
            "summary": "No completed analysis profile available.",
            "patterns": [],
            "untagged": untagged_empty,
        }

    profile_data = {
        "engine_name": profile.engine_name,
        "engine_version": profile.engine_version,
        "depth": profile.depth,
    }
    query = (
        select(Game, GameAnalysis)
        .join(GameAnalysis, GameAnalysis.game_id == Game.id)
        .where(
            GameAnalysis.status == "complete",
            GameAnalysis.engine_name == profile.engine_name,
            GameAnalysis.engine_version == profile.engine_version,
            GameAnalysis.depth == profile.depth,
        )
    )
    if platform:
        query = query.where(Game.platform == platform)
    if time_control:
        query = query.where(Game.time_control == time_control)
    if colour:
        query = query.where(Game.user_color == colour)
    if start_date:
        start_utc = datetime.combine(start_date, time.min, tzinfo=user_zone).astimezone(UTC)
        query = query.where(Game.played_at_utc >= start_utc)
    if end_date:
        after_end_utc = datetime.combine(
            end_date + timedelta(days=1), time.min, tzinfo=user_zone
        ).astimezone(UTC)
        query = query.where(Game.played_at_utc < after_end_utc)

    selected = session.execute(query.order_by(Game.played_at_utc, Game.id)).all()
    if not selected:
        return {
            "profile": profile_data,
            "filters": filters,
            "empty": True,
            "ranking_loss_cap_cp": RANKING_LOSS_CAP_CP,
            "min_sample_for_summary": MIN_SAMPLE_FOR_SUMMARY,
            "total_mistakes": 0,
            "excluded_decided_mistakes": 0,
            "excluded_unstable_mistakes": 0,
            "total_mistake_cp_lost": 0,
            "raw_total_mistake_cp_lost": 0,
            "top_n_coverage": {
                "n": 0,
                "patterns": [],
                "mistake_count": 0,
                "total_cp_lost": 0,
                "share_of_total_cp_lost": 0.0,
            },
            "summary": "No analyzed games match the selected filters.",
            "patterns": [],
            "untagged": untagged_empty,
        }

    games = {game.id: game for game, _analysis in selected}
    analyses = {analysis.id: analysis for _game, analysis in selected}
    move_query = (
        select(MoveAnalysis, MoveVerification.move_id)
        .outerjoin(MoveVerification, unstable_verification())
        .where(
            MoveAnalysis.analysis_id.in_(analyses),
            MoveAnalysis.classification.in_(("mistake", "blunder")),
        )
        .order_by(MoveAnalysis.analysis_id, MoveAnalysis.ply)
    )

    totals: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "mistake_count": 0,
            "game_ids": set(),
            "total_cp_lost": 0,
            "raw_total_cp_lost": 0,
            "rule_counts": defaultdict(int),
            "examples": [],
        }
    )
    untagged_games: set[int] = set()
    untagged_count = 0
    untagged_capped = 0
    untagged_raw = 0
    untagged_examples: list[dict[str, Any]] = []
    total_mistakes = 0
    excluded_decided_mistakes = 0
    excluded_unstable_mistakes = 0
    total_capped = 0
    total_raw = 0
    mistake_records: list[tuple[int, set[str]]] = []

    for move, unstable_id in session.execute(move_query):
        game = games[analyses[move.analysis_id].game_id]
        is_white_move = move.ply % 2 == 1
        if game.user_color == "white" and not is_white_move:
            continue
        if game.user_color == "black" and is_white_move:
            continue
        if game.user_color not in {"white", "black"}:
            continue
        if not include_decided and is_already_decided(move.eval_before_cp, move.eval_after_cp):
            excluded_decided_mistakes += 1
            continue
        if not include_unstable and unstable_id is not None:
            excluded_unstable_mistakes += 1
            continue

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
        capped = _capped_loss(move.centipawn_loss)
        total_mistakes += 1
        total_capped += capped
        total_raw += move.centipawn_loss

        matches = tag_move(evidence)
        mistake_records.append((capped, {match.pattern for match in matches}))
        if not matches:
            untagged_count += 1
            untagged_games.add(game.id)
            untagged_capped += capped
            untagged_raw += move.centipawn_loss
            untagged_examples.append(_example_record(game, move, "no_pattern", NO_PATTERN_LABEL))
            continue

        for match in matches:
            bucket = totals[match.pattern]
            bucket["mistake_count"] += 1
            bucket["game_ids"].add(game.id)
            bucket["total_cp_lost"] += capped
            bucket["raw_total_cp_lost"] += move.centipawn_loss
            bucket["rule_counts"][match.rule] += 1
            bucket["examples"].append(_example_record(game, move, match.rule, match.reason))

    def _sort_examples(examples: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(
            examples,
            key=lambda item: (
                -item["capped_cp_loss"],
                -item["centipawn_loss"],
                item["game_id"],
                item["ply"],
            ),
        )[:MAX_EXAMPLES_PER_PATTERN]

    patterns: list[dict[str, Any]] = []
    for pattern, bucket in totals.items():
        count = bucket["mistake_count"]
        patterns.append(
            {
                "pattern": pattern,
                "label": PATTERN_LABELS[pattern],
                "mistake_count": count,
                "game_count": len(bucket["game_ids"]),
                "total_cp_lost": bucket["total_cp_lost"],
                "raw_total_cp_lost": bucket["raw_total_cp_lost"],
                "mean_cp_lost": round(bucket["total_cp_lost"] / count, 2),
                "share_of_total_cp_lost": (
                    round(bucket["total_cp_lost"] / total_capped, 4) if total_capped else 0.0
                ),
                "low_sample": count < MIN_SAMPLE_FOR_SUMMARY,
                "rule_counts": dict(sorted(bucket["rule_counts"].items())),
                "examples": _sort_examples(bucket["examples"]),
            }
        )
    patterns.sort(key=lambda row: (-row["total_cp_lost"], -row["mistake_count"], row["pattern"]))

    eligible_patterns = [row for row in patterns if not row["low_sample"]]
    top_coverage = _top_n_unique_coverage(
        mistake_records,
        eligible_patterns if eligible_patterns else patterns,
        total_capped,
        n=3,
    )
    untagged = {
        "label": NO_PATTERN_LABEL,
        "mistake_count": untagged_count,
        "game_count": len(untagged_games),
        "total_cp_lost": untagged_capped,
        "raw_total_cp_lost": untagged_raw,
        "examples": _sort_examples(untagged_examples),
    }
    summary = _build_summary(patterns, total_mistakes, top_coverage)
    if excluded_unstable_mistakes:
        suffix = "move" if excluded_unstable_mistakes == 1 else "moves"
        summary += f" Excluded {excluded_unstable_mistakes} unstable {suffix}."
    return {
        "profile": profile_data,
        "filters": filters,
        "empty": total_mistakes == 0,
        "ranking_loss_cap_cp": RANKING_LOSS_CAP_CP,
        "min_sample_for_summary": MIN_SAMPLE_FOR_SUMMARY,
        "total_mistakes": total_mistakes,
        "excluded_decided_mistakes": excluded_decided_mistakes,
        "excluded_unstable_mistakes": excluded_unstable_mistakes,
        "total_mistake_cp_lost": total_capped,
        "raw_total_mistake_cp_lost": total_raw,
        "top_n_coverage": top_coverage,
        "summary": summary,
        "patterns": patterns,
        "untagged": untagged,
    }
