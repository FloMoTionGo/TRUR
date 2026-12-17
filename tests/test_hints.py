"""Hints chosen when a game starts: shade, grey, counts, starts, words (tasks/todo.md H1)."""

import json
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import db_snapshot
from trur import db, hints, rankings
from trur.solver import Lexicon

GAMES = "/api/games"
GE_AR = [[4, 0], [5, 1]]   # GEAR on GARDEN × SUMMER
DE_ER = [[4, 3], [5, 4]]   # DEER
GS_AS = [[0, 0], [0, 1]]   # not a word
ALL = ["shade", "grey", "counts", "starts"]

Player = Callable[[str], TestClient]


@pytest.fixture
def alice(player: Player) -> TestClient:
    return player("Alice")


def start(c: TestClient, *names: str, mode: str = "free", **more: object) -> dict:
    r = c.post(GAMES, json={"mode": mode, "hints": list(names), **more})
    assert r.status_code == 201, r.text
    return r.json()


def submit(c: TestClient, game: dict, tiles: list[list[int]]) -> dict:
    r = c.post(f"{GAMES}/{game['game_id']}/submit", json={"tiles": tiles})
    assert r.status_code == 200, r.text
    return r.json()


# --- the module ---

def test_masks_round_trip_in_the_order_of_names() -> None:
    assert hints.to_mask([]) == 0 and hints.from_mask(0) == []
    assert hints.to_mask(["starts", "shade"]) == 0b1001
    assert hints.from_mask(0b1001) == ["shade", "starts"]
    assert hints.from_mask(hints.to_mask(ALL)) == ALL
    with pytest.raises(ValueError):
        hints.to_mask(["answers"])


def test_grids_count_the_words_still_to_find() -> None:
    answers = ["ABCD", "ABAB", "CDAB"]  # on AC × BD: tiles AB CB / AD CD
    g = hints.grids(hints.to_mask(ALL), "AC", "BD", answers, [])
    assert g == {"max": 4, "counts": [[4, 0], [0, 2]], "starts": [[2, 0], [0, 1]]}
    g = hints.grids(hints.to_mask(ALL), "AC", "BD", answers, ["ABAB"])
    assert g == {"max": 4, "counts": [[2, 0], [0, 2]], "starts": [[1, 0], [0, 1]]}  # the scale stays, the numbers drop
    assert hints.grids(0, "AC", "BD", answers, []) is None


def test_word_hints_give_the_tiles_of_the_longest_word_through_each_pair() -> None:
    answers = ["ABCD", "ABCDAD"]  # on AC × BD: tiles AB CB / AD CD
    words = hints.grids(hints.to_mask(["words"]), "AC", "BD", answers, [])["words"]
    abcdad = [(0, 0), (1, 0), (1, 1)]  # AB, AD, CD by their place, not AB, CD, AD as the word spells them
    assert words[0][0] == words[1][0] == words[1][1] == abcdad
    assert words[0][1] == []  # no word uses CB
    words = hints.grids(hints.to_mask(["words"]), "AC", "BD", answers, ["ABCDAD"])["words"]
    assert words == [[[], []], [[], []]]  # what is left has 4 letters, which is never hinted


def test_word_hints_pick_the_nearest_of_two_equal_tiles() -> None:
    # on AC × BDB the tiles are AB CB / AD CD / AB CB
    words = hints.grids(hints.to_mask(["words"]), "AC", "BDB", ["ABCBCD"], [])["words"]
    assert words[0][0] == [(0, 0), (0, 1), (1, 1)]
    assert words[2][0] == [(1, 1), (2, 0), (2, 1)]


def test_grids_hold_only_what_the_chosen_hints_need() -> None:
    answers = ["ABCD"]
    assert set(hints.grids(hints.to_mask(["starts"]), "AC", "BD", answers, [])) == {"starts"}
    assert set(hints.grids(hints.to_mask(["words"]), "AC", "BD", answers, [])) == {"words"}
    for name in ("shade", "grey", "counts"):
        assert set(hints.grids(hints.to_mask([name]), "AC", "BD", answers, [])) == {"max", "counts"}


# --- free play ---

def test_a_game_without_hints_has_none(alice: TestClient) -> None:
    game = alice.post(GAMES, json={"mode": "free"}).json()
    assert (game["hints"], game["hint_grids"]) == ([], None)
    assert submit(alice, game, GE_AR)["hint_grids"] is None


def test_a_free_game_with_hints_sends_the_numbers_and_updates_them(alice: TestClient, lex: Lexicon, db_path: Path) -> None:
    game = start(alice, "starts", "counts")
    assert game["hints"] == ["counts", "starts"]  # in the order of hints.NAMES, whatever was sent
    answers = lex.solve("GARDEN", "SUMMER")
    grids = game["hint_grids"]
    assert grids == hints.grids(hints.to_mask(["counts", "starts"]), "GARDEN", "SUMMER", answers, [])
    assert len(grids["counts"]) == 6 and all(len(row) == 6 for row in grids["counts"])
    assert (grids["counts"][4][0], grids["starts"][4][0]) == (2, 2)   # GE: GEAR and GENRES, both start there
    assert (grids["counts"][5][1], grids["starts"][5][1]) == (4, 0)   # AR: GEAR, DEARER, NEAR, NEARER
    assert grids["counts"][0][0] == 0                                 # GS is in no word

    after = submit(alice, game, GE_AR)["hint_grids"]
    assert (after["counts"][4][0], after["starts"][4][0], after["counts"][5][1]) == (1, 1, 3)
    assert after["max"] == grids["max"]
    assert submit(alice, game, GE_AR)["hint_grids"] == after   # a duplicate changes nothing
    assert submit(alice, game, GS_AS)["hint_grids"] == after   # nor does a wrong word
    assert alice.get(f"{GAMES}/current?mode=free").json()["game"]["hint_grids"] == after  # a reload gets them back

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT hints FROM games").fetchall() == [(0b1100,)]
    (payload,) = conn.execute("SELECT payload FROM events WHERE type = 'game_started'").fetchone()
    conn.close()
    assert json.loads(payload) == {"mode": "free", "hints": ["counts", "starts"]}


def test_hints_are_fixed_for_the_game_and_chosen_anew_for_the_next(alice: TestClient) -> None:
    first = start(alice, *ALL)
    assert first["hints"] == ALL
    assert alice.get(f"{GAMES}/current?mode=free").json()["game"]["hints"] == ALL
    second = start(alice)  # replaces the open game
    assert second["game_id"] != first["game_id"] and (second["hints"], second["hint_grids"]) == ([], None)


def test_the_daily_challenge_takes_no_hints(alice: TestClient, db_path: Path) -> None:
    before = db_snapshot(db_path)
    r = alice.post(GAMES, json={"mode": "daily", "hints": ["counts"]})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "invalid_request")
    assert db_snapshot(db_path) == before
    daily = alice.post(GAMES, json={"mode": "daily", "hints": []}).json()
    assert (daily["hints"], daily["hint_grids"]) == ([], None)


@pytest.mark.parametrize("bad", [["answers"], ["counts", "counts"], "counts", [1], ALL + ["shade"], None, {"counts": True}])
def test_bad_hint_lists_are_refused(alice: TestClient, db_path: Path, bad: object) -> None:
    before = db_snapshot(db_path)
    assert alice.post(GAMES, json={"mode": "free", "hints": bad}).status_code == 422
    assert db_snapshot(db_path) == before


def test_a_replayed_day_takes_hints(alice: TestClient, lex: Lexicon) -> None:
    game = start(alice, "shade", mode="archive", date="2026-10-10")
    assert (game["mode"], game["hints"]) == ("archive", ["shade"])
    assert game["hint_grids"] == hints.grids(1, "STRONG", "MEANING", lex.solve("STRONG", "MEANING"), [])
    again = alice.post(GAMES, json={"mode": "archive", "date": "2026-10-10", "hints": ["counts"]})
    assert again.status_code == 200 and again.json()["hints"] == ["shade"]  # the open game comes back as it is


def test_a_finished_game_still_names_its_hints(alice: TestClient) -> None:
    game = start(alice, "counts")
    submit(alice, game, GE_AR)
    over = alice.post(f"{GAMES}/{game['game_id']}/end", json={}).json()
    assert over["game_over"] and over["hints"] == ["counts"] and over["hint_grids"]["counts"][4][0] == 1


# --- the board marks a score played with hints ---

def board(c: TestClient) -> list[tuple[str, int, bool]]:
    return [(e["nickname"], e["score"], e["hints"]) for e in c.get("/api/rankings?mode=free").json()["entries"]]


def ended_game(db_path: Path, nickname: str, score: int, hint_mask: int) -> None:
    """An ended free game with this score, and the board cache rebuilt as ending a game does."""
    conn = db.connect(db_path)
    (user,) = conn.execute("SELECT id FROM users WHERE nickname = ?", (nickname,)).fetchone()
    with db.tx(conn):
        conn.execute(
            "INSERT INTO games (id, user_id, mode, word1, word2, total_words, started_at, ended_at, score, hints)"
            " VALUES (?, ?, 'free', 'GARDEN', 'SUMMER', 9, '2026-10-11T10:00:00.000000Z', '2026-10-11T10:05:00.000000Z', ?, ?)",
            (str(uuid.uuid4()), user, score, hint_mask),
        )
        rankings.recompute_ranking(conn, user, "free", "2026-10")
    conn.close()


def test_the_board_marks_a_best_score_played_with_hints(player: Player, db_path: Path) -> None:
    alice = player("Alice")
    player("Bob")
    ended_game(db_path, "Alice", 4, 0b0100)
    ended_game(db_path, "Bob", 4, 0)
    assert board(alice) == [("Alice", 4, True), ("Bob", 4, False)]
    ended_game(db_path, "Alice", 4, 0)        # the same score without hints takes the mark off
    assert board(alice) == [("Alice", 4, False), ("Bob", 4, False)]
    ended_game(db_path, "Alice", 8, 0b0010)   # a better one with hints puts it back
    assert board(alice) == [("Alice", 8, True), ("Bob", 4, False)]
    ended_game(db_path, "Alice", 5, 0)        # a lower score changes nothing
    assert board(alice) == [("Alice", 8, True), ("Bob", 4, False)]


def test_ending_a_real_game_with_hints_marks_its_row(alice: TestClient) -> None:
    game = start(alice, "counts")
    submit(alice, game, GE_AR)
    alice.post(f"{GAMES}/{game['game_id']}/end", json={})
    assert board(alice) == [("Alice", 4, True)]
