"""The tray of picked tiles under the grid: dragging and arrow keys change the word's order."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.screens import SEL, STATES, reach, tap
from trur.solver import Lexicon

pytestmark = pytest.mark.e2e


def pick(page: Page, *pairs: str) -> None:
    for pair in pairs:
        page.locator(f'#grid .tile[data-pair="{pair}"]').first.click()


def drag(page: Page, source: int, target: int) -> None:
    chips = page.locator("#chips .chip")
    a, b = chips.nth(source).bounding_box(), chips.nth(target).bounding_box()
    y = a["y"] + a["height"] / 2
    page.mouse.move(a["x"] + a["width"] / 2, y)
    page.mouse.down()
    edge = b["x"] + (b["width"] * 0.1 if target < source else b["width"] * 0.9)
    page.mouse.move(edge, y, steps=8)
    page.mouse.up()


def test_dragging_a_chip_reorders_the_word(game_page: Page) -> None:
    pick(game_page, "AR", "GE")
    drag(game_page, 1, 0)
    expect(game_page.locator("#preview")).to_have_text("→ GEAR")
    expect(game_page.locator("#chips .chip")).to_have_text(["GE", "AR"])
    drag(game_page, 0, 1)
    expect(game_page.locator("#preview")).to_have_text("→ ARGE")


def test_arrow_keys_move_a_chip(game_page: Page) -> None:
    pick(game_page, "AR", "GE")
    game_page.locator("#chips .chip").nth(1).press("ArrowLeft")
    expect(game_page.locator("#preview")).to_have_text("→ GEAR")


def test_the_tray_sits_under_the_grid(game_page: Page) -> None:
    grid = game_page.locator("#grid").bounding_box()
    tray = game_page.locator("#chips").bounding_box()
    assert tray["y"] >= grid["y"] + grid["height"]


def finger_drag(page: Page, chips: str, source: int, target: int) -> None:
    """A real touch sequence: the browser turns it into pointer events, or takes it over to scroll the page."""
    a, b = page.locator(chips).nth(source).bounding_box(), page.locator(chips).nth(target).bounding_box()
    x, y = a["x"] + a["width"] / 2, a["y"] + a["height"] / 2
    edge = b["x"] + b["width"] * (0.1 if target < source else 0.9)
    touch = page.context.new_cdp_session(page)
    touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for step in range(1, 9):
        at = {"x": x + (edge - x) * step / 8, "y": y + step}  # a finger never moves in a straight line
        touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [at]})
    touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.mobile
def test_a_finger_reorders_the_word_and_submit_sends_it(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["game-6x6"])
    pick(phone, "AR", "GE")
    finger_drag(phone, "#chips .chip", 1, 0)
    expect(phone.locator("#chips .chip")).to_have_text(["GE", "AR"])
    expect(phone.locator("#preview")).to_have_text("→ GEAR")
    with phone.expect_request(lambda r: r.method == "POST" and "tiles" in (r.post_data or "")) as sent:
        phone.locator(SEL.format("submit")).click()
    assert sent.value.post_data_json["tiles"] == [[4, 0], [5, 1]]


@pytest.mark.mobile
def test_a_finger_reorders_the_word_in_a_match(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["match"])
    tap(phone, (0, 0), (1, 1), (2, 2))
    before = phone.locator("#m-chips .chip").all_text_contents()
    assert len(before) == 3
    finger_drag(phone, "#m-chips .chip", 0, 2)
    after = [before[1], before[2], before[0]]
    expect(phone.locator("#m-chips .chip")).to_have_text(after)
    expect(phone.locator("#m-preview")).to_have_text("→ " + "".join(after))
    phone.locator("#m-chips .chip").nth(2).press("ArrowLeft")
    expect(phone.locator("#m-chips .chip")).to_have_text([before[1], before[0], before[2]])
