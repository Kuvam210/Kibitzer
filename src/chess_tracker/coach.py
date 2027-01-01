"""Build and render coach explanations from verified engine evidence."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import chess
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from chess_tracker.coach_concepts import NOTES, ConceptNote
from chess_tracker.coach_features import detect_observations
from chess_tracker.models import GameAnalysis, MoveAnalysis
from chess_tracker.thresholds import MATE_THRESHOLD_CP

logger = logging.getLogger(__name__)
MAX_LINE_PLIES = 8
MAX_FACTS = 8


@dataclass(frozen=True)
class PositionEvidence:
    ply: int
    fen: str
    played: str
    eval_before_cp: int
    eval_after_cp: int
    best_line: tuple[str, ...]
    reply_line: tuple[str, ...]


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    moves: tuple[str, ...] = ()
    motif: str | None = None


@dataclass(frozen=True)
class GameStats:
    moves: int
    mistakes: int
    blunders: int


@dataclass(frozen=True)
class CoachPrompt:
    engine_name: str
    engine_version: str
    depth: int
    positions: tuple[PositionEvidence, ...]
    facts: tuple[Fact, ...]
    notes: tuple[ConceptNote, ...]
    stats: GameStats | None = None


@dataclass(frozen=True)
class CoachResult:
    explanation: str
    definitions: tuple[ConceptNote, ...]
    evidence_ids: tuple[str, ...]
    evidence: tuple[Fact, ...]
    engine_name: str
    engine_version: str
    depth: int
    provider: str
    model: str | None
    attempts: int
    guard_rejections: int


class ProviderUnavailable(Exception):
    """The provider could not generate a response within the configured limits."""


class CoachProvider(Protocol):
    name: str

    @property
    def model(self) -> str | None: ...

    def complete(self, prompt: CoachPrompt, *, retry: bool) -> str: ...


class _Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    facts: list[str] = Field(min_length=1, max_length=MAX_FACTS)
    definitions: list[str] = Field(max_length=3)


def _score(cp: int, mover: str) -> str:
    if cp >= MATE_THRESHOLD_CP:
        return f"forced mate for {mover}"
    if cp <= -MATE_THRESHOLD_CP:
        return f"forced mate against {mover}"
    return f"{cp / 100:+.2f}"


def _validated_line(board: chess.Board, values: Sequence[str]) -> tuple[chess.Move, ...]:
    board = board.copy()
    line = []
    for value in values[:MAX_LINE_PLIES]:
        move = board.parse_uci(value)
        if not move:
            raise ValueError("Null moves are not playable")
        board.push(move)
        line.append(move)
    return tuple(line)


def _position_facts(move: MoveAnalysis) -> tuple[PositionEvidence, list[Fact]]:
    try:
        board = chess.Board(move.fen)
        if not board.is_valid():
            raise ValueError("Invalid board")
        played = board.parse_uci(move.uci)
        if not played:
            raise ValueError("Invalid played move")
        best = _validated_line(board, move.best_line_uci or ())
        if not best:
            raise ValueError("Missing best line")
        after = board.copy()
        after.push(played)
        reply = _validated_line(after, move.refutation_line_uci or ())
    except (ValueError, TypeError) as error:
        raise ValueError(f"Unusable Stockfish evidence at ply {move.ply}") from error

    position = PositionEvidence(
        ply=move.ply,
        fen=move.fen,
        played=played.uci(),
        eval_before_cp=move.eval_before_cp,
        eval_after_cp=move.eval_after_cp,
        best_line=tuple(m.uci() for m in best),
        reply_line=tuple(m.uci() for m in reply),
    )
    prefix = f"p{move.ply}"
    mover = chess.COLOR_NAMES[board.turn].title()
    before, later = (_score(cp, mover) for cp in (move.eval_before_cp, move.eval_after_cp))
    facts = [
        Fact(
            f"{prefix}-eval",
            f"At ply {move.ply}, {mover} played {board.san(played)}. "
            f"Stockfish's evaluation for {mover} went from {before} to {later}.",
            (position.played,),
        ),
        Fact(
            f"{prefix}-best",
            f"Stockfish's preferred line at ply {move.ply} is {board.variation_san(best)}.",
            position.best_line,
        ),
    ]
    if reply:
        facts.append(
            Fact(
                f"{prefix}-reply",
                f"After {board.san(played)}, "
                f"the stored reply line is {after.variation_san(reply)}.",
                position.reply_line,
            )
        )
    if move.eval_before_cp > -MATE_THRESHOLD_CP >= move.eval_after_cp:
        facts.append(
            Fact(
                f"{prefix}-mate",
                f"After {board.san(played)}, Stockfish sees a forced mate against {mover}.",
                (position.played,),
                "king_safety",
            )
        )
    for label, start, line, ucis in (
        ("preferred", board, best, position.best_line),
        ("reply", after, reply, position.reply_line),
    ):
        for feature in detect_observations(start.copy(), line):
            facts.append(
                Fact(
                    f"{prefix}-{label}-{feature.tag}",
                    f"{label.title()} line at ply {move.ply}. {feature.text}",
                    ucis,
                    feature.tag,
                )
            )
    return position, facts


def build_prompt(
    analysis: GameAnalysis,
    moves: Sequence[MoveAnalysis],
    *,
    include_notes: bool = True,
    summary: bool = False,
) -> CoachPrompt:
    """Gather stored scores and legal continuations without PGNs or account metadata."""
    if (
        analysis.status != "complete"
        or not analysis.engine_name.casefold().startswith("stockfish")
        or analysis.depth < 1
        or not moves
    ):
        raise ValueError("Completed Stockfish analysis is required")
    ordered: Sequence[MoveAnalysis] = moves
    stats: GameStats | None = None
    facts: list[Fact] = []
    if summary:
        stats = GameStats(
            len(moves),
            sum(move.classification == "mistake" for move in moves),
            sum(move.classification == "blunder" for move in moves),
        )
        facts.append(
            Fact(
                "overview",
                f"Stockfish reviewed {stats.moves} "
                f"{'move' if stats.moves == 1 else 'moves'} for the selected side. "
                f"It flagged {stats.mistakes} as mistakes and {stats.blunders} as blunders.",
            )
        )
        ranked = sorted(moves, key=lambda m: (m.eval_after_cp - m.eval_before_cp, m.ply))
        ordered = sorted(ranked[:3], key=lambda m: m.ply)
    elif len(moves) != 1:
        raise ValueError("One position is required for a move explanation")
    positions = []
    for move in ordered:
        position, evidence = _position_facts(move)
        positions.append(position)
        facts.extend(evidence)
    motifs = {fact.motif for fact in facts}
    notes = tuple(note for tag, note in NOTES.items() if include_notes and tag in motifs)
    return CoachPrompt(
        analysis.engine_name,
        analysis.engine_version,
        analysis.depth,
        tuple(positions),
        tuple(facts),
        notes,
        stats,
    )


def validate_proposal(prompt: CoachPrompt, raw: str) -> _Proposal:
    proposal = _Proposal.model_validate_json(raw)
    facts = {fact.id: fact for fact in prompt.facts}
    chosen = set(proposal.facts)
    if (
        len(chosen) != len(proposal.facts)
        or not chosen <= facts.keys()
        or prompt.facts[0].id not in chosen
    ):
        raise ValueError("Proposal contains unsupported or missing evidence")
    motifs = {facts[key].motif for key in chosen}
    allowed = {note.tag for note in prompt.notes if note.tag in motifs}
    if (
        len(set(proposal.definitions)) != len(proposal.definitions)
        or not set(proposal.definitions) <= allowed
    ):
        raise ValueError("Proposal contains an unsupported definition")
    return proposal


class MockCoachProvider:
    """Choose supported evidence locally, with optional scripted replies for tests."""

    name = "mock"
    model: str | None = None

    def __init__(self, responses: Iterable[str] = ()) -> None:
        self._script = iter(responses)
        self.requests: list[CoachPrompt] = []

    def complete(self, prompt: CoachPrompt, *, retry: bool) -> str:
        self.requests.append(prompt)
        scripted = next(self._script, None)
        if scripted is not None:
            return scripted
        factual = [fact for fact in prompt.facts if fact.motif is None]
        features = [fact for fact in prompt.facts if fact.motif is not None]
        if prompt.stats is None:
            selected = factual + features[:3]
        else:
            overview = factual[:1]
            scores = [fact for fact in factual[1:] if fact.id.endswith("-eval")]
            lines = [fact for fact in factual[1:] if fact.id.endswith("-best")]
            selected = overview + scores + lines + features[:1]
        motifs = {fact.motif for fact in selected}
        return json.dumps(
            {
                "facts": [fact.id for fact in selected],
                "definitions": [note.tag for note in prompt.notes if note.tag in motifs][:3],
            }
        )


class Coach:
    def __init__(self, provider: CoachProvider) -> None:
        self.provider = provider

    def explain(self, prompt: CoachPrompt, *, max_attempts: Literal[1, 2] = 2) -> CoachResult:
        if (
            not prompt.engine_name.casefold().startswith("stockfish")
            or not prompt.engine_version
            or prompt.depth < 1
            or not prompt.positions
            or not prompt.facts
            or any(not position.best_line for position in prompt.positions)
        ):
            raise ValueError("Usable Stockfish evidence is required")
        rejected = 0
        for attempt in range(1, max_attempts + 1):
            try:
                raw = self.provider.complete(prompt, retry=attempt == 2)
            except ProviderUnavailable:
                logger.warning("coach_provider_fallback provider=%s", self.provider.name)
                return self._fallback(prompt, attempt, rejected)
            try:
                proposal = validate_proposal(prompt, raw)
            except (ValidationError, ValueError):
                rejected += 1
                logger.warning(
                    "coach_guard_rejected provider=%s attempt=%d", self.provider.name, attempt
                )
                continue
            return self._render(
                prompt, proposal, self.provider.name, self.provider.model, attempt, rejected
            )
        return self._fallback(prompt, max_attempts, rejected)

    @classmethod
    def _fallback(cls, prompt: CoachPrompt, attempts: int, rejected: int) -> CoachResult:
        logger.info("coach_template_used guard_rejections=%d", rejected)
        template = [fact.id for fact in prompt.facts if fact.motif is None][:MAX_FACTS]
        return cls._render(
            prompt, _Proposal(facts=template, definitions=[]), "template", None, attempts, rejected
        )

    @staticmethod
    def _render(
        prompt: CoachPrompt,
        proposal: _Proposal,
        provider: str,
        model: str | None,
        attempts: int,
        rejected: int,
    ) -> CoachResult:
        facts = {fact.id: fact for fact in prompt.facts}
        notes = {note.tag: note for note in prompt.notes}
        evidence = tuple(facts[key] for key in proposal.facts)
        return CoachResult(
            explanation=" ".join(fact.text for fact in evidence),
            definitions=tuple(notes[key] for key in proposal.definitions),
            evidence_ids=tuple(proposal.facts),
            evidence=evidence,
            engine_name=prompt.engine_name,
            engine_version=prompt.engine_version,
            depth=prompt.depth,
            provider=provider,
            model=model,
            attempts=attempts,
            guard_rejections=rejected,
        )
