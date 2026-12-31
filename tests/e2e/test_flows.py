"""E2E flows (docs/test-strategy.md §5) on the live server; only flow 9 keeps its mocked API."""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import enter, register, watch_errors

pytestmark = pytest.mark.e2e

SEL = '[data-testid="{}"]'
GE, AR, NE, ER, DE = (4, 0), (5, 1), (4, 5), (5, 4), (4, 3)
WRONG = [[(0, 0), (0, 1)], [(0, 0), (1, 0)], [(0, 2), (0, 3)]]  # GSAS, GSGU, RSDS


def tile(page: Page, rc: tuple[int, int]):
    return page.locator(f'.tile[data-row="{rc[0]}"][data-col="{rc[1]}"]')


def play(page: Page, *tiles: tuple[int, int]) -> None:
    for rc in tiles:
        tile(page, rc).click()
    page.locator(SEL.format("submit")).click()
    expect(page.locator(".chip")).to_have_count(0)  # the selection clears after every submit


def test_flow_1_first_visit(page: Page, live_server, console_errors) -> None:
    page.goto(live_server.base_url + "/")
    expect(page.get_by_role("heading", name="Pick a nickname")).to_be_visible()
    register(page, "Tester")
    expect(page.locator(".tile")).to_have_count(36)
    expect(page.locator(".grid .head-col")).to_have_text(list("GARDEN"))
    expect(tile(page, (0, 0))).to_have_text("GS")  # column letter first, row letter second
    expect(page.locator(SEL.format("score"))).to_have_text("0")
    expect(page.locator(SEL.format("tries"))).to_have_attribute("aria-label", "3 of 3 tries left")
    expect(page.locator(SEL.format("counter"))).to_have_text("Found 0 of 9")
    assert console_errors == []


def test_flow_2_play_a_word(game_page: Page) -> None:
    tile(game_page, GE).click()
    tile(game_page, AR).click()
    expect(tile(game_page, GE)).to_have_attribute("data-state", "selected")
    expect(tile(game_page, AR)).to_have_attribute("data-state", "selected")
    expect(game_page.locator("#preview")).to_have_text("→ GEAR")

    game_page.locator(SEL.format("submit")).click()

    expect(game_page.locator(SEL.format("found-list"))).to_contain_text("GEAR4")
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    expect(game_page.locator(SEL.format("counter"))).to_have_text("Found 1 of 9")
    expect(game_page.locator('.tile[data-state="selected"]')).to_have_count(0)


def test_flow_3_undo_and_clear_send_nothing(game_page: Page) -> None:
    """Undo and Clear are client-side: no game request. The batched event log is the only API traffic."""
    api_calls: list[str] = []
    game_page.on("request", lambda r: api_calls.append(r.url) if "/api/" in r.url and "/api/events" not in r.url else None)
    for rc in (GE, AR, NE, AR):  # GE, AR, NE, then AR again
        tile(game_page, rc).click()
    expect(game_page.locator("#preview")).to_have_text("→ GENE")
    game_page.locator(SEL.format("clear")).click()
    expect(game_page.locator("#preview")).to_have_text("Click or type tiles to build a word")
    expect(game_page.locator('.tile[data-state="selected"]')).to_have_count(0)
    assert api_calls == []


def test_tile_clicks_reach_the_event_log(game_page: Page, live_server) -> None:
    with game_page.expect_response("**/api/events") as info:
        tile(game_page, GE).click()
        tile(game_page, AR).click()
        game_page.locator(SEL.format("clear")).click()
    assert info.value.status == 204
    batch = info.value.request.post_data_json["events"]
    assert [e["type"] for e in batch] == ["tile_clicked", "tile_clicked", "selection_cleared"]
    assert batch[0]["selected"] is True and {"row", "col", "game_id", "client_ms"} <= set(batch[0])


def test_flow_4_rejected_word(game_page: Page) -> None:
    for rc in WRONG[0]:
        tile(game_page, rc).click()
    game_page.locator(SEL.format("submit")).click()

    expect(tile(game_page, (0, 0))).to_have_attribute("data-state", "rejected")
    expect(game_page.locator(SEL.format("toast"))).to_contain_text("GSAS isn’t in the dictionary")
    expect(game_page.locator(SEL.format("toast"))).to_contain_text("2 tries left")
    expect(tile(game_page, (0, 0))).to_have_attribute("data-state", "default")
    expect(game_page.locator(SEL.format("tries"))).to_have_attribute("aria-label", "2 of 3 tries left")
    expect(game_page.locator(".chip")).to_have_count(0)


def test_flow_5_game_over_lists_missed_words(game_page: Page) -> None:
    play(game_page, GE, AR)
    for tiles in WRONG:
        play(game_page, *tiles)
    expect(game_page.locator("#screen-over")).to_be_visible()
    expect(game_page.locator("#screen-game")).to_be_hidden()
    expect(game_page.locator(SEL.format("over-reason"))).to_have_text("Three wrong words · GARDEN × SUMMER")
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("4")
    expect(game_page.locator(SEL.format("missed")).locator("li")).to_have_count(8)
    expect(game_page.locator(SEL.format("missed")).locator("li").first).to_have_text("DEARER9")


def test_flow_6_reload_resumes_the_game(game_page: Page) -> None:
    play(game_page, GE, AR)
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    game_page.reload()
    game_page.locator(".tile").first.wait_for()
    expect(game_page.locator(".grid .head-col")).to_have_text(list("GARDEN"))
    expect(game_page.locator(SEL.format("found-list"))).to_contain_text("GEAR4")
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    expect(game_page.locator(SEL.format("tries"))).to_have_attribute("aria-label", "3 of 3 tries left")


def test_end_then_new_game(game_page: Page) -> None:
    play(game_page, GE, AR)
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-reason"))).to_have_text("You ended the game · GARDEN × SUMMER")
    expect(game_page.locator(SEL.format("over-found"))).to_have_text("GEAR4")
    expect(game_page.locator(SEL.format("missed")).locator("li")).to_have_count(8)
    game_page.locator(SEL.format("new-game")).click()
    game_page.locator(SEL.format("hints-go")).click()  # the hints dialog, left as it is: none (H1)
    expect(game_page.locator("#screen-game")).to_be_visible()
    expect(game_page.locator(SEL.format("score"))).to_have_text("0")
    expect(game_page.locator(SEL.format("counter"))).to_contain_text("Found 0 of")


def test_duplicate_shows_the_already_found_popup(game_page: Page) -> None:
    play(game_page, GE, AR)
    play(game_page, GE, AR)
    expect(game_page.locator(SEL.format("toast"))).to_contain_text("GEAR is already in your list")
    expect(game_page.locator(SEL.format("tries"))).to_have_attribute("aria-label", "3 of 3 tries left")


@pytest.mark.parametrize(("word1", "word2"), [("GREAT", "SUMMR"), ("ABCDEFGHIJ", "KLMNOPQRST")])
def test_flow_9_grids_fit_the_game_area(page: Page, live_server, fake_api, console_errors, word1, word2) -> None:
    fake_api.word1, fake_api.word2 = word1, word2
    page.set_viewport_size({"width": 1000, "height": 800})
    page.goto(live_server.base_url + "/")
    enter(page)
    page.locator(".tile").first.wait_for()

    app = page.locator("#app").bounding_box()
    found = page.locator(".found").bounding_box()
    boxes = [t.bounding_box() for t in page.locator(".tile").all()]
    assert len(boxes) == len(word1) * len(word2)
    for b in boxes:
        assert app["x"] <= b["x"] and b["x"] + b["width"] + 3 <= found["x"]  # +3: the drop shadow
        assert app["y"] + 64 <= b["y"] and b["y"] + b["height"] + 3 <= app["y"] + 640 - 112
    for a, b in zip(boxes, boxes[1:]):
        if a["y"] == b["y"]:
            assert a["x"] + a["width"] <= b["x"]  # no overlap within a row
    assert console_errors == []


def test_theme_toggle_switches_and_is_remembered(game_page: Page) -> None:
    html = game_page.locator("html")
    toggle = game_page.locator(SEL.format("theme-toggle"))
    expect(html).not_to_have_class("is-dark")  # Chromium in tests reports a light system setting
    toggle.click()
    expect(html).to_have_class("is-dark")
    expect(html).to_have_attribute("data-theme", "dark")
    assert game_page.evaluate("getComputedStyle(document.body).getPropertyValue('--ground').trim()") == "#171A12"
    game_page.reload()
    expect(html).to_have_class("is-dark")
    toggle.click()
    expect(html).not_to_have_class("is-dark")


# --- daily (T24): MEDICAL across, CORRECT down on the fake clock's 2026-10-11 ---

DEMOCRATIC = [(4, 2), (1, 0), (2, 4), (6, 5), (0, 3)]  # DE MO CR AT IC


def open_daily(page: Page) -> None:
    page.locator(SEL.format("mode-daily")).click()
    expect(page.locator(".grid .head-col")).to_have_text(list("MEDICAL"))
    expect(page.locator('.modes [data-mode="daily"]')).to_have_attribute("aria-current", "page")


def test_flow_7_daily_game(game_page: Page) -> None:
    open_daily(game_page)
    expect(game_page.locator(".grid .head:not(.head-col)")).to_have_text(list("CORRECT"))
    expect(game_page.locator(SEL.format("answers-note"))).to_contain_text("after midnight UTC")
    expect(game_page.locator(SEL.format("won"))).to_be_hidden()

    play(game_page, *DEMOCRATIC)
    won = game_page.locator(SEL.format("won"))
    expect(won).to_contain_text("Daily challenge won · Sun 11 Oct")
    expect(won).to_contain_text("You found DEMOCRATIC (10 letters)")
    expect(game_page.locator(SEL.format("score"))).to_have_text("25")
    expect(game_page.locator(".tile").first).to_be_enabled()  # play continues after the win

    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("25")
    expect(game_page.locator(SEL.format("missed"))).to_be_hidden()  # no missed words in daily
    expect(game_page.locator(SEL.format("over-answers-note"))).to_contain_text("after midnight UTC")
    expect(game_page.locator(SEL.format("new-game"))).to_have_text("Play free")
    # the server's clock stands at noon UTC; this browser's clock is today's real time
    expect(game_page.locator(SEL.format("over-next"))).to_have_text("New daily in 12 h")
    expect(game_page.locator(SEL.format("over-streak"))).to_have_text("1 day in a row")


def test_daily_tab_again_shows_the_finished_game(game_page: Page) -> None:
    open_daily(game_page)
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_be_visible()
    game_page.locator('.modes [data-mode="free"]').click()
    expect(game_page.locator(".grid .head-col")).to_have_text(list("GARDEN"))
    game_page.locator(SEL.format("mode-daily")).click()
    expect(game_page.locator(SEL.format("over-answers-note"))).to_be_visible()  # one daily game a day


def test_past_answers_before_midnight_show_yesterday(game_page: Page) -> None:
    open_daily(game_page)
    game_page.locator(SEL.format("past-answers")).click()
    expect(game_page.locator(SEL.format("answers-date"))).to_have_text("Sat 10 Oct 2026")
    expect(game_page.locator(SEL.format("answers-meta"))).to_have_text("STRONG × MEANING · 2 words")
    # a day not played: the choice comes first, and no answer is on the page (L6)
    expect(game_page.locator(SEL.format("answers-play-text"))).to_have_text("You didn’t play this day. Play it now, or see its answers.")
    expect(game_page.locator(SEL.format("answers-list"))).to_be_hidden()
    assert "GENERATION" not in game_page.locator("#screen-answers").inner_text()
    game_page.locator(SEL.format("answers-show")).click()
    expect(game_page.locator(SEL.format("answers-list")).locator("li").first).to_have_text("GENERATION25")
    expect(game_page.locator(SEL.format("answers-play"))).to_be_hidden()
    expect(game_page.locator(SEL.format("answers-next"))).to_be_disabled()  # today's answers aren't out
    expect(game_page.locator(SEL.format("answers-you"))).to_be_hidden()  # no daily game that day
    game_page.locator(SEL.format("answers-back")).click()
    expect(game_page.locator(".grid .head-col")).to_have_text(list("MEDICAL"))


def test_past_answers_after_midnight_mark_your_finds(game_page: Page, live_server) -> None:
    open_daily(game_page)
    play(game_page, *DEMOCRATIC)
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("25")
    live_server.clock.advance(12 * 3600)  # 2026-10-12T00:00Z: yesterday's answers are out

    game_page.locator(SEL.format("past-answers-over")).click()
    expect(game_page.locator(SEL.format("answers-date"))).to_have_text("Sun 11 Oct 2026")
    expect(game_page.locator(SEL.format("answers-meta"))).to_contain_text("MEDICAL × CORRECT")
    expect(game_page.locator(SEL.format("answers-you"))).to_have_text("You: 1 word · 25")
    mine = game_page.locator(f'{SEL.format("answers-list")} li[data-mine="true"]')
    expect(mine).to_have_text(["DEMOCRATIC25"])
    expect(game_page.locator(SEL.format("answers-next"))).to_be_disabled()

    game_page.locator(SEL.format("answers-prev")).click()
    expect(game_page.locator(SEL.format("answers-date"))).to_have_text("Sat 10 Oct 2026")
    expect(game_page.locator(SEL.format("answers-you"))).to_be_hidden()
    expect(game_page.locator(SEL.format("answers-play"))).to_be_visible()  # not played: the choice, not the list
    game_page.locator(SEL.format("answers-prev")).click()
    expect(game_page.locator(SEL.format("answers-empty"))).to_have_text("There was no daily challenge on that day.")
    expect(game_page.locator(SEL.format("answers-play"))).to_be_hidden()
    game_page.locator(SEL.format("answers-back")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("25")  # back where it came from


# --- leaderboards ---

XSS = "<img src=x onerror=window.__x=1>"


def board_rows(page: Page) -> list[str]:
    return page.locator(f'{SEL.format("boards-rows")} tr').all_inner_texts()


def test_boards_show_your_game_and_go_back(game_page: Page) -> None:
    play(game_page, GE, AR)
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("4")

    game_page.locator(SEL.format("boards-open")).click()
    expect(game_page.get_by_role("heading", name="Leaderboards")).to_be_visible()
    expect(game_page.get_by_role("tab", name="Free · month")).to_have_attribute("aria-selected", "true")
    expect(game_page.locator(SEL.format("boards-period"))).to_have_text("October 2026")
    mine = game_page.locator(f'{SEL.format("boards-rows")} tr[data-me="true"]')
    expect(mine.locator("td")).to_have_text(["1", "Tester (you)", "4"])
    expect(game_page.locator(SEL.format("boards-next"))).to_be_disabled()  # no boards from the future

    game_page.locator(SEL.format("boards-prev")).click()
    expect(game_page.locator(SEL.format("boards-period"))).to_have_text("September 2026")
    expect(game_page.locator(SEL.format("boards-empty"))).to_have_text("No scores yet.")
    game_page.locator(SEL.format("boards-next")).click()
    expect(mine).to_have_count(1)

    game_page.get_by_role("tab", name="Today’s daily").click()
    expect(game_page.locator(SEL.format("boards-period"))).to_have_text("Sun 11 Oct 2026")
    expect(game_page.locator(SEL.format("boards-empty"))).to_be_visible()
    game_page.get_by_role("tab", name="Daily · month").click()
    expect(game_page.locator(SEL.format("boards-period"))).to_have_text("October 2026")

    game_page.locator(SEL.format("boards-back")).click()
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("4")  # back where it came from


def test_flow_8_nickname_shows_as_text_on_the_board(game_page: Page, live_server) -> None:
    conn = sqlite3.connect(live_server.app.state.settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO users (id, token_hash, nickname, nickname_key, created_at) VALUES (?, ?, ?, ?, ?)",
            ("xss-user", "0" * 64, XSS, XSS.lower(), "2026-10-11T00:00:00.000000Z"),
        )
        conn.execute("INSERT INTO rankings VALUES ('xss-user', 'free', '2026-10', 99, 0)")
    conn.close()
    game_page.locator(SEL.format("boards-open")).click()
    cells = game_page.locator(f'{SEL.format("boards-rows")} tr').first.locator("td")
    expect(cells).to_have_text(["1", XSS, "99"])
    expect(game_page.locator("#screen-boards img")).to_have_count(0)
    assert game_page.evaluate("window.__x") is None


# --- the daily record (L1): the streak and the statistics ---

def stat(page: Page, block: str, key: str):
    return page.locator(f'{SEL.format(block)} [data-stat="{key}"] dd')


def open_you(page: Page) -> None:
    page.locator(SEL.format("boards-open")).click()
    page.get_by_role("tab", name="You", exact=True).click()


def test_finishing_a_daily_takes_the_streak_from_0_to_1(game_page: Page) -> None:
    open_you(game_page)
    expect(stat(game_page, "stats-you", "streak")).to_have_text("0")
    expect(game_page.locator(f'{SEL.format("stats-you")} .stats-more')).to_have_text("Find a word in the daily to start a streak.")
    expect(game_page.locator(SEL.format("boards-period"))).to_be_hidden()  # no month to page through here
    game_page.locator(SEL.format("boards-back")).click()

    open_daily(game_page)
    play(game_page, *DEMOCRATIC)
    game_page.locator(SEL.format("end")).click()
    for key, text in (("played", "1"), ("rate", "100"), ("streak", "1"), ("best", "1")):
        expect(stat(game_page, "stats-over", key)).to_have_text(text)
    record = game_page.locator(SEL.format("stats-over"))
    expect(record.locator(".stats-more")).to_have_text("Best score 25 · Longest word DEMOCRATIC")
    expect(record.locator(".stats-days span")).to_have_count(30)
    expect(record.locator('.stats-days [data-day="won"]')).to_have_count(1)
    expect(record.locator(".stats-days")).to_have_attribute("aria-label", "Last 30 days: played on 1, won on 1. Today is last.")
    expect(game_page.locator(SEL.format("streak"))).to_be_hidden()  # one day is no badge yet

    open_you(game_page)
    expect(stat(game_page, "stats-you", "streak")).to_have_text("1")
    game_page.get_by_role("tab", name="Free · month").click()  # the board comes back with its month
    expect(game_page.locator(SEL.format("boards-period"))).to_have_text("October 2026")
    expect(game_page.locator(SEL.format("stats-you"))).to_be_hidden()


def test_the_header_shows_the_streak_from_two_days_on(page: Page, live_server, fake_api, console_errors) -> None:
    fake_api.mode, fake_api.daily_date, fake_api.word1, fake_api.word2 = "daily", "2026-10-11", "MEDICAL", "CORRECT"
    fake_api.past = {1: False}  # played yesterday: a streak of one until today's first word
    page.goto(live_server.base_url + "/")
    enter(page)
    opener, badge = page.locator(SEL.format("boards-open")), page.locator(SEL.format("streak"))
    expect(opener).to_have_attribute("data-streak", "1")
    expect(badge).to_be_hidden()
    expect(opener).to_have_attribute("aria-label", "Leaderboards and your statistics")

    play(page, *DEMOCRATIC)
    expect(badge).to_have_text("2")
    expect(badge).to_have_attribute("aria-hidden", "true")  # the button's label carries it for screen readers
    expect(opener).to_have_attribute("aria-label", "Leaderboards and your statistics, 2 days in a row")
    assert console_errors == []


def test_a_failed_statistics_request_leaves_the_game_playable(page: Page, live_server, fake_api, console_errors) -> None:
    page.route("**/api/users/me/stats", lambda route: route.abort())
    fake_api.mode, fake_api.daily_date, fake_api.over = "daily", "2026-10-11", True
    page.goto(live_server.base_url + "/")
    enter(page)
    expect(page.locator(f'{SEL.format("stats-over")} .stats-more')).to_have_text("Couldn’t load your statistics.")
    expect(page.locator(SEL.format("new-game"))).to_be_enabled()
    expect(page.locator(SEL.format("streak"))).to_be_hidden()


# --- the next daily (L4): a countdown on the server's clock ---

SERVER_NOON = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)  # FakeApi.server_time
COUNT_NOTES = """() => {
  window.__notes = 0;
  new MutationObserver((list) => { window.__notes += list.length; })
    .observe(document.querySelector('[data-testid="over-next"]'), { childList: true, characterData: true, subtree: true });
}"""


def daily_over_page(page: Page, live_server, fake_api, device_time: datetime) -> None:
    fake_api.mode, fake_api.daily_date, fake_api.word1, fake_api.word2 = "daily", "2026-10-11", "MEDICAL", "CORRECT"
    fake_api.found, fake_api.over, fake_api.past = ["DEMOCRATIC"], True, {1: False, 2: False}
    page.clock.install(time=device_time)
    page.goto(live_server.base_url + "/")
    enter(page)
    expect(page.locator(SEL.format("over-streak"))).to_have_text("3 days in a row")


@pytest.mark.parametrize("hours_off", [2, -2])
def test_the_countdown_runs_on_the_servers_clock(page: Page, live_server, fake_api, console_errors, hours_off: int) -> None:
    daily_over_page(page, live_server, fake_api, SERVER_NOON + timedelta(hours=hours_off))
    note, button = page.locator(SEL.format("over-next")), page.locator(SEL.format("new-game"))
    expect(note).to_have_text("New daily in 12 h")  # midnight UTC, whatever the device says
    expect(button).to_have_text("Play free")
    assert page.evaluate("document.querySelector('[data-testid=over-next]').closest('[aria-live], [role=status], [role=alert]')") is None

    page.evaluate(COUNT_NOTES)
    page.clock.run_for(3 * 60_000)
    expect(note).to_have_text("New daily in 11 h 57 min")
    assert page.evaluate("window.__notes") == 3  # once a minute, not every second

    page.clock.fast_forward(11 * 3600_000 + 56 * 60_000)  # a jump, as after a sleeping laptop: the next tick catches up
    expect(note).to_have_text("New daily in 1 min")
    page.clock.fast_forward(60_000)
    expect(note).to_have_text("Today’s daily is ready.")
    expect(button).to_have_text("Play today’s daily")
    fake_api.daily_date, fake_api.found, fake_api.over = "2026-10-12", [], False
    button.click()
    expect(page.locator(".tile").first).to_be_visible()
    assert "POST /api/games" in fake_api.calls[-3:]
    assert console_errors == []


# --- sharing a daily result (L2): how the game went, and no word ---

SHARE_TEXT = "async ([game, host, streak]) => (await import('/js/share.js')).shareText(game, host, streak)"
FILLED = "async ([found, total]) => (await import('/js/share.js')).filled(found, total)"
# the squares the ladder is drawn with: green, yellow, orange, purple, and white for what wasn't found
GREEN, YELLOW, ORANGE, PURPLE, WHITE = "\U0001F7E9", "\U0001F7E8", "\U0001F7E7", "\U0001F7EA", "\u2B1C"
KEYCAP = {4: "4\ufe0f\u20e3", 6: "6\ufe0f\u20e3", 8: "8\ufe0f\u20e3", 10: "\U0001F51F"}
TROPHY, FIRE = "\U0001F3C6", "\U0001F525"


def words_of(counts: dict[int, int]) -> list[dict]:
    """Found words as the page holds them; the ladder reads only their lengths, so the letters don't matter."""
    return [{"word": "A" * length, "points": 0} for length, n in counts.items() for _ in range(n)]


def test_share_copies_a_result_without_any_word(game_page: Page, lex) -> None:
    # the page's own clipboard call is caught, so a test run never overwrites the system clipboard
    game_page.evaluate("navigator.clipboard.writeText = (text) => { window.__copied = text; return Promise.resolve(); }")
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("share"))).to_be_hidden()  # free play has nothing to compare
    open_daily(game_page)
    play(game_page, *DEMOCRATIC)
    game_page.locator(SEL.format("end")).click()
    game_page.locator(SEL.format("share")).click()
    expect(game_page.locator("#toast-title")).to_have_text("Copied")

    text = game_page.evaluate("window.__copied")
    answers = lex.solve("MEDICAL", "CORRECT")  # one of 4, one of 6, one of 10 and one of 12 letters
    host = game_page.evaluate("location.host")
    assert text.split("\n") == [
        f"TRUR daily · Sun 11 Oct {TROPHY}", f"25 points · 1 of {len(answers)} words", "",
        f"{KEYCAP[4]} {WHITE * 8}", f"{KEYCAP[6]} {WHITE * 8}", f"{KEYCAP[10]} {PURPLE}", host,  # no 8-letter answer, no 8 row
    ]
    assert not [w for w in (*answers, "MEDICAL", "CORRECT") if w in text.upper()]


def test_share_text_is_a_ladder_of_bars_by_word_length(game_page: Page) -> None:
    # the 16 Dec 2026 board: 47 answers of 4 letters, 49 of 6, 7 of 8 and one of 10 or more
    totals = {"4": 47, "6": 49, "8": 7, "10": 1}
    game = {"daily_date": "2026-12-16", "score": 477, "won": True, "found_count": 64, "total_words": 104,
            "found": words_of({4: 30, 6: 28, 8: 5, 10: 1}), "length_totals": totals}
    text = game_page.evaluate(SHARE_TEXT, [game, "trur.fly.dev", 5])
    assert text.split("\n") == [
        f"TRUR daily · Wed 16 Dec {TROPHY}", "477 points · 64 of 104 words", f"{FIRE} 5 days in a row", "",
        f"{KEYCAP[4]} {GREEN * 5}{WHITE * 3}", f"{KEYCAP[6]} {YELLOW * 5}{WHITE * 3}",
        f"{KEYCAP[8]} {ORANGE * 6}{WHITE * 2}", f"{KEYCAP[10]} {PURPLE}", "trur.fly.dev",
    ]


def test_share_text_for_a_day_not_won_and_a_streak_of_one(game_page: Page) -> None:
    totals = {"4": 47, "6": 49, "8": 7, "10": 1}
    game = {"daily_date": "2026-12-16", "score": 1, "won": False, "found_count": 1, "total_words": 104,
            "found": words_of({4: 1}), "length_totals": totals}
    text = game_page.evaluate(SHARE_TEXT, [game, "trur.fly.dev", 1])
    assert text.split("\n") == [
        "TRUR daily · Wed 16 Dec", "1 point · 1 of 104 words", "",  # no trophy, no flame, one point
        f"{KEYCAP[4]} {GREEN}{WHITE * 7}", f"{KEYCAP[6]} {WHITE * 8}", f"{KEYCAP[8]} {WHITE * 8}", f"{KEYCAP[10]} {WHITE}",
        "trur.fly.dev",
    ]


def test_share_text_counts_a_longer_word_in_the_ten_row_and_skips_a_length_with_no_answers(game_page: Page) -> None:
    game = {"daily_date": "2026-12-16", "score": 36, "won": True, "found_count": 1, "total_words": 3,
            "found": words_of({12: 1}), "length_totals": {"4": 1, "10": 2}}
    assert game_page.evaluate(SHARE_TEXT, [game, "trur.fly.dev"]).split("\n")[3:] == [
        f"{KEYCAP[4]} {WHITE * 8}", f"{KEYCAP[10]} {PURPLE}", "trur.fly.dev"]


def test_share_text_without_the_answer_counts_has_no_ladder(game_page: Page) -> None:
    # a game closed by the page itself (day over, ended in another tab) never got them
    for totals in (None, {}):
        game = {"daily_date": "2026-12-16", "score": 9, "won": False, "found_count": 1, "total_words": 104,
                "found": words_of({6: 1}), "length_totals": totals}
        assert game_page.evaluate(SHARE_TEXT, [game, "trur.fly.dev", 3]).split("\n") == [
            "TRUR daily · Wed 16 Dec", "9 points · 1 of 104 words", f"{FIRE} 3 days in a row", "trur.fly.dev"]


@pytest.mark.parametrize(("found", "total", "squares"), [
    (0, 47, 0), (1, 47, 1), (1, 200, 1),  # one word shows, however many there are
    (12, 47, 2), (24, 47, 4), (30, 47, 5), (46, 47, 7), (47, 47, 8),  # all but one never reads as all
    (1, 1, 8), (3, 2, 8), (0, 0, 0), (5, 0, 0),  # the lot found; a stored total a dictionary change has since passed; none exist
])
def test_the_bar_fills_in_proportion(game_page: Page, found: int, total: int, squares: int) -> None:
    assert game_page.evaluate(FILLED, [found, total]) == squares


def test_share_says_so_when_the_clipboard_refuses(page: Page, live_server, fake_api) -> None:
    fake_api.mode, fake_api.daily_date, fake_api.over = "daily", "2026-10-11", True
    page.add_init_script("Object.defineProperty(navigator, 'clipboard', { value: { writeText: () => Promise.reject(new Error('no')) } });")
    page.goto(live_server.base_url + "/")
    enter(page)
    page.locator(SEL.format("share")).click()
    expect(page.locator("#toast-title")).to_have_text("Couldn’t share")


# --- how to play (U1) ---

# Tab may pass through the browser's own controls (then <body> has focus), never through the page behind
HELP_FOCUS = "() => { const a = document.activeElement; return a === document.body || document.getElementById('help').contains(a); }"


def test_a_new_player_sees_the_rules_once_and_a_returning_one_never(page: Page, live_server, console_errors) -> None:
    page.goto(live_server.base_url + "/")
    expect(page.locator("#help")).to_be_hidden()  # not over the nickname prompt
    page.locator("#nick").fill("Tester")
    page.get_by_role("button", name="Play").click()
    rules = page.locator("#help")
    expect(page.locator("#screen-welcome")).to_be_visible()
    expect(rules).to_be_hidden()  # they come with the first game
    page.locator(SEL.format("welcome-free")).click()
    expect(rules).to_be_visible()
    expect(rules.get_by_role("heading", name="How to play")).to_be_visible()
    expect(rules.locator(".help-steps li")).to_have_count(3)
    expect(rules.locator("img")).to_have_count(0)  # the pictures are the real tile styles
    assert page.evaluate("document.getElementById('help').matches(':modal')")
    page.locator(SEL.format("help-done")).click()
    expect(rules).to_be_hidden()
    expect(page.locator(".tile")).to_have_count(36)

    page.reload()
    expect(page.locator(".tile")).to_have_count(36)
    expect(rules).to_be_hidden()
    page.evaluate("localStorage.clear()")  # even without the mark: only the nickname flow shows it unasked
    page.reload()
    expect(page.locator(".tile")).to_have_count(36)
    expect(rules).to_be_hidden()
    assert console_errors == []


def test_the_question_mark_opens_the_rules_and_escape_returns_to_it(game_page: Page) -> None:
    opener, rules = game_page.locator(SEL.format("help-open")), game_page.locator("#help")
    expect(opener).to_have_attribute("aria-label", "How to play")
    opener.click()
    expect(rules).to_be_visible()
    for _ in range(6):  # focus never reaches the page behind the dialog
        game_page.keyboard.press("Tab")
        assert game_page.evaluate(HELP_FOCUS)
    game_page.keyboard.press("Escape")
    expect(rules).to_be_hidden()
    expect(opener).to_be_focused()

    opener.click()
    game_page.locator(SEL.format("help-close")).click()
    expect(rules).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    game_page.mouse.click(5, 5)  # the backdrop
    expect(rules).to_be_hidden()

    play(game_page, GE, AR)  # the game is as it was
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    game_page.locator(SEL.format("end")).click()
    expect(opener).to_be_hidden()  # the "?" belongs to the game's action area


# --- ranks inside one grid (L3): GARDEN × SUMMER holds 56 points, so the ranks come at 3, 9, 17, 28 and 40 ---

COUNT_RANK_NEWS = """() => {
  window.__rankNews = 0;
  new MutationObserver(() => { if (/Rank reached/.test(document.getElementById("sr-status").textContent)) window.__rankNews += 1; })
    .observe(document.getElementById("sr-status"), { childList: true, characterData: true, subtree: true });
}"""


def test_a_rank_is_shown_with_its_bar_and_announced_once(game_page: Page) -> None:
    name, to_next, bar = (game_page.locator(SEL.format(t)) for t in ("rank-name", "rank-next", "rank-bar"))
    expect(name).to_have_text("No rank yet")
    expect(to_next).to_have_text("3 points to Apprentice")
    expect(bar).to_have_attribute("aria-label", "Rank 0 of 5, 3 points to the next")
    game_page.evaluate(COUNT_RANK_NEWS)

    play(game_page, GE, AR)  # GEAR, 4 points
    expect(name).to_have_text("Apprentice")
    expect(to_next).to_have_text("5 points to Builder")
    expect(bar).to_have_attribute("aria-label", "Rank 1 of 5, 5 points to the next")
    expect(game_page.locator(SEL.format("rank"))).to_have_attribute("data-up", "a")
    expect(game_page.locator("#sr-status")).to_have_text("GEAR, 4 points. 1 of 9 found. Rank reached: Apprentice.")
    assert round(float(game_page.evaluate("getComputedStyle(document.querySelector('[data-testid=rank-bar]')).getPropertyValue('--share')")), 3) == round(1 / 6, 3)

    play(game_page, NE, AR)  # NEAR: 8 points, one short of Builder
    expect(to_next).to_have_text("1 point to Builder")
    expect(bar).to_have_attribute("aria-label", "Rank 1 of 5, 1 point to the next")
    expect(game_page.locator("#sr-status")).to_have_text("NEAR, 4 points. 2 of 9 found.")
    assert game_page.evaluate("window.__rankNews") == 1  # told once, with the word that reached it

    game_page.reload()  # the rank comes back with the game, and reaching it isn't announced again
    expect(name).to_have_text("Apprentice")
    expect(game_page.locator("#sr-status")).to_have_text("")
    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-meta"))).to_have_text("points · 2 of 9 words · Apprentice")


def test_a_game_without_ranks_shows_no_rank(page: Page, live_server, fake_api, console_errors) -> None:
    fake_api.ranked = False
    page.goto(live_server.base_url + "/")
    enter(page)
    expect(page.locator(SEL.format("counter"))).to_have_text("Found 0 of 9")
    expect(page.locator(SEL.format("rank"))).to_be_hidden()
    play(page, GE, AR)
    expect(page.locator(SEL.format("score"))).to_have_text("4")
    expect(page.locator("#sr-status")).to_have_text("GEAR, 4 points. 1 of 9 found.")
    assert console_errors == []


# --- the pick order on picked tiles (U3) ---

# the drawn number: '"1"' from content '"1" / ""' (the empty alt text keeps it out of the tile's name)
AFTER = "(el) => { const s = getComputedStyle(el, '::after'); return s.display === 'none' ? null : s.content.split(' / ')[0]; }"


def test_picked_tiles_show_their_order_and_keep_their_name(game_page: Page) -> None:
    ge, ar = tile(game_page, GE), tile(game_page, AR)
    assert ge.evaluate(AFTER) == "none"  # nothing drawn on a tile that isn't picked
    ge.click()
    ar.click()
    assert (ge.evaluate(AFTER), ar.evaluate(AFTER)) == ('"1"', '"2"')
    expect(game_page.get_by_role("button", name="GE", exact=True, pressed=True)).to_have_count(1)  # the name is still the two letters
    expect(ge).to_have_attribute("aria-description", "pick 1 of 2")
    expect(ar).to_have_attribute("aria-description", "pick 2 of 2")

    ge.click()  # taking the first one back moves the second up
    assert (ge.evaluate(AFTER), ar.evaluate(AFTER)) == ("none", '"1"')
    expect(ge).not_to_have_attribute("aria-description", re.compile(".*"))
    expect(ar).to_have_attribute("aria-description", "pick 1 of 1")
    game_page.locator(SEL.format("clear")).click()
    expect(game_page.locator(".tile[data-order]")).to_have_count(0)


def test_small_tiles_leave_the_pick_order_out(page: Page, live_server, fake_api, console_errors) -> None:
    fake_api.word1, fake_api.word2 = "ABCDEFGHIJ", "KLMNOPQRST"  # 10 × 10: tiles under 36 px
    page.goto(live_server.base_url + "/")
    enter(page)
    first = tile(page, (0, 0))
    first.click()
    expect(page.locator("#grid")).to_have_attribute("data-dense", "true")
    expect(first).to_have_attribute("data-order", "1")
    assert first.evaluate(AFTER) is None
    expect(first).to_have_attribute("aria-description", "pick 1 of 1")  # still told to screen readers
    assert console_errors == []


# --- feedback when a word lands (U2) ---

def test_an_accepted_word_pops_its_tiles_and_counts_the_score_up(game_page: Page) -> None:
    game_page.evaluate("""() => { window.__scores = [];
      new MutationObserver(() => window.__scores.push(Number(document.querySelector('[data-testid="score"]').textContent)))
        .observe(document.querySelector('[data-testid="score"]'), { childList: true, characterData: true, subtree: true }); }""")
    play(game_page, GE, AR)
    expect(tile(game_page, GE)).to_have_attribute("data-pop", "a")
    assert game_page.evaluate("getComputedStyle(document.querySelector('.tile[data-pop]')).animationName") == "pop-a"
    delays = [tile(game_page, rc).evaluate("(el) => el.style.getPropertyValue('--pop-delay')") for rc in (GE, AR)]
    assert delays == ["0ms", "40ms"]  # in pick order
    tile(game_page, AR).click()  # selectable while it pops
    expect(tile(game_page, AR)).to_have_attribute("data-state", "selected")
    expect(game_page.locator(".burst span")).to_have_count(12)  # the first rank, from the rank block
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    scores = game_page.evaluate("window.__scores")
    assert scores == sorted(scores) and scores[-1] == 4 and len(scores) > 1  # it counts up, never down
    expect(game_page.locator(".burst")).to_have_count(0)
    expect(game_page.locator(".tile[data-pop]")).to_have_count(0)

    game_page.locator(SEL.format("clear")).click()
    play(game_page, NE, AR)  # no new rank: no blocks
    expect(game_page.locator(SEL.format("score"))).to_have_text("8")
    expect(game_page.locator(".burst")).to_have_count(0)


def test_a_daily_win_throws_blocks_from_the_won_banner(game_page: Page) -> None:
    open_daily(game_page)
    play(game_page, *DEMOCRATIC)
    expect(game_page.locator(SEL.format("won"))).to_be_visible()
    expect(game_page.locator(".burst")).to_have_count(1)  # one burst for the win, not a second for the rank
    box = game_page.locator(SEL.format("won")).bounding_box()
    tops = game_page.locator(".burst span").evaluate_all("(els) => els.map((el) => parseFloat(el.style.getPropertyValue('--y')))")
    app_top = game_page.locator("#app").bounding_box()["y"]
    assert all(box["y"] <= app_top + y <= box["y"] + box["height"] for y in tops)


# --- the recovery code (B1): save a player, bring it back in another browser ---

CODE_SHAPE = re.compile(r"^([bdfghjklmnprstvz][aeiou]){2}(-([bdfghjklmnprstvz][aeiou]){2}){3}$")


def test_a_saved_player_comes_back_in_another_browser(game_page: Page, live_server, new_context) -> None:
    play(game_page, GE, AR)
    open_you(game_page)
    game_page.locator(SEL.format("save-open")).click()
    shown = game_page.locator(SEL.format("save-code"))
    expect(shown).to_have_text(CODE_SHAPE)
    code = shown.inner_text()
    expect(game_page.locator(SEL.format("save-open"))).to_have_text("Make a new code")
    game_page.get_by_role("tab", name="Free · month").click()  # shown once: leaving the tab takes it away
    game_page.get_by_role("tab", name="You", exact=True).click()
    expect(game_page.locator(SEL.format("save-box"))).to_be_hidden()
    expect(shown).to_have_text("")

    other = new_context().new_page()  # another browser: no cookie
    errors = watch_errors(other)
    other.goto(live_server.base_url + "/")
    other.locator(SEL.format("recover-open")).click()
    expect(other.get_by_role("heading", name="Bring back your player")).to_be_visible()
    expect(other.locator("#nick-form")).to_be_hidden()
    other.locator("#recover-nick").fill("Tester")
    other.locator("#recover-code").fill("bada-bada-bada-bada")
    other.locator(SEL.format("recover-submit")).click()
    expect(other.locator("#recover-error")).to_have_text("That nickname and code don’t match.".replace("’", "'"))
    other.locator("#recover-code").fill(code.upper().replace("-", " "))
    other.locator(SEL.format("recover-submit")).click()
    other.locator(SEL.format("welcome-free")).click()
    expect(other.locator(".tile")).to_have_count(36)
    expect(other.locator("#help")).to_be_hidden()  # a returning player isn't shown the rules
    expect(other.locator(SEL.format("score"))).to_have_text("4")  # the same player's open game
    other.reload()
    expect(other.locator(SEL.format("score"))).to_have_text("4")  # and it stays that player
    assert [e for e in errors if "403" not in e] == []  # the wrong code's 403 is expected

    game_page.reload()
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")  # the first browser is still signed in


def test_the_recovery_form_swaps_with_the_nickname_form(page: Page, live_server, fake_api, console_errors) -> None:
    fake_api.nickname, fake_api.saved = None, ("Tester", "lodi-banu-kefa-tumo")
    page.goto(live_server.base_url + "/")
    toggle = page.locator(SEL.format("recover-open"))
    expect(toggle).to_have_text("I have a recovery code")
    toggle.click()
    expect(page.locator("#recover-nick")).to_be_focused()
    expect(toggle).to_have_text("I’m new here: pick a nickname")
    toggle.click()
    expect(page.get_by_role("heading", name="Pick a nickname")).to_be_visible()
    expect(page.locator("#recover-form")).to_be_hidden()
    expect(page.locator("#nick")).to_be_focused()
    expect(page.locator(SEL.format("privacy"))).to_contain_text("recovery code")

    toggle.click()
    page.locator("#recover-nick").fill("Tester")
    page.locator("#recover-code").fill("lodi-banu-kefa-tumo")
    page.keyboard.press("Enter")
    expect(page.locator(SEL.format("welcome-title"))).to_have_text("Hello, Tester")
    enter(page)
    expect(page.locator(".tile").first).to_be_visible()
    expect(page.locator("#help")).to_be_hidden()


# --- how rare each word was (L5) ---

def daily_over(fake_api) -> None:
    fake_api.mode, fake_api.daily_date, fake_api.word1, fake_api.word2 = "daily", "2026-10-11", "MEDICAL", "CORRECT"
    fake_api.found, fake_api.over = ["DEMOCRATIC"], True


def test_past_answers_show_each_words_share_as_a_bar_with_a_text(page: Page, live_server, fake_api, console_errors) -> None:
    daily_over(fake_api)
    fake_api.players = 12
    page.goto(live_server.base_url + "/")
    enter(page)
    page.locator(SEL.format("past-answers-over")).click()
    expect(page.locator(SEL.format("answers-players"))).to_have_text("share of the day’s 12 players")
    mine = page.locator(f'{SEL.format("answers-list")} li[data-mine="true"]')
    expect(mine).to_have_attribute("data-share", "100")
    expect(mine).to_have_text("DEMOCRATIC25, found by 100 percent")  # the bar's text equivalent, for screen readers
    expect(mine).to_have_attribute("title", "Found by 100 % of players")
    rows = page.locator(f'{SEL.format("answers-list")} li')
    assert rows.count() == 4 and page.locator(f'{SEL.format("answers-list")} li[data-share]').count() == 4
    widths = rows.evaluate_all("(els) => els.map((el) => [Number(el.dataset.share), parseFloat(getComputedStyle(el, '::after').width), el.clientWidth - 8])")
    assert all(abs(bar - full * share / 100) <= 1 for share, bar, full in widths)  # the bar is as wide as the share
    assert console_errors == []


def test_past_answers_without_shares_show_no_bars(page: Page, live_server, fake_api, console_errors) -> None:
    daily_over(fake_api)  # a day with too few players: the server sends no shares
    page.goto(live_server.base_url + "/")
    enter(page)
    page.locator(SEL.format("past-answers-over")).click()
    expect(page.locator(f'{SEL.format("answers-list")} li')).to_have_count(4)
    expect(page.locator(SEL.format("answers-shares"))).to_be_hidden()
    expect(page.locator(f'{SEL.format("answers-list")} li[data-share]')).to_have_count(0)
    expect(page.locator(f'{SEL.format("answers-list")} li[data-mine="true"]')).to_have_text("DEMOCRATIC25")
    assert console_errors == []


def test_the_statistics_name_the_rarest_find(page: Page, live_server, fake_api, console_errors) -> None:
    daily_over(fake_api)
    page.goto(live_server.base_url + "/")
    enter(page)
    expect(page.locator(f'{SEL.format("stats-over")} [data-stat]').first).to_be_visible()
    expect(page.locator(SEL.format("stats-rarest"))).to_have_count(0)  # none yet
    fake_api.rarest = {"word": "DEARER", "share": 8, "date": "2026-10-09"}
    open_you(page)
    expect(page.locator(SEL.format("stats-rarest"))).to_have_text("Rarest find: DEARER, found by 8 % of players")
    assert console_errors == []


# --- the daily archive (L6): STRONG across, MEANING down on 2026-10-10 ---

SAGE = [(2, 0), (1, 5)]  # SA GE


def test_a_past_day_is_replayed_from_past_answers(game_page: Page) -> None:
    open_daily(game_page)
    game_page.locator(SEL.format("past-answers")).click()
    game_page.locator(SEL.format("answers-play-go")).click()
    game_page.locator(SEL.format("hints-go")).click()  # a new replay offers its hints first (H1)
    expect(game_page.locator(".grid .head-col")).to_have_text(list("STRONG"))
    expect(game_page.locator(".grid .head:not(.head-col)")).to_have_text(list("MEANING"))
    expect(game_page.locator(SEL.format("answers-note"))).to_have_text("Sat 10 Oct, replayed. It counts for no board and no streak.")
    expect(game_page.locator(SEL.format("won"))).to_be_hidden()
    play(game_page, *SAGE)
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")

    game_page.locator(SEL.format("past-answers")).click()  # back to the archive with the game still open
    expect(game_page.locator(SEL.format("answers-play-text"))).to_have_text("You’re replaying this day. Go on, or see its answers.")
    expect(game_page.locator(SEL.format("answers-play-go"))).to_have_text("Go on playing")
    game_page.locator(SEL.format("answers-play-go")).click()
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")

    game_page.locator(SEL.format("end")).click()
    expect(game_page.locator(SEL.format("over-reason"))).to_have_text("Sat 10 Oct, replayed · You ended the game · STRONG × MEANING")
    expect(game_page.locator(f'{SEL.format("missed")} li')).to_have_text(["GENERATION25"])  # a past day's answers are public
    expect(game_page.locator(SEL.format("share"))).to_be_hidden()
    expect(game_page.locator(SEL.format("stats-over"))).to_be_hidden()
    game_page.locator(SEL.format("past-answers-over")).click()
    expect(game_page.locator(f'{SEL.format("answers-list")} li[data-mine="true"]')).to_have_text(["SAGE4"])
    game_page.locator(SEL.format("answers-back")).click()

    open_you(game_page)  # it counted for nothing
    expect(stat(game_page, "stats-you", "played")).to_have_text("0")
    game_page.get_by_role("tab", name="Today’s daily").click()
    expect(game_page.locator(SEL.format("boards-empty"))).to_be_visible()


def test_showing_the_answers_ends_a_replayed_day(game_page: Page) -> None:
    open_daily(game_page)
    game_page.locator(SEL.format("past-answers")).click()
    game_page.locator(SEL.format("answers-play-go")).click()
    game_page.locator(SEL.format("hints-go")).click()  # a new replay offers its hints first (H1)
    expect(game_page.locator(".grid .head-col")).to_have_text(list("STRONG"))
    game_page.locator(SEL.format("past-answers")).click()
    game_page.locator(SEL.format("answers-show")).click()
    expect(game_page.locator(SEL.format("answers-list")).locator("li").first).to_have_text("GENERATION25")
    game_page.locator(SEL.format("answers-back")).click()
    # back from the answers the game is over, and nothing more can be sent
    expect(game_page.locator(SEL.format("over-reason"))).to_have_text("Sat 10 Oct, replayed · You ended the game · STRONG × MEANING")
    expect(game_page.locator(f'{SEL.format("missed")} li')).to_have_text(["GENERATION25", "SAGE4"])
    expect(game_page.locator(SEL.format("over-score"))).to_have_text("0")


# --- typing on desktop (U4) ---

def picked(page: Page) -> list[str]:
    return page.locator('.tile[data-state="selected"]').evaluate_all(
        "(els) => els.sort((a, b) => a.dataset.order - b.dataset.order).map((el) => `${el.textContent}@${el.dataset.row},${el.dataset.col}`)")


def test_gear_is_spelled_by_typing(game_page: Page) -> None:
    preview = game_page.locator("#preview")
    game_page.keyboard.press("g")
    expect(preview).to_have_text("→ G…")  # the first letter of a pair waits for the second
    game_page.keyboard.type("ear")
    expect(preview).to_have_text("→ GEAR")
    assert picked(game_page) == ["GE@4,0", "AR@5,1"]
    game_page.keyboard.press("Enter")
    expect(game_page.locator(SEL.format("score"))).to_have_text("4")
    expect(game_page.locator(SEL.format("found-list")).locator("li")).to_have_text(["GEAR4"])

    game_page.keyboard.type("GMgmgm")  # the pair is on the grid twice: the first one not picked yet, then none left
    assert picked(game_page) == ["GM@2,0", "GM@3,0"]
    game_page.keyboard.type("zz")  # no such tile
    expect(preview).to_have_text("→ GMGM")
    game_page.keyboard.press("n")
    game_page.keyboard.press("Backspace")  # first the waiting letter,
    expect(preview).to_have_text("→ GMGM")
    game_page.keyboard.press("Backspace")  # then the last tile
    assert picked(game_page) == ["GM@2,0"]
    game_page.keyboard.press("Escape")
    expect(game_page.locator('.tile[data-state="selected"]')).to_have_count(0)
    expect(preview).to_have_text("Click or type tiles to build a word")

    tile(game_page, GE).click()  # mouse and keys together: the clicked tile has the focus,
    game_page.keyboard.type("ar")  # typing takes it off the grid,
    game_page.keyboard.press("Enter")  # so Enter submits and doesn't press the tile again
    expect(game_page.locator("#toast-title")).to_have_text("GEAR is already in your list")
    game_page.keyboard.press("Tab")  # keyboard focus on a tile: Enter picks it, as it always did
    focused = game_page.locator(".tile:focus")
    expect(focused).to_have_count(1)
    game_page.keyboard.press("Enter")
    expect(focused).to_have_attribute("data-state", "selected")
    game_page.locator("body").click(position={"x": 5, "y": 5})
    game_page.keyboard.press("Escape")

    game_page.keyboard.press("Control+g")  # shortcuts with a modifier are left to the browser
    game_page.keyboard.press("e")
    expect(preview).to_have_text("→ E…")


def test_typing_is_off_in_text_fields_dialogs_and_on_other_screens(page: Page, live_server, console_errors) -> None:
    page.goto(live_server.base_url + "/")
    expect(page.locator("#nick")).to_be_focused()  # the nickname screen is up; before that the keys would go nowhere
    page.locator("#nick").press_sequentially("Gear")  # the nickname field takes its letters itself
    expect(page.locator("#nick")).to_have_value("Gear")
    page.keyboard.press("Enter")  # and Enter sends the form
    page.locator(SEL.format("welcome-free")).click()
    expect(page.locator("#help")).to_be_visible()
    page.keyboard.type("gear")  # the rules are open: nothing is picked behind them
    page.keyboard.press("Escape")
    expect(page.locator("#help")).to_be_hidden()
    expect(page.locator('.tile[data-state="selected"]')).to_have_count(0)
    expect(page.locator("#preview")).to_have_text("Click or type tiles to build a word")

    page.keyboard.type("gear")
    page.locator(SEL.format("clear")).focus()
    page.keyboard.press("Enter")  # Enter on a focused button presses that button, here Clear
    expect(page.locator('.tile[data-state="selected"]')).to_have_count(0)
    expect(page.locator(SEL.format("score"))).to_have_text("0")

    page.locator(SEL.format("boards-open")).click()
    page.keyboard.type("gear")  # on the leaderboards
    page.keyboard.press("Enter")
    page.locator(SEL.format("boards-back")).click()
    expect(page.locator('.tile[data-state="selected"]')).to_have_count(0)
    expect(page.locator(SEL.format("score"))).to_have_text("0")
    assert console_errors == []
