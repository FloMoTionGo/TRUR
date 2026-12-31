"""H1: hints chosen when a game starts, drawn on the grid, and the legend behind a button (tasks/todo.md)."""

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import FakeApi, enter
from tests.e2e.screens import SEL, STATES, board, match_view, reach
from trur import hints
from trur.solver import Lexicon

pytestmark = [pytest.mark.e2e, pytest.mark.mobile]


def t(page: Page, name: str):
    return page.locator(SEL.format(name))


def tile(page: Page, pair: str, grid: str = "#grid"):
    return page.locator(f'{grid} .tile[data-pair="{pair}"]').first


def box(page: Page, name: str):
    return page.locator(f"#hint-{name}")


def background(page: Page, pair: str) -> str:
    """The drawn tile's colour: the button itself on desktop, its ::before on phones."""
    return tile(page, pair).evaluate(
        "e => { const own = getComputedStyle(e).backgroundColor;"
        " return own === 'rgba(0, 0, 0, 0)' ? getComputedStyle(e, '::before').backgroundColor : own; }")


def test_h1_a_game_without_hints_shows_none_of_it(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["game-6x6"])
    expect(t(phone, "legend-open")).to_be_hidden()
    expect(phone.locator("#grid .hint-n")).to_have_count(0)
    expect(tile(phone, "GE")).to_have_text("GE")
    assert tile(phone, "GE").get_attribute("aria-label") is None  # the tile's name stays its two letters
    assert phone.locator("#grid").get_attribute("data-hint-shade") == "false"


def test_h1_choosing_hints_for_a_new_free_game(phone: Page, live_server, lex: Lexicon) -> None:
    api = reach(phone, live_server.base_url, lex, STATES["hints-dialog"])
    expect(t(phone, "hints-title")).to_have_text("Hints")
    for name in ("shade", "grey", "counts", "starts", "words"):
        expect(box(phone, name)).not_to_be_checked()  # nothing is on until the player says so
        expect(box(phone, name)).to_be_enabled()
    box(phone, "counts").check()
    box(phone, "starts").check()
    t(phone, "hints-go").click()
    expect(tile(phone, "GE").locator(".hint-n")).to_have_text("2")
    assert api.hints == ["counts", "starts"]
    expect(tile(phone, "GE")).to_have_attribute("data-start", "true")       # GEAR and GENRES start there
    assert tile(phone, "AR").get_attribute("data-start") is None            # no word starts with AR
    expect(tile(phone, "AR").locator(".hint-n")).to_have_text("4")
    expect(tile(phone, "GS").locator(".hint-n")).to_have_text("0")
    expect(tile(phone, "GE")).to_have_attribute("aria-label", "GE, in 2 words still to find, starts 2")
    assert phone.locator("#grid").get_attribute("data-hint-shade") == "false"  # not chosen: today's olive stays

    # the numbers follow the words found
    tile(phone, "GE").click()
    tile(phone, "AR").click()
    t(phone, "submit").click()
    expect(tile(phone, "GE").locator(".hint-n")).to_have_text("1")
    expect(tile(phone, "AR").locator(".hint-n")).to_have_text("3")

    # and the choice is remembered for the next start
    phone.reload()
    enter(phone)
    phone.locator(".tile").first.wait_for()
    t(phone, "mode-free").click()
    expect(box(phone, "counts")).to_be_checked()
    expect(box(phone, "starts")).to_be_checked()
    expect(box(phone, "shade")).not_to_be_checked()


def test_h1_backing_out_starts_without_hints(phone: Page, live_server, lex: Lexicon) -> None:
    api = reach(phone, live_server.base_url, lex, STATES["hints-dialog"])
    box(phone, "shade").check()
    expect(t(phone, "hints-cancel")).to_have_text("No hints")
    t(phone, "hints-cancel").click()
    expect(phone.locator("#hints")).to_be_hidden()
    assert api.hints == []
    expect(t(phone, "legend-open")).to_be_hidden()


def test_h1_the_legend_is_a_popup_behind_its_button(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["game-hints"])
    legend = phone.locator("#legend")
    expect(legend).to_be_hidden()                    # nothing of it is on screen during play
    expect(t(phone, "legend-open")).to_be_visible()
    t(phone, "legend-open").click()
    expect(legend).to_be_visible()
    expect(t(phone, "legend-list").locator("li")).to_have_count(4)  # one line per hint that is on
    t(phone, "legend-close").click()
    expect(legend).to_be_hidden()
    expect(t(phone, "legend-open")).to_be_focused()
    # the action area still fits: the button and Submit are inside the screen, on one screen without scrolling
    fits = phone.evaluate("""() => ['legend-open', 'submit', 'end'].every((id) => {
      const r = document.querySelector(`[data-testid="${id}"]`).getBoundingClientRect();
      return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
    }) && document.documentElement.scrollWidth <= innerWidth""")
    assert fits


def test_h1_gradient_and_grey(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["game-hints"])
    unused, some, most = background(phone, "GS"), background(phone, "GE"), background(phone, "AR")
    assert len({unused, some, most}) == 3
    assert unused == "rgb(230, 230, 225)"  # grey wins over the gradient for a pair in no word
    selected = tile(phone, "AR")
    selected.click()
    assert background(phone, "AR") == "rgb(217, 133, 59)"  # a picked tile is orange, whatever its hint


@pytest.mark.parametrize("state,grid", [("game-hints", "#grid"), ("match-hints", "#m-grid")])
def test_h1_start_borders_go_while_a_tile_is_picked(phone: Page, live_server, lex: Lexicon, state: str,
                                                     grid: str) -> None:
    reach(phone, live_server.base_url, lex, STATES[state])

    def bordered() -> int:
        """How many tiles show the start border: on the button itself on desktop, its ::before on phones."""
        return phone.locator(f"{grid} .tile").evaluate_all(
            "tiles => tiles.filter(e => [null, '::before'].some("
            "p => getComputedStyle(e, p).boxShadow.includes('inset'))).length")

    before = bordered()
    assert before > 1
    start = phone.locator(f'{grid} .tile[data-start]:not([aria-disabled="true"])').first  # a match locks used tiles
    start.click()
    assert bordered() == 0  # the picked tile is filled orange, and no other one competes with it
    start.click()  # taken back
    assert bordered() == before


def word_hinted(api: FakeApi) -> None:
    api.hints = ["words"]
    api.found.append("GEAR")


def word_hinted_match(api: FakeApi) -> None:
    grids = hints.grids(hints.to_mask(["words"]), "GARDEN", "SUMMER", api.answers, ["GEAR", "DEER"])
    api.match_view = match_view("running", **board(), hints=["words"], hint_grids=grids)


@pytest.mark.parametrize("setup,grid", [(word_hinted, "#grid"), (word_hinted_match, "#m-grid")])
def test_word_hints_stay_with_the_first_pick_until_nothing_is_picked(phone: Page, live_server, lex: Lexicon,
                                                                     setup, grid: str) -> None:
    api = reach(phone, live_server.base_url, lex, type(STATES["game-hints"])(f"{grid} .tile", setup=setup))
    words = hints.grids(hints.to_mask(["words"]), "GARDEN", "SUMMER", api.answers, ["GEAR", "DEER"])["words"]
    free = [(r, c) for r in range(6) for c in range(6) if (r, c) not in {(4, 0), (5, 1), (4, 3)}]  # a match locks these
    first = next(t for t in free if words[t[0]][t[1]])
    other = next(t for t in free if words[t[0]][t[1]] and words[t[0]][t[1]] != words[first[0]][first[1]])

    def at(place: tuple[int, int]):
        return phone.locator(f'{grid} .tile[data-row="{place[0]}"][data-col="{place[1]}"]')

    def linked() -> set[tuple[int, int]]:
        found = phone.locator(f"{grid} .tile[data-linked]").evaluate_all(
            "tiles => tiles.map(t => [Number(t.dataset.row), Number(t.dataset.col)])")
        return {(r, c) for r, c in found}

    lines = phone.locator(f"{grid} .word-line line")
    assert linked() == set()
    expect(lines).to_have_count(0)

    at(first).click()
    hinted = set(words[first[0]][first[1]])
    assert len(hinted) >= 3 and linked() == hinted
    expect(lines).to_have_count(len(hinted) - 1)  # joined up, with no loop
    at(other).click()
    assert linked() == hinted
    at(first).click()  # the first pick is taken back, another is still picked: the hint stays
    assert linked() == hinted
    at(other).click()  # nothing is picked
    assert linked() == set()
    expect(lines).to_have_count(0)

    at(other).click()
    assert linked() == set(words[other[0]][other[1]])


def test_h1_the_board_marks_a_score_played_with_hints(phone: Page, live_server, lex: Lexicon) -> None:
    def setup(api: FakeApi) -> None:
        api.board, api.hinted = [("Mira", 41), ("Tester", 25)], frozenset({"Mira"})
    state = STATES["boards"]
    reach(phone, live_server.base_url, lex, type(state)(state.ready, setup=setup, act=state.act))
    rows = t(phone, "boards-rows").locator("tr")
    expect(rows.nth(0).locator(".board-tag")).to_have_text("hints")
    expect(rows.nth(1).locator(".board-tag")).to_have_count(0)


def test_h1_a_match_with_hints(phone: Page, live_server, lex: Lexicon) -> None:
    reach(phone, live_server.base_url, lex, STATES["match-hints"])
    expect(tile(phone, "GE", "#m-grid").locator(".hint-n")).to_have_text("1")  # GEAR is found: GENRES is left
    expect(t(phone, "m-legend-open")).to_be_visible()
    t(phone, "m-legend-open").click()
    expect(t(phone, "legend-list").locator("li")).to_have_count(2)
    t(phone, "legend-close").click()
    tops = {t(phone, name).bounding_box()["y"] for name in ("m-showcase-button", "m-clear", "m-submit")}
    assert len(tops) == 1  # the three match buttons keep their row (U5)


def test_h1_joining_a_forming_match_shows_its_hints_first(phone: Page, live_server, lex: Lexicon) -> None:
    def setup(api: FakeApi) -> None:
        api.forming = {"waiting": 2, "hints": ["counts", "starts"]}
    api = reach(phone, live_server.base_url, lex, type(STATES["game-6x6"])(".tile", setup=setup))
    t(phone, "mode-match").click()
    expect(t(phone, "hints-title")).to_have_text("Join this match?")
    expect(t(phone, "hints-text")).to_contain_text("2 players are waiting for a match with numbers, start pairs marked")
    expect(box(phone, "counts")).to_be_checked()
    expect(box(phone, "counts")).to_be_disabled()  # the opener chose: a joiner agrees or doesn't
    expect(box(phone, "shade")).not_to_be_checked()
    t(phone, "hints-cancel").click()               # "Not now"
    expect(phone.locator("#screen-game")).to_be_visible()
    assert api.queued_with is None

    t(phone, "mode-match").click()
    t(phone, "hints-go").click()                   # "Join"
    expect(t(phone, "lobby-text")).to_contain_text("Hints: numbers, start pairs marked.")
    assert api.queued_with == ["counts", "starts"]


def test_h1_opening_a_match_chooses_its_hints(phone: Page, live_server, lex: Lexicon) -> None:
    api = reach(phone, live_server.base_url, lex, STATES["game-6x6"])
    t(phone, "mode-match").click()
    expect(t(phone, "hints-title")).to_have_text("Hints")
    expect(box(phone, "grey")).to_be_enabled()
    box(phone, "grey").check()
    t(phone, "hints-go").click()
    expect(t(phone, "lobby-text")).to_contain_text("Hints: unused pairs grey.")
    assert api.queued_with == ["grey"]
