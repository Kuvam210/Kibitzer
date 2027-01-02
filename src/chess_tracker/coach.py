"""Build and render coach explanations from verified engine evidence."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import chess
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from chess_tracker.coach_concepts import NOTES, ConceptNote
from chess_tracker.coach_lines import (
    LineConsequences,
    LineReason,
    compare_lines,
    describe_reply,
    line_consequences,
)
from chess_tracker.coach_verification import VerifiedEvidence
from chess_tracker.models import GameAnalysis, MoveAnalysis
from chess_tracker.thresholds import MATE_THRESHOLD_CP

logger = logging.getLogger(__name__)
MAX_LINE_PLIES = 8
MAX_FACTS = 13


@dataclass(frozen=True)
class PositionEvidence:
    ply: int
    fen: str
    played: str
    eval_before_cp: int
    eval_after_cp: int
    best_line: tuple[str, ...]
    reply_line: tuple[str, ...]
    preferred: LineConsequences
    played_line: LineConsequences


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    moves: tuple[str, ...] = ()
    motif: str | None = None
    choice_for_ply: int | None = None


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
    excluded_unstable_moves: int = 0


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


def _position_facts(
    move: MoveAnalysis,
    following: MoveAnalysis | None,
    search_reply: Callable[[chess.Board], Sequence[str]] | None,
    verified: VerifiedEvidence | None,
) -> tuple[PositionEvidence, list[Fact]]:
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
        if verified is not None and not verified.unstable:
            best, reply = verified.preferred, verified.played[1:]
        else:
            stored_reply = move.refutation_line_uci
            if not stored_reply and following is not None and following.fen == after.fen():
                stored_reply = following.best_line_uci
            if not stored_reply and not after.is_game_over() and search_reply is not None:
                stored_reply = list(search_reply(after))
            reply = _validated_line(after, (stored_reply or ())[: MAX_LINE_PLIES - 1])
        if not reply and not after.is_game_over():
            raise ValueError("Missing Stockfish reply line")
    except (ValueError, TypeError) as error:
        raise ValueError(f"Unusable Stockfish evidence at ply {move.ply}. {error}.") from error

    played_moves = (played, *reply)
    preferred, best_end = line_consequences(board, best)
    played_line, played_end = line_consequences(board, played_moves)

    position = PositionEvidence(
        ply=move.ply,
        fen=move.fen,
        played=played.uci(),
        eval_before_cp=move.eval_before_cp,
        eval_after_cp=move.eval_after_cp,
        best_line=tuple(m.uci() for m in best),
        reply_line=tuple(m.uci() for m in reply),
        preferred=preferred,
        played_line=played_line,
    )
    prefix = f"p{move.ply}"
    mover = chess.COLOR_NAMES[board.turn].title()
    before, later = (_score(cp, mover) for cp in (move.eval_before_cp, move.eval_after_cp))
    reply_text = describe_reply(chess.COLOR_NAMES[after.turn], played_line)
    if reply:
        reply_text += f" The reply line is {after.variation_san(reply)}."
    facts = [
        Fact(
            f"{prefix}-eval",
            f"{mover} played {played_line.san[0]}, and Stockfish's evaluation "
            f"for {mover} went from {before} to {later}.",
            (position.played,),
        ),
        Fact(
            f"{prefix}-best",
            f"Stockfish preferred {board.variation_san(best)}.",
            position.best_line,
        ),
        Fact(f"{prefix}-reply", reply_text, position.reply_line),
    ]
    if verified is not None and verified.unstable:
        if verified.before is None or verified.after is None:
            detail = "The played move was also the preferred move in the saved analysis."
        else:
            fresh_before, fresh_after = (
                _score(cp, mover) for cp in (verified.before, verified.after)
            )
            detail = (
                f"At depth {verified.depth}, the preferred move scored {fresh_before} "
                f"and the played move scored {fresh_after}. "
                "The fresh comparison did not reproduce the saved drop."
            )
        facts.append(
            Fact(
                f"{prefix}-unstable",
                f"The evaluation is unstable. {detail}",
                choice_for_ply=move.ply,
            )
        )
        return position, facts
    reasons = (
        compare_lines(
            board,
            best,
            played_moves,
            preferred,
            played_line,
            best_end,
            played_end,
            move.eval_before_cp > -MATE_THRESHOLD_CP >= move.eval_after_cp,
            include_material=verified is None,
        )
        if move.eval_after_cp < move.eval_before_cp
        else []
    )
    if verified is not None:
        reasons.extend(verified.reasons)
        if verified.threat is not None:
            facts.append(
                Fact(
                    f"{prefix}-threat",
                    verified.threat.text,
                    (*verified.threat.moves, *position.reply_line),
                )
            )
    if (
        not reasons
        and move.eval_after_cp < move.eval_before_cp
        and not (verified and verified.threat)
    ):
        reasons.append(
            LineReason(
                "uncertain",
                "These continuations do not show a clear reason for the lower evaluation.",
            )
        )
    facts.extend(
        Fact(
            f"{prefix}-{reason.kind}",
            reason.text,
            (*position.best_line, position.played, *position.reply_line),
            reason.motif,
            move.ply,
        )
        for reason in reasons
    )
    return position, facts


def build_prompt(
    analysis: GameAnalysis,
    moves: Sequence[MoveAnalysis],
    *,
    include_notes: bool = True,
    summary: bool = False,
    search_reply: Callable[[chess.Board], Sequence[str]] | None = None,
    verified: VerifiedEvidence | None = None,
    unstable_by_ply: Mapping[int, VerifiedEvidence] | None = None,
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
        if verified is not None:
            raise ValueError("Verified evidence belongs to one position")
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
    by_ply = (
        {move.ply: move for move in analysis.moves}
        if any(not move.refutation_line_uci for move in ordered)
        else {}
    )
    positions = []
    for move in ordered:
        verification = verified or (unstable_by_ply or {}).get(move.ply)
        position, evidence = _position_facts(
            move, by_ply.get(move.ply + 1), search_reply, verification
        )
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
        or any(f.id not in chosen for f in prompt.facts if f.choice_for_ply is None)
    ):
        raise ValueError("Proposal contains unsupported or missing evidence")
    for position in prompt.positions:
        choices = {f.id for f in prompt.facts if f.choice_for_ply == position.ply}
        if choices and len(chosen & choices) != 1:
            raise ValueError("Select one supported consequence for each position with choices")
    motifs = {facts[key].motif for key in chosen}
    allowed = {note.tag for note in prompt.notes if note.tag in motifs}
    if (
        len(set(proposal.definitions)) != len(proposal.definitions)
        or not set(proposal.definitions) <= allowed
    ):
        raise ValueError("Proposal contains an unsupported definition")
    return proposal


def default_facts(prompt: CoachPrompt) -> list[Fact]:
    """Choose the required facts and the first supported consequence for each position."""
    result = []
    explained = set()
    for fact in prompt.facts:
        if fact.choice_for_ply is None:
            result.append(fact)
        elif fact.choice_for_ply not in explained:
            result.append(fact)
            explained.add(fact.choice_for_ply)
    return result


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
        selected = default_facts(prompt)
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
        template = [fact.id for fact in default_facts(prompt)]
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
        notes = {note.tag: note for note in prompt.notes}
        selected = set(proposal.facts)
        evidence = tuple(fact for fact in prompt.facts if fact.id in selected)
        return CoachResult(
            explanation=" ".join(fact.text for fact in evidence),
            definitions=tuple(notes[key] for key in proposal.definitions),
            evidence_ids=tuple(fact.id for fact in evidence),
            evidence=evidence,
            engine_name=prompt.engine_name,
            engine_version=prompt.engine_version,
            depth=prompt.depth,
            provider=provider,
            model=model,
            attempts=attempts,
            guard_rejections=rejected,
        )
