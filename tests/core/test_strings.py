import csv

import pytest

from malpedia_flossed_plugin.core import strings
from malpedia_flossed_plugin.core.lookup import MAX_FIELD, LookupFailed, Match
from malpedia_flossed_plugin.core.strings import (
    COMMON_COLOR,
    INVALID_COLOR,
    Filter,
    Row,
    analyze,
    color,
    printable,
    rank_families,
    score,
    select,
    trash_score,
)

STRINGS = [
    (0x6000, "ASCII", "FIXME"),
    (0x1000, "ASCII", "FIXME"),
    (0x2000, "UTF-16", "PRAGMA foreign_keys=OFF;"),
    (0x3000, "ASCII", "never seen before"),
    (0x4000, "ASCII", "<!@#$%^&*>"),
    (0x5000, "UTF-8", "Привет"),
    (0x7000, "ASCII", ""),
]


@pytest.fixture
def rows(config):
    return analyze(iter(STRINGS), config)


def addresses(rows, **options):
    return [row.address for row in select(rows, Filter(**options))]


def match(families):
    return Match(tuple(f"win.{number}" for number in range(families)), (), (), ())


def test_only_valid_strings_are_sent_once(rows, service):
    (request,) = service.requests
    sent = {text for _, _, text in STRINGS if text.isascii() and text}
    assert sorted(next(csv.reader([request]))) == sorted(sent)


def test_a_string_over_the_limit_of_the_service_is_not_sent(config, service):
    rows = analyze([(0, "ASCII", "A" * (MAX_FIELD + 1)), (1, "ASCII", "FIXME")], config)
    assert [row.valid for row in rows] == [False, True]
    assert service.requests == ['"FIXME"']


def test_a_cancel_ends_the_collection(config, service):
    seen = []
    strings = (seen.append(number) or (number, "ASCII", "FIXME") for number in range(50_000))
    with pytest.raises(LookupFailed, match="Cancelled"):
        analyze(strings, config, lambda: len(seen) > 10)
    assert len(seen) < 5000
    assert not service.requests


def test_a_family_only_finds_its_members():
    rows = [
        Row(number, "ASCII", text, True, Match(families, (), (), ()) if families else None, 95, 0)
        for number, (text, families) in enumerate(
            [("a", ("win.zeus",)), ("b", ("win.zeus_sphinx",)), ("win.zeus", ())]
        )
    ]
    assert addresses(rows, text="family:Win.Zeus") == [0]
    assert addresses(rows, text="win.zeus") == [0, 1, 2]
    text = [rows[2]._replace(text="Family: smith")]
    assert addresses(text, text="family: s") == [2]


def test_filters(rows):
    assert addresses(rows) == [0x1000, 0x2000, 0x3000]
    assert addresses(rows, duplicates=True) == [0x1000, 0x2000, 0x3000, 0x6000]
    assert addresses(rows, trash=True) == [0x1000, 0x2000, 0x3000, 0x4000]
    assert addresses(rows, invalid=True) == [0x1000, 0x2000, 0x3000, 0x5000, 0x7000]
    assert addresses(rows, min_score=100) == [0x3000]


def test_search_covers_strings_families_and_tags(rows):
    assert addresses(rows, text="pragma") == [0x2000]
    assert addresses(rows, text="Win.ZEUS") == [0x1000]
    assert addresses(rows, text="nothing") == []


def test_ranking_adds_up_scores(rows):
    ranking = {entry.family: entry for entry in rank_families(rows)}
    expected = 2 * score(next(row.match for row in rows if row.text == "FIXME"))
    assert ranking["win.kins"].score == pytest.approx(expected)
    assert ranking["win.kins"].strings == 2


def test_score_falls_with_the_family_count():
    assert [score(match(count)) for count in (1, 20, 100, 2136)] == [95.24, 50, 16.67, 1]
    assert score(None) == 100


def test_trash_score():
    assert trash_score("plain text_1.0") == 0
    assert trash_score("ab!") == 34
    assert trash_score("") == 100


@pytest.mark.parametrize(
    ("families", "expected"),
    [
        (0, (0x00, 0xFF, 0xFF)),
        (1, (0x00, 0xFF, 0x00)),
        (2, (0xC0, 0xFF, 0x00)),
        (100, (0xFF, 0x40, 0x00)),
        (101, COMMON_COLOR),
    ],
)
def test_color_follows_the_family_count(families, expected):
    assert color(Row(0, "", "", True, match(families), 0, 0)) == expected
    assert color(Row(0, "", "", False, None, 0, 0)) == INVALID_COLOR


def test_printable_neutralises_control_and_bidi_characters():
    assert printable("a\r\n\u202eexe.txt 💎") == "a\\r\\n\\u202eexe.txt 💎"
    assert printable("\n\\t") != printable("\\n\t")
    assert printable("C:\\temp") == "C:\\temp"


def test_a_filter_by_family_never_becomes_a_search_for_the_text():
    member = Row(1, "ASCII", "member", True, match(1), 95.0, 0)
    family = member.match.families[0]
    literal = Row(2, "ASCII", f"family:{family}", True, None, 100.0, 0)
    assert select([member, literal], Filter(text=f"family:{family}")) == [member]
    assert select([member, literal], Filter(text=f"family:{family}", min_score=96)) == []
    assert select([literal], Filter(text=f"family:{family}")) == [literal]
    assert select([literal], Filter(text=f"family:{family}", exact_family=True)) == []


def test_the_ranking_does_not_depend_on_the_order_of_the_strings():
    def ranked(order):
        rows = []
        for at in order:
            names = (("a", "b")[at // 3],) + tuple(
                f"{at}.{i}" for i in range((0, 0, 13, 1, 2, 7)[at])
            )
            found = Match(names, (), (), ())
            rows.append(Row(at, "ASCII", str(at), True, found, score(found), 0))
        return [entry for entry in rank_families(rows) if entry.family in "ab"]

    first = ranked(range(6))
    assert [entry.score for entry in first] == [249.3, 249.3]
    assert first == ranked([1, 2, 0, 4, 5, 3]) == ranked([5, 4, 3, 2, 1, 0])
    assert [entry.family for entry in first] == ["a", "b"]


def test_strings_with_the_same_match_share_the_work():
    class Names(tuple):
        visits = 0

        def __iter__(self):
            self.visits += 1
            return super().__iter__()

        __add__ = None

    names = Names(("one", "two"))
    found = Match(names, ("library",), (), ())
    rows = [Row(at, "ASCII", "text", True, found, 90.48, 0) for at in range(100)]
    assert rank_families(rows)[0] == ("one", 9048.0, 100)
    assert select(rows, Filter(duplicates=True, text="LIBRARY")) == rows
    assert names.visits < 10


def test_a_repeated_string_is_checked_once(config, monkeypatch):
    checked, check = [], strings.is_valid
    monkeypatch.setattr(strings, "is_valid", lambda text: checked.append(text) or check(text))
    assert len(strings.analyze([(at, "ASCII", "repeated") for at in range(9)], config)) == 9
    assert checked == ["repeated"]
