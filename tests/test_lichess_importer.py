from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from chess_tracker.importers.lichess import LichessImporter

FIXTURE = Path(__file__).parent / "fixtures" / "lichess_sample.pgn"


def test_importer_sends_identity_and_parses_recorded_pgn() -> None:
    pgn = FIXTURE.read_text(encoding="utf-8")
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=pgn)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    importer = LichessImporter("ChessTracker test (contact: test@example.com)", client=client)
    games = importer.fetch_games("player_a")

    assert len(games) == 1
    assert games[0].external_id == "abcdefgh"
    assert len(games[0].clocks_seconds) == 4
    assert requests[0].url.path == "/api/games/user/player_a"
    assert requests[0].url.host == "lichess.org"
    assert requests[0].headers["user-agent"] == "ChessTracker test (contact: test@example.com)"
    assert requests[0].url.params["opening"] == "true"
    client.close()


def test_importer_waits_a_full_minute_after_rate_limit() -> None:
    responses = iter([httpx.Response(429), httpx.Response(200, text="")])
    waits: list[float] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda _: next(responses)))
    importer = LichessImporter("ChessTracker test", client=client, sleep=waits.append)

    assert importer.fetch_pgns("player_a") == ""
    assert waits == [60.0]
    client.close()


def test_incremental_request_uses_utc_epoch_milliseconds() -> None:
    captured: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text="")

    client = httpx.Client(transport=httpx.MockTransport(respond))
    importer = LichessImporter("ChessTracker test", client=client)

    importer.fetch_pgns("player_a", datetime(2026, 1, 1, tzinfo=UTC))

    assert captured[0].url.params["since"] == "1767225600000"
    client.close()


def test_empty_username_is_rejected() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    importer = LichessImporter("ChessTracker test", client=client)

    with pytest.raises(ValueError, match="username cannot be empty"):
        importer.fetch_pgns("  ")
    client.close()


def test_importer_pages_through_large_archives_in_reverse_date_order() -> None:
    newest = FIXTURE.read_text(encoding="utf-8")
    older = newest.replace("abcdefgh", "older001").replace("2026.11.30", "2026.11.29")
    responses = iter([newest, older])
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=next(responses))

    client = httpx.Client(transport=httpx.MockTransport(respond))
    importer = LichessImporter("ChessTracker test", client=client, page_size=1, max_total_games=2)

    games = importer.fetch_games("player_a")

    assert [game.external_id for game in games] == ["abcdefgh", "older001"]
    assert len(requests) == 2
    assert requests[1].url.params["until"] == str(
        int(datetime(2026, 11, 30, 14, 5, tzinfo=UTC).timestamp() * 1000) - 1
    )
    client.close()


def test_limited_sync_does_not_advance_cursor_and_later_sync_imports_older_fixture() -> None:
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from chess_tracker.importers.lichess import sync_lichess_user
    from chess_tracker.models import Base, Game, ImportCursor

    newest = FIXTURE.read_text(encoding="utf-8")
    older = newest.replace("abcdefgh", "older001").replace("2026.11.30", "2026.11.29")
    pages = iter([newest, newest, older, ""])
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=next(pages))

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    client = httpx.Client(transport=httpx.MockTransport(respond))
    with Session(engine) as session:
        limited = LichessImporter(
            "ChessTracker test", client=client, page_size=1, max_total_games=1
        )
        first = sync_lichess_user("player_a", session, limited, max_games=1)
        assert first.fetched_games == 1
        assert session.scalar(select(ImportCursor)) is None

        unbounded = LichessImporter("ChessTracker test", client=client, page_size=1)
        second = sync_lichess_user("player_a", session, unbounded)
        assert second.fetched_games == 2
        assert session.scalars(select(Game.external_id).order_by(Game.external_id)).all() == [
            "abcdefgh",
            "older001",
        ]
    assert [request.url.params.get("since") for request in requests] == [None, None, None, None]
    client.close()
    engine.dispose()
