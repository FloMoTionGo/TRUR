"""The friends board: groups joined by a code, today's score and days won (tasks/todo.md L7)."""

import random
import sqlite3
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import FakeClock, db_snapshot, make_client, make_settings
from trur import friends
from trur.app import create_app

FRIENDS = "/api/friends"
JOIN = "/api/friends/join"
LEAVE = "/api/friends/leave"
TODAY = "2026-10-11"  # the FakeClock's day

Players = Callable[[str], TestClient]


def error(r) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def new_group(c: TestClient) -> str:
    r = c.post(FRIENDS, json={})
    assert r.status_code == 201, r.text
    return r.json()["code"]


def group(c: TestClient) -> dict | None:
    r = c.get(FRIENDS)
    assert r.status_code == 200, r.text
    return r.json()["group"]


def rows(c: TestClient) -> list[tuple]:
    return [(m["rank"], m["nickname"], m["today"], m["days_won"], m["you"]) for m in group(c)["members"]]


def score(db_path: Path, nickname: str, day: str, points: int) -> None:
    """What ending a daily game leaves on the boards: the day's row and the month's."""
    conn = sqlite3.connect(db_path)
    (user,) = conn.execute("SELECT id FROM users WHERE nickname = ?", (nickname,)).fetchone()
    for period in (day, day[:7]):
        conn.execute("INSERT OR REPLACE INTO rankings (user_id, game_mode, period, best_score) VALUES (?, 'daily', ?, ?)",
                     (user, period, points))
    conn.commit()
    conn.close()


# --- membership ---

def test_a_player_without_a_group_gets_none(player: Players) -> None:
    assert group(player("Alice")) is None


def test_the_board_needs_a_player(client: TestClient) -> None:
    assert error(client.get(FRIENDS)) == (401, "no_player")
    for path, body in ((FRIENDS, {}), (JOIN, {"code": "ABCDEF"}), (LEAVE, {})):
        assert error(client.post(path, json=body)) == (401, "no_player")


def test_a_new_group_has_a_readable_code_and_its_maker_in_it(player: Players) -> None:
    alice = player("Alice")
    code = new_group(alice)
    assert len(code) == friends.CODE_LENGTH and set(code) <= set(friends.CODE_ALPHABET)
    assert not set("01IO") & set(friends.CODE_ALPHABET)
    g = group(alice)
    assert (g["code"], g["date"], g["month"], g["max_members"]) == (code, TODAY, TODAY[:7], 20)
    assert rows(alice) == [(1, "Alice", None, 0, True)]


def test_joining_takes_the_code_as_people_type_it(player: Players) -> None:
    alice, bob, cara = player("Alice"), player("Bob"), player("Cara")
    code = new_group(alice)
    assert bob.post(JOIN, json={"code": f" {code[:3].lower()}-{code[3:].lower()} "}).status_code == 204
    assert cara.post(JOIN, json={"code": code}).status_code == 204
    assert [m[1] for m in rows(alice)] == ["Alice", "Bob", "Cara"]
    assert [m[4] for m in rows(bob)] == [False, True, False]
    assert group(bob)["code"] == code  # every member can read the code out to the next friend


def test_a_wrong_code_and_a_malformed_one_get_the_same_answer(player: Players, db_path: Path) -> None:
    alice, bob = player("Alice"), player("Bob")
    code = new_group(alice)
    other = next(c for c in "23456789" if c != code[0]) + code[1:]
    before = db_snapshot(db_path)
    answers = [bob.post(JOIN, json={"code": c}) for c in (other, "ABC", "0OI1LL", "'; DROP TABLE users;--", "")]
    assert {error(r) for r in answers} == {(404, "no_group")}
    assert len({r.text for r in answers}) == 1
    assert db_snapshot(db_path) == before and group(bob) is None


def test_one_group_per_player(player: Players) -> None:
    alice, bob = player("Alice"), player("Bob")
    code_a, code_b = new_group(alice), new_group(bob)
    assert error(alice.post(FRIENDS, json={})) == (409, "already_in_group")
    assert error(alice.post(JOIN, json={"code": code_b})) == (409, "already_in_group")
    assert error(alice.post(JOIN, json={"code": code_a})) == (409, "already_in_group")
    assert [m[1] for m in rows(alice)] == ["Alice"] and [m[1] for m in rows(bob)] == ["Bob"]


def test_a_full_group_takes_nobody(app: FastAPI, db_path: Path, clock: FakeClock, garden_seed: int) -> None:
    small = create_app(make_settings(db_path.parent, friends_max_members=2), clock, random.Random(garden_seed))
    with make_client(small) as alice, make_client(small) as bob, make_client(small) as cara:
        for c, name in ((alice, "Alice"), (bob, "Bob"), (cara, "Cara")):
            assert c.post("/api/users", json={"nickname": name}).status_code == 201
        code = new_group(alice)
        assert bob.post(JOIN, json={"code": code}).status_code == 204
        assert error(cara.post(JOIN, json={"code": code})) == (409, "group_full")
        assert bob.post(LEAVE, json={}).status_code == 204
        assert cara.post(JOIN, json={"code": code}).status_code == 204


def test_leaving_and_the_last_member_takes_the_group_along(player: Players, db_path: Path) -> None:
    alice, bob = player("Alice"), player("Bob")
    code = new_group(alice)
    bob.post(JOIN, json={"code": code})
    assert alice.post(LEAVE, json={}).status_code == 204
    assert group(alice) is None and [m[1] for m in rows(bob)] == ["Bob"]
    assert alice.post(LEAVE, json={}).status_code == 204  # leaving nothing is fine
    assert bob.post(LEAVE, json={}).status_code == 204
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT (SELECT COUNT(*) FROM friend_groups), (SELECT COUNT(*) FROM group_members)").fetchone() == (0, 0)
    conn.close()
    assert error(alice.post(JOIN, json={"code": code})) == (404, "no_group")  # the code died with the group


def test_deleting_a_player_removes_the_membership(player: Players, db_path: Path) -> None:
    alice, bob = player("Alice"), player("Bob")
    bob.post(JOIN, json={"code": new_group(alice)})
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("DELETE FROM users WHERE nickname = 'Bob'")
    conn.commit()
    conn.close()
    assert [m[1] for m in rows(alice)] == ["Alice"]


def test_bodies_are_strict(player: Players) -> None:
    alice = player("Alice")
    assert alice.post(FRIENDS, json={"code": "ABCDEF"}).status_code == 422
    assert alice.post(FRIENDS, json={"group_id": "x"}).status_code == 422
    assert alice.post(JOIN, json={"code": "A" * 33}).status_code == 422
    assert alice.post(JOIN, json={"code": "ABCDEF", "user_id": "x"}).status_code == 422
    assert alice.post(JOIN, json={}).status_code == 422
    assert alice.post(LEAVE, json={"user_id": "x"}).status_code == 422
    assert alice.post(JOIN, content="code=ABCDEF", headers={"content-type": "text/plain"}).status_code == 415
    assert alice.post(LEAVE, json={}, headers={"Origin": "https://evil.example"}).status_code == 403


# --- the board ---

def test_days_won_today_and_the_order(player: Players, db_path: Path) -> None:
    alice, bob, cara = player("Alice"), player("Bob"), player("Cara")
    code = new_group(alice)
    for c in (bob, cara):
        c.post(JOIN, json={"code": code})
    score(db_path, "Alice", "2026-10-01", 30)   # Alice alone: her day
    score(db_path, "Alice", "2026-10-02", 10)
    score(db_path, "Bob", "2026-10-02", 25)     # Bob's day
    score(db_path, "Alice", "2026-10-03", 16)   # a tie: both win it
    score(db_path, "Bob", "2026-10-03", 16)
    score(db_path, "Cara", "2026-10-03", 4)
    score(db_path, "Cara", "2026-10-04", 0)     # nobody wins a day with 0
    score(db_path, "Cara", "2026-09-30", 99)    # last month
    score(db_path, "Cara", TODAY, 50)           # today shows, but isn't won before it is over
    score(db_path, "Bob", TODAY, 20)
    assert rows(alice) == [
        (1, "Bob", 20, 2, False),      # 2 days each: today's score orders the tie, the rank is shared
        (1, "Alice", None, 2, True),
        (3, "Cara", 50, 0, False),
    ]


def test_the_board_shows_only_the_callers_group(player: Players, db_path: Path) -> None:
    alice, bob, cara = player("Alice"), player("Bob"), player("Cara")
    new_group(alice)
    bob.post(JOIN, json={"code": new_group(cara)})
    score(db_path, "Cara", "2026-10-02", 40)
    score(db_path, "Alice", "2026-10-02", 10)
    assert rows(alice) == [(1, "Alice", None, 1, True)]  # Cara's 40 is another group's
    assert rows(bob) == [(1, "Cara", None, 1, False), (2, "Bob", None, 0, True)]


def test_a_hidden_member_is_left_out_for_the_others(player: Players, db_path: Path) -> None:
    alice, bob = player("Alice"), player("Bob")
    bob.post(JOIN, json={"code": new_group(alice)})
    score(db_path, "Bob", "2026-10-02", 40)
    score(db_path, "Alice", "2026-10-02", 10)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE users SET hidden = 1 WHERE nickname = 'Bob'")
    conn.commit()
    conn.close()
    assert rows(alice) == [(1, "Alice", None, 1, True)]
    assert [m[1] for m in rows(bob)] == ["Bob", "Alice"]  # they still see their own numbers


def test_a_real_daily_game_reaches_the_board(player: Players) -> None:
    alice = player("Alice")
    new_group(alice)
    game = alice.post("/api/games", json={"mode": "daily"}).json()
    alice.post(f"/api/games/{game['game_id']}/end", json={})
    assert rows(alice) == [(1, "Alice", 0, 0, True)]  # ended with no word: played, 0 points


# --- rate limits ---

def test_code_tries_are_limited_per_player_and_per_ip(db_path: Path, clock: FakeClock, garden_seed: int) -> None:
    limited = create_app(
        make_settings(db_path.parent, rl_group_joins_per_player_hour=3, rl_group_joins_per_ip_hour=5, rl_groups_per_player_hour=1),
        clock, random.Random(garden_seed),
    )
    with make_client(limited) as alice, make_client(limited) as bob, make_client(limited) as cara:
        for c, name in ((alice, "Alice"), (bob, "Bob"), (cara, "Cara")):
            assert c.post("/api/users", json={"nickname": name}).status_code == 201
        code = new_group(alice)
        for _ in range(3):
            assert error(bob.post(JOIN, json={"code": "222222"})) == (404, "no_group")
        r = bob.post(JOIN, json={"code": code})  # the fourth try is refused even with the right code
        assert error(r) == (429, "rate_limited") and r.headers["retry-after"] == "3600"
        assert group(bob) is None
        for _ in range(2):
            assert error(cara.post(JOIN, json={"code": "222222"})) == (404, "no_group")
        assert error(cara.post(JOIN, json={"code": code})) == (429, "rate_limited")  # the IP's five are used up
        clock.advance(3600)
        assert bob.post(JOIN, json={"code": code}).status_code == 204
        alice.post(LEAVE, json={})
        new_group(alice)  # an hour on, Alice may start one again
        alice.post(LEAVE, json={})
        assert error(alice.post(FRIENDS, json={})) == (429, "rate_limited")  # but only one an hour here


def test_normalize_code() -> None:
    assert friends.normalize_code(" ab2-cd3 ") == "AB2CD3"
    for bad in ("", "AB2CD", "AB2CD34", "AB0CD3", "AB2CDÄ", "AB2 CD"):
        assert friends.normalize_code(bad) is None
