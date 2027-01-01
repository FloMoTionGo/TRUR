"""Browser flows against the real page with a mocked API (docs/test-strategy.md §5, step 2).

The page is served by the live_server fixture; every /api/ request is answered by FakeApi through
page.route, so these flows don't depend on the backend's state.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest
from playwright.sync_api import ConsoleMessage, Page, Route

from tests.e2e.devices import Device, selected
from trur import games, hints, stats
from trur.solver import Lexicon, points, word_from_tiles


TODAY = "2026-10-11"  # the FakeClock start (tests/conftest.py)


def by_points(words) -> list[str]:
    """The server's answer order: points, then A–Z."""
    return sorted(words, key=lambda w: (-points(w), w))


def long_words(n: int) -> list[str]:
    """n distinct made-up answers of 4–12 letters, for long answer and missed-word lists."""
    letters = "AEIORSTLNDMC"
    return [
        "".join(letters[(i + 5 * k) % len(letters)] for k in range(4 + 2 * (i % 5))) + letters[i // len(letters) % len(letters)] * 2
        for i in range(n)
    ]


def long_board(n: int) -> list[tuple[str, int]]:
    """n ranking rows, best first."""
    return [(f"Player {i + 1}", 400 - 7 * i) for i in range(n)]


@dataclass
class FakeApi:
    lex: Lexicon
    word1: str = "GARDEN"
    word2: str = "SUMMER"
    found: list[str] = field(default_factory=list)
    tries: int = 3
    over: bool = False
    mode: str = "free"
    daily_date: str | None = None    # set with mode="daily"
    won: bool = False
    win_on_accept: bool = False      # the next accepted word wins the daily
    words: list[str] | None = None   # the answers; None: the solver's answers for the pair
    nickname: str | None = "Tester"  # None: no player yet, so /api/users/me answers 401
    board: list[tuple[str, int]] = field(default_factory=list)  # (nickname, score), best first
    day_game: str | None = "daily"   # the player's game on a past day: "daily", "archive", "open" or None (not played)
    match_view: dict | None = None   # the MatchView of a queue or match the player is in (docs/multiplayer.md §6.4)
    hints: list[str] = field(default_factory=list)  # the hints the game was started with (todo H1)
    hinted: frozenset[str] = frozenset()  # board nicknames whose score was played with hints
    forming: dict | None = None      # a match others are forming: {"waiting", "hints"}, shown before joining
    queued_with: list[str] | None = None  # the hints the page last joined the queue with
    group: dict | None = None        # the player's friends group, as /api/friends sends it (todo L7)
    group_code: str = "ABC234"       # the code that joins; any other is a 404
    match_results: dict | None = None  # the results of the match a "#match/<id>" link names
    players: int | None = None       # a closed day's player count: the answers then carry a share per word
    rarest: dict | None = None       # the statistics' rarest find
    saved: tuple[str, str] | None = None  # (nickname, recovery code) of a player to bring back
    ranked: bool = True              # False: a game from before ranks existed
    past: dict[int, bool] = field(default_factory=dict)  # earlier dailies: days back -> won
    best_score: int = 0              # of the earlier dailies
    longest_word: str | None = None  # of the earlier dailies
    server_time: str = "2026-10-11T12:00:00.000000Z"  # what the server's clock says, whatever the page's does
    calls: list[str] = field(default_factory=list)

    @property
    def answers(self) -> tuple[str, ...]:
        return tuple(self.words) if self.words is not None else self.lex.solve(self.word1, self.word2)

    def state(self) -> dict:
        score = sum(points(w) for w in self.found)
        missed = by_points(w for w in self.answers if w not in self.found) if self.over and self.mode != "daily" else None
        return {
            "game_id": "00000000-0000-4000-8000-000000000001", "mode": self.mode, "daily_date": self.daily_date,
            "word1": self.word1, "word2": self.word2, "tries_left": self.tries,
            "hints": list(self.hints), "hint_grids": self.hint_grids(),
            "total_words": len(self.answers), "found": [{"word": w, "points": points(w)} for w in self.found],
            "found_count": len(self.found), "score": score, "won": self.won, "game_over": self.over,
            "missed_words": missed, "ranks": games.rank_thresholds(games.total_points(self.answers)) if self.ranked else None,
            "length_totals": games.length_totals(self.answers) if self.over and self.mode == "daily" else None,
        }

    def stats(self) -> dict:
        """The daily record as trur.stats builds it: the earlier days, and today once a daily word is found."""
        today = date.fromisoformat(self.daily_date or TODAY)
        won = {today - timedelta(days=back): w for back, w in self.past.items()}
        mine = self.found if self.mode == "daily" else []
        if mine:
            won[today] = self.won
        longest = min([*mine, *([self.longest_word] if self.longest_word else [])], key=lambda w: (-len(w), w), default=None)
        recent = [today - timedelta(days=back) for back in range(stats.RECENT_DAYS - 1, -1, -1)]
        return {
            "played": len(won), "won": sum(won.values()), "server_time": self.server_time, "rarest": self.rarest,
            "current_streak": stats.current_streak(won, today), "best_streak": stats.best_streak(won),
            "best_score": max(self.best_score, sum(points(w) for w in mine)), "longest_word": longest,
            "days": [{"date": d.isoformat(), "played": d in won, "won": won.get(d, False)} for d in recent],
        }

    def entries(self) -> list[dict]:
        return [{"rank": i + 1, "nickname": n, "score": s, "hints": n in self.hinted} for i, (n, s) in enumerate(self.board)]

    def submit(self, tiles: list[list[int]]) -> dict:
        word = word_from_tiles(self.word1, self.word2, [tuple(t) for t in tiles])
        if word in self.found:
            status = "duplicate"
        elif word in self.answers:
            status = "accepted"
            self.found.append(word)
            self.won = self.won or self.win_on_accept
        else:
            status = "rejected"
            self.tries -= 1
        self.over = self.tries == 0 or len(self.found) == len(self.answers)
        s = self.state()
        return {"status": status, "word": word, "points": points(word) if status == "accepted" else 0,
                **{k: s[k] for k in ("score", "tries_left", "found_count", "total_words", "won", "game_over", "missed_words", "hint_grids",
                                                  "length_totals")}}

    def hint_grids(self) -> dict | None:
        """What the server sends for the game's hints: numbers for the words still to find."""
        return hints.grids(hints.to_mask(self.hints), self.word1, self.word2, self.answers, self.found)

    def handle(self, route: Route) -> None:
        request = route.request
        path = re.sub(r"^https?://[^/]+", "", request.url).split("?")[0]
        self.calls.append(f"{request.method} {path}")
        if request.method == "GET" and path == "/api/users/me":
            if self.nickname is None:
                return route.fulfill(status=401, json={"error": {"code": "not_authenticated", "message": "No player."}})
            return route.fulfill(json={"nickname": self.nickname})
        if request.method == "POST" and path == "/api/users/me/recovery":
            return route.fulfill(json={"code": "lodi-banu-kefa-tumo"})
        if request.method == "POST" and path == "/api/users/recover":
            body = json.loads(request.post_data)
            if self.saved != (body["nickname"], body["code"]):
                return route.fulfill(status=403, json={"error": {"code": "recovery_failed", "message": "That nickname and code don't match."}})
            self.nickname = body["nickname"]
            return route.fulfill(json={"nickname": self.nickname})
        if request.method == "GET" and path == "/api/users/me/stats":
            return route.fulfill(json=self.stats())
        if path == "/api/friends" and request.method == "GET":
            return route.fulfill(json={"group": self.group})
        if path in ("/api/friends", "/api/friends/join") and request.method == "POST":
            typed = json.loads(request.post_data).get("code", self.group_code).upper().replace("-", "").strip()
            if typed != self.group_code:
                return route.fulfill(status=404, json={"error": {"code": "no_group", "message": "No group has that code."}})
            me = {"rank": 1, "nickname": self.nickname, "today": None, "days_won": 0, "you": True}
            self.group = {"code": self.group_code, "date": "2026-10-11", "month": "2026-10", "max_members": 20, "members": [me]}
            return route.fulfill(status=201, json={"code": self.group_code}) if path == "/api/friends" else route.fulfill(status=204)
        if path == "/api/friends/leave" and request.method == "POST":
            self.group = None
            return route.fulfill(status=204)
        if request.method == "POST" and path == "/api/users":
            if len(json.loads(request.post_data)["nickname"]) < 3:  # the server checks the rules; one is enough here
                return route.fulfill(status=422, json={"error": {"code": "invalid_nickname", "message": "Use 3–16 characters."}})
            self.nickname = json.loads(request.post_data)["nickname"]
            return route.fulfill(status=201, json={"nickname": self.nickname})
        if request.method == "GET" and path == "/api/games/current":
            return route.fulfill(json={"game": None})
        if request.method == "GET" and path == "/api/match/current":  # boot asks, to resume a match after a reload
            return route.fulfill(json=self.match_view or {"state": "idle", "queue": None, "forming": self.forming, "match": None})
        if request.method == "POST" and path == "/api/match/queue":
            self.queued_with = json.loads(request.post_data)["hints"]
            others = (self.forming or {}).get("waiting", 0)
            queue = {"waiting": 1 + others, "open": others > 0, "hints": self.queued_with,
                     "players": [{"nickname": f"Player {i + 1}", "ready": False, "you": False} for i in range(others)]
                     + [{"nickname": self.nickname, "ready": False, "you": True}]}
            self.match_view = {"state": "queued", "queue": queue, "forming": None, "match": None}
            return route.fulfill(json=self.match_view)
        if request.method == "POST" and path == "/api/match/queue/leave":
            self.match_view = None
            return route.fulfill(status=204)
        if request.method == "GET" and path == "/api/match/stream":
            if self.match_view is None:
                return route.fulfill(status=204)
            # one snapshot, then the response ends; "retry" keeps EventSource from asking again for ten minutes
            body = f"retry: 600000\nevent: snapshot\ndata: {json.dumps(self.match_view)}\n\n"
            return route.fulfill(status=200, content_type="text/event-stream", body=body)
        if request.method == "GET" and re.fullmatch(r"/api/match/[0-9a-f-]{36}/results", path) and self.match_results:
            return route.fulfill(json=self.match_results)
        if request.method == "POST" and path == "/api/games":
            body = json.loads(request.post_data)
            if body.get("hints"):  # a start without hints keeps what the test set up beforehand
                self.hints = [n for n in hints.NAMES if n in body["hints"]]
            if body["mode"] == "archive":  # a past day replayed: a fresh game on that date
                self.mode, self.daily_date, self.found, self.tries, self.over, self.won = "archive", body["date"], [], 3, False, False
                self.day_game = "open"
            return route.fulfill(status=201, json=self.state())
        if request.method == "POST" and path.endswith("/submit"):
            return route.fulfill(json=self.submit(json.loads(request.post_data)["tiles"]))
        if request.method == "POST" and path.endswith("/end"):
            self.over = True
            return route.fulfill(json=self.state())
        if request.method == "GET" and (m := re.fullmatch(r"/api/daily/([\d-]+)", path)):
            return route.fulfill(json={"date": m[1], "word1": self.word1, "word2": self.word2,
                                       "total_words": len(self.answers), "game": self.day_game})
        if request.method == "GET" and (m := re.fullmatch(r"/api/daily/([\d-]+)/answers", path)):
            if self.day_game == "open":  # seeing the answers ends an archive game
                self.day_game, self.over = "archive", True
            words = [{"word": w, "points": points(w)} for w in by_points(self.answers)]
            rated = {}
            if self.players is not None:  # made-up shares: common short words, rare long ones
                rated = {"players": self.players}
                for i, w in enumerate(words):
                    w["share"] = 100 if w["word"] in self.found else max(1, (i * 37 + 3 * len(w["word"])) % 97)
            return route.fulfill(json={
                "date": m[1], "word1": self.word1, "word2": self.word2, "total_words": len(words), "words": words,
                "found": list(self.found) if self.mode != "free" else None, **rated,
            })
        if request.method == "GET" and path == "/api/rankings":
            return route.fulfill(json={"mode": "free", "month": "2026-10", "entries": self.entries()})
        if request.method == "GET" and path == "/api/rankings/daily":
            return route.fulfill(json={"date": "2026-10-11", "entries": self.entries()})
        if request.method == "POST" and path == "/api/events":
            return route.fulfill(status=204)
        route.fulfill(status=404, json={"error": {"code": "not_found", "message": "Not found."}})


@pytest.fixture
def console_errors(page: Page) -> list[str]:
    """Console errors (including CSP violations) and uncaught exceptions; each flow asserts none."""
    return watch_errors(page)


def watch_errors(page: Page) -> list[str]:
    """Collect console errors and uncaught exceptions on any page; the caller asserts the list is empty."""
    errors: list[str] = []

    def on_console(msg: ConsoleMessage) -> None:
        url = msg.location.get("url", "")
        # By design: a first visit has no player yet (401 on /me); past answers answer 403 before
        # midnight UTC and 404 for a day without a challenge, and the screen shows that as text.
        expected_401 = "status of 401" in msg.text and url.endswith("/api/users/me")
        expected_answers = re.search(r"status of 40[34]\b", msg.text) and re.search(r"/api/daily/[^/]+(/answers)?$", url)
        expected_code = "status of 404" in msg.text and url.endswith("/api/friends/join")  # a wrong group code, shown as text
        expected_code = expected_code or ("status of 422" in msg.text and url.endswith("/api/users"))  # a refused nickname, shown as text
        if msg.type == "error" and not expected_401 and not expected_answers and not expected_code:
            errors.append(msg.text)

    page.on("console", on_console)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    # "ResizeObserver loop" errors reach only window's error event, never the console (TS §7, L8).
    page.add_init_script(
        "addEventListener('error', (e) => { if (/ResizeObserver/.test(e.message)) console.error(e.message); });"
    )
    return errors


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """A test that takes `phone_device` runs once per selected portrait device (--devices; landscape from P14)."""
    if "phone_device" in metafunc.fixturenames:
        devices = [d for d in selected(metafunc.config) if d.portrait]
        metafunc.parametrize("phone_device", devices, ids=[d.id for d in devices])


@pytest.fixture
def phone(phone_device: Device, new_context, playwright) -> Page:
    """A page in a context for `phone_device`; console errors and ResizeObserver loops fail the test."""
    page = new_context(**phone_device.context_args(playwright)).new_page()
    errors = watch_errors(page)
    yield page
    assert errors == []


@pytest.fixture
def fake_api(page: Page, lex: Lexicon) -> FakeApi:
    api = FakeApi(lex)
    page.route("**/api/**", api.handle)
    return api


def register(page: Page, nickname: str = "Tester") -> None:
    """Flow 1's first steps: the nickname prompt, the welcome screen, then the first free game."""
    page.locator("#nick").fill(nickname)
    page.get_by_role("button", name="Play").click()
    page.locator('[data-testid="welcome-free"]').click()
    page.locator('[data-testid="grid"] .tile').first.wait_for()
    page.locator('[data-testid="help-done"]').click()  # a new player's first game opens with the rules (U1)


def enter(page: Page) -> None:
    """From the welcome screen into the solo game a FakeApi answers with. It never has an open game, so the
    hints are offered first; "No hints" keeps what the test set up."""
    page.locator('[data-testid="welcome-free"]').click()
    page.locator('[data-testid="hints-cancel"]').click()


@pytest.fixture
def game_page(page: Page, live_server, console_errors: list[str]) -> Page:
    """A registered player in their first free game (GARDEN × SUMMER) on the real backend."""
    page.set_viewport_size({"width": 1000, "height": 800})
    page.goto(live_server.base_url + "/")
    register(page)
    yield page
    assert console_errors == []
