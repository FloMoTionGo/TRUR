"""U5: the design pass of the multiplayer screens (tasks/todo.md). One test per thing the first look showed."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.screens import SEL, STATES, reach
from trur.solver import Lexicon

pytestmark = [pytest.mark.e2e, pytest.mark.mobile]

DESKTOP = {"width": 1280, "height": 800}
SHORT = {"width": 1280, "height": 600}


def top(page: Page, testid: str) -> float:
    return page.locator(SEL.format(testid)).bounding_box()["y"]


def test_u5_match_hint_is_whole_on_desktop(page: Page, live_server, lex: Lexicon) -> None:
    page.set_viewport_size(DESKTOP)
    reach(page, live_server.base_url, lex, STATES["match"])
    expect(page.locator(SEL.format("m-preview"))).to_have_text("Click tiles to build a word")
    spare = page.evaluate("""() => {
      const hint = document.getElementById('m-preview').getBoundingClientRect();
      const well = document.querySelector('#screen-match .solution-word').getBoundingClientRect();
      return well.right - hint.right;
    }""")
    assert spare >= 8  # "Click tiles to build a word" ends inside the well


def test_u5_value_labels_stay_on_the_drawn_tile(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["match"])
    insets = phone.evaluate("""() => {
      const grid = document.getElementById('m-grid');
      if (grid.dataset.dense === 'true') return null;  // under 36 px the labels are hidden
      const tile = grid.querySelector('.tile[data-label]');
      const label = getComputedStyle(tile, '::after');
      const drawn = getComputedStyle(tile, '::before');
      return { right: parseFloat(label.right) - parseFloat(drawn.right),
               bottom: parseFloat(label.bottom) - parseFloat(drawn.bottom) };
    }""")
    if insets is not None:
        assert insets["right"] >= 2 and insets["bottom"] >= 2  # inside the visible tile, not on the cell's gap


def test_u5_match_buttons_share_one_row(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["match"])
    tops = {top(phone, name) for name in ("m-showcase-button", "m-clear", "m-submit")}
    assert len(tops) == 1


def test_u5_vote_fills_the_phone_screen(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["vote"])
    widths = phone.evaluate("""() => {
      const list = document.getElementById('vote-cands').getBoundingClientRect().width;
      return [...document.querySelectorAll('.cand')].map((c) => c.getBoundingClientRect().width / list);
    }""")
    assert all(share > .98 for share in widths)  # one wide button per word, not a short row at the top
    expect(phone.locator(SEL.format("vote-slots"))).to_be_hidden()  # the buttons carry the rank instead
    for button in phone.locator(".cand").all():
        button.click()
    expect(phone.locator(".cand-rank")).to_have_text(["1st · 5 points", "2nd · 3 points", "3rd · 1 point"])
    fits = phone.evaluate("(() => { const m = document.querySelector('.vote-main');"
                          " return m.scrollHeight <= m.clientHeight; })()")
    assert fits  # nothing to scroll, down to 320 × 568


def test_u5_vote_sits_in_the_middle_on_desktop(page: Page, live_server, lex: Lexicon) -> None:
    page.set_viewport_size(DESKTOP)
    reach(page, live_server.base_url, lex, STATES["vote"])
    above, below = page.evaluate("""() => {
      const main = document.querySelector('.vote-main').getBoundingClientRect();
      const first = document.querySelector('.vote-main > :first-child').getBoundingClientRect();
      const last = document.getElementById('vote-slots').getBoundingClientRect();
      return [first.top - main.top, main.bottom - last.bottom];
    }""")
    assert abs(above - below) <= 2
    expect(page.locator(".slot-label").last).to_have_text("3rd · 1 point")


MORE = "want => document.querySelector('.res-main').dataset.more === want"  # a function: the page's CSP allows no eval
OVERFLOWS = "() => { const m = document.querySelector('.res-main'); return m.scrollHeight > m.clientHeight + 4; }"


def check_more_cue(page: Page) -> None:
    cue = page.locator(SEL.format("res-more"))
    if not page.evaluate(OVERFLOWS):  # a tall phone shows all four players and the missed words
        assert page.viewport_size["height"] > 600
        page.wait_for_function(MORE, arg="false")
        expect(cue).to_be_hidden()
        return
    page.wait_for_function(MORE, arg="true")
    expect(cue).to_be_visible()
    page.evaluate("() => { const m = document.querySelector('.res-main'); m.scrollTop = m.scrollHeight; }")
    page.wait_for_function(MORE, arg="false")
    expect(cue).to_be_hidden()


def test_u5_results_say_when_there_is_more_below(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["results"])
    check_more_cue(phone)


def test_u5_results_say_when_there_is_more_below_on_a_short_desktop(page: Page, live_server, lex: Lexicon) -> None:
    page.set_viewport_size(SHORT)
    reach(page, live_server.base_url, lex, STATES["results"])
    check_more_cue(page)
