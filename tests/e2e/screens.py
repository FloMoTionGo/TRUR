"""Screen recipes shared by the desktop baseline (test_layout.py) and the shots helper (scripts/mobile_shots.py).

Each State configures a FakeApi, acts on the loaded page, and names what shows once the screen is reached.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from playwright.sync_api import Page, expect

from tests.e2e.conftest import FakeApi, enter, long_board, long_words
from trur import hints as hint_rules
from trur.solver import Lexicon

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)  # the FakeClock start, a Sunday
SEL = '[data-testid="{}"]'
GE, AR = (4, 0), (5, 1)
GSAS = [(0, 0), (0, 1)]
FRAMES = "() => document.fonts.ready.then(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))"


def tap(page: Page, *tiles: tuple[int, int]) -> None:
    for row, col in tiles:
        page.locator(f'.tile[data-row="{row}"][data-col="{col}"]').click()


def submit_paused(page: Page, *tiles: tuple[int, int]) -> None:
    """Submit with the page clock stopped, so the toast stays up; the rejected flash (420 ms) runs out."""
    page.clock.pause_at(NOW + timedelta(minutes=1))
    tap(page, *tiles)
    page.locator(SEL.format("submit")).click()
    expect(page.locator(SEL.format("toast"))).to_be_visible()
    page.clock.run_for(1000)
    expect(page.locator('.tile[data-state="rejected"]')).to_have_count(0)


def daily(api: FakeApi, over: bool = False) -> None:
    """Today's daily, MEDICAL × CORRECT, won with DEMOCRATIC."""
    api.mode, api.daily_date, api.word1, api.word2 = "daily", "2026-10-11", "MEDICAL", "CORRECT"
    api.found, api.won, api.over = ["DEMOCRATIC"], True, over
    # earlier days: with today a streak of 4, the best 5; the header badge shows from 2
    api.past = {1: False, 2: True, 3: False, 6: False, 7: True, 8: False, 9: False, 10: False, 14: False, 21: True}
    api.best_score, api.longest_word = 41, "UNDEMOCRATIC"
    api.rarest = {"word": "UNDEMOCRATIC", "share": 4, "date": "2026-10-09"}


def over_free(api: FakeApi) -> None:
    api.found, api.over = ["GEAR"], True
    api.words = [*api.answers, *long_words(22)]  # 30 missed words


def answers(api: FakeApi) -> None:
    daily(api, over=True)
    api.words = ["DEMOCRATIC", *long_words(39)]
    api.players = 12


def open_you(page: Page) -> None:
    page.locator(SEL.format("boards-open")).click()
    page.get_by_role("tab", name="You").click()


def open_friends(page: Page) -> None:
    page.locator(SEL.format("boards-open")).click()
    page.get_by_role("tab", name="Friends").click()


def friends(api: FakeApi) -> None:
    """A group of four: a shared first place, a member who hasn't played today, and the player in the middle."""
    members = [(1, "Mira", 41, 4), (1, "Tester", 25, 4), (3, "Jonas", None, 2), (4, "Ada", 9, 0)]
    api.group = {"code": "ABC234", "date": "2026-10-11", "month": "2026-10", "max_members": 20,
                 "members": [{"rank": r, "nickname": n, "today": t, "days_won": d, "you": n == "Tester"} for r, n, t, d in members]}


def regular(api: FakeApi) -> None:
    """A player who comes often: six days in a row, a few gaps before that, and a group of four."""
    api.past = {back: back % 3 != 1 for back in range(1, 27) if back not in (7, 12, 19, 20)}
    friends(api)


def unplayed(api: FakeApi) -> None:
    """Past answers for a day the player has no game on: the choice to play it comes first (L6)."""
    answers(api)
    api.day_game = None


def nothing(_: object) -> None:
    pass


# --- multiplayer (docs/multiplayer.md §8): each screen as the server's MatchView would bring it back after a reload ---

MATCH_ID = "7b0c5a0e-3d2f-4c1e-9a77-1f6e2b9d8c40"
MATCH_PLAYERS = ["Tester", "Mira", "Jonas", "Ada"]


def match_view(state: str, **fields: object) -> dict:
    view = {"match_id": MATCH_ID, "players": MATCH_PLAYERS, "starts_in_ms": None, "ends_in_ms": None, "word1": None,
            "word2": None, "pct": None, "locked": [], "found": [], "showcase": None, "vote": None, **fields}
    return {"state": state, "queue": None, "match": view}


def queued(api: FakeApi) -> None:
    api.match_view = {"state": "queued", "match": None, "queue": {
        "waiting": 1, "open": False, "hints": [], "players": [{"nickname": "Tester", "ready": False, "you": True}]}}


def lobby_of_six(api: FakeApi) -> None:
    """A full lobby with the longest names: some are ready, this player isn't yet."""
    names = ["Wordsmith-of-Ulm", "Ana", "FloMo", "WWWWWWWWWWWWWWWW", "Bea", "Tester"]
    api.match_view = {"state": "queued", "match": None, "queue": {
        "waiting": 6, "open": True, "hints": ["counts", "starts"],
        "players": [{"nickname": n, "ready": i % 2 == 0, "you": n == "Tester"} for i, n in enumerate(names)]}}


def match_found(api: FakeApi) -> None:
    api.match_view = match_view("forming")


def board(**fields: object) -> dict:
    """GARDEN × SUMMER some way into a match: two words found, their tiles used, others worn down."""
    pct = [[100] * 6 for _ in range(6)]
    for (row, col), value in {(4, 0): 50, (5, 1): 50, (4, 5): 75, (5, 4): 25, (0, 2): 75, (2, 3): 50}.items():
        pct[row][col] = value
    return {"ends_in_ms": 150_000, "word1": "GARDEN", "word2": "SUMMER", "pct": pct, "locked": [[4, 0], [5, 1], [4, 3]],
            "found": ["GEAR", "DEER"], "showcase": "GEAR", **fields}


def running(api: FakeApi) -> None:
    api.match_view = match_view("running", **board())


ALL_HINTS = ["shade", "grey", "counts", "starts"]


def hinted(api: FakeApi) -> None:
    """A free game started with every hint on, one word in."""
    api.hints = list(ALL_HINTS)
    api.found.append("GEAR")


def running_with_hints(api: FakeApi) -> None:
    """The match above, opened with numbers and start pairs: this player's own numbers, two words in."""
    names = ["counts", "starts"]
    grids = hint_rules.grids(hint_rules.to_mask(names), "GARDEN", "SUMMER", api.answers, ["GEAR", "DEER"])
    api.match_view = match_view("running", **board(), hints=names, hint_grids=grids)


def open_legend(page: Page) -> None:
    page.locator(SEL.format("legend-open")).click()


def ask_hints(page: Page) -> None:
    page.locator(SEL.format("mode-free")).click()  # no open free game: a new one offers its hints first


def voting(api: FakeApi) -> None:
    candidates = [{"id": "c1", "word": "NEARER"}, {"id": "c2", "word": "RERUNS"}, {"id": "c3", "word": "GENRES"}]
    api.match_view = match_view("voting", **board(vote={"ends_in_ms": 25_000, "candidates": candidates, "voted": False}))


def results(api: FakeApi) -> None:
    def player(place: int, nickname: str, words: list[str], showcase: tuple[str, int, int] | None) -> dict:
        word_score = sum((len(w) // 2) ** 2 for w in words)
        bonus = showcase[2] if showcase else 0
        return {"place": place, "nickname": nickname, "score": word_score + bonus, "word_score": word_score,
                "showcase": {"word": showcase[0], "votes": showcase[1], "bonus": bonus} if showcase else None,
                "words": [{"word": w, "points": (len(w) // 2) ** 2} for w in words]}
    api.match_results = {
        "match_id": MATCH_ID, "word1": "GARDEN", "word2": "SUMMER", "total_words": 9,
        "players": [
            player(1, "Mira", ["NEARER", "RERUNS", "DEER"], ("NEARER", 8, 6)),
            player(2, "Tester", ["GEAR", "DEER"], ("GEAR", 5, 3)),
            player(3, "Jonas", ["GENRES"], ("GENRES", 3, 1)),
            player(4, "Ada", ["RUNE"], None),
        ],
        "missed_words": ["DEARER", "AMAM", "NEAR"],
    }


@dataclass(frozen=True)
class State:
    ready: str                                    # shown once the state is reached
    setup: Callable[[FakeApi], None] = nothing
    act: Callable[[Page], None] = nothing
    paused: bool = False                          # the page clock is stopped
    path: str = "/"                               # what the page is opened with
    welcome: bool = False                         # act starts on the welcome screen, not in the solo game


def shape(word1: str, word2: str) -> Callable[[FakeApi], None]:
    def setup(api: FakeApi) -> None:
        api.word1, api.word2 = word1, word2
    return setup


def on_welcome(testid: str) -> Callable[[Page], None]:
    return lambda page: page.locator(SEL.format(testid)).click()


STATES = {
    "welcome": State(SEL.format("welcome-daily"), welcome=True),
    "welcome-full": State(f'{SEL.format("welcome-group")} [data-you="true"]', setup=regular, welcome=True),
    "guide": State(SEL.format("guide"), act=on_welcome("welcome-guide"), welcome=True),
    "settings": State(SEL.format("settings-close"), act=on_welcome("welcome-settings"), welcome=True),
    "nickname": State("#nick", setup=lambda api: setattr(api, "nickname", None)),
    "recover": State("#recover-code", setup=lambda api: setattr(api, "nickname", None),
                     act=lambda page: page.locator(SEL.format("recover-open")).click()),
    "game-6x6": State(".tile"),
    "selected": State('.tile[data-state="selected"]', act=lambda page: tap(page, GE, AR)),
    "rejected-toast": State(SEL.format("toast"), act=lambda page: submit_paused(page, *GSAS), paused=True),
    "duplicate-toast": State(SEL.format("toast"), setup=lambda api: api.found.append("GEAR"),
                             act=lambda page: submit_paused(page, GE, AR), paused=True),
    "help": State(SEL.format("help-done"), act=lambda page: page.locator(SEL.format("help-open")).click()),
    "game-5x5": State(".tile", setup=shape("GREAT", "SUMMR")),
    "game-10x10": State(".tile", setup=shape("ABCDEFGHIJ", "KLMNOPQRST")),
    "daily-won": State(SEL.format("won"), setup=daily),
    "over-free": State(f'{SEL.format("missed")} li', setup=over_free),
    "over-daily": State(f'{SEL.format("stats-over")} [data-stat]', setup=lambda api: daily(api, over=True)),
    "answers": State(f'{SEL.format("answers-list")} li', setup=answers,
                     act=lambda page: page.locator(SEL.format("past-answers-over")).click()),
    "answers-play": State(SEL.format("answers-play-go"), setup=unplayed,
                          act=lambda page: page.locator(SEL.format("past-answers-over")).click()),
    "boards": State(f'{SEL.format("boards-rows")} tr', setup=lambda api: setattr(api, "board", long_board(25)),
                    act=lambda page: page.locator(SEL.format("boards-open")).click()),
    "lobby-queue": State(SEL.format("lobby-cancel"), setup=queued),
    "lobby-ready": State(f'{SEL.format("lobby-players")} li', setup=lobby_of_six),
    "lobby-found": State(f'{SEL.format("lobby-players")} li', setup=match_found),
    "match": State("#m-grid .tile", setup=running),
    "vote": State(f'{SEL.format("vote-cands")} li', setup=voting),
    "results": State(f'{SEL.format("res-players")} li', setup=results, path=f"/#match/{MATCH_ID}"),
    "boards-friends": State(f'{SEL.format("friends-rows")} tr', setup=friends, act=open_friends),
    "friends-none": State(SEL.format("friends-new"), act=open_friends),
    "game-hints": State("#grid .tile .hint-n", setup=hinted),
    "legend": State(f'{SEL.format("legend-list")} li', setup=hinted, act=open_legend),
    "hints-dialog": State(SEL.format("hints-go"), act=ask_hints),
    "match-hints": State("#m-grid .tile .hint-n", setup=running_with_hints),
    "boards-you": State(f'{SEL.format("stats-you")} [data-stat]', setup=lambda api: daily(api, over=True), act=open_you),
}


def reach(page: Page, base_url: str, lex: Lexicon, state: State) -> FakeApi:
    """Load the page against a FakeApi set up for `state`, act, and wait until the state shows and settles."""
    api = FakeApi(lex)
    state.setup(api)
    page.route("**/api/**", api.handle)
    page.clock.install(time=NOW)
    page.goto(base_url + state.path)
    expect(page.locator("#screen-loading")).to_be_hidden()
    solo = api.match_view is None and api.match_results is None  # a match screen never loads the solo game
    if api.nickname is not None and solo:  # the streak badge comes with its own request: wait until it has landed
        page.locator(f'{SEL.format("boards-open")}[data-streak]').wait_for(state="attached")
        if not state.welcome:
            enter(page)
    state.act(page)
    page.locator(state.ready).first.wait_for()
    if state.paused:  # the page clock is stopped, so frames come from run_for
        page.evaluate("() => document.fonts.ready.then(() => 0)")
        page.clock.run_for(50)
    else:
        page.evaluate(FRAMES)
    return api


# Screens that exist on phones only (the shots helper; P9 designs them).
PHONE_STATES = {
    "found-sheet": State("#sheet .found-list li", setup=lambda api: api.found.extend(["GEAR", "DEARER"]),
                         act=lambda page: page.locator(SEL.format("found-open")).click()),
}
