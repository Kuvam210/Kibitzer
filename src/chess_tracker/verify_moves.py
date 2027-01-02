"""Resumable Stockfish verification of flags in a saved analysis profile."""

import argparse
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from dataclasses import asdict
from queue import SimpleQueue
from time import perf_counter

import chess.engine
from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from chess_tracker.analysis_jobs import engine_identity
from chess_tracker.config import get_settings
from chess_tracker.database import make_engine
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis, MoveVerification
from chess_tracker.move_verification import (
    FLAGGED,
    HASH_MB,
    POLICY_VERSION,
    THREADS,
    Candidate,
    Verification,
    verify_candidate,
)

EngineIdentity = tuple[str, str]


def _profile(identity: EngineIdentity, depth: int) -> tuple[ColumnElement[bool], ...]:
    return (
        GameAnalysis.status == "complete",
        GameAnalysis.engine_name == identity[0],
        GameAnalysis.engine_version == identity[1],
        GameAnalysis.depth == depth,
    )


def _current_verification() -> ColumnElement[bool]:
    return and_(
        MoveVerification.move_id == MoveAnalysis.id,
        MoveVerification.policy_version == POLICY_VERSION,
    )


def _candidate(move: MoveAnalysis) -> Candidate:
    preferred = move.best_move_uci or next(iter(move.best_line_uci or ()), None)
    return Candidate(
        move.id, move.fen, preferred, move.uci, move.eval_before_cp, move.eval_after_cp
    )


def pending_candidates(session: Session, identity: EngineIdentity, depth: int) -> list[Candidate]:
    query = (
        select(MoveAnalysis)
        .join(GameAnalysis)
        .outerjoin(MoveVerification, _current_verification())
        .where(
            *_profile(identity, depth),
            MoveAnalysis.classification.in_(FLAGGED),
            MoveVerification.move_id.is_(None),
        )
        .order_by(MoveAnalysis.id)
    )
    return [_candidate(move) for move in session.scalars(query)]


def save_verification(
    session: Session, move: Candidate, identity: EngineIdentity, result: Verification
) -> bool:
    original = session.get(MoveAnalysis, move.id)
    if original is None or _candidate(original) != move or original.classification not in FLAGGED:
        raise ValueError(
            "Stored analysis changed during verification; resume from the current profile"
        )
    statement = (
        insert(MoveVerification)
        .values(
            move_id=move.id,
            policy_version=POLICY_VERSION,
            status=result.status,
            reason=result.reason,
            engine_name=identity[0],
            engine_version=identity[1],
            hash_mb=HASH_MB,
            threads=THREADS,
            preferred_uci=move.preferred_uci,
            played_uci=move.played_uci,
            checks=[asdict(check) for check in result.checks],
        )
        .on_conflict_do_nothing()
        .returning(MoveVerification.move_id)
    )
    inserted = session.scalar(statement) is not None
    session.commit()
    return inserted


def profile_counts(
    session: Session, identity: EngineIdentity, depth: int
) -> tuple[int, dict[str, int], dict[str, int]]:
    games = (
        session.scalar(
            select(func.count()).select_from(GameAnalysis).where(*_profile(identity, depth))
        )
        or 0
    )
    owner = or_(
        and_(Game.user_color == "white", MoveAnalysis.ply % 2 == 1),
        and_(Game.user_color == "black", MoveAnalysis.ply % 2 == 0),
    )
    query = (
        select(MoveVerification.status, func.count(), func.sum(case((owner, 1), else_=0)))
        .select_from(MoveAnalysis)
        .join(GameAnalysis)
        .join(Game)
        .outerjoin(MoveVerification, _current_verification())
        .where(*_profile(identity, depth), MoveAnalysis.classification.in_(FLAGGED))
        .group_by(MoveVerification.status)
    )
    totals = dict.fromkeys(("confirmed", "unstable", "pending"), 0)
    player = totals.copy()
    for status, count, owned in session.execute(query):
        key = status or "pending"
        totals[key], player[key] = count, owned
    return games, totals, player


def run_verification(
    session: Session, stockfish_path: str, depth: int, *, workers: int, sample: int | None = None
) -> None:
    started = perf_counter()
    with ExitStack() as engines:

        def open_engine() -> chess.engine.SimpleEngine:
            engine = engines.enter_context(
                chess.engine.SimpleEngine.popen_uci(stockfish_path, timeout=120)
            )
            engine.configure({"Threads": THREADS, "Hash": HASH_MB})
            return engine

        first = open_engine()
        identity = engine_identity(first)
        if not identity[0].casefold().startswith("stockfish"):
            raise ValueError("Flag verification requires Stockfish")
        pending = pending_candidates(session, identity, depth)
        session.commit()
        if sample is not None:
            pending = random.Random(42).sample(pending, min(sample, len(pending)))
        count = min(workers, len(pending))
        print(
            f"{identity[0]}, saved depth {depth}. "
            f"Verifying {len(pending)} moves with {count} workers.",
            flush=True,
        )
        inserted = 0
        if count:
            pool: SimpleQueue[chess.engine.SimpleEngine] = SimpleQueue()
            pool.put(first)
            for _ in range(count - 1):
                engine = open_engine()
                if engine_identity(engine) != identity:
                    raise ValueError("Verification workers must use the same Stockfish version")
                pool.put(engine)

            def verify(move: Candidate) -> Verification:
                engine = pool.get()
                try:
                    return verify_candidate(engine, move, depth)
                finally:
                    pool.put(engine)

            executor = ThreadPoolExecutor(max_workers=count)
            try:
                futures = {executor.submit(verify, move): move for move in pending}
                for index, future in enumerate(as_completed(futures), 1):
                    inserted += save_verification(
                        session, futures[future], identity, future.result()
                    )
                    if index % 20 == 0 or index == len(pending):
                        elapsed = perf_counter() - started
                        print(
                            f"Rechecked {index}/{len(pending)} moves in {elapsed:.1f}s.",
                            flush=True,
                        )
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
    elapsed = perf_counter() - started
    games, totals, player = profile_counts(session, identity, depth)
    print(f"Saved {inserted} new verifications in {elapsed:.1f}s across the {games}-game profile.")
    for label, counts in (
        ("All flagged moves", totals),
        ("Tracked player's flagged moves", player),
    ):
        checked = counts["confirmed"] + counts["unstable"]
        share = f" ({counts['unstable'] / checked:.1%})" if checked else ""
        print(
            f"{label}: {counts['unstable']}/{checked} unstable{share}; "
            f"{counts['confirmed']} confirmed, {counts['pending']} pending."
        )
    if sample is not None and inserted and totals["pending"]:
        estimate_minutes = elapsed * totals["pending"] / inserted / 60
        print(f"Estimated remaining time at the sample rate: {estimate_minutes:.1f} min.")


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--depth", type=int, default=settings.analysis_depth, help="Saved analysis depth"
    )
    parser.add_argument(
        "--workers", type=int, default=1, help="Number of independent one-thread engines"
    )
    parser.add_argument(
        "--sample", type=int, help="Verify a fixed-seed sample of the remaining flags"
    )
    args = parser.parse_args()
    if args.depth < 1 or args.workers < 1 or (args.sample is not None and args.sample < 1):
        parser.error("Depth, workers and sample size must be positive")
    database = make_engine(settings.database_url)
    try:
        with Session(database) as session:
            run_verification(
                session,
                settings.stockfish_path,
                args.depth,
                workers=args.workers,
                sample=args.sample,
            )
    finally:
        database.dispose()


if __name__ == "__main__":
    main()
