"""Create a private paired coach review sheet from tune positions only."""

from __future__ import annotations

import argparse
import csv
import hashlib
import random
from dataclasses import replace
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from chess_tracker.coach import (
    Coach,
    CoachPrompt,
    CoachProvider,
    CoachResult,
    MockCoachProvider,
    build_prompt,
)
from chess_tracker.coach_chat import serialize_prompt
from chess_tracker.coach_provider import coach_provider
from chess_tracker.config import get_settings
from chess_tracker.database import make_engine
from chess_tracker.label_sheet import _position_key
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis


def _tune_keys(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"split", "fen"}.issubset(reader.fieldnames or ()):
            raise ValueError("The source sheet must have split and fen columns")
        return {_position_key(row["fen"]) for row in reader if row["split"] == "tune"}


def _prompts(
    session: Session,
    tune_keys: set[str],
    engine_version: str,
    depth: int,
) -> list[CoachPrompt]:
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
    prompts: list[CoachPrompt] = []
    seen: set[str] = set()
    for move_id, fen in session.execute(query):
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


def _answer(result: CoachResult) -> str:
    definitions = [
        f"{note.term}: {note.definition} {note.attribution}. {note.source} {note.license_url}"
        for note in result.definitions
    ]
    return " ".join([result.explanation, *definitions])


class ReviewProgress(BaseModel):
    fingerprint: str
    completed: set[str] = Field(default_factory=set)
    attempts: int = Field(default=0, ge=0)
    fallbacks: int = Field(default=0, ge=0)

    @classmethod
    def load(
        cls, path: Path, provider: CoachProvider, selected: list[CoachPrompt], seed: int
    ) -> ReviewProgress:
        digest = hashlib.sha256()
        for part in ("groq-review-v1", provider.name, provider.model or "", str(seed)):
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

    def record(self, path: Path, answer_id: str, *, accepted: bool) -> None:
        if accepted and answer_id in self.completed:
            return
        self.attempts += 1
        if accepted:
            self.completed.add(answer_id)
        else:
            self.fallbacks += 1
        temporary = path.with_suffix(".tmp")
        temporary.write_text(self.model_dump_json() + "\n", encoding="utf-8")
        temporary.replace(path)

    def report(self) -> None:
        rate = self.fallbacks / self.attempts if self.attempts else 0
        label = "fallback" if self.fallbacks == 1 else "fallbacks"
        print(
            f"Review fallback rate: {self.fallbacks} {label} in "
            f"{self.attempts} answer attempts ({rate:.1%})."
        )


def generate_review(
    session: Session,
    tune_sheet: Path,
    output: Path,
    *,
    engine_version: str,
    depth: int,
    limit: int = 30,
    seed: int = 42,
    provider: CoachProvider | None = None,
    require_paid: bool = False,
    require_live: bool = False,
) -> int:
    """Generate both conditions for each selected position without adding reviewer results."""
    if limit < 1:
        raise ValueError("Review limit must be positive")
    if require_paid and (provider is None or provider.name != "openai"):
        raise ValueError("A paid review requires OpenAI. Set LLM_PROVIDER=openai in .env.")
    if require_live and (provider is None or provider.name not in {"groq", "openai"}):
        raise ValueError("A live review requires LLM_PROVIDER=groq or LLM_PROVIDER=openai")
    key_path = output.with_suffix(".key.csv")
    if output.exists() or key_path.exists() or key_path == output:
        raise ValueError("Choose a new review output path")

    rng = random.Random(seed)
    available = _prompts(session, _tune_keys(tune_sheet), engine_version, depth)
    if len(available) < limit:
        raise ValueError(f"Found only {len(available)} usable tune positions; need {limit}")
    # Prefer positions where retrieval can help. Keep the rest if needed for sample size.
    rng.shuffle(available)
    available.sort(key=lambda prompt: not prompt.notes)
    selected = available[:limit]
    rng.shuffle(selected)
    configured = provider or MockCoachProvider()
    strict = require_paid or require_live or configured.name == "groq"
    coach = Coach(configured)
    progress_path = output.with_suffix(".progress.json")
    progress = (
        ReviewProgress.load(progress_path, configured, selected, seed)
        if configured.name == "groq"
        else None
    )
    if progress is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
    paired: list[tuple[CoachPrompt, list[tuple[str, CoachResult]]]] = []
    for number, prompt in enumerate(selected, start=1):
        variants = [("with_notes", prompt), ("without_notes", replace(prompt, notes=()))]
        rng.shuffle(variants)
        answers: list[tuple[str, CoachResult]] = []
        for name, variant in variants:
            answer = coach.explain(variant)
            accepted = answer.provider == configured.name and answer.model == configured.model
            if progress is not None:
                progress.record(progress_path, f"{number}:{name}", accepted=accepted)
            if strict and not accepted:
                if progress is not None:
                    progress.report()
                display_name = "Groq" if configured.name == "groq" else "OpenAI"
                raise ValueError(
                    f"Position {number} did not get a valid answer from {display_name}. "
                    "Review files were not written."
                )
            answers.append((name, answer))
        paired.append((prompt, answers))

    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("x", encoding="utf-8", newline="") as handle,
        key_path.open("x", encoding="utf-8", newline="") as key_handle,
    ):
        review, key = csv.writer(handle), csv.writer(key_handle)
        review.writerow(
            (
                "case",
                "fen",
                "played_uci",
                "eval_before_cp",
                "eval_after_cp",
                "best_line_uci",
                "reply_line_uci",
                "answer_a",
                "answer_b",
                "errors_a",
                "errors_b",
                "preferred",
                "notes",
            )
        )
        key.writerow(
            (
                "case",
                "variant_a",
                "variant_b",
                "notes_available",
                "provider_a",
                "provider_b",
                "model_a",
                "model_b",
                "guard_rejections_a",
                "guard_rejections_b",
            )
        )
        for number, (prompt, answers) in enumerate(paired, start=1):
            (a_name, a), (b_name, b) = answers
            position = prompt.positions[0]
            review.writerow(
                (
                    number,
                    position.fen,
                    position.played,
                    position.eval_before_cp,
                    position.eval_after_cp,
                    " ".join(position.best_line),
                    " ".join(position.reply_line),
                    _answer(a),
                    _answer(b),
                    "",
                    "",
                    "",
                    "",
                )
            )
            key.writerow(
                (
                    number,
                    a_name,
                    b_name,
                    len(prompt.notes),
                    a.provider,
                    b.provider,
                    a.model,
                    b.model,
                    a.guard_rejections,
                    b.guard_rejections,
                )
            )
    if progress is not None:
        progress.report()
    return len(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tune-sheet", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/raw/coach_review.csv"))
    parser.add_argument("--engine-version", required=True)
    parser.add_argument("--depth", type=int, required=True)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--use-configured-provider",
        action="store_true",
        help="Require both answers to come from the configured Groq or OpenAI model",
    )
    args = parser.parse_args()
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        provider: CoachProvider = MockCoachProvider()
        if args.use_configured_provider:
            provider = coach_provider(settings, engine)
        with Session(engine) as session:
            count = generate_review(
                session,
                args.tune_sheet,
                args.output,
                engine_version=args.engine_version,
                depth=args.depth,
                limit=args.limit,
                seed=args.seed,
                provider=provider,
                require_live=args.use_configured_provider,
            )
    except ValueError as error:
        parser.error(str(error))
    finally:
        engine.dispose()
    print(
        f"Wrote {count} paired positions to {args.output} using {provider.model or provider.name}."
    )


if __name__ == "__main__":
    main()
