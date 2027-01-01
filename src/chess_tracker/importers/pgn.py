"""PGN parsing and cleaning for imported games."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass

import chess.pgn

_CLOCK = re.compile(r"\[%clk\s+([0-9]+(?::[0-9]{1,2}){1,2}(?:\.[0-9]+)?)\]")


@dataclass(frozen=True)
class ParsedGame:
    """Clean game data derived from one immutable source PGN."""

    external_id: str
    raw_pgn: str
    result: str
    date: str | None
    utc_time: str | None
    white: str
    black: str
    white_rating: int | None
    black_rating: int | None
    time_control: str | None
    opening: str | None
    moves_san: tuple[str, ...]
    clocks_seconds: tuple[float | None, ...]
    legacy_external_id: str | None = None


def _clock_seconds(value: str) -> float:
    """Convert PGN clock notation to seconds without rounding away fractions."""
    parts = [float(part) for part in value.split(":")]
    total = parts[-1]
    if len(parts) >= 2:
        total += parts[-2] * 60
    if len(parts) == 3:
        total += parts[0] * 3600
    return total


def _rating(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    return int(value)


def _external_id(headers: chess.pgn.Headers, raw_pgn: str) -> str:
    site = headers.get("Site", "")
    site_id = site.rstrip("/").rsplit("/", 1)[-1]
    return site_id or hashlib.sha256(raw_pgn.encode("utf-8")).hexdigest()


def parse_pgn_text(text: str) -> list[ParsedGame]:
    """Keep finished, legal games and ignore malformed or abandoned entries."""
    games: list[ParsedGame] = []
    stream = io.StringIO(text)
    while True:
        start = stream.tell()
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        end = stream.tell()
        raw_pgn = text[start:end]
        if game.errors or game.end().board().is_valid() is False:
            continue
        headers = game.headers
        result = headers.get("Result", "*")
        if result not in {"1-0", "0-1", "1/2-1/2"}:
            continue
        moves_san: list[str] = []
        clocks_seconds: list[float | None] = []
        board = game.board()
        for node in game.mainline():
            moves_san.append(board.san(node.move))
            match = _CLOCK.search(node.comment)
            clocks_seconds.append(_clock_seconds(match.group(1)) if match else None)
            board.push(node.move)
        games.append(
            ParsedGame(
                external_id=_external_id(headers, raw_pgn),
                raw_pgn=raw_pgn,
                result=result,
                date=headers.get("UTCDate", headers.get("Date")) or None,
                utc_time=headers.get("UTCTime") or None,
                white=headers.get("White", "?") or "?",
                black=headers.get("Black", "?") or "?",
                white_rating=_rating(headers.get("WhiteElo")),
                black_rating=_rating(headers.get("BlackElo")),
                time_control=headers.get("TimeControl") or None,
                opening=headers.get("Opening") or headers.get("ECO") or None,
                moves_san=tuple(moves_san),
                clocks_seconds=tuple(clocks_seconds),
            )
        )
    return games
