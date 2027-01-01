"""The welcome screen: where a visit starts, its seven ways on, and the ways back to it."""

import re
import sqlite3
from contextlib import closing

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import FakeApi, register
from tests.e2e.layout import l1, l2, l3, press, snapshot
from tests.e2e.screens import SEL, STATES, State, daily, friends, reach, regular
from trur.solver import Lexicon

pytestmark = pytest.mark.e2e


def t(page: Page, name: str):
    return page.locator(SEL.format(name))


def shown(page: Page, name: str) -> None:
    expect(page.locator(f"#screen-{name}")).to_be_visible()


def games_started(db_path) -> int:
    with closing(sqlite3.connect(db_path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]


@pytest.fixture
def welcome(page: Page, live_server, console_errors: list[str]) -> Page:
    """A new player on the real backend, on the welcome screen."""
    page.set_viewport_size({"width": 1000, "height": 800})
    page.goto(live_server.base_url + "/")
    page.locator("#nick").fill("Tester")
    page.get_by_role("button", name="Play").click()
    shown(page, "welcome")
    yield page
    assert console_errors == []


# --- the ways on, on the real backend ---

def test_a_new_player_is_greeted_and_no_game_is_started_yet(welcome: Page, db_path) -> None:
    expect(t(welcome, "welcome-title")).to_have_text("Hello, Tester")
    expect(t(welcome, "home")).to_be_disabled()
    assert games_started(db_path) == 0  # a free game counts toward the 20 a day


def test_daily_opens_todays_game_with_the_rules_once(welcome: Page) -> None:
    t(welcome, "welcome-daily").click()
    shown(welcome, "game")
    expect(welcome.locator("#grid .head-col")).to_have_text(list("MEDICAL"))
    expect(t(welcome, "mode-daily")).to_have_attribute("aria-current", "page")
    t(welcome, "help-done").click()

    t(welcome, "home").click()
    expect(t(welcome, "welcome-daily-note")).to_have_text(re.compile(r"^Go on: 0 of \d+ words found$"))
    t(welcome, "welcome-daily").click()
    shown(welcome, "game")
    expect(welcome.locator("#help")).to_be_hidden()  # the rules came with the first game


def test_free_asks_for_hints_from_the_second_game_on(welcome: Page) -> None:
    t(welcome, "welcome-free").click()
    shown(welcome, "game")
    t(welcome, "help-done").click()  # the first game: the rules, not the hints
    t(welcome, "home").click()
    expect(t(welcome, "welcome-free-note")).to_have_text("Go on: 0 of 9 words found")
    t(welcome, "welcome-free").click()  # the open game, without a question
    expect(welcome.locator("#grid .head-col")).to_have_text(list("GARDEN"))
    t(welcome, "end").click()
    t(welcome, "home").click()
    expect(t(welcome, "welcome-free-note")).to_have_text("A new pair of words each game")
    t(welcome, "welcome-free").click()
    expect(t(welcome, "hints-go")).to_be_visible()


def test_settings_change_the_theme_and_hold_the_recovery_code(welcome: Page) -> None:
    html = welcome.locator("html")
    t(welcome, "welcome-settings").click()
    expect(t(welcome, "settings-nick")).to_have_text("Tester")
    expect(welcome.get_by_role("radio", name="System")).to_be_checked()
    welcome.get_by_role("radio", name="Dark").check(force=True)
    expect(html).to_have_class("is-dark")
    t(welcome, "save-open").click()
    expect(t(welcome, "save-code")).to_have_text(re.compile(r"^\w+(-\w+){3}$"))
    t(welcome, "settings-close").click()
    expect(t(welcome, "welcome-settings")).to_be_focused()

    welcome.reload()
    expect(html).to_have_class("is-dark")  # remembered
    t(welcome, "welcome-settings").click()
    expect(t(welcome, "save-box")).to_be_hidden()  # the code was shown once
    expect(welcome.get_by_role("radio", name="Dark")).to_be_checked()
    welcome.get_by_role("radio", name="System").check(force=True)
    expect(html).not_to_have_class("is-dark")
    assert welcome.evaluate("localStorage.getItem('trur-theme')") is None
    welcome.keyboard.press("Escape")

    t(welcome, "boards-open").click()  # "Save my player" is back on the You tab
    welcome.get_by_role("tab", name="You", exact=True).click()
    expect(t(welcome, "save-open")).to_be_visible()


def test_help_opens_the_guide_and_its_pictures(welcome: Page) -> None:
    t(welcome, "welcome-guide").click()
    shown(welcome, "guide")
    expect(welcome.get_by_role("heading", name="Help", exact=True)).to_be_visible()
    expect(welcome.locator("#screen-guide h2")).to_have_count(8)
    t(welcome, "guide-pictures").click()
    expect(welcome.locator("#help .help-steps li")).to_have_count(3)
    t(welcome, "help-done").click()
    expect(t(welcome, "guide-pictures")).to_be_focused()
    t(welcome, "guide-back").click()
    shown(welcome, "welcome")


# --- past answers: yesterday first, on the page's own (fake) data ---

def test_past_answers_open_on_yesterday_and_lead_back(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "welcome-past").click()
    shown(page, "answers")
    expect(t(page, "answers-date")).to_have_text("Sat 10 Oct 2026")  # the server's today is Sun 11 Oct
    expect(t(page, "answers-next")).to_be_disabled()
    expect(t(page, "answers-back")).to_have_text("Back")
    t(page, "answers-prev").click()
    expect(t(page, "answers-date")).to_have_text("Fri 9 Oct 2026")
    t(page, "answers-back").click()
    shown(page, "welcome")

    t(page, "welcome-past").click()
    shown(page, "answers")
    page.go_back()  # the browser's own Back does the same
    shown(page, "welcome")
    assert console_errors == []


def test_a_past_day_played_from_the_welcome_screen_goes_to_its_game(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = reach(page, live_server.base_url, lex, STATES["welcome"])
    api.day_game = None  # not played
    t(page, "welcome-past").click()
    t(page, "answers-play-go").click()
    t(page, "hints-go").click()
    shown(page, "game")
    assert (api.mode, api.daily_date) == ("archive", "2026-10-10")
    t(page, "home").click()
    shown(page, "welcome")
    assert console_errors == []


# --- the daily's block: the last weeks ---

def test_a_new_player_sees_empty_weeks_with_today_marked(welcome: Page) -> None:
    days = t(welcome, "welcome-days").locator("span")
    expect(days).to_have_count(28)
    expect(t(welcome, "welcome-streak")).to_have_text("Start a streak")
    assert days.evaluate_all("els => els.every((el) => el.dataset.day === 'none')")
    expect(days.last).to_have_attribute("data-today", "true")
    expect(t(welcome, "welcome-group")).to_have_text("Start a groupJoin with a code")


def test_the_daily_block_shows_the_last_weeks(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = reach(page, live_server.base_url, lex, STATES["welcome-full"])
    days = t(page, "welcome-days").locator("span")
    got = days.evaluate_all("els => els.map((el) => [el.textContent, el.dataset.day, el.dataset.today])")
    assert len(got) == 28 and [d[2] for d in got] == ["false"] * 27 + ["true"]
    assert got[-4:] == [["8", "won", "false"], ["9", "won", "false"], ["10", "played", "false"], ["11", "none", "true"]]
    assert got[0][0] == "14"  # 14 September, four weeks back
    expect(t(page, "welcome-streak")).to_have_text("6 days in a row")
    expect(t(page, "welcome-daily")).to_have_attribute("data-done", "false")
    past = api.past
    daily(api, over=True)
    api.past = past
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # back to the tab
    expect(t(page, "welcome-daily")).to_have_attribute("data-done", "true")
    expect(days.last).to_have_attribute("data-day", "won")
    expect(t(page, "welcome-streak")).to_have_text("7 days in a row")
    assert console_errors == []


# --- the friends' block ---

def group_of(*members: tuple[str, int | None]):
    """A group in the server's order; the player is "Tester"."""
    def setup(api: FakeApi) -> None:
        friends(api)
        api.group["members"] = [{"rank": i + 1, "nickname": n, "today": s, "days_won": 0, "you": n == "Tester"}
                                for i, (n, s) in enumerate(members)]
    return setup


@pytest.mark.parametrize(("members", "note", "rows"), [
    ([("Tester", None)], "Only you so far: pass the code on", ["You–not played yet", "Group codeABC-234"]),
    ([("Mira", 41), ("Tester", 52)], "Today’s scores in your group", ["You52", "Mira41", "Group codeABC-234"]),
    ([("Tester", 25), ("Jonas", None), ("Mira", 41)], "Today’s scores in your group",
     ["Mira41", "You25", "Jonas–not played yet", "CodeABC-234"]),
    ([("Mira", 41), ("Tester", 25), ("Jonas", None), ("Ada", 0)], "Today’s scores in your group",
     ["Mira41", "You25", "Ada0", "Jonas–not played yet"]),
    ([("Ada", 9), ("Tester", None), ("Mira", 41), ("Jonas", 30), ("Bea", 12), ("Kim", None)], "Today’s scores in your group",
     ["Mira41", "Jonas30", "Bea12", "You–not played yet"]),  # never without the player
])
def test_the_friends_block_shows_todays_scores_and_the_code_in_free_rows(
        page: Page, live_server, lex: Lexicon, console_errors, members, note: str, rows: list[str]) -> None:
    reach(page, live_server.base_url, lex, State(SEL.format("welcome-group") + " > span", setup=group_of(*members), welcome=True))
    expect(t(page, "welcome-friends-note")).to_have_text(note)
    expect(t(page, "welcome-group").locator("> span")).to_have_text(rows)
    assert console_errors == []


def test_the_friends_block_opens_the_friends_tab_and_leads_back(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "welcome-group").get_by_text("Start a group").click()
    shown(page, "boards")
    expect(page.locator('#screen-boards [data-tab="friends"]')).to_have_attribute("aria-selected", "true")
    t(page, "friends-new").click()
    expect(t(page, "friends-code-shown")).to_have_text("ABC-234")
    t(page, "boards-back").click()
    shown(page, "welcome")
    expect(t(page, "welcome-group").locator("> span")).to_have_text(["You–not played yet", "Group codeABC-234"])
    t(page, "boards-open").click()  # the header's button still opens on the free board
    expect(page.locator('#screen-boards [data-tab="free"]')).to_have_attribute("aria-selected", "true")
    assert console_errors == []


def test_join_with_a_code_goes_straight_to_the_code(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "welcome-group").get_by_text("Join with a code").click()
    expect(page.locator("#friends-code")).to_be_focused()
    page.keyboard.type("abc-234")
    page.keyboard.press("Enter")
    expect(t(page, "friends-code-shown")).to_have_text("ABC-234")
    assert console_errors == []


# --- multiplayer ---

def test_multiplayer_cancelled_in_the_queue_comes_back_and_starts_no_game(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "welcome-match").click()
    t(page, "hints-cancel").click()  # backing out of the question stays here
    shown(page, "welcome")
    t(page, "welcome-match").click()
    t(page, "hints-go").click()
    shown(page, "lobby")
    t(page, "lobby-cancel").click()
    shown(page, "welcome")
    assert "POST /api/match/queue/leave" in api.calls and "POST /api/games" not in api.calls
    assert console_errors == []


def test_cancel_after_a_reload_in_the_queue_starts_no_game(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = reach(page, live_server.base_url, lex, STATES["lobby-queue"])  # the server brings the queue back
    t(page, "lobby-cancel").click()
    shown(page, "welcome")
    assert "POST /api/games" not in api.calls
    assert console_errors == []


def test_cancel_after_multi_in_a_game_still_goes_to_a_solo_game(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "welcome-match").click()
    t(page, "hints-go").click()
    t(page, "lobby-cancel").click()
    t(page, "welcome-free").click()
    t(page, "hints-cancel").click()
    t(page, "mode-match").click()
    t(page, "hints-go").click()
    t(page, "lobby-cancel").click()
    shown(page, "game")
    assert console_errors == []


# --- what the buttons say, and the ways back ---

def test_the_daily_button_says_when_the_day_is_done(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = FakeApi(lex)
    daily(api, over=True)  # won today; the server's clock says noon UTC
    page.route("**/api/**", api.handle)
    page.goto(live_server.base_url + "/")
    expect(t(page, "welcome-daily-note")).to_have_text("Won today. Next in 12 h")
    api.won = False
    page.reload()
    expect(t(page, "welcome-daily-note")).to_have_text("Played today. Next in 12 h")
    assert console_errors == []


def test_without_an_answer_the_buttons_keep_their_words(page: Page, live_server, lex: Lexicon) -> None:
    api = FakeApi(lex)
    page.route("**/api/**", api.handle)
    for path in ("**/api/users/me/stats", "**/api/games/current**", "**/api/friends"):
        page.route(path, lambda route: route.abort())
    page.goto(live_server.base_url + "/")
    expect(t(page, "welcome-group")).to_have_text("See your friends’ scores")  # not "Start a group": nobody knows
    expect(t(page, "welcome-daily-note")).to_have_text("One grid a day, for everyone")
    expect(t(page, "welcome-days").locator("span")).to_have_count(28)
    expect(t(page, "welcome-streak")).to_have_text("")
    page.unroute("**/api/games/current**")
    t(page, "welcome-free").click()
    t(page, "hints-cancel").click()
    shown(page, "game")


def test_a_game_that_cannot_start_says_so_and_stays(page: Page, live_server, lex: Lexicon) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    page.route("**/api/games", lambda route: route.fulfill(
        status=429, json={"error": {"code": "daily_limit", "message": "That was game 20 for today."}}))
    t(page, "welcome-free").click()
    t(page, "hints-cancel").click()
    expect(t(page, "toast")).to_contain_text("Couldn’t open a free game")
    expect(t(page, "toast")).to_contain_text("That was game 20 for today.")
    shown(page, "welcome")


def test_a_reload_comes_back_to_the_open_game_and_never_starts_one(page: Page, live_server, console_errors, db_path) -> None:
    page.goto(live_server.base_url + "/")
    register(page)
    t(page, "mode-daily").click()
    expect(page.locator("#grid .head-col")).to_have_text(list("MEDICAL"))
    page.reload()
    expect(page.locator("#grid .head-col")).to_have_text(list("MEDICAL"))  # the daily, not the free game
    t(page, "end").click()
    shown(page, "over")
    page.reload()
    shown(page, "welcome")
    t(page, "welcome-free").click()
    expect(page.locator("#grid .head-col")).to_have_text(list("GARDEN"))
    t(page, "home").click()
    shown(page, "welcome")
    page.reload()
    shown(page, "welcome")  # the player went there, so it stays
    assert games_started(db_path) == 2
    assert console_errors == []


def test_the_logo_leads_back_from_screens_over_the_game(page: Page, live_server, lex: Lexicon, console_errors) -> None:
    api = reach(page, live_server.base_url, lex, STATES["boards"])
    expect(t(page, "boards-back")).to_have_text("Back to game")
    before = page.evaluate("history.length")
    t(page, "home").click()
    shown(page, "welcome")
    t(page, "boards-open").click()  # the leaderboards work from here too, and lead back here
    shown(page, "boards")
    expect(t(page, "boards-back")).to_have_text("Back")
    assert page.evaluate("history.length") == before  # the first entry was undone, not piled on
    t(page, "boards-back").click()
    shown(page, "welcome")
    assert api.calls.count("POST /api/games") == 1
    assert console_errors == []


@pytest.mark.parametrize("name", ["match", "vote", "nickname"])
def test_the_logo_is_off_where_a_stray_press_would_cost_something(page: Page, live_server, lex: Lexicon, name: str) -> None:
    reach(page, live_server.base_url, lex, STATES[name])
    expect(t(page, "home")).to_be_disabled()


def test_the_keyboard_reaches_every_button_in_order(page: Page, live_server, lex: Lexicon) -> None:
    reach(page, live_server.base_url, lex, STATES["welcome"])
    t(page, "boards-open").focus()
    seen = []
    for _ in range(7):
        page.keyboard.press("Tab")
        seen.append(page.evaluate("document.activeElement.dataset.testid"))
    assert seen == [f"welcome-{n}" for n in ("daily", "friends", "free", "match", "past", "settings", "guide")]
    page.keyboard.press("Enter")
    shown(page, "guide")


# --- phones ---

# What sticks out of its block, or is cut off in it. A long nickname ends in an ellipsis, on purpose.
SPILLED = """() => [...document.querySelectorAll(".welcome-body")].flatMap((body) => {
  const b = body.getBoundingClientRect();
  return [...body.querySelectorAll("*")].filter((el) => {
    if (!el.checkVisibility() || el instanceof SVGElement || el.className === "sr-only") return false;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.left < b.left - 1 || r.right > b.right + 1 || r.top < b.top - 1 || r.bottom > b.bottom + 1
      || (cs.textOverflow !== "ellipsis" && cs.fontSize !== "0px" && el.scrollWidth > el.clientWidth + 1);
  }).map((el) => `${el.className || el.parentElement.className}: ${el.textContent.trim().slice(0, 20)}`);
})"""
FRIENDS = {"none": lambda api: None, "alone": group_of(("Tester", None)), "two": group_of(("W" * 16, 1234), ("Tester", None)),
           "three": group_of(("W" * 16, 1234), ("Tester", 25), ("Ada", None)), "four": regular}


def fits(page: Page, base_url: str, lex: Lexicon, case: str) -> FakeApi:
    api = reach(page, base_url, lex, State(SEL.format("welcome-group") + " > span", setup=FRIENDS[case], welcome=True))
    s = snapshot(page)
    assert l1(s) + l2(s) + l3(s) == []
    assert page.evaluate(SPILLED) == []
    assert page.evaluate("(() => { const s = document.getElementById('screen-welcome'); return s.scrollHeight - s.clientHeight; })()") <= 0
    expect(t(page, "welcome-group").locator('[data-you="true"]')).to_have_count(0 if case == "none" else 1)
    return api


@pytest.mark.mobile
@pytest.mark.parametrize("case", list(FRIENDS))
def test_the_welcome_screen_fits_phones_without_scrolling(phone: Page, live_server, lex: Lexicon, case: str) -> None:
    api = fits(phone, live_server.base_url, lex, case)
    s = snapshot(phone)
    assert all(c["rect"][3] - c["rect"][1] >= 44 for c in s["controls"]), s["controls"]
    home = t(phone, "home").bounding_box()
    assert home["width"] >= 44 and home["height"] >= 44 and home["x"] >= 0

    api.nickname = "W" * 16  # the longest name, in the widest letter
    phone.reload()
    expect(t(phone, "welcome-title")).to_have_text(f"Hello, {'W' * 16}")
    assert l1(snapshot(phone)) == []


@pytest.mark.mobile
def test_the_guide_scrolls_to_its_end_on_phones(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["guide"])
    assert l1(snapshot(phone)) == []
    last = phone.locator("#screen-guide section").last
    last.scroll_into_view_if_needed()
    box = last.bounding_box()
    assert box["y"] + box["height"] <= phone.viewport_size["height"] + 0.5
    press(t(phone, "guide-back"))
    shown(phone, "welcome")


@pytest.mark.mobile
@pytest.mark.parametrize("case", list(FRIENDS))
@pytest.mark.parametrize("device_id", ["land", "land-short", "desk-short"])
def test_the_welcome_screen_fits_short_views(new_context, playwright, live_server, lex: Lexicon, device_id: str, case: str) -> None:
    from tests.e2e.devices import BY_ID
    page = new_context(**BY_ID[device_id].context_args(playwright)).new_page()
    fits(page, live_server.base_url, lex, case)


@pytest.mark.parametrize("case", list(FRIENDS))
def test_the_welcome_screen_fits_the_desktop(page: Page, live_server, lex: Lexicon, case: str) -> None:
    page.set_viewport_size({"width": 1000, "height": 800})
    fits(page, live_server.base_url, lex, case)
