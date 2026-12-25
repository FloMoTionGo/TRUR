"""The tray of picked tiles under the grid: dragging and arrow keys change the word's order."""

import pytest
from playwright.sync_api import Page, expect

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
