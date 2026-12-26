"""Scores, filters and ranks the strings of a binary."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import chain, islice
from operator import attrgetter
from typing import NamedTuple

from .config import FlossedConfig
from .lookup import MAX_FIELD, Match, Stop, look_up, paused_gc

TRASH_LIMIT = 40
MAX_SHOWN = 20_000
FAMILY = "family:"
UNKNOWN_SCORE = 100.0
INVALID_COLOR = (0x99, 0x99, 0x99)
# the most families a string may have to get the color
COLORS = (
    (0, (0x00, 0xFF, 0xFF)),
    (1, (0x00, 0xFF, 0x00)),
    (5, (0xC0, 0xFF, 0x00)),
    (10, (0xFF, 0xFF, 0x00)),
    (20, (0xFF, 0xC0, 0x00)),
    (50, (0xFF, 0x80, 0x00)),
    (100, (0xFF, 0x40, 0x00)),
)
COMMON_COLOR = (0xFF, 0x00, 0x00)
MATCH = attrgetter("match")

_VALID = re.compile(r"[ -~\t\r\n]+")
_READABLE = re.compile(r"[ A-Za-z0-9()._-]+")


class Row(NamedTuple):
    address: int
    type: str
    text: str
    valid: bool
    match: Match | None
    score: float
    trash_score: int

    @property
    def family_count(self) -> int:
        return len(self.match.families) if self.match else 0


class FamilyScore(NamedTuple):
    family: str
    score: float
    strings: int


@dataclass
class Filter:
    text: str = ""
    min_score: float = 50
    invalid: bool = False
    trash: bool = False
    duplicates: bool = False
    # the text names a family even if no string has it
    exact_family: bool = False


def is_valid(text: str) -> bool:
    """The service only takes printable ASCII, tabs and line breaks, up to its field limit."""
    return len(text) <= MAX_FIELD and _VALID.fullmatch(text) is not None


def trash_score(text: str) -> int:
    """Percentage of characters that are rare in readable text, rounded up."""
    return -(-100 * len(_READABLE.sub("", text)) // len(text)) if text else 100


def score(match: Match | None) -> float:
    """Rarity from 100 down to 1; a string outside the collection is the rarest."""
    return round(max(1, 2000 / (len(match.families) + 20)), 2) if match else UNKNOWN_SCORE


def color(row: Row) -> tuple[int, int, int]:
    if not row.valid:
        return INVALID_COLOR
    return next((rgb for limit, rgb in COLORS if row.family_count <= limit), COMMON_COLOR)


def analyze(
    strings: Iterable[tuple[int, str, str]],
    config: FlossedConfig,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> list[Row]:
    """Look up (address, type, text) tuples and return them by address."""
    source, strings = iter(strings), []
    while part := list(islice(source, 1000)):
        Stop(is_cancelled).check()
        strings += part
    strings.sort()
    texts = {}
    for _, _, text in strings:
        if text not in texts:
            texts[text] = is_valid(text)
    valid = [text for text in texts if texts[text]]
    matches = look_up(valid, config.service_url, config.request_timeout, is_cancelled)
    with paused_gc():
        verdicts = {}
        for text, valid_text in texts.items():
            match = matches.get(text)
            rarity = score(match) if valid_text else 0.0
            verdicts[text] = (valid_text, match, rarity, trash_score(text))
        return [Row(address, kind, text, *verdicts[text]) for address, kind, text in strings]


def select(rows: list[Row], options: Filter) -> list[Row]:
    needle = options.text.casefold()
    members = set()
    if needle.startswith(FAMILY):
        family = needle.removeprefix(FAMILY).strip()
        members = _matches_with(rows, family.__eq__, "families")
    rows = [
        row
        for row in rows
        if (
            row.score >= options.min_score and (options.trash or row.trash_score < TRASH_LIMIT)
            if row.valid
            else options.invalid
        )
    ]
    if not options.duplicates:
        seen = set()
        rows = [row for row in rows if not (row.text in seen or seen.add(row.text))]
    if members or options.exact_family:
        rows = [row for row in rows if id(row.match) in members]
    elif needle:
        named = _matches_with(rows, lambda name: needle in name, "families", "tags")
        rows = [row for row in rows if needle in row.text.casefold() or id(row.match) in named]
    return rows


def _by_match(rows: list[Row]) -> dict[int, Row]:
    """Return one row for each match, by its id. Rows of the same string share the match."""
    found = dict(zip(map(id, map(MATCH, rows)), rows, strict=True))
    found.pop(id(None), None)
    return found


def _matches_with(rows: list[Row], is_wanted: Callable[[str], bool], *fields: str) -> set[int]:
    """Return the ids of the matches that have a wanted name in one of the fields."""
    matches = {key: row.match for key, row in _by_match(rows).items()}
    found = set()
    for field in map(attrgetter, fields):
        names = set().union(*map(field, matches.values()))
        if wanted := {name for name in names if is_wanted(name.casefold())}:
            is_absent = wanted.isdisjoint
            found |= {key for key, match in matches.items() if not is_absent(field(match))}
    return found


def rank_families(rows: list[Row]) -> list[FamilyScore]:
    """Add up the scores of all strings by family."""
    occurrences = Counter(map(id, map(MATCH, rows)))
    # families of strings with the same score and number of occurrences only need counting
    groups = defaultdict(list)
    for key, row in _by_match(rows).items():
        groups[row.score, occurrences[key]].append(row.match.families)
    totals: dict[str, list] = {}
    for (rarity, times), families in groups.items():
        # whole numbers, because the sum of fractions depends on their order
        hundredths = round(100 * rarity) * times
        for family, count in Counter(chain.from_iterable(families)).items():
            total = totals.setdefault(family, [0, 0])
            total[0] += hundredths * count
            total[1] += times * count
    ranking = [FamilyScore(family, total / 100, count) for family, (total, count) in totals.items()]
    return sorted(ranking, key=lambda entry: (-entry.score, entry.family))


def preview(text: str, limit: int = MAX_SHOWN) -> str:
    """The hosts need many seconds to lay out a text of megabytes."""
    shown = printable(text[: limit + 1])
    return shown if len(shown) <= limit else shown[:limit] + " …"


def printable(text: str) -> str:
    """Escape control and bidirectional characters so a sample cannot disguise its strings."""
    if text.isprintable():
        return text
    return "".join(
        char if char.isprintable() and char != "\\" else ascii(char)[1:-1] for char in text
    )
