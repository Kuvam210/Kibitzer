"""Chess.com public monthly archive importer with serial conditional requests."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy.orm import Session

from chess_tracker.database import (
    get_archive_states,
    save_archive_state,
    save_cursor,
    save_games,
    utc_now,
)
from chess_tracker.importers.pgn import ParsedGame, parse_pgn_text

CHESSCOM_API = "https://api.chess.com/pub/player"


@dataclass(frozen=True)
class ArchiveBatch:
    """Completed games and cache validators returned for one monthly archive."""

    archive_url: str
    games: list[ParsedGame]
    etag: str | None
    last_modified: str | None
    not_modified: bool


@dataclass(frozen=True)
class ChessComSyncResult:
    """Counts that describe the result of one archive synchronization."""

    fetched_games: int
    inserted_games: int
    requested_archives: int


class ChessComImporter:
    """Fetch finished monthly archives one response at a time."""

    def __init__(
        self,
        user_agent: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        if not user_agent.strip() or "contact:" not in user_agent.casefold():
            raise ValueError("Chess.com imports require a User-Agent with contact information")
        if "set-your-email@example.com" in user_agent.casefold():
            raise ValueError(
                "Replace IMPORT_USER_AGENT's contact placeholder in .env before importing"
            )
        self._headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self._client = client or httpx.Client(headers=self._headers, timeout=30)
        self._owns_client = client is None
        self._sleep = sleep
        self._max_retries = max_retries

    @classmethod
    def from_environment(cls) -> ChessComImporter:
        """Read the required User-Agent from the shared `.env` settings."""
        from chess_tracker.config import get_settings

        return cls(get_settings().import_user_agent)

    def close(self) -> None:
        """Close the connection pool when this importer created it."""
        if self._owns_client:
            self._client.close()

    def _get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
        request_headers = {**self._headers, **(headers or {})}
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(url, headers=request_headers, follow_redirects=True)
            except httpx.TransportError:
                if attempt == self._max_retries:
                    raise
                self._sleep(float(min(2**attempt, 60)))
                continue
            if response.status_code == 304:
                return response
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == self._max_retries:
                    response.raise_for_status()
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = (
                        float(retry_after)
                        if retry_after is not None
                        else float(min(2**attempt, 60))
                    )
                except ValueError:
                    delay = float(min(2**attempt, 60))
                self._sleep(delay)
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("Chess.com retry loop ended unexpectedly")

    def list_archives(self, username: str) -> list[str]:
        """Return the monthly archive URLs published for a username."""
        normalized = username.strip()
        if not normalized:
            raise ValueError("Chess.com username cannot be empty")
        url = f"{CHESSCOM_API}/{quote(normalized, safe='')}/games/archives"
        payload = self._get(url).json()
        archives = payload.get("archives") if isinstance(payload, dict) else None
        if not isinstance(archives, list) or any(not isinstance(item, str) for item in archives):
            raise ValueError("Chess.com archive response did not contain a string archives list")
        for archive_url in archives:
            self._validate_archive_url(archive_url)
        return sorted(archives, key=self._archive_sort_key)

    @staticmethod
    def _validate_archive_url(archive_url: str) -> None:
        parsed = urlsplit(archive_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.chess.com"
            or re.fullmatch(r"/pub/player/[^/]+/games/[0-9]{4}/[0-9]{2}", parsed.path) is None
        ):
            raise ValueError(f"Unexpected Chess.com archive URL: {archive_url}")

    @staticmethod
    def _archive_sort_key(archive_url: str) -> tuple[int, int]:
        year, month = urlsplit(archive_url).path.rstrip("/").rsplit("/", 2)[-2:]
        return int(year), int(month)

    def fetch_archive(
        self,
        archive_url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> ArchiveBatch:
        """Fetch one completed monthly archive, reusing server cache validators."""
        self._validate_archive_url(archive_url)
        conditional: dict[str, str] = {}
        if etag:
            conditional["If-None-Match"] = etag
        if last_modified:
            conditional["If-Modified-Since"] = last_modified
        response = self._get(archive_url, conditional)
        response_etag = response.headers.get("ETag") or etag
        response_last_modified = response.headers.get("Last-Modified") or last_modified
        if response.status_code == 304:
            return ArchiveBatch(archive_url, [], response_etag, response_last_modified, True)
        payload = response.json()
        records = payload.get("games") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            raise ValueError(f"Chess.com archive response had no games list: {archive_url}")
        games: list[ParsedGame] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            pgn = record.get("pgn")
            if isinstance(pgn, str):
                parsed_games = parse_pgn_text(pgn)
                game_url = record.get("url")
                if isinstance(game_url, str):
                    parsed_url = urlsplit(game_url)
                    match = re.fullmatch(r"/game/(?:live|daily)/([0-9]+)", parsed_url.path)
                    if parsed_url.hostname == "www.chess.com" and match:
                        game_id = match.group(1)
                        parsed_games = [
                            replace(game, external_id=game_id, legacy_external_id=game.external_id)
                            if game.external_id != game_id
                            else game
                            for game in parsed_games
                        ]
                games.extend(parsed_games)
        return ArchiveBatch(archive_url, games, response_etag, response_last_modified, False)


def sync_chesscom_user(
    username: str,
    session: Session,
    importer: ChessComImporter,
    *,
    now: Callable[[], datetime] | None = None,
    max_games: int | None = None,
) -> ChessComSyncResult:
    """Import all archive months once, then conditionally check only the newest month."""
    normalized_username = username.strip()
    if not normalized_username:
        raise ValueError("Chess.com username cannot be empty")
    if max_games is not None and max_games < 1:
        raise ValueError("max_games must be positive")
    sync_started_at = (now or utc_now)()
    try:
        archives = importer.list_archives(normalized_username)
        states = get_archive_states(session, "chesscom", normalized_username)
        unknown_archives = [url for url in archives if url not in states]
        if max_games is not None:
            # A limited import walks newest months first and leaves partial months uncached,
            # so a later unrestricted sync can fetch the unimported older games in them.
            archives_to_fetch = list(reversed(archives))
        elif unknown_archives:
            archives_to_fetch = unknown_archives
        elif archives:
            archives_to_fetch = [archives[-1]]
        else:
            archives_to_fetch = []

        fetched_games = 0
        inserted_games = 0
        requested_archives = 0
        for archive_url in archives_to_fetch:
            # A capped replay must count the newest games, even in a cached month.
            previous = states.get(archive_url) if max_games is None else None
            batch = importer.fetch_archive(
                archive_url,
                etag=previous.etag if previous else None,
                last_modified=previous.last_modified if previous else None,
            )
            requested_archives += 1
            games = sorted(
                batch.games,
                key=lambda game: (game.date or "", game.utc_time or ""),
                reverse=True,
            )
            remaining = max_games - fetched_games if max_games is not None else None
            selected = games[:remaining] if remaining is not None else games
            fetched_games += len(selected)
            inserted_games += save_games(session, "chesscom", normalized_username, selected)
            if max_games is None or len(selected) == len(batch.games):
                save_archive_state(
                    session,
                    "chesscom",
                    normalized_username,
                    archive_url,
                    batch.etag,
                    batch.last_modified,
                )
            if max_games is not None and fetched_games >= max_games:
                break
        save_cursor(session, "chesscom", normalized_username, sync_started_at)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return ChessComSyncResult(
        fetched_games=fetched_games,
        inserted_games=inserted_games,
        requested_archives=requested_archives,
    )
