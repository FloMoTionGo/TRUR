"""Daily pairs: import the workflow's JSON, make sure a day has a pair, past answers (docs/architecture.md §2).

Stdlib only. The JSON is untrusted input (S10): it's read from one fixed source with a timeout and
a size cap, and every entry is validated. Nothing here raises on a bad source: the fallback picker
fills the gap, so the game never stops for lack of a daily pair.
"""

import logging
import random
import sqlite3
import threading
import urllib.request
from datetime import date
from pathlib import Path
from typing import NamedTuple

from trur.config import Settings
from trur.errors import ApiError
from trur.solver import (
    DailyEntry, Lexicon, is_win_word, pair_key, parse_daily_json, pick_pair, points, validate_daily_entry,
)

log = logging.getLogger("trur")

_lock = threading.Lock()  # one picker at a time; the app runs as a single process (--workers 1)


def _read_source(s: Settings) -> bytes:
    """The raw JSON, at most daily_fetch_max_bytes. OSError or ValueError on any failure."""
    cap = s.daily_fetch_max_bytes
    if s.daily_json_source.lower().startswith("https://"):
        with urllib.request.urlopen(s.daily_json_source, timeout=s.daily_fetch_timeout_s) as response:
            raw = response.read(cap + 1)
    else:
        with Path(s.daily_json_source).open("rb") as f:
            raw = f.read(cap + 1)
    if len(raw) > cap:
        raise ValueError(f"daily JSON is over {cap} bytes")
    return raw


def read_daily_entries(lex: Lexicon, s: Settings) -> list[DailyEntry]:
    """Every valid entry in the JSON. Logs and skips bad entries; logs and returns [] if the source fails."""
    try:
        items = parse_daily_json(_read_source(s))
    except (OSError, ValueError) as exc:  # includes timeouts, HTTP errors and bad JSON
        log.error("daily JSON could not be read: %s", type(exc).__name__)
        return []
    entries = []
    for i, item in enumerate(items):
        entry = validate_daily_entry(lex, item)
        if entry is None:
            log.warning("daily JSON entry %d skipped: not a valid pair", i)  # the content itself isn't logged
        else:
            entries.append(entry)
    return entries


def import_daily(conn: sqlite3.Connection, lex: Lexicon, s: Settings) -> list[DailyEntry]:
    """Store the JSON's valid entries as 'workflow'. A stored date is never overwritten. Returns the entries."""
    entries = read_daily_entries(lex, s)
    conn.executemany(
        "INSERT OR IGNORE INTO daily_challenges (date, word1, word2, picked_by) VALUES (?, ?, ?, 'workflow')",
        [(e.date.isoformat(), e.word1, e.word2) for e in entries],
    )
    return entries


def get_daily_pair(conn: sqlite3.Connection, day: date) -> DailyEntry | None:
    row = conn.execute("SELECT word1, word2 FROM daily_challenges WHERE date = ?", (day.isoformat(),)).fetchone()
    return None if row is None else DailyEntry(day, row["word1"], row["word2"])


def ensure_daily_pair(conn: sqlite3.Connection, lex: Lexicon, s: Settings, rng: random.Random, day: date) -> DailyEntry:
    """The day's pair: stored, else imported from the JSON, else a fallback pick that has never been used.

    503 no_pair_available if no unused qualifying pair is left.
    """
    found = get_daily_pair(conn, day)
    if found is not None:
        return found
    with _lock:
        found = get_daily_pair(conn, day)  # another request may have filled it while we waited
        if found is not None:
            return found
        planned = import_daily(conn, lex, s)
        found = get_daily_pair(conn, day)
        if found is not None:
            return found
        used = {pair_key(r["word1"], r["word2"]) for r in conn.execute("SELECT word1, word2 FROM daily_challenges")}
        used |= {pair_key(e.word1, e.word2) for e in planned}  # don't take a pair the workflow has planned
        try:
            word1, word2, _ = pick_pair(
                lex, rng, lambda w1, w2, answers: pair_key(w1, w2) not in used and any(map(is_win_word, answers))
            )
        except LookupError:
            raise ApiError(503, "no_pair_available", "No daily pair is available right now. Please try again.") from None
        conn.execute(
            "INSERT OR IGNORE INTO daily_challenges (date, word1, word2, picked_by) VALUES (?, ?, ?, 'fallback')",
            (day.isoformat(), word1, word2),
        )
        log.warning("no daily pair for %s; picked a fallback pair", day.isoformat())
    return get_daily_pair(conn, day)


# --- how rare each word was (todo L5) ---

class Rarity(NamedTuple):
    players: int            # that day's players: unflagged games of visible players with a word found
    found_by: dict[str, int]  # word → how many of them found it


class RarityCache:
    """A closed day's rarity, counted once and kept in memory until the process ends.

    A closed day takes no more submissions, so the numbers only change when an admin flags a game or
    hides a player afterwards; that shows after the next restart. One process only (--workers 1).
    """

    KEEP = 400  # days; the oldest read goes first

    def __init__(self) -> None:
        self._days: dict[str, Rarity] = {}
        self._lock = threading.Lock()

    def get(self, conn: sqlite3.Connection, day: date) -> Rarity:
        key = day.isoformat()
        with self._lock:
            cached = self._days.get(key)
            if cached is None:
                cached = self._days[key] = _count_rarity(conn, key)
                if len(self._days) > self.KEEP:
                    del self._days[next(iter(self._days))]
            return cached


# Hidden players and flagged games are left out, as on the boards; so are archive games.
_RARITY = (
    "SELECT s.word, COUNT(*) AS n, (SELECT COUNT(DISTINCT g2.user_id) FROM games g2 JOIN users u2 ON u2.id = g2.user_id"
    "   WHERE g2.daily_date = :day AND g2.archive = 0 AND g2.flagged = 0 AND u2.hidden = 0"
    "   AND EXISTS (SELECT 1 FROM submissions s2 WHERE s2.game_id = g2.id AND s2.is_valid = 1)) AS players"
    " FROM submissions s JOIN games g ON g.id = s.game_id JOIN users u ON u.id = g.user_id"
    " WHERE g.daily_date = :day AND g.archive = 0 AND g.flagged = 0 AND u.hidden = 0 AND s.is_valid = 1 GROUP BY s.word"
)


def _count_rarity(conn: sqlite3.Connection, day: str) -> Rarity:
    rows = conn.execute(_RARITY, {"day": day}).fetchall()
    return Rarity(rows[0]["players"] if rows else 0, {r["word"]: r["n"] for r in rows})


def share(found_by: int, players: int) -> int:
    """The percentage of players who found a word. Never 0 for a word somebody found."""
    return max(1, round(100 * found_by / players)) if found_by else 0


def rarest_found(
    conn: sqlite3.Connection, cache: RarityCache, user_id: str, today: date, since: date, min_players: int,
) -> dict | None:
    """The rarest word the player found in a closed daily from `since` on: the lowest share, then the
    longest word, then A–Z. Only days with enough players count, and none of the player's flagged games."""
    best: tuple[int, int, str, str] | None = None
    for row in conn.execute(
        "SELECT g.daily_date, s.word FROM submissions s JOIN games g ON g.id = s.game_id"
        " WHERE g.user_id = ? AND g.mode = 'daily' AND g.archive = 0 AND g.flagged = 0 AND s.is_valid = 1"
        " AND g.daily_date >= ? AND g.daily_date < ?",
        (user_id, since.isoformat(), today.isoformat()),
    ):
        rarity = cache.get(conn, date.fromisoformat(row["daily_date"]))
        if rarity.players < min_players or row["word"] not in rarity.found_by:
            continue  # too few players, or the player is hidden and so not in the count
        candidate = (share(rarity.found_by[row["word"]], rarity.players), -len(row["word"]), row["word"], row["daily_date"])
        if best is None or candidate < best:
            best = candidate
    return None if best is None else {"word": best[2], "share": best[0], "date": best[3]}


def day_summary(conn: sqlite3.Connection, lex: Lexicon, user_id: str | None, day: date, today: date) -> dict:
    """A past day without its answers: the pair, how many words, and whether the caller has a game on it.

    `game` is "daily" (played live), "archive" (replayed, over), "open" (an archive game still running) or
    null. The page asks this first, so it can offer "Play this day" before any answer is on the screen.
    """
    if day >= today:
        raise ApiError(403, "day_not_over", "Answers are published after midnight UTC.")
    entry = get_daily_pair(conn, day)
    if entry is None:
        raise ApiError(404, "not_found", "There was no daily challenge on that day.")
    game = None
    if user_id is not None:
        row = conn.execute(
            "SELECT archive, ended_at FROM games WHERE user_id = ? AND daily_date = ?", (user_id, day.isoformat())
        ).fetchone()
        if row is not None:
            game = "daily" if not row["archive"] else "open" if row["ended_at"] is None else "archive"
    return {"date": day.isoformat(), "word1": entry.word1, "word2": entry.word2,
            "total_words": len(lex.solve(entry.word1, entry.word2)), "game": game}


def daily_answers(
    conn: sqlite3.Connection, lex: Lexicon, user_id: str | None, day: date, today: date,
    cache: RarityCache | None = None, min_players: int = 0, ended_at: str = "",
) -> dict:
    """A past day's full answer list, plus the caller's own finds. Today and later stay hidden (S3).

    With a cache, each word also says what share of that day's players found it, if the day had at least
    min_players of them. Below that nothing about shares is sent, so a share never points at one person.
    """
    if day >= today:
        raise ApiError(403, "day_not_over", "Answers are published after midnight UTC.")
    entry = get_daily_pair(conn, day)
    if entry is None:
        raise ApiError(404, "not_found", "There was no daily challenge on that day.")
    answers = lex.solve(entry.word1, entry.word2)
    found = None
    if user_id is not None:
        game = conn.execute(
            "SELECT id FROM games WHERE user_id = ? AND daily_date = ?", (user_id, day.isoformat())
        ).fetchone()
        if game is not None:
            # Seeing the answers ends an archive game on that day: it can't go on with the list open.
            conn.execute(
                "UPDATE games SET ended_at = ? WHERE id = ? AND archive = 1 AND ended_at IS NULL", (ended_at, game["id"])
            )
            found = [r["word"] for r in conn.execute(
                "SELECT word FROM submissions WHERE game_id = ? AND is_valid = 1 ORDER BY id", (game["id"],)
            )]
    words: list[dict] = [{"word": w, "points": points(w)} for w in sorted(answers, key=lambda w: (-points(w), w))]
    out = {
        "date": day.isoformat(),
        "word1": entry.word1,
        "word2": entry.word2,
        "total_words": len(answers),
        "words": words,
        "found": found,
    }
    rarity = cache.get(conn, day) if cache is not None else None
    if rarity is not None and rarity.players >= max(1, min_players):
        out["players"] = rarity.players
        for item in words:
            item["share"] = share(rarity.found_by.get(item["word"], 0), rarity.players)
    return out
