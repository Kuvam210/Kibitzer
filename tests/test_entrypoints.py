from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from chess_tracker import import_cli, worker
from chess_tracker.importers.chesscom import ChessComImporter


class FakeImporter:
    def __init__(self, *_args: object) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("platform", ["lichess", "chesscom"])
def test_import_cli_runs_and_closes_selected_importer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], platform: str
) -> None:
    monkeypatch.setattr(sys, "argv", ["import", "--platform", platform, "--username", "alice"])
    monkeypatch.setattr(
        import_cli,
        "get_settings",
        lambda: SimpleNamespace(import_user_agent="test", database_url="sqlite:///test.db"),
    )
    db_engine = SimpleNamespace(dispose=lambda: None)
    monkeypatch.setattr(import_cli, "make_engine", lambda _url: db_engine)
    monkeypatch.setattr(import_cli, "make_session_factory", lambda _engine: lambda: _session())
    importer = FakeImporter()
    if platform == "lichess":
        monkeypatch.setattr(import_cli, "LichessImporter", lambda _ua, **_kwargs: importer)
        monkeypatch.setattr(
            import_cli,
            "sync_lichess_user",
            lambda *_args, **_kwargs: SimpleNamespace(fetched_games=3, inserted_games=2),
        )
    else:
        monkeypatch.setattr(ChessComImporter, "from_environment", lambda: importer)
        monkeypatch.setattr(
            import_cli,
            "sync_chesscom_user",
            lambda *_args, **_kwargs: SimpleNamespace(fetched_games=3, inserted_games=2),
        )

    import_cli.main()

    assert importer.closed
    assert "Fetched 3 finished games; inserted 2 new games." in capsys.readouterr().out


@pytest.mark.parametrize("platform", ["lichess", "chesscom"])
def test_import_cli_passes_optional_max_games(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["import", "--platform", platform, "--username", "alice", "--max-games", "100"],
    )
    monkeypatch.setattr(
        import_cli,
        "get_settings",
        lambda: SimpleNamespace(import_user_agent="test", database_url="sqlite:///test.db"),
    )
    monkeypatch.setattr(
        import_cli, "make_engine", lambda _url: SimpleNamespace(dispose=lambda: None)
    )
    monkeypatch.setattr(import_cli, "make_session_factory", lambda _engine: lambda: _session())
    importer = FakeImporter()
    seen: dict[str, object] = {}
    if platform == "lichess":
        monkeypatch.setattr(
            import_cli, "LichessImporter", lambda _ua, **kwargs: seen.update(kwargs) or importer
        )
        monkeypatch.setattr(
            import_cli,
            "sync_lichess_user",
            lambda *args, **kwargs: (
                seen.update(kwargs) or SimpleNamespace(fetched_games=1, inserted_games=1)
            ),
        )
    else:
        monkeypatch.setattr(ChessComImporter, "from_environment", lambda: importer)
        monkeypatch.setattr(
            import_cli,
            "sync_chesscom_user",
            lambda *args, **kwargs: (
                seen.update(kwargs) or SimpleNamespace(fetched_games=1, inserted_games=1)
            ),
        )

    import_cli.main()

    assert seen["max_games"] == 100


@contextmanager
def _session() -> Iterator[object]:
    yield object()


def test_worker_runs_analysis_loop_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = SimpleNamespace(
        database_url="sqlite:///test.db", stockfish_path="stockfish", analysis_depth=16
    )
    disposed = []
    db_engine = SimpleNamespace(dispose=lambda: disposed.append(True))
    calls: list[tuple[object, str, int]] = []
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker, "make_engine", lambda _url: db_engine)
    monkeypatch.setattr(worker, "make_session_factory", lambda _engine: lambda: _session())

    def run_stub(session: object, path: str, depth: int) -> int:
        calls.append((session, path, depth))
        return 4

    monkeypatch.setattr(worker, "run_pending_analyses", run_stub)

    worker.main()

    assert len(calls) == 1
    assert calls[0][1:] == ("stockfish", 16)
    assert disposed == [True]
    assert "Analyzed 4 pending game(s) at depth 16." in capsys.readouterr().out
