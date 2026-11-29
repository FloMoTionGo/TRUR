"""Hints: what a player may switch on when starting a game (tasks/todo.md H1).

Four hints, chosen freely and fixed for the game:

- shade:  each tile is shaded by how many words still to find use its pair
- grey:   pairs no word still to find uses are greyed out
- counts: each tile shows that number
- starts: pairs a word still to find starts with get a border

They are for free play, a replayed past day and multiplayer, never for the daily challenge. A game stores
them as a bit mask (`games.hints`), in the order of NAMES. Every hint counts the words *still to find*,
so the numbers go down as the player finds words. Two tiles with the same letters share their numbers.

The grids give a number for every tile and nothing else: no word, and no position inside a word beyond
"starts here". Stdlib only.
"""

from collections import Counter
from collections.abc import Collection, Iterable
from typing import Literal, TypedDict

Name = Literal["shade", "grey", "counts", "starts"]
NAMES: tuple[Name, ...] = ("shade", "grey", "counts", "starts")
_USES = 0b0111    # shade, grey and counts all need the number of words per pair
_STARTS = 0b1000


class Grids(TypedDict, total=False):
    max: int                   # the largest number on the full board: the shade's fixed scale
    counts: list[list[int]]    # [row][col], words still to find that use the pair
    starts: list[list[int]]    # [row][col], words still to find that start with it


def to_mask(names: Iterable[str]) -> int:
    mask = 0
    for name in names:
        mask |= 1 << NAMES.index(name)  # type: ignore[arg-type]  # ValueError for an unknown name
    return mask


def from_mask(mask: int) -> list[Name]:
    return [name for i, name in enumerate(NAMES) if mask & (1 << i)]


def _pairs(word: str) -> list[str]:
    return [word[i:i + 2] for i in range(0, len(word), 2)]


def grids(mask: int, word1: str, word2: str, answers: Collection[str], found: Collection[str]) -> Grids | None:
    """The numbers the chosen hints need, or None without hints. word1 runs across, word2 down."""
    if not mask:
        return None
    got = set(found)
    left = [w for w in answers if w not in got]

    def table(per_pair: Counter[str]) -> list[list[int]]:
        return [[per_pair[c + r] for c in word1] for r in word2]

    out: Grids = {}
    if mask & _USES:
        out["max"] = max(Counter(p for w in answers for p in _pairs(w)).values(), default=0)
        out["counts"] = table(Counter(p for w in left for p in _pairs(w)))
    if mask & _STARTS:
        out["starts"] = table(Counter(w[:2] for w in left))
    return out
