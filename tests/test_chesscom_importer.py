import json
import os
from pathlib import Path

import httpx
import pytest

from chess_tracker.config import get_settings
from chess_tracker.importers.chesscom import ChessComImporter

FIXTURES = Path(__file__).parent / "fixtures"


def test_importer_rejects_example_contact_placeholder() -> None:
    with pytest.raises(ValueError, match="contact placeholder"):
        ChessComImporter("ChessTracker/0.0.1 (contact: set-your-email@example.com)")


def test_importer_reads_user_agent_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    user_agent = "ChessTracker/0.0.1 (contact: owner@example.org)"
    monkeypatch.setenv("IMPORT_USER_AGENT", user_agent)
    get_settings.cache_clear()
    importer = ChessComImporter.from_environment()

    assert importer._headers["User-Agent"] == user_agent
    importer.close()
    get_settings.cache_clear()


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("CHESS_TRACKER_LIVE_TESTS") != "1", reason="set CHESS_TRACKER_LIVE_TESTS=1"
)
def test_live_chesscom_archive_smoke() -> None:
    try:
        importer = ChessComImporter.from_environment()
    except ValueError as error:
        pytest.skip(str(error))
    try:
        archives = importer.list_archives("hikaru")
        assert archives
        batch = importer.fetch_archive(archives[-1])
    finally:
        importer.close()

    assert all(game.result in {"1-0", "0-1", "1/2-1/2"} for game in batch.games)


def test_importer_uses_contact_user_agent_and_only_completed_archive_games() -> None:
    archives = json.loads((FIXTURES / "chesscom_archives.json").read_text(encoding="utf-8"))
    month = json.loads((FIXTURES / "chesscom_month.json").read_text(encoding="utf-8"))
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/archives"):
            return httpx.Response(200, json=archives)
        if request.headers.get("if-none-match") == '"month-v1"':
            return httpx.Response(304, headers={"ETag": '"month-v1"'})
        return httpx.Response(200, json=month, headers={"ETag": '"month-v1"'})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    importer = ChessComImporter(
        "ChessTracker test (contact: contact@example.com)",
        client=client,
        sleep=lambda _: None,
    )

    urls = importer.list_archives("Player_A")
    first = importer.fetch_archive(urls[0])
    cached = importer.fetch_archive(urls[0], etag=first.etag)

    assert len(urls) == 2
    assert len(first.games) == 1
    assert first.games[0].external_id == "123456789"
    assert first.games[0].time_control == "180+2"
    assert first.etag == '"month-v1"'
    assert cached.not_modified is True
    assert [request.url.path for request in requests] == [
        "/pub/player/Player_A/games/archives",
        "/pub/player/player_a/games/2026/11",
        "/pub/player/player_a/games/2026/11",
    ]
    assert all(
        request.headers["user-agent"] == "ChessTracker test (contact: contact@example.com)"
        for request in requests
    )
    assert requests[2].headers["if-none-match"] == '"month-v1"'
    client.close()


def test_importer_retries_rate_limits_with_backoff() -> None:
    waits: list[float] = []
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"archives": []}),
        ]
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda _: next(responses)))
    importer = ChessComImporter(
        "ChessTracker test (contact: x@example.com)", client=client, sleep=waits.append
    )

    assert importer.list_archives("player_a") == []
    assert waits == [2.0]
    client.close()
