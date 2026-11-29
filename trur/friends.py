"""The friends board: a small group joined by a short code (tasks/todo.md L7).

No accounts: the code is the membership. A player is in one group at most (`group_members.user_id` is the
primary key), anyone who has the code can join until the group is full, and the last member to leave
takes the group with them. The code is stored as it is, because every member has to be able to read it
out to the next friend; it opens nothing but nicknames and daily scores, which the public boards show too.

The board is read from `rankings`, as the public boards are, so flagged, unfinished and archive games
are left out the same way. Per member it shows today's daily score and the days won this month. A day is
won by every member who has that day's top score in the group, above 0. Today is not counted until it is
over, or the first to finish would lead for a few hours. Days count from the first of the month for
whoever is a member now, also the days before they joined. A hidden player is left out for everyone but
themselves, as on the public boards.

Days are UTC dates, as the daily challenge's are. This module never reads a clock. Stdlib only.
"""

import random
import sqlite3
import uuid
from datetime import date, datetime
from typing import TypedDict

from trur.db import iso, tx
from trur.errors import ApiError

CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O, 1/I: the code is read out and typed
CODE_LENGTH = 6
_CODE_TRIES = 20


class Member(TypedDict):
    rank: int
    nickname: str
    today: int | None  # today's finished daily; None = not played yet
    days_won: int
    you: bool


class Group(TypedDict):
    code: str
    date: str
    month: str
    max_members: int
    members: list[Member]


def normalize_code(text: str) -> str | None:
    """What a player typed, as stored: upper case, without spaces and hyphens. None if it can't be a code."""
    code = "".join(ch for ch in text.upper() if ch not in " -")
    if len(code) != CODE_LENGTH or any(ch not in CODE_ALPHABET for ch in code):
        return None
    return code


def _group_of(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT g.id, g.code FROM group_members m JOIN friend_groups g ON g.id = m.group_id WHERE m.user_id = ?",
        (user_id,),
    ).fetchone()


def _already_in_one() -> ApiError:
    return ApiError(409, "already_in_group", "You are in a group already. Leave it first.")


def create(conn: sqlite3.Connection, user_id: str, rng: random.Random, now: datetime) -> str:
    """A new group with the caller as its first member. Returns the code."""
    with tx(conn):
        if _group_of(conn, user_id) is not None:
            raise _already_in_one()
        for _ in range(_CODE_TRIES):
            code = "".join(rng.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            if conn.execute("SELECT 1 FROM friend_groups WHERE code = ?", (code,)).fetchone() is None:
                break
        else:  # 32^6 codes: this needs a broken rng
            raise ApiError(503, "try_again", "Could not make a code. Please try again.")
        group_id = str(uuid.uuid4())
        conn.execute("INSERT INTO friend_groups (id, code, created_at) VALUES (?, ?, ?)", (group_id, code, iso(now)))
        conn.execute("INSERT INTO group_members (user_id, group_id, joined_at) VALUES (?, ?, ?)", (user_id, group_id, iso(now)))
    return code


def join(conn: sqlite3.Connection, user_id: str, text: str, max_members: int, now: datetime) -> None:
    code = normalize_code(text)
    with tx(conn):
        if _group_of(conn, user_id) is not None:
            raise _already_in_one()
        group = None if code is None else conn.execute("SELECT id FROM friend_groups WHERE code = ?", (code,)).fetchone()
        if group is None:
            raise ApiError(404, "no_group", "No group has that code.")
        (size,) = conn.execute("SELECT COUNT(*) FROM group_members WHERE group_id = ?", (group["id"],)).fetchone()
        if size >= max_members:
            raise ApiError(409, "group_full", f"That group is full ({max_members} players).")
        conn.execute("INSERT INTO group_members (user_id, group_id, joined_at) VALUES (?, ?, ?)", (user_id, group["id"], iso(now)))


def leave(conn: sqlite3.Connection, user_id: str) -> None:
    """Leave the group, if any. A group without members is deleted, and its code with it."""
    with tx(conn):
        group = _group_of(conn, user_id)
        if group is None:
            return
        conn.execute("DELETE FROM group_members WHERE user_id = ?", (user_id,))
        conn.execute(
            "DELETE FROM friend_groups WHERE id = ? AND NOT EXISTS (SELECT 1 FROM group_members WHERE group_id = ?)",
            (group["id"], group["id"]),
        )


_MEMBERS = (
    "SELECT u.id, u.nickname, u.nickname_key FROM group_members m JOIN users u ON u.id = m.user_id"
    " WHERE m.group_id = ? AND (u.hidden = 0 OR u.id = ?)"
)
# The daily board's rows are the ones whose period is a day ('YYYY-MM-DD'); the month's rows are 'YYYY-MM'.
_SCORES = (
    "SELECT r.user_id, r.period, r.best_score FROM rankings r JOIN group_members m ON m.user_id = r.user_id"
    " WHERE m.group_id = ? AND r.game_mode = 'daily' AND r.period BETWEEN ? AND ? AND length(r.period) = 10"
)


def board(conn_ro: sqlite3.Connection, user_id: str, today: date, max_members: int) -> Group | None:
    """The caller's group, or None. Members by days won, then today's score, then nickname; ties share a rank."""
    group = _group_of(conn_ro, user_id)
    if group is None:
        return None
    members = {r["id"]: r for r in conn_ro.execute(_MEMBERS, (group["id"], user_id))}
    day = today.isoformat()
    by_day: dict[str, dict[str, int]] = {}
    for r in conn_ro.execute(_SCORES, (group["id"], f"{day[:7]}-01", day)):
        if r["user_id"] in members:
            by_day.setdefault(r["period"], {})[r["user_id"]] = r["best_score"]
    won = dict.fromkeys(members, 0)
    for period, scores in by_day.items():
        top = max(scores.values())
        if period == day or top <= 0:
            continue
        for member, score in scores.items():
            won[member] += score == top
    todays = by_day.get(day, {})
    order = sorted(members, key=lambda m: (-won[m], -todays.get(m, -1), members[m]["nickname_key"]))
    rows: list[Member] = []
    for i, m in enumerate(order):
        rank = rows[-1]["rank"] if rows and rows[-1]["days_won"] == won[m] else i + 1
        rows.append({"rank": rank, "nickname": members[m]["nickname"], "today": todays.get(m),
                     "days_won": won[m], "you": m == user_id})
    return {"code": group["code"], "date": day, "month": day[:7], "max_members": max_members, "members": rows}
