"""Create a private single-answer Groq review from tune positions only."""

from __future__ import annotations

import argparse
import csv
import hashlib
import random
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

import chess.engine
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from chess_tracker.coach import (
    Coach,
    CoachPrompt,
    CoachProvider,
    CoachResult,
    build_prompt,
)
from chess_tracker.coach_chat import serialize_prompt
from chess_tracker.coach_verification import VerifiedEvidence, verify_evidence
from chess_tracker.config import get_settings
from chess_tracker.database import make_engine
from chess_tracker.groq_provider import GroqCoachProvider
from chess_tracker.label_sheet import _position_key
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis, MoveVerification
from chess_tracker.review_scope import unstable_verification


def _tune_keys(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"split", "fen"}.issubset(reader.fieldnames or ()):
            raise ValueError("The source sheet must have split and fen columns")
        tune, heldout = set(), set()
        for row in reader:
            if row["split"] == "tune":
                tune.add(_position_key(row["fen"]))
            elif row["split"] == "heldout":
                heldout.add(_position_key(row["fen"]))
        return tune - heldout


def _review_query(
    engine_version: str, depth: int, *, include_unstable: bool = False
) -> Select[tuple[int, str]]:
    # Read only IDs and position keys until a row is known to be in tune.
    query = (
        select(MoveAnalysis.id, MoveAnalysis.fen)
        .join(GameAnalysis, MoveAnalysis.analysis_id == GameAnalysis.id)
        .join(Game, GameAnalysis.game_id == Game.id)
        .where(
            GameAnalysis.status == "complete",
            GameAnalysis.engine_version == engine_version,
            GameAnalysis.depth == depth,
            MoveAnalysis.classification.in_(("mistake", "blunder")),
            or_(
                and_(Game.user_color == "white", MoveAnalysis.ply % 2 == 1),
                and_(Game.user_color == "black", MoveAnalysis.ply % 2 == 0),
            ),
        )
        .order_by(MoveAnalysis.id)
    )
    if not include_unstable:
        query = query.where(
            ~select(MoveVerification.move_id).where(unstable_verification()).exists()
        )
    return query


def _prompts(
    session: Session, tune_keys: set[str], engine_version: str, depth: int
) -> list[CoachPrompt]:
    prompts: list[CoachPrompt] = []
    seen: set[str] = set()
    for move_id, fen in session.execute(_review_query(engine_version, depth)):
        key = _position_key(fen)
        if key not in tune_keys or key in seen:
            continue
        move = session.get(MoveAnalysis, move_id)
        if move is None:
            continue
        try:
            prompt = build_prompt(move.analysis, [move])
        except ValueError:
            continue
        prompts.append(prompt)
        seen.add(key)
    return prompts


def _replay_positions(
    session: Session, path: Path, tune_keys: set[str], engine_version: str, depth: int, limit: int
) -> list[tuple[MoveAnalysis, CoachPrompt]]:
    fields = {
        "case",
        "fen",
        "played_san",
        "eval_before_cp",
        "eval_after_cp",
        "preferred_line_san",
        "reply_line_san",
    }
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not fields.issubset(reader.fieldnames or ()):
            raise ValueError("The prior review is missing position evidence")
        rows = list(reader)
    if len(rows) != limit or any(row["case"] != str(i) for i, row in enumerate(rows, 1)):
        raise ValueError("The replay needs the complete prior review in its original case order")
    keys = {_position_key(row["fen"]) for row in rows}
    if not keys <= tune_keys:
        raise ValueError("The prior review contains a position outside the tune set")
    if len(keys) != len(rows):
        raise ValueError("The prior review contains repeated positions")

    ids: dict[str, list[int]] = {}
    query = _review_query(engine_version, depth, include_unstable=True).where(
        MoveAnalysis.fen.in_([r["fen"] for r in rows])
    )
    for move_id, fen in session.execute(query):
        ids.setdefault(fen, []).append(move_id)
    matched = []
    for row in rows:
        candidates = (session.get(MoveAnalysis, move_id) for move_id in ids.get(row["fen"], ()))
        for move in candidates:
            if move is None or (move.san, str(move.eval_before_cp), str(move.eval_after_cp)) != (
                row["played_san"],
                row["eval_before_cp"],
                row["eval_after_cp"],
            ):
                continue
            try:
                prompt = build_prompt(move.analysis, [move])
            except ValueError:
                continue
            position = prompt.positions[0]
            if (" ".join(position.preferred.san), " ".join(position.played_line.san[1:])) != (
                row["preferred_line_san"],
                row["reply_line_san"],
            ):
                continue
            matched.append((move, prompt))
            break
        else:
            raise ValueError(f"Could not match prior tune case {row['case']} to stored analysis")
    return matched


def _answer(result: CoachResult) -> str:
    definitions = [
        f"{note.term}: {note.definition} {note.attribution}. {note.source} {note.license_url}"
        for note in result.definitions
    ]
    return " ".join([result.explanation, *definitions])


class ReviewedAnswer(BaseModel):
    text: str
    no_clear_reason: bool
    evaluation_unstable: bool = False
    verification_depth: int | None = None
    preferred_san: str | None = None
    reply_san: str | None = None


class ReviewProgress(BaseModel):
    fingerprint: str
    answers: dict[int, ReviewedAnswer] = Field(default_factory=dict)
    fallbacks: int = Field(default=0, ge=0)
    claim_retries: int = Field(default=0, ge=0)
    rate_limit_retries: int = Field(default=0, ge=0)
    http_requests: int = Field(default=0, ge=0)

    @classmethod
    def load(
        cls,
        path: Path,
        provider: GroqCoachProvider,
        selected: list[CoachPrompt],
        seed: int,
        *,
        verified: bool = False,
    ) -> ReviewProgress:
        digest = hashlib.sha256()
        version = "groq-verified-review-v1" if verified else "groq-single-review-v1"
        for part in (version, provider.model, str(seed)):
            digest.update(part.encode() + b"\0")
        for prompt in selected:
            digest.update(serialize_prompt(prompt).encode() + b"\0")
        fingerprint = digest.hexdigest()
        if not path.exists():
            return cls(fingerprint=fingerprint)
        try:
            checkpoint = cls.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError) as error:
            raise ValueError("Review checkpoint is unreadable; use a new output path") from error
        if checkpoint.fingerprint != fingerprint:
            raise ValueError("The review checkpoint uses a different model or sample")
        return checkpoint

    def save(self, path: Path) -> None:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(self.model_dump_json() + "\n", encoding="utf-8")
        temporary.replace(path)

    def report(self) -> None:
        completed = len(self.answers)
        attempts = completed + self.fallbacks
        unclear = sum(answer.no_clear_reason for answer in self.answers.values())
        unstable = sum(answer.evaluation_unstable for answer in self.answers.values())
        fallback_rate = self.fallbacks / attempts if attempts else 0
        unclear_rate = unclear / completed if completed else 0
        print(
            f"Fallbacks: {self.fallbacks}/{attempts} ({fallback_rate:.1%}). "
            f"Claim-guard retries: {self.claim_retries}. "
            f"HTTP 429 retries: {self.rate_limit_retries}. "
            f"Groq HTTP requests: {self.http_requests}. "
            f"No clear reason: {unclear}/{completed} ({unclear_rate:.1%}). "
            f"Evaluation unstable: {unstable}/{completed}."
        )


def _write_review(
    output: Path, selected: list[CoachPrompt], progress: ReviewProgress, model: str
) -> None:
    temporary = output.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        review = csv.writer(handle)
        review.writerow(
            (
                "case",
                "fen",
                "played_san",
                "eval_before_cp",
                "eval_after_cp",
                "preferred_line_san",
                "reply_line_san",
                "engine",
                "depth",
                "verification_depth",
                "evaluation_unstable",
                "model",
                "answer",
                "factual_error",
                "useful",
                "comment",
            )
        )
        for number, prompt in enumerate(selected, start=1):
            position = prompt.positions[0]
            answer = progress.answers[number]
            review.writerow(
                (
                    number,
                    position.fen,
                    position.played_line.san[0],
                    position.eval_before_cp,
                    position.eval_after_cp,
                    answer.preferred_san
                    if answer.preferred_san is not None
                    else " ".join(position.preferred.san),
                    answer.reply_san
                    if answer.reply_san is not None
                    else " ".join(position.played_line.san[1:]),
                    prompt.engine_name,
                    prompt.depth,
                    answer.verification_depth,
                    "yes" if answer.evaluation_unstable else "",
                    model,
                    answer.text,
                    "",
                    "",
                    "",
                )
            )
    # The completed sheet is created in one step, with no partial rows exposed.
    temporary.replace(output)


def generate_review(
    session: Session,
    tune_sheet: Path,
    output: Path,
    *,
    engine_version: str,
    depth: int,
    limit: int = 30,
    seed: int = 42,
    provider: CoachProvider,
    replay: Path | None = None,
    verify: Callable[[GameAnalysis, MoveAnalysis], VerifiedEvidence] | None = None,
) -> int:
    """Write one guarded Groq answer per distinct position, leaving reviewer fields empty."""
    if not isinstance(provider, GroqCoachProvider):
        raise ValueError("A coach review requires Groq")
    if limit < 1:
        raise ValueError("Review limit must be positive")
    if output.suffix.lower() != ".csv" or output.exists():
        raise ValueError("Choose a new CSV review output path")

    if (replay is None) != (verify is None):
        raise ValueError("A verified run requires the prior review and a Stockfish verifier")
    keys = _tune_keys(tune_sheet)
    matched = []
    if replay is None:
        available = _prompts(session, keys, engine_version, depth)
        if len(available) < limit:
            raise ValueError(f"Found only {len(available)} usable tune positions; need {limit}")
        selected = random.Random(seed).sample(available, limit)
    else:
        matched = _replay_positions(session, replay, keys, engine_version, depth, limit)
        selected = [prompt for _, prompt in matched]
    coach = Coach(provider)
    progress_path = output.with_suffix(".progress.json")
    progress = ReviewProgress.load(
        progress_path, provider, selected, seed, verified=verify is not None
    )
    output.parent.mkdir(parents=True, exist_ok=True)

    for number, prompt in enumerate(selected, start=1):
        if number in progress.answers:
            continue
        evidence = None
        if verify is not None:
            move = matched[number - 1][0]
            evidence = verify(move.analysis, move)
            prompt = build_prompt(move.analysis, [move], verified=evidence)
        initial_requests, initial_retries = provider.http_requests, provider.rate_limit_retries
        answer = coach.explain(prompt)
        progress.http_requests += provider.http_requests - initial_requests
        progress.rate_limit_retries += provider.rate_limit_retries - initial_retries
        progress.claim_retries += answer.attempts - 1
        accepted = answer.provider == provider.name and answer.model == provider.model
        if accepted:
            position = prompt.positions[0]
            progress.answers[number] = ReviewedAnswer(
                text=_answer(answer),
                no_clear_reason=any(fact.endswith("-uncertain") for fact in answer.evidence_ids),
                evaluation_unstable=evidence is not None and evidence.unstable,
                verification_depth=evidence.depth if evidence is not None else None,
                preferred_san=" ".join(position.preferred.san),
                reply_san=" ".join(position.played_line.san[1:]),
            )
        else:
            progress.fallbacks += 1
        progress.save(progress_path)
        if not accepted:
            progress.report()
            raise ValueError(
                f"Position {number} did not get a valid answer from Groq. "
                "The final CSV has not been written. Run the same command to resume."
            )

    _write_review(output, selected, progress, provider.model)
    progress.report()
    return len(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tune-sheet", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/raw/coach_review.groq.csv"))
    parser.add_argument("--engine-version", required=True)
    parser.add_argument("--depth", type=int, required=True)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--replay-review",
        type=Path,
        help="Verify the exact tune sample in an existing review with local Stockfish",
    )
    parser.add_argument("--use-configured-provider", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    settings = get_settings()
    if settings.llm_provider != "groq":
        parser.error("The coach review requires LLM_PROVIDER=groq and a Groq key in .env")
    engine = make_engine(settings.database_url)
    try:
        provider = GroqCoachProvider.from_settings(settings, engine)
        with ExitStack() as resources, Session(engine) as session:
            verifier = None
            if args.replay_review is not None:
                local = resources.enter_context(
                    chess.engine.SimpleEngine.popen_uci(settings.stockfish_path)
                )
                local.configure({"Threads": 1, "Hash": 32})

                def verifier(analysis: GameAnalysis, move: MoveAnalysis) -> VerifiedEvidence:
                    return verify_evidence(local, analysis, move)

            count = generate_review(
                session,
                args.tune_sheet,
                args.output,
                engine_version=args.engine_version,
                depth=args.depth,
                limit=args.limit,
                seed=args.seed,
                provider=provider,
                replay=args.replay_review,
                verify=verifier,
            )
    except ValueError as error:
        parser.error(str(error))
    finally:
        engine.dispose()
    print(f"Wrote {count} private explanations to {args.output} using {provider.model}.")


if __name__ == "__main__":
    main()
