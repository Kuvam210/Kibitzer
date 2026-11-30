from chess_tracker.importers.pgn import parse_pgn_text


def test_parser_keeps_finished_game_metadata_and_clock_comments() -> None:
    pgn = """[Event "Rated Blitz game"]
[Site "https://lichess.org/abcdefgh"]
[Date "2026.11.30"]
[UTCDate "2026.11.30"]
[UTCTime "14:05:00"]
[White "player_a"]
[Black "player_b"]
[Result "1-0"]
[WhiteElo "1500"]
[BlackElo "1450"]
[TimeControl "180+2"]
[Opening "Italian Game"]

1. e4 {[%clk 0:03:00]} e5 {[%clk 0:03:00]} 2. Nf3 {[%clk 0:02:58]} Nc6 {[%clk 0:02:59]} 1-0
"""

    games = parse_pgn_text(pgn)

    assert len(games) == 1
    game = games[0]
    assert game.external_id == "abcdefgh"
    assert game.raw_pgn == pgn
    assert game.result == "1-0"
    assert game.time_control == "180+2"
    assert game.opening == "Italian Game"
    assert game.white_rating == 1500
    assert game.black_rating == 1450
    assert game.clocks_seconds == (180.0, 180.0, 178.0, 179.0)


def test_parser_drops_abandoned_and_malformed_games() -> None:
    abandoned = """[Event "unfinished"]
[Site "https://lichess.org/unfinished"]
[Result "*"]

1. e4 *
"""
    malformed = """[Event "bad"]
[Site "https://lichess.org/bad"]
[Result "1-0"]

1. e5 1-0
"""

    assert parse_pgn_text(abandoned + "\n" + malformed) == []
