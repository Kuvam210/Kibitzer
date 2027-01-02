"""Tests for weakness ranking, engine-profile isolation, API, and M9 label sheet."""

from __future__ import annotations

import csv
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from chess_tracker import analytics_api
from chess_tracker.app import app
from chess_tracker.config import Settings
from chess_tracker.database import make_engine
from chess_tracker.demo_app import app as demo_app
from chess_tracker.label_sheet import (
    LABEL_SHEET_COLUMNS,
    PROVENANCE_COLUMNS,
    default_provenance_path,
    generate_label_sheet,
)
from chess_tracker.models import Game, GameAnalysis, MoveAnalysis, MoveVerification
from chess_tracker.move_verification import POLICY_VERSION
from chess_tracker.weakness_report import MIN_SAMPLE_FOR_SUMMARY, build_weakness_report


@pytest.fixture
def seeded_db(tmp_path: Path) -> tuple[Path, str]:
    db_path = tmp_path / "weakness.db"
    url = f"sqlite:///{db_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    engine = make_engine(url)
    with Session(engine) as session:
        # Game 1: White (user) plays several depth-16 mistakes + 1 opponent blunder (ignored).
        g1 = Game(
            platform="lichess",
            external_id="g1",
            username="Hero",
            raw_pgn='[Result "0-1"]\n\n1. e4 e5 0-1',
            result="0-1",
            user_color="white",
            played_date="2026.11.10",
            utc_time="12:00:00",
            played_at_utc=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
            white="Hero",
            black="Villain",
            white_rating=1500,
            black_rating=1500,
            time_control="600+0",
            opening="Italian Game",
            moves_san=["e4", "e5"],
            clocks_seconds=[600.0, 600.0],
        )
        # Game 2: Black (user) analyzed at depth 16 and older depth 8.
        g2 = Game(
            platform="chesscom",
            external_id="g2",
            username="Hero",
            raw_pgn='[Result "1-0"]\n\n1. e4 e5 1-0',
            result="1-0",
            user_color="black",
            played_date="2026.11.11",
            utc_time="18:00:00",
            played_at_utc=datetime(2026, 11, 11, 18, 0, tzinfo=UTC),
            white="Other",
            black="Hero",
            white_rating=1480,
            black_rating=1510,
            time_control="300+0",
            opening="Ruy Lopez",
            moves_san=["e4", "e5"],
            clocks_seconds=[300.0, 300.0],
        )
        session.add_all([g1, g2])
        session.flush()

        # Depth 16 profile (most recent).
        a1 = GameAnalysis(
            game_id=g1.id,
            engine_name="Stockfish 19",
            engine_version="19",
            depth=16,
            status="complete",
            white_accuracy=70.0,
            black_accuracy=80.0,
            completed_at=datetime(2026, 11, 12, 10, 0, tzinfo=UTC),
        )
        a2 = GameAnalysis(
            game_id=g2.id,
            engine_name="Stockfish 19",
            engine_version="19",
            depth=16,
            status="complete",
            white_accuracy=85.0,
            black_accuracy=75.0,
            completed_at=datetime(2026, 11, 12, 11, 0, tzinfo=UTC),
        )
        # Older depth 8 profile (must NEVER be mixed with depth 16).
        a1_old = GameAnalysis(
            game_id=g1.id,
            engine_name="Stockfish 19",
            engine_version="19",
            depth=8,
            status="complete",
            white_accuracy=60.0,
            black_accuracy=80.0,
            completed_at=datetime(2026, 11, 11, 9, 0, tzinfo=UTC),
        )
        session.add_all([a1, a2, a1_old])
        session.flush()

        session.add_all(
            [
                # White (user) misses mate in 1 -> missed_mate (raw loss 99999, capped 1000).
                MoveAnalysis(
                    analysis_id=a1.id,
                    ply=1,
                    fen="6k1/5ppp/8/8/8/8/P4QPP/6K1 w - - 0 1",
                    san="a3",
                    uci="a2a3",
                    best_move_uci="f2e2",
                    best_line_uci=["f2e2"],
                    eval_before_cp=99_999,
                    eval_after_cp=0,
                    centipawn_loss=99_999,
                    classification="blunder",
                    phase="endgame",
                    critical=True,
                ),
                # Black (opponent!) hangs piece -> must NOT appear in user's report.
                MoveAnalysis(
                    analysis_id=a1.id,
                    ply=2,
                    fen="4k3/8/6p1/8/3n4/8/8/4K3 b - - 0 1",
                    san="Nf5",
                    uci="d4f5",
                    best_move_uci="e8e7",
                    best_line_uci=["e8e7"],
                    eval_before_cp=300,
                    eval_after_cp=-200,
                    centipawn_loss=500,
                    classification="blunder",
                    phase="endgame",
                    critical=True,
                ),
                # White (user) bad trade (5 for 3, loss 300).
                MoveAnalysis(
                    analysis_id=a1.id,
                    ply=3,
                    fen="4k3/8/4p3/3n4/8/8/8/3R2K1 w - - 0 1",
                    san="Rxd5",
                    uci="d1d5",
                    best_move_uci="g1g2",
                    best_line_uci=["g1g2"],
                    eval_before_cp=100,
                    eval_after_cp=-200,
                    centipawn_loss=300,
                    classification="blunder",
                    phase="endgame",
                    critical=True,
                ),
                # White (user) quiet mistake -> No pattern found (loss 130).
                MoveAnalysis(
                    analysis_id=a1.id,
                    ply=5,
                    fen="r1b2rk1/pppp1ppp/2n5/8/8/5N2/PPPP1PPP/R1B2RK1 w - - 0 1",
                    san="b3",
                    uci="b2b3",
                    best_move_uci="d2d4",
                    best_line_uci=["d2d4"],
                    eval_before_cp=50,
                    eval_after_cp=-80,
                    centipawn_loss=130,
                    classification="mistake",
                    phase="middlegame",
                    critical=True,
                ),
                # Black (user) in game 2: bad trade (loss 250) -> ranks bad_trade total 550.
                MoveAnalysis(
                    analysis_id=a2.id,
                    ply=2,
                    fen="3r2k1/8/8/3N4/4P3/8/8/4K3 b - - 0 1",
                    san="Rxd5",
                    uci="d8d5",
                    best_move_uci="g8f8",
                    best_line_uci=["g8f8"],
                    eval_before_cp=100,
                    eval_after_cp=-150,
                    centipawn_loss=250,
                    classification="blunder",
                    phase="endgame",
                    critical=True,
                ),
                # Depth-8 only move (must NOT leak into depth-16 report).
                MoveAnalysis(
                    analysis_id=a1_old.id,
                    ply=1,
                    fen="4k3/4p3/4K3/4P3/8/8/8/8 w - - 0 1",
                    san="Kf5",
                    uci="e6f5",
                    best_move_uci="e6d5",
                    best_line_uci=["e6d5"],
                    eval_before_cp=450,
                    eval_after_cp=0,
                    centipawn_loss=450,
                    classification="blunder",
                    phase="endgame",
                    critical=True,
                ),
            ]
        )
        session.commit()
    engine.dispose()
    return db_path, url


def test_weakness_report_ranks_deterministically_and_isolates_profiles(
    seeded_db: tuple[Path, str],
) -> None:
    _path, url = seeded_db
    engine = make_engine(url)
    with Session(engine) as session:
        report = build_weakness_report(session)
        assert report["profile"] == {
            "engine_name": "Stockfish 19",
            "engine_version": "19",
            "depth": 16,
        }
        assert report["empty"] is False
        assert report["total_mistakes"] == 4
        assert report["untagged"]["label"] == "No pattern found"
        assert report["untagged"]["mistake_count"] == 1
        assert report["untagged"]["total_cp_lost"] == 130

        # Deterministic ranking by (-capped total_cp_lost, -mistake_count, pattern):
        # Multi-label means:
        # - missed_mate move (capped 1000, raw 99999) matches missed_mate + endgame_conversion
        # - bad_trade moves (300 + 250 = 550) match bad_trade + hanging_piece
        # Tie-breaker on pattern name orders endgame_conversion < missed_mate
        # and bad_trade < hanging_piece.
        patterns = report["patterns"]
        assert [row["pattern"] for row in patterns] == [
            "endgame_conversion",
            "missed_mate",
            "bad_trade",
            "hanging_piece",
        ]
        by_pattern = {row["pattern"]: row for row in patterns}
        assert by_pattern["missed_mate"]["total_cp_lost"] == 1000
        assert by_pattern["missed_mate"]["raw_total_cp_lost"] == 99_999
        assert by_pattern["missed_mate"]["mistake_count"] == 1
        assert by_pattern["missed_mate"]["low_sample"] is True
        assert by_pattern["bad_trade"]["total_cp_lost"] == 550
        assert by_pattern["bad_trade"]["mistake_count"] == 2
        assert by_pattern["bad_trade"]["game_count"] == 2
        assert by_pattern["bad_trade"]["low_sample"] is (2 < MIN_SAMPLE_FOR_SUMMARY)
        assert by_pattern["bad_trade"]["rule_counts"] == {"bad_trade:unfavorable_exchange": 2}
        assert by_pattern["bad_trade"]["examples"][0]["rule"] == "bad_trade:unfavorable_exchange"
        assert by_pattern["missed_mate"]["rule_counts"] == {"missed_mate:dropped_forced_mate": 1}
        # Depth-8 endgame_conversion blunder (450 cp) must NOT leak into depth-16 total (1000 cp).
        assert by_pattern["endgame_conversion"]["total_cp_lost"] == 1000
        assert by_pattern["endgame_conversion"]["mistake_count"] == 1
        # Opponent blunder must NOT appear in examples.
        for row in patterns:
            for example in row["examples"]:
                assert example["san"] != "Nf5"
        # Requesting depth 8 explicitly returns only depth 8.
        old_report = build_weakness_report(session, engine_version="19", depth=8)
        assert old_report["profile"]["depth"] == 8
        assert [row["pattern"] for row in old_report["patterns"]] == ["endgame_conversion"]
        # Summary refuses to claim weaknesses from tiny samples.
        assert (
            "not enough" in report["summary"].lower() or "small sample" in report["summary"].lower()
        )
        # Overlapping tags must NOT double-count lost evaluation in top_n_coverage.
        # Unique capped mistake losses: 1000 + 300 + 130 + 250 = 1680.
        # Naive sum of the top 3 patterns would be 1000 + 1000 + 550 = 2550 (> 100%!).
        assert report["total_mistake_cp_lost"] == 1680
        naive_top3 = sum(row["total_cp_lost"] for row in patterns[:3])
        assert naive_top3 > report["total_mistake_cp_lost"]
        coverage = report["top_n_coverage"]
        assert coverage["total_cp_lost"] == 1550
        assert coverage["total_cp_lost"] <= report["total_mistake_cp_lost"]
        assert coverage["share_of_total_cp_lost"] == round(1550 / 1680, 4)
        assert coverage["mistake_count"] == 3
    engine.dispose()


def test_weakness_api_supports_filters_and_empty_database(
    seeded_db: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _path, url = seeded_db
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=url))
    with TestClient(app) as client:
        response = client.get("/api/weaknesses", params={"platform": "chesscom"})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total_mistakes"] == 1
        assert [row["pattern"] for row in data["patterns"]] == ["bad_trade", "hanging_piece"]

        bad = client.get("/api/weaknesses", params={"engine_version": "19"})
        assert bad.status_code == 422

    # Empty personal database returns clean empty payload with no invented stats.
    empty_url = f"sqlite:///{(tmp_path / 'empty.db').as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", empty_url)
    command.upgrade(config, "head")
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=empty_url))
    with TestClient(app) as client:
        empty = client.get("/api/weaknesses")
        assert empty.status_code == 200
        assert empty.json()["empty"] is True
        assert empty.json()["patterns"] == []


def test_weakness_api_on_demo_app_stays_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ensure demo_app does not touch DATABASE_URL.
    missing_url = f"sqlite:///{(tmp_path / 'does_not_exist.db').as_posix()}"
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=missing_url))
    with TestClient(demo_app) as client:
        resp = client.get("/api/weaknesses")
        # Either 200 from seeded demo or 503 if unseeded — never touches missing_url.
        assert resp.status_code in {200, 503}
    assert not (tmp_path / "does_not_exist.db").exists()


@pytest.fixture
def decided_db(seeded_db: tuple[Path, str]) -> str:
    _path, url = seeded_db
    engine = make_engine(url)
    with Session(engine) as session:
        analysis = session.scalars(
            select(GameAnalysis).where(GameAnalysis.depth == 16).order_by(GameAnalysis.game_id)
        ).first()
        assert analysis is not None
        for ply, before, after in (
            (7, 800, 650),  # decisively ahead
            (9, -650, -800),  # decisively behind
            (11, 650, -650),  # changes the side with the advantage
            (13, 650, 500),  # exactly +5.00
            (15, -500, -650),  # exactly -5.00
            (17, 650, 530),  # decisively ahead, disjoint opening position
            (4, 800, 650),  # opponent's move
        ):
            session.add(
                MoveAnalysis(
                    analysis_id=analysis.id,
                    ply=ply,
                    fen=(
                        "4k3/8/8/8/8/1P6/P7/4K3 w - - 0 1"
                        if ply == 17
                        else f"4k3/8/8/8/8/8/P7/4K3 w - - 0 {ply}"
                    ),
                    san="a3",
                    uci="a2a3",
                    best_line_uci=[],
                    eval_before_cp=before,
                    eval_after_cp=after,
                    centipawn_loss=before - after,
                    classification="mistake" if before - after <= 200 else "blunder",
                    phase="opening",
                    critical=True,
                )
            )
        session.commit()
    engine.dispose()
    return url


def test_decided_positions_are_excluded_and_counted_by_default(
    decided_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=decided_db))
    with TestClient(app) as client:
        defaults = client.get("/api/weaknesses", params={"platform": "lichess"}).json()
        inclusive = client.get(
            "/api/weaknesses", params={"platform": "lichess", "include_decided": "true"}
        ).json()
        no_match = client.get("/api/weaknesses", params={"platform": "unknown"}).json()
    assert (defaults["total_mistakes"], defaults["excluded_decided_mistakes"]) == (6, 3)
    assert (inclusive["total_mistakes"], inclusive["excluded_decided_mistakes"]) == (9, 0)
    assert inclusive["total_mistake_cp_lost"] - defaults["total_mistake_cp_lost"] == 420
    assert defaults["filters"]["include_decided"] is False
    assert inclusive["filters"]["include_decided"] is True
    assert no_match["excluded_decided_mistakes"] == 0


def test_report_excludes_current_unstable_flags_after_decided_filter(
    decided_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = make_engine(decided_db)
    with Session(engine) as session:
        analysis = session.scalars(
            select(GameAnalysis).where(GameAnalysis.depth == 16).order_by(GameAnalysis.game_id)
        ).first()
        assert analysis is not None
        for move in analysis.moves:
            if move.ply in (4, 11, 13, 17):
                session.add(
                    MoveVerification(
                        move_id=move.id,
                        policy_version=POLICY_VERSION + int(move.ply == 13),
                        status="unstable",
                        reason="below_threshold",
                        engine_name=analysis.engine_name,
                        engine_version=analysis.engine_version,
                        hash_mb=32,
                        threads=1,
                        preferred_uci="a2a4",
                        played_uci=move.uci,
                        checks=[],
                    )
                )
        session.commit()
    engine.dispose()
    monkeypatch.setattr(analytics_api, "get_settings", lambda: Settings(database_url=decided_db))
    with TestClient(app) as client:
        path = "/api/weaknesses"
        default = client.get(path, params={"platform": "lichess"}).json()
        included = client.get(path, params={"platform": "lichess", "include_unstable": True}).json()
        decided = client.get(path, params={"platform": "lichess", "include_decided": True}).json()
        empty = client.get(path, params={"platform": "unknown"}).json()
    assert (default["total_mistakes"], default["excluded_unstable_mistakes"]) == (5, 1)
    assert default["excluded_decided_mistakes"] == 3
    assert "Excluded 1 unstable move." in default["summary"]
    assert (included["total_mistakes"], included["excluded_unstable_mistakes"]) == (6, 0)
    assert (decided["total_mistakes"], decided["excluded_unstable_mistakes"]) == (7, 2)
    assert empty["excluded_unstable_mistakes"] == 0


def test_label_sheet_filters_decided_and_preserves_original_tune_positions(
    decided_db: str, tmp_path: Path
) -> None:
    output = tmp_path / "filtered.csv"
    inclusive = tmp_path / "inclusive.csv"
    engine = make_engine(decided_db)
    with Session(engine) as session:
        generate_label_sheet(session, output, seed=19)
        generate_label_sheet(session, inclusive, include_decided=True)
    engine.dispose()
    with inclusive.open(encoding="utf-8") as stream:
        all_rows = list(csv.DictReader(stream))
    # The legacy sheet shuffled row indices, before either position grouping or filtering.
    indices = list(range(len(all_rows)))
    random.Random(42).shuffle(indices)
    past_tune = {" ".join(all_rows[i]["fen"].split()[:4]) for i in indices[:5]}
    with output.open(encoding="utf-8") as stream:
        filtered = list(csv.DictReader(stream))
    assert len(all_rows) == 10
    assert len(filtered) == 7
    assert {int(row["ply"]) for row in filtered}.isdisjoint({7, 9, 17})
    assert {11, 13, 15} <= {int(row["ply"]) for row in filtered}
    assert {row["split"] for row in filtered} == {"tune", "heldout"}
    assert past_tune.isdisjoint(
        " ".join(row["fen"].split()[:4]) for row in filtered if row["split"] == "heldout"
    )


def test_label_sheet_keeps_positions_from_prior_tune_files_out_of_heldout(
    seeded_db: tuple[Path, str],
    tmp_path: Path,
) -> None:
    _path, url = seeded_db
    engine = make_engine(url)
    output = tmp_path / "protected.csv"
    prior = tmp_path / "prior.csv"
    with Session(engine) as session:
        with prior.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("split", "fen"))
            for move in session.scalars(select(MoveAnalysis)):
                # Clocks can differ when a board position reappears in a later game.
                writer.writerow(("tune", " ".join(move.fen.split()[:4] + ["0", "10"])))
        generate_label_sheet(session, output, prior_tune_sheets=(prior,))
    engine.dispose()
    with output.open(encoding="utf-8") as stream:
        assert [row["split"] for row in csv.DictReader(stream)] == ["tune"] * 4


def test_label_sheet_generator_creates_empty_human_label_columns(
    seeded_db: tuple[Path, str], tmp_path: Path
) -> None:
    _path, url = seeded_db
    output = tmp_path / "label_sheet.csv"
    prov_output = default_provenance_path(output)
    engine = make_engine(url)
    with Session(engine) as session:
        count = generate_label_sheet(session, output, limit=10, seed=42)
    engine.dispose()
    assert count == 4
    with output.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(LABEL_SHEET_COLUMNS)
        rows = list(reader)
    assert len(rows) == 4
    assert all(row["my_label"] == "" for row in rows)
    assert all(row["notes"] == "" for row in rows)
    # Blind sheet must never expose assigned tags, rule IDs, or tag reasons.
    assert "assigned_tags" not in (reader.fieldnames or [])
    assert "rules" not in (reader.fieldnames or [])
    assert "tag_reasons" not in (reader.fieldnames or [])
    # Split column must contain both tune and heldout deterministically for seed 42.
    splits = [row["split"] for row in rows]
    assert set(splits) == {"tune", "heldout"}
    assert splits.count("tune") == 2
    assert splits.count("heldout") == 2

    # Hidden companion join file holds rule provenance keyed by sample_id.
    with prov_output.open(encoding="utf-8", newline="") as handle:
        prov_reader = csv.DictReader(handle)
        assert prov_reader.fieldnames == list(PROVENANCE_COLUMNS)
        prov_rows = list(prov_reader)
    assert [row["sample_id"] for row in prov_rows] == [row["sample_id"] for row in rows]
    assert any(row["assigned_tags"] == "No pattern found" for row in prov_rows)
    assert any("bad_trade:unfavorable_exchange" in row["rules"] for row in prov_rows)
    assert any(row["rules"] == "no_pattern" for row in prov_rows)

    # Same seed produces identical split assignment.
    output_repeat = tmp_path / "label_sheet_repeat.csv"
    engine = make_engine(url)
    with Session(engine) as session:
        generate_label_sheet(session, output_repeat, limit=10, seed=42)
    engine.dispose()
    with output_repeat.open(encoding="utf-8", newline="") as handle:
        repeat_splits = [row["split"] for row in csv.DictReader(handle)]
    assert repeat_splits == splits
