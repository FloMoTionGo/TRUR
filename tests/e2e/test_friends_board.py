"""L7: the friends board, a tab of the leaderboards (tasks/todo.md)."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.screens import SEL, STATES, reach
from trur.solver import Lexicon

pytestmark = [pytest.mark.e2e, pytest.mark.mobile]


def t(page: Page, name: str):
    return page.locator(SEL.format(name))


def test_l7_start_a_group_see_the_code_and_leave(phone: Page, live_server, lex: Lexicon) -> None:
    api = reach(phone, live_server.base_url, lex, STATES["friends-none"])
    expect(t(phone, "friends-group")).to_be_hidden()
    t(phone, "friends-new").click()
    expect(t(phone, "friends-code-shown")).to_have_text("ABC-234")
    expect(t(phone, "friends-size")).to_have_text("1 of 20 players")
    expect(t(phone, "friends-rows").locator("tr")).to_have_text(["1Tester (you)–0"])
    expect(t(phone, "friends-none")).to_be_hidden()

    t(phone, "friends-leave").click()  # leaving asks once more, in the page
    expect(t(phone, "friends-leave-sure")).to_be_visible()
    t(phone, "friends-leave-no").click()
    expect(t(phone, "friends-leave-sure")).to_be_hidden()
    assert "POST /api/friends/leave" not in api.calls
    t(phone, "friends-leave").click()
    t(phone, "friends-leave-yes").click()
    expect(t(phone, "friends-new")).to_be_visible()
    assert api.group is None


def test_l7_join_with_a_code_and_a_wrong_one(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["friends-none"])
    phone.locator("#friends-code").fill("zzz-999")
    t(phone, "friends-join-submit").click()
    expect(t(phone, "friends-error")).to_have_text("No group has that code.")
    expect(t(phone, "friends-new")).to_be_visible()
    phone.locator("#friends-code").fill("abc-234")
    t(phone, "friends-join-submit").click()
    expect(t(phone, "friends-code-shown")).to_have_text("ABC-234")
    expect(t(phone, "friends-error")).to_be_hidden()


def test_l7_the_board_lists_the_group_and_marks_the_player(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["boards-friends"])
    rows = t(phone, "friends-rows").locator("tr")
    expect(rows).to_have_text(["1Mira414", "1Tester (you)254", "3Jonas–2", "4Ada90"])
    expect(rows.nth(1)).to_have_attribute("data-me", "true")
    expect(phone.locator("#boards-table")).to_be_hidden()  # the public board's table and its month stepper are away
    expect(t(phone, "boards-prev")).to_be_hidden()
    # the page never scrolls sideways, and all five tabs stay inside the screen
    fits = phone.evaluate("""() => {
      const tabs = [...document.querySelectorAll('#screen-boards [role=tab]')].map((b) => b.getBoundingClientRect());
      return document.documentElement.scrollWidth <= innerWidth && tabs.every((r) => r.left >= 0 && r.right <= innerWidth);
    }""")
    assert fits
    phone.get_by_role("tab", name="You").click()
    expect(phone.locator("#boards-friends")).to_be_hidden()
