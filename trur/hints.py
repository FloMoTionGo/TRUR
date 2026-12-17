"""Hints: what a player may switch on when starting a game (tasks/todo.md H1).

Five hints, chosen freely and fixed for the game:

- shade:  each tile is shaded by how many words still to find use its pair
- grey:   pairs no word still to find uses are greyed out
- counts: each tile shows that number
- starts: pairs a word still to find starts with get a border
- words:  the first tile picked shows which tiles make up its longest word still to find (6 letters or
          more); the page joins them with a line

They are for free play, a replayed past day and multiplayer, never for the daily challenge. A game stores
them as a bit mask (`games.hints`), in the order of NAMES. Every hint counts the words *still to find*,
so the numbers go down as the player finds words. Two tiles with the same letters share their numbers.

The grids never hold a word or an order of letters. Beyond numbers per tile they say "starts here" and, for
word hints, which tiles belong together, listed by their place on the grid. Stdlib only.
"""

from collections import Counter
from collections.abc import Collection, Iterable
from typing import Literal, TypedDict

Name = Literal["shade", "grey", "counts", "starts", "words"]
NAMES: tuple[Name, ...] = ("shade", "grey", "counts", "starts", "words")
_USES = 0b0111    # shade, grey and counts all need the number of words per pair
_STARTS = 0b1000
_WORDS = 0b10000
WORD_HINT_MIN_TILES = 3    # a 4-letter word (2 tiles) is never hinted


class Grids(TypedDict, total=False):
    max: int                   # the largest number on the full board: the shade's fixed scale
    counts: list[list[int]]    # [row][col], words still to find that use the pair
    starts: list[list[int]]    # [row][col], words still to find that start with it
    words: list[list[list[tuple[int, int]]]]  # [row][col], the tiles of the longest word through this one


def to_mask(names: Iterable[str]) -> int:
    mask = 0
    for name in names:
        mask |= 1 << NAMES.index(name)  # type: ignore[arg-type]  # ValueError for an unknown name
    return mask


def from_mask(mask: int) -> list[Name]:
    return [name for i, name in enumerate(NAMES) if mask & (1 << i)]


def _pairs(word: str) -> list[str]:
    return [word[i:i + 2] for i in range(0, len(word), 2)]


def _word_tiles(word1: str, word2: str, word: str, start: tuple[int, int]) -> list[tuple[int, int]]:
    """Tiles that spell the word's pairs, `start` among them, sorted by place so that no letter order shows.

    A pair can be on the grid twice: the tiles are grown from `start`, each time taking the one nearest to
    those already chosen, so the line that joins them stays short.
    """
    need = Counter(_pairs(word))
    need[word1[start[1]] + word2[start[0]]] -= 1
    chosen = [start]
    while +need:
        _, tile = min(
            (min((row - r) ** 2 + (col - c) ** 2 for r, c in chosen), (row, col))
            for row, b in enumerate(word2) for col, a in enumerate(word1)
            if need[a + b] > 0 and (row, col) not in chosen
        )
        chosen.append(tile)
        need[word1[tile[1]] + word2[tile[0]]] -= 1
    return sorted(chosen)


def _longest(left: Collection[str]) -> dict[str, str]:
    """pair -> the longest word long enough to hint that uses it; of equals, the first in the alphabet."""
    best: dict[str, str] = {}
    for word in sorted(left, key=lambda w: (-len(w), w)):
        pairs = _pairs(word)
        if len(pairs) < WORD_HINT_MIN_TILES:
            break
        for pair in pairs:
            best.setdefault(pair, word)
    return best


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
    if mask & _WORDS:
        best = _longest(left)
        out["words"] = [[_word_tiles(word1, word2, best[a + b], (row, col)) if a + b in best else []
                         for col, a in enumerate(word1)] for row, b in enumerate(word2)]
    return out
