"""The game service: create, resume and end games (docs/architecture.md §2). Stdlib only.

The server is authoritative: it picks the grid, rebuilds words from tile coordinates and keeps
the score. Answers never leave the server for an open game (S12); `missed_words` is filled in
only once a free game is over. A game is checked for plausibility and ranked when it ends (S4).
"""

import json
import random
import sqlite3
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, TypedDict

from trur import daily, db, hints, rankings
from trur.config import Settings
from trur.errors import ApiError
from trur.solver import MAX_TRIES, WIN_LETTERS, Lexicon, Tile, is_win_word, pick_pair, points, word_from_tiles

Mode = Literal["free", "daily"]  # as stored; an archive game is a daily game with games.archive = 1
EndReason = Literal["player", "tries", "all_found", "replaced", "day_closed"]


class FoundWord(TypedDict):
    word: str
    points: int


class Rank(TypedDict):
    name: str
    points: int  # the score that reaches it


# Ranks inside one grid (todo L3): each is reached at a share of the points of all answers, in percent.
# The names and shares are a first proposal; the owner hasn't confirmed them.
RANKS: tuple[tuple[str, int], ...] = (
    ("Apprentice", 5), ("Builder", 15), ("Crafter", 30), ("Architect", 50), ("Master", 70),
)


def rank_thresholds(total_points: int | None) -> list[Rank] | None:
    """The ranks in points, lowest first, each above the one before. None for a game without a stored total.

    Only sums leave the server, never a word. On a tiny grid, ranks that would need more than every
    answer are left out.
    """
    if total_points is None:
        return None
    ranks: list[Rank] = []
    floor = 0
    for name, percent in RANKS:
        floor = max(floor + 1, -(-total_points * percent // 100))  # rounded up
        if floor <= total_points:
            ranks.append({"name": name, "points": floor})
    return ranks


def total_points(answers: tuple[str, ...]) -> int:
    return sum(points(word) for word in answers)


def length_totals(answers: tuple[str, ...]) -> dict[str, int]:
    """How many answers there are of each length, for the daily share's ladder (todo L2).

    Keys are the letters, "4", "6", "8" and "10", the last one for ten or more (WIN_LETTERS). Counts only,
    never a word, and only for a daily game that is over.
    """
    totals: dict[str, int] = {}
    for word in answers:
        key = str(min(len(word), WIN_LETTERS))
        totals[key] = totals.get(key, 0) + 1
    return dict(sorted(totals.items(), key=lambda kv: int(kv[0])))


class GameState(TypedDict):
    game_id: str
    mode: Literal["free", "daily", "archive"]  # "archive": a past day replayed (todo L6); it counts nowhere
    daily_date: str | None
    word1: str  # columns
    word2: str  # rows
    tries_left: int
    total_words: int
    found: list[FoundWord]  # submission order
    found_count: int
    score: int
    won: bool
    game_over: bool
    missed_words: list[str] | None  # free play only, once the game is over
    ranks: list[Rank] | None  # None for games from before ranks existed
    hints: list[hints.Name]  # what the game was started with (todo H1); never on a daily game
    hint_grids: hints.Grids | None  # the numbers those hints show, for the words still to find
    length_totals: dict[str, int] | None  # answers per length, for the share's ladder: a finished daily game only


class SubmitResult(TypedDict):
    status: Literal["accepted", "duplicate", "rejected"]
    word: str
    points: int  # 0 unless accepted
    score: int
    tries_left: int
    found_count: int
    total_words: int
    won: bool
    game_over: bool
    missed_words: list[str] | None
    hint_grids: hints.Grids | None  # after this word
    length_totals: dict[str, int] | None


def create_game(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, rng: random.Random, user_id: str, mode: Mode, now: datetime,
    hint_mask: int = 0,
) -> tuple[GameState, bool]:
    """Start a game. The bool is True when a game was created. `hint_mask` is for free play only.

    Free: a new game, ending the player's open one as `replaced`. Daily: today's game, created on the
    first call and returned (open or over) on every later one, so each player gets one per day.
    """
    sweep_abandoned(conn, lex, s, now, user_id)
    today = now.date()
    if mode == "daily":
        return _daily_game(conn, lex, s, rng, user_id, now)
    try:
        todays = daily.ensure_daily_pair(conn, lex, s, rng, today)
        excluded = {todays.word1, todays.word2}
    except ApiError:
        excluded = set()  # no daily pair to protect; free play still works
    def accept(w1: str, w2: str, found: tuple[str, ...]) -> bool:
        if w1 in excluded or w2 in excluded or len(found) < s.min_free_words:
            return False
        return not s.max_free_words or len(found) <= s.max_free_words
    try:  # the picker runs outside the transaction: it can take a while and needs no lock
        word1, word2, answers = pick_pair(lex, rng, accept)
    except LookupError:
        raise ApiError(503, "no_pair_available", "No word pair is available right now. Please try again.") from None
    game_id = str(uuid.uuid4())
    with db.tx(conn):
        day_start = datetime.combine(today, time(), timezone.utc)
        (started_today,) = conn.execute(  # every free start counts, however the game ended (S6)
            "SELECT COUNT(*) FROM games WHERE user_id = ? AND mode = 'free' AND started_at >= ? AND started_at < ?",
            (user_id, db.iso(day_start), db.iso(day_start + timedelta(days=1))),
        ).fetchone()
        if started_today >= s.free_games_per_day:  # checked before the open game is touched
            raise ApiError(429, "limit_reached", f"You've played {s.free_games_per_day} free games today. Come back after midnight UTC.")
        open_game = conn.execute(
            "SELECT * FROM games WHERE user_id = ? AND mode = 'free' AND ended_at IS NULL", (user_id,)
        ).fetchone()
        if open_game is not None:
            _end(conn, lex, s, open_game, "replaced", now)
        conn.execute(
            "INSERT INTO games (id, user_id, mode, word1, word2, total_words, total_points, started_at, hints) "
            "VALUES (?, ?, 'free', ?, ?, ?, ?, ?, ?)",
            (game_id, user_id, word1, word2, len(answers), total_points(answers), db.iso(now), hint_mask),
        )
        _log_event(conn, user_id, game_id, "game_started", _started("free", hint_mask), now)
        game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _state(conn, lex, game), True


def _daily_game(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, rng: random.Random, user_id: str, now: datetime
) -> tuple[GameState, bool]:
    """Today's daily game for this player. The SELECT and INSERT share one IMMEDIATE transaction, so two
    parallel starts give one row (and UNIQUE (user_id, daily_date) backs that up)."""
    entry = daily.ensure_daily_pair(conn, lex, s, rng, now.date())
    with db.tx(conn):
        game = conn.execute(
            "SELECT * FROM games WHERE user_id = ? AND daily_date = ?", (user_id, entry.date.isoformat())
        ).fetchone()
        if game is not None:
            return _state(conn, lex, game), False
        game_id = str(uuid.uuid4())
        answers = lex.solve(entry.word1, entry.word2)
        conn.execute(
            "INSERT INTO games (id, user_id, mode, daily_date, word1, word2, total_words, total_points, started_at) "
            "VALUES (?, ?, 'daily', ?, ?, ?, ?, ?, ?)",
            (game_id, user_id, entry.date.isoformat(), entry.word1, entry.word2,
             len(answers), total_points(answers), db.iso(now)),
        )
        _log_event(conn, user_id, game_id, "game_started", {"mode": "daily"}, now)
        game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _state(conn, lex, game), True


def archive_game(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, user_id: str, day: date, now: datetime, hint_mask: int = 0
) -> tuple[GameState, bool]:
    """Replay a past day's pair (todo L6). The bool is True when a game was created.

    Only for a day the player has no game on: a day played live can't be replayed, and an archive game
    that is over stays over. An open one is returned as it is, with the hints it has. Starting one ends the player's other open
    archive game, so there is one at a time. It reaches no board, no streak and no rarity share.
    """
    sweep_abandoned(conn, lex, s, now, user_id)
    if day >= now.date():
        raise ApiError(403, "day_not_over", "Only a past day can be replayed.")
    entry = daily.get_daily_pair(conn, day)
    if entry is None:
        raise ApiError(404, "not_found", "There was no daily challenge on that day.")
    with db.tx(conn):
        game = conn.execute(
            "SELECT * FROM games WHERE user_id = ? AND daily_date = ?", (user_id, day.isoformat())
        ).fetchone()
        if game is not None:
            if game["archive"] and game["ended_at"] is None:
                return _state(conn, lex, game), False
            raise ApiError(409, "already_played", "You've already played that day.")
        for other in conn.execute(
            "SELECT * FROM games WHERE user_id = ? AND archive = 1 AND ended_at IS NULL", (user_id,)
        ).fetchall():
            _end(conn, lex, s, other, "replaced", now)
        game_id = str(uuid.uuid4())
        answers = lex.solve(entry.word1, entry.word2)
        conn.execute(
            "INSERT INTO games (id, user_id, mode, daily_date, word1, word2, total_words, total_points, started_at, archive, hints)"
            " VALUES (?, ?, 'daily', ?, ?, ?, ?, ?, ?, 1, ?)",
            (game_id, user_id, day.isoformat(), entry.word1, entry.word2, len(answers), total_points(answers), db.iso(now), hint_mask),
        )
        _log_event(conn, user_id, game_id, "game_started", _started("archive", hint_mask), now)
        game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _state(conn, lex, game), True


def current_game(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, user_id: str, mode: Mode, now: datetime
) -> GameState | None:
    """The player's open game in this mode, so a reload can resume it."""
    sweep_abandoned(conn, lex, s, now, user_id)  # a game from a past day is closed, not resumed
    game = conn.execute(
        "SELECT * FROM games WHERE user_id = ? AND mode = ? AND archive = 0 AND ended_at IS NULL", (user_id, mode)
    ).fetchone()
    return None if game is None else _state(conn, lex, game)


def submit(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, user_id: str, game_id: str, tiles: list[Tile], now: datetime
) -> SubmitResult:
    """Check one word, all in one IMMEDIATE transaction, so parallel submits can't score twice or beat the 3 tries (S5).

    `day_closed` and `game_over` are raised after COMMIT, so a game closed by the day check stays closed.
    """
    closed = None
    with db.tx(conn):
        game = _load_owned(conn, user_id, game_id)
        if _day_over(game, now):
            _end(conn, lex, s, game, "day_closed", now)
            closed = ApiError(409, "day_closed", "This game's day is over, so the game has been closed.")
        elif game["ended_at"] is not None:
            closed = ApiError(409, "game_over", "This game is over.")
        else:
            result = _check_word(conn, lex, s, game, tiles, now)
    if closed is not None:
        raise closed
    return result


def end_by_player(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, user_id: str, game_id: str, now: datetime
) -> GameState:
    """The player presses End game. Same order of checks as submit: ownership, the day, already over."""
    closed = None
    with db.tx(conn):
        game = _load_owned(conn, user_id, game_id)
        if _day_over(game, now):
            _end(conn, lex, s, game, "day_closed", now)
            closed = ApiError(409, "day_closed", "This game's day is over, so the game has been closed.")
        elif game["ended_at"] is not None:
            closed = ApiError(409, "game_over", "This game is over.")
        else:
            _end(conn, lex, s, game, "player", now)
            state = _state(conn, lex, conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone())
    if closed is not None:
        raise closed
    return state


def sweep_abandoned(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, now: datetime, user_id: str | None = None
) -> int:
    """Close open games whose UTC day is over, with their current score (reason day_closed).

    There's no timer, because the machine stops when idle: this runs at startup, before a board
    is served, and whenever a request touches a player's games. Returns how many were closed.
    """
    today = now.date().isoformat()
    sql = (
        "SELECT * FROM games WHERE ended_at IS NULL"
        " AND ((mode = 'daily' AND archive = 0 AND daily_date < ?)"
        "  OR ((mode = 'free' OR archive = 1) AND substr(started_at, 1, 10) < ?))"  # archive: the day it was started
    )
    params: tuple = (today, today)
    if user_id is not None:
        sql += " AND user_id = ?"
        params += (user_id,)
    with db.tx(conn):
        stale = conn.execute(sql, params).fetchall()
        for game in stale:
            _end(conn, lex, s, game, "day_closed", now)
    return len(stale)


def is_implausible(found: int, total: int, cells: int, minutes: float, s: Settings) -> bool:
    """The S4 check when a game ends (§8 item 9). `minutes` runs from the start to the last valid word.

    The word-share rule applies only with the timing rule and only on big grids, because every
    complete game finds 100 %.
    """
    wpm = found / max(0.5, minutes)
    too_fast = wpm > s.plaus_max_wpm and found >= s.plaus_min_words
    too_complete = cells >= s.plaus_min_cells and found >= s.plaus_found_ratio * total and wpm > s.plaus_soft_wpm
    return too_fast or too_complete


def log_client_events(conn: sqlite3.Connection, user_id: str, events: list[dict], now: datetime) -> None:
    """Store a batch of client events (tile clicks). 404 and nothing stored if any game isn't the player's (S2)."""
    with db.tx(conn):
        for game_id in {e["game_id"] for e in events}:
            _load_owned(conn, user_id, game_id)
        for e in events:
            payload = {k: v for k, v in e.items() if k not in ("type", "game_id")}
            _log_event(conn, user_id, e["game_id"], e["type"], payload, now)


def pick_match_pair(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, rng: random.Random, today: date
) -> tuple[str, str, tuple[str, ...]]:
    """A multiplayer board (docs/multiplayer.md §3.5): at least MIN_MATCH_WORDS answers, and neither
    word one of today's or tomorrow's daily words, because match results list every word and
    tomorrow's pair is public about 3 hours early. LookupError if no pair qualifies.

    Tomorrow's pair comes from the DB, after an import if it's missing; if it hasn't been picked at
    all, there's nothing to exclude.
    """
    excluded: set[str] = set()
    try:
        todays = daily.ensure_daily_pair(conn, lex, s, rng, today)
        excluded |= {todays.word1, todays.word2}
    except ApiError:
        pass  # no daily pair to protect
    tomorrow = today + timedelta(days=1)
    entry = daily.get_daily_pair(conn, tomorrow)
    if entry is None:
        daily.import_daily(conn, lex, s)
        entry = daily.get_daily_pair(conn, tomorrow)
    if entry is not None:
        excluded |= {entry.word1, entry.word2}
    return pick_pair(lex, rng, lambda w1, w2, answers: not {w1, w2} & excluded and len(answers) >= s.min_match_words)


# --- private helpers ---

def _load_owned(conn: sqlite3.Connection, user_id: str, game_id: str) -> sqlite3.Row:
    """The game, if it belongs to this player. Someone else's game looks exactly like a missing one (S2)."""
    game = conn.execute("SELECT * FROM games WHERE id = ? AND user_id = ?", (game_id, user_id)).fetchone()
    if game is None:
        raise ApiError(404, "not_found", "There is no such game.")
    return game


def _day_over(game: sqlite3.Row, now: datetime) -> bool:
    """A game belongs to its UTC day (daily: daily_date; free and archive: the started_at date) and closes at midnight."""
    day = game["started_at"][:10] if game["archive"] else game["daily_date"] or game["started_at"][:10]
    return day < now.date().isoformat()


def _check_word(
    conn: sqlite3.Connection, lex: Lexicon, s: Settings, game: sqlite3.Row, tiles: list[Tile], now: datetime
) -> SubmitResult:
    try:
        word = word_from_tiles(game["word1"], game["word2"], tiles, lex.max_tiles)
    except ValueError:
        raise ApiError(422, "invalid_tiles", "Those tiles aren't a valid selection on this grid.") from None
    month = (game["daily_date"] or game["started_at"])[:7]  # the game's month decides its board
    found_before = conn.execute(
        "SELECT 1 FROM submissions WHERE game_id = ? AND word = ? AND is_valid = 1", (game["id"], word)
    ).fetchone()
    gained = 0
    if found_before is not None:
        status = "duplicate"  # no row, no try used
    elif word in lex.words:
        status, gained = "accepted", points(word)
        conn.execute(
            "INSERT INTO submissions (user_id, game_id, game_mode, word, is_valid, points, submitted_at, month) "
            "VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
            (game["user_id"], game["id"], game["mode"], word, gained, db.iso(now), month),
        )
        won = game["mode"] == "daily" and not game["archive"] and is_win_word(word)
        conn.execute("UPDATE games SET score = score + ?, won = MAX(won, ?) WHERE id = ?", (gained, int(won), game["id"]))
        found = conn.execute("SELECT COUNT(*) FROM submissions WHERE game_id = ? AND is_valid = 1", (game["id"],)).fetchone()[0]
        if found >= game["total_words"]:
            _end(conn, lex, s, game, "all_found", now)
    else:
        status = "rejected"
        conn.execute(
            "INSERT INTO submissions (user_id, game_id, game_mode, word, is_valid, points, submitted_at, month) "
            "VALUES (?, ?, ?, ?, 0, 0, ?, ?)",
            (game["user_id"], game["id"], game["mode"], word, db.iso(now), month),
        )
        conn.execute("UPDATE games SET wrong_count = wrong_count + 1 WHERE id = ?", (game["id"],))
        if game["wrong_count"] + 1 >= MAX_TRIES:
            _end(conn, lex, s, game, "tries", now)
    _log_event(conn, game["user_id"], game["id"], f"word_{status}", {"word": word, "points": gained}, now)
    state = _state(conn, lex, conn.execute("SELECT * FROM games WHERE id = ?", (game["id"],)).fetchone())
    return {
        "status": status,
        "word": word,
        "points": gained,
        "score": state["score"],
        "tries_left": state["tries_left"],
        "found_count": state["found_count"],
        "total_words": state["total_words"],
        "won": state["won"],
        "game_over": state["game_over"],
        "missed_words": state["missed_words"],
        "hint_grids": state["hint_grids"],
        "length_totals": state["length_totals"],
    }


def _end(conn: sqlite3.Connection, lex: Lexicon, s: Settings, game: sqlite3.Row, reason: EndReason, now: datetime) -> None:
    """Close a game with its current score. Runs inside the caller's transaction."""
    cur = conn.execute("UPDATE games SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.iso(now), game["id"]))
    if cur.rowcount == 0:
        return  # already closed by a request that got there first
    found, last = conn.execute(
        "SELECT COUNT(*), MAX(submitted_at) FROM submissions WHERE game_id = ? AND is_valid = 1", (game["id"],)
    ).fetchone()
    minutes = (datetime.fromisoformat(last) - datetime.fromisoformat(game["started_at"])).total_seconds() / 60 if last else 0.0
    cells = len(game["word1"]) * len(game["word2"])
    flagged = is_implausible(found, game["total_words"], cells, minutes, s)
    conn.execute("UPDATE games SET flagged = ? WHERE id = ?", (int(flagged), game["id"]))
    for period in rankings.periods(game):
        rankings.recompute_ranking(conn, game["user_id"], game["mode"], period)
    ended = conn.execute("SELECT score, flagged FROM games WHERE id = ?", (game["id"],)).fetchone()
    payload = {"reason": reason, "score": ended["score"], "flagged": bool(ended["flagged"])}
    _log_event(conn, game["user_id"], game["id"], "game_ended", payload, now)


def _started(mode: str, hint_mask: int) -> dict:
    """The game_started payload: hints are named only when there are some."""
    return {"mode": mode, "hints": hints.from_mask(hint_mask)} if hint_mask else {"mode": mode}


def _log_event(
    conn: sqlite3.Connection, user_id: str, game_id: str, type_: str, payload: dict, now: datetime
) -> None:
    """One row in the gameplay log. Runs inside the caller's transaction; the payload never holds an IP."""
    conn.execute(
        "INSERT INTO events (user_id, game_id, type, payload, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, game_id, type_, json.dumps(payload, separators=(",", ":")), db.iso(now)),
    )


def _state(conn: sqlite3.Connection, lex: Lexicon, game: sqlite3.Row) -> GameState:
    found: list[FoundWord] = [
        {"word": r["word"], "points": r["points"]}
        for r in conn.execute(
            "SELECT word, points FROM submissions WHERE game_id = ? AND is_valid = 1 ORDER BY id", (game["id"],)
        )
    ]
    over = game["ended_at"] is not None
    return {
        "game_id": game["id"],
        "mode": "archive" if game["archive"] else game["mode"],
        "daily_date": game["daily_date"],
        "word1": game["word1"],
        "word2": game["word2"],
        "tries_left": MAX_TRIES - game["wrong_count"],
        "total_words": game["total_words"],  # stored at creation, so a dictionary change can't shift it
        "found": found,
        "found_count": len(found),
        "score": game["score"],
        "won": bool(game["won"]),
        "game_over": over,
        # a past day's answers are public, so an archive game lists what was missed, as free play does
        "missed_words": _missed(lex, game, found) if over and (game["mode"] == "free" or game["archive"]) else None,
        "ranks": rank_thresholds(game["total_points"]),  # from the stored total, as total_words is
        "hints": hints.from_mask(game["hints"]),
        # counts for the share's ladder, once a daily game is over: a day's answers stay hidden until it ends
        "length_totals": length_totals(lex.solve(game["word1"], game["word2"]))
        if over and game["mode"] == "daily" and not game["archive"] else None,
        # solved only for a game with hints, so a game without them costs what it did before
        "hint_grids": hints.grids(game["hints"], game["word1"], game["word2"], lex.solve(game["word1"], game["word2"]),
                                  [f["word"] for f in found]) if game["hints"] else None,
    }


def _missed(lex: Lexicon, game: sqlite3.Row, found: list[FoundWord]) -> list[str]:
    """The answers not found, by points then A–Z."""
    got = {f["word"] for f in found}
    return sorted((w for w in lex.solve(game["word1"], game["word2"]) if w not in got), key=lambda w: (-points(w), w))
