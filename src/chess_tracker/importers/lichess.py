"""Lichess public PGN export importer with conservative request pacing."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from chess_tracker.importers.pgn import ParsedGame, parse_pgn_text

LICHESS_API = "https://lichess.org/api/games/user"


def _game_timestamp_ms(game: ParsedGame) -> int | None:
    if game.date is None or game.utc_time is None:
        return None
    try:
        moment = datetime.strptime(f"{game.date} {game.utc_time}", "%Y.%m.%d %H:%M:%S")
    except ValueError:
        return None
    return int(moment.replace(tzinfo=UTC).timestamp() * 1000)


class LichessImporter:
    """Fetch one user's public games without parallel calls or hidden auth."""

    def __init__(
        self,
        user_agent: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
        page_size: int = 300,
        max_total_games: int | None = None,
    ) -> None:
        if not 1 <= page_size <= 300:
            raise ValueError("Lichess page_size must be between 1 and 300")
        if max_total_games is not None and max_total_games < 1:
            raise ValueError("max_total_games must be positive")
        self._headers = {"User-Agent": user_agent, "Accept": "application/x-chess-pgn"}
        self._client = client or httpx.Client(
            headers=self._headers,
            timeout=30,
        )
        self._owns_client = client is None
        self._sleep = sleep
        self._max_retries = max_retries
        self._page_size = min(page_size, max_total_games) if max_total_games else page_size
        self._max_total_games = max_total_games

    def close(self) -> None:
        """Close the HTTP connection pool when the importer created it."""
        if self._owns_client:
            self._client.close()

    def fetch_pgns(
        self,
        username: str,
        since: datetime | None = None,
        until_ms: int | None = None,
    ) -> str:
        """Download one bounded page of games in a serial request."""
        normalized = username.strip()
        if not normalized:
            raise ValueError("Lichess username cannot be empty")
        params: dict[str, str | int] = {
            "clocks": "true",
            "finished": "true",
            "max": self._page_size,
            "opening": "true",
            "sort": "dateDesc",
        }
        if since is not None:
            utc_since = since.replace(tzinfo=UTC) if since.tzinfo is None else since
            params["since"] = int(utc_since.timestamp() * 1000)
        if until_ms is not None:
            params["until"] = until_ms
        url = f"{LICHESS_API}/{normalized}"
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(url, params=params, headers=self._headers)
            except httpx.TransportError:
                if attempt == self._max_retries:
                    raise
                self._sleep(float(min(2**attempt, 30)))
                continue
            if response.status_code == 429:
                if attempt == self._max_retries:
                    response.raise_for_status()
                self._sleep(60.0)
                continue
            if response.status_code >= 500:
                if attempt == self._max_retries:
                    response.raise_for_status()
                self._sleep(float(min(2**attempt, 30)))
                continue
            response.raise_for_status()
            return response.text
        raise RuntimeError("Lichess retry loop ended unexpectedly")

    def fetch_games(
        self, username: str, since: datetime | None = None, *, max_games: int | None = None
    ) -> list[ParsedGame]:
        """Fetch newest-first pages until the archive or configured cap is reached."""
        if max_games is not None and max_games < 1:
            raise ValueError("max_games must be positive")
        limit = max_games if max_games is not None else self._max_total_games
        games: list[ParsedGame] = []
        until_ms: int | None = None
        since_ms = None
        if since is not None:
            utc_since = since.replace(tzinfo=UTC) if since.tzinfo is None else since
            since_ms = int(utc_since.timestamp() * 1000)
        while True:
            page_text = self.fetch_pgns(username, since, until_ms)
            page = parse_pgn_text(page_text)
            games.extend(page)
            if limit is not None and len(games) >= limit:
                return games[:limit]
            raw_game_count = len(re.findall(r"(?m)^\[Event\s", page_text))
            if raw_game_count < self._page_size or not page:
                return games
            page_timestamps = [
                timestamp for item in page if (timestamp := _game_timestamp_ms(item)) is not None
            ]
            if not page_timestamps:
                return games
            oldest_ms = min(page_timestamps)
            if since_ms is not None and oldest_ms <= since_ms:
                return games
            next_until_ms = oldest_ms - 1
            if until_ms is not None and next_until_ms >= until_ms:
                raise RuntimeError("Lichess returned a page that did not advance its time boundary")
            until_ms = next_until_ms


@dataclass(frozen=True)
class SyncResult:
    """Counts that explain what one account sync did."""

    fetched_games: int
    accepted_games: int
    inserted_games: int


def sync_lichess_user(
    username: str,
    session: Session,
    importer: LichessImporter,
    *,
    now: Callable[[], datetime] | None = None,
    max_games: int | None = None,
) -> SyncResult:
    """Import new games and advance the cursor only after a successful fetch."""
    from chess_tracker.database import get_cursor, save_cursor, save_games, utc_now

    normalized_username = username.strip()
    if not normalized_username:
        raise ValueError("Lichess username cannot be empty")
    cursor = get_cursor(session, "lichess", normalized_username)
    sync_started_at = (now or utc_now)()
    games = (
        importer.fetch_games(normalized_username, cursor)
        if max_games is None
        else importer.fetch_games(normalized_username, cursor, max_games=max_games)
    )
    inserted = save_games(session, "lichess", normalized_username, games)
    if max_games is None:
        save_cursor(session, "lichess", normalized_username, sync_started_at)
    session.commit()
    return SyncResult(fetched_games=len(games), accepted_games=len(games), inserted_games=inserted)
