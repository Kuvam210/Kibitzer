"""Build a small, transient synthetic-mistake benchmark from the Lichess puzzle DB."""

from __future__ import annotations

import argparse
import csv
import io
import random
import sys
import time
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import Any

import chess
import chess.engine
import httpx

from chess_tracker.analysis import _phase, classify_loss
from chess_tracker.config import get_settings
from chess_tracker.thresholds import MATE_SCORE_CP
from chess_tracker.weaknesses import MISSED_FORK, MISSED_MATE, MISSED_TACTIC, MoveEvidence, tag_move

PUZZLE_DATABASE_URL = "https://database.lichess.org/lichess_db_puzzle.csv.zst"
TARGETS = (MISSED_FORK, MISSED_MATE, MISSED_TACTIC)
TACTIC_THEMES = frozenset(
    {
        "advancedPawn",
        "attackingF2F7",
        "attraction",
        "capturingDefender",
        "clearance",
        "defensiveMove",
        "deflection",
        "discoveredAttack",
        "doubleCheck",
        "exposedKing",
        "hangingPiece",
        "interference",
        "intermezzo",
        "kingsideAttack",
        "pin",
        "promotion",
        "quietMove",
        "sacrifice",
        "skewer",
        "trappedPiece",
        "underPromotion",
        "xRayAttack",
        "zugzwang",
    }
)


def wilson_interval(
    successes: int, trials: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Return the two-sided Wilson score interval for a binomial proportion."""
    if trials < 1 or not 0 <= successes <= trials:
        raise ValueError("Wilson interval requires 0 <= successes <= trials and trials >= 1")
    proportion = successes / trials
    z2 = z * z
    denominator = 1 + z2 / trials
    center = (proportion + z2 / (2 * trials)) / denominator
    margin = z * ((proportion * (1 - proportion) / trials + z2 / (4 * trials**2)) ** 0.5)
    return max(0.0, center - margin / denominator), min(1.0, center + margin / denominator)


def mapped_target(themes: str) -> str | None:
    """Map one puzzle's motif tags to the narrow M4 benchmark targets."""
    tags = set(themes.split())
    if "fork" in tags:
        return MISSED_FORK
    if any(tag == "mate" or tag.startswith("mateIn") or tag.endswith("Mate") for tag in tags):
        return MISSED_MATE
    if tags & TACTIC_THEMES:
        # In particular, Lichess's hangingPiece tag describes a free enemy piece to capture.
        return MISSED_TACTIC
    return None


def puzzle_position(fen: str, moves_text: str) -> tuple[chess.Board, chess.Move] | None:
    """Return the solver's position after the setup move and the puzzle's solution move."""
    moves = moves_text.split()
    if len(moves) < 2:
        return None
    board = chess.Board(fen)
    try:
        setup, solution = (chess.Move.from_uci(value) for value in moves[:2])
    except ValueError:
        return None
    if setup not in board.legal_moves:
        return None
    board.push(setup)
    if solution not in board.legal_moves:
        return None
    return board, solution


def _download_puzzle_database(destination: Path) -> None:
    timeout = httpx.Timeout(60.0, connect=30.0)
    print("Downloading the transient CC0 puzzle export...", file=sys.stderr, flush=True)
    with httpx.stream(
        "GET", PUZZLE_DATABASE_URL, timeout=timeout, follow_redirects=True
    ) as response:
        response.raise_for_status()
        expected = int(response.headers.get("content-length", "0"))
        downloaded = 0
        with destination.open("wb") as handle:
            for chunk in response.iter_bytes():
                handle.write(chunk)
                downloaded += len(chunk)
                if downloaded >= 20 * 1024 * 1024:
                    print(
                        f"Downloaded {downloaded // (1024 * 1024)} MiB",
                        file=sys.stderr,
                        flush=True,
                    )
                    downloaded = 0
        if expected and destination.stat().st_size != expected:
            raise RuntimeError("Puzzle export download was incomplete")


def _sample_rows(path: Path, reservoir_size: int, seed: int) -> dict[str, list[dict[str, str]]]:
    try:
        zstandard = import_module("zstandard")
    except ImportError as exc:
        raise RuntimeError(
            "Install the optional zstandard package to read the puzzle database"
        ) from exc

    rng = random.Random(seed)
    reservoirs: dict[str, list[dict[str, str]]] = {target: [] for target in TARGETS}
    seen: Counter[str] = Counter()
    with path.open("rb") as compressed:
        reader = zstandard.ZstdDecompressor().stream_reader(compressed)
        with io.TextIOWrapper(reader, encoding="utf-8", newline="") as text:
            for row_number, row in enumerate(csv.DictReader(text), start=1):
                if row_number % 1_000_000 == 0:
                    print(f"Sampled {row_number:,} puzzle rows", file=sys.stderr, flush=True)
                target = mapped_target(row.get("Themes", ""))
                if target is None:
                    continue
                seen[target] += 1
                reservoir = reservoirs[target]
                if len(reservoir) < reservoir_size:
                    reservoir.append(row)
                else:
                    index = rng.randrange(seen[target])
                    if index < reservoir_size:
                        reservoir[index] = row
    return reservoirs


def _cp(info: chess.engine.InfoDict, color: chess.Color) -> int:
    score = info["score"].pov(color).score(mate_score=MATE_SCORE_CP)
    if score is None:
        raise ValueError("Stockfish returned no evaluation score")
    return score


def _synthetic_evidence(
    row: dict[str, str],
    engine: chess.engine.SimpleEngine,
    depth: int,
    rng: random.Random,
    candidate_limit: int = 8,
) -> tuple[str, MoveEvidence] | None:
    position = puzzle_position(row["FEN"], row["Moves"])
    if position is None:
        return None
    board, solution = position
    mover = board.turn
    before_info = engine.analyse(board, chess.engine.Limit(depth=depth))
    best_line = tuple(move.uci() for move in before_info.get("pv", []))
    if not best_line:
        return None
    best_move = chess.Move.from_uci(best_line[0])
    if best_move not in board.legal_moves:
        return None

    candidates = [move for move in board.legal_moves if move not in {best_move, solution}]
    rng.shuffle(candidates)
    before_cp = _cp(before_info, mover)
    for played in candidates[:candidate_limit]:
        after = board.copy(stack=False)
        after.push(played)
        if after.is_game_over(claim_draw=False):
            outcome = after.outcome(claim_draw=False)
            after_cp = (
                0
                if outcome is None or outcome.winner is None
                else MATE_SCORE_CP
                if outcome.winner == mover
                else -MATE_SCORE_CP
            )
        else:
            after_info = engine.analyse(after, chess.engine.Limit(depth=depth))
            after_cp = _cp(after_info, mover)
        loss = max(0, before_cp - after_cp)
        if loss < 150:
            continue
        ply = (board.fullmove_number - 1) * 2 + (0 if mover == chess.WHITE else 1) + 1
        evidence = MoveEvidence(
            fen=board.fen(),
            uci=played.uci(),
            best_move_uci=best_move.uci(),
            best_line_uci=best_line,
            eval_before_cp=before_cp,
            eval_after_cp=after_cp,
            centipawn_loss=loss,
            classification=classify_loss(loss),
            phase=_phase(after, ply),
        )
        return mapped_target(row.get("Themes", "")) or "", evidence
    return None


def run_benchmark(
    *, samples_per_theme: int = 10, seed: int = 20261226, puzzle_file: Path | None = None
) -> dict[str, Any]:
    settings = get_settings()
    reservoir_size = samples_per_theme * 6
    if puzzle_file is None:
        database = Path("data/downloads/lichess_db_puzzle.csv.zst")
        if not database.exists():
            database.parent.mkdir(parents=True, exist_ok=True)
            _download_puzzle_database(database)
        reservoirs = _sample_rows(database, reservoir_size, seed)
        return _run_sample(
            reservoirs,
            settings.stockfish_path,
            settings.analysis_depth,
            samples_per_theme,
            seed,
        )
    reservoirs = _sample_rows(puzzle_file, reservoir_size, seed)
    return _run_sample(
        reservoirs, settings.stockfish_path, settings.analysis_depth, samples_per_theme, seed
    )


def _run_sample(
    reservoirs: dict[str, list[dict[str, str]]],
    engine_path: str,
    depth: int,
    samples_per_theme: int,
    seed: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    rng = random.Random(seed)
    report: dict[str, Any] = {
        "label": "synthetic, not real-game accuracy",
        "engine": None,
        "depth": depth,
        "seed": seed,
        "themes": {},
    }
    with chess.engine.SimpleEngine.popen_uci(engine_path) as engine:
        report["engine"] = engine.id.get("name", "unknown")
        if "Threads" in engine.options:
            engine.configure({"Threads": 1})
        if "Hash" in engine.options:
            engine.configure({"Hash": 128})
        for target in TARGETS:
            eligible = 0
            detected = 0
            considered = 0
            for row in reservoirs[target]:
                if eligible >= samples_per_theme:
                    break
                considered += 1
                synthetic = _synthetic_evidence(row, engine, depth, rng)
                if synthetic is None:
                    continue
                _, evidence = synthetic
                eligible += 1
                detected += any(match.pattern == target for match in tag_move(evidence))
            interval = wilson_interval(detected, eligible) if eligible else None
            report["themes"][target] = {
                "synthetic_mistakes": eligible,
                "detected": detected,
                "recall": round(detected / eligible, 4) if eligible else None,
                "wilson_95": (
                    {"lower": round(interval[0], 4), "upper": round(interval[1], 4)}
                    if interval
                    else None
                ),
                "puzzles_considered": considered,
            }
    report["runtime_seconds"] = round(time.perf_counter() - started, 2)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples-per-theme", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261226)
    parser.add_argument("--puzzle-file", type=Path)
    parser.add_argument("--output", type=Path, default=Path("eval/synthetic_puzzle_benchmark.json"))
    args = parser.parse_args()
    if args.samples_per_theme < 1:
        parser.error("--samples-per-theme must be at least 1")
    import json

    report = run_benchmark(
        samples_per_theme=args.samples_per_theme,
        seed=args.seed,
        puzzle_file=args.puzzle_file,
    )
    report_text = json.dumps(report, indent=2)
    args.output.write_text(report_text + "\n", encoding="utf-8")
    print(report_text)
    print(f"Wrote aggregate results to {args.output}")


if __name__ == "__main__":
    main()
