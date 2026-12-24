import pytest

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
    assert len(service.requests) == 1
    assert service.requests[0].count("FIXME") == 1
    assert "code" not in service.requests[0]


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
