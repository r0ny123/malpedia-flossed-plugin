import pytest

from malpedia_flossed_plugin.core import lookup
from malpedia_flossed_plugin.core.lookup import LookupFailed, look_up

KNOWN = "PRAGMA foreign_keys=OFF;"


def test_one_request_answers_every_string(service):
    awkward = ['say "hi", you', "two\r\nlines", " padded ", ",", '"']
    matches = look_up([KNOWN, "FIXME", *awkward, KNOWN], service.url, 5)
    assert set(matches) == {KNOWN, "FIXME"}
    assert "win.zeus" in matches["FIXME"].families
    assert len(service.requests) == 1


def test_no_strings_need_no_request(service):
    assert look_up([], service.url, 5) == {}
    assert not service.requests


def test_large_input_is_split_near_the_body_limit(service, monkeypatch):
    monkeypatch.setattr(lookup, "MAX_BODY", 60)
    strings = [f'string "{number}"' for number in range(20)]
    assert set(look_up([*strings, "FIXME"], service.url, 5)) == {"FIXME"}
    assert max(map(len, service.requests)) <= 60


def test_a_field_over_the_csv_limit_is_left_out(service):
    assert set(look_up(["A" * (lookup.MAX_FIELD + 1), "FIXME"], service.url, 5)) == {"FIXME"}
    assert service.requests == ['"FIXME"']


def test_a_smaller_body_limit_halves_the_batch(service):
    service.max_body = 40
    assert set(look_up(["a" * 30, "b" * 30, "FIXME"], service.url, 5)) == {"FIXME"}
    with pytest.raises(LookupFailed, match="413"):
        look_up(["a" * 50], service.url, 5)


def test_a_short_rate_limit_is_waited_out_once(service):
    service.failures = [(429, {"Retry-After": "0"}, b"")]
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    service.failures = [(429, {"Retry-After": "0"}, b"")] * 2
    with pytest.raises(LookupFailed, match="429"):
        look_up(["FIXME"], service.url, 5)


@pytest.mark.parametrize(
    ("headers", "message"), [({"Retry-After": "90"}, "in 90 s"), ({}, "again later")]
)
def test_a_long_rate_limit_is_reported(service, headers, message):
    service.failures = [(429, headers, b"")]
    with pytest.raises(LookupFailed, match=message):
        look_up(["FIXME"], service.url, 5)
    assert len(service.requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"<html>",
        b"[]",
        b'{"data": []}',
        b'{"data": [1]}',
        b'{"data": null}',
        b"\xff",
        b"[" * 100_000,
    ],
)
def test_an_unexpected_answer_is_reported(service, body):
    service.failures = [(200, {}, body)]
    with pytest.raises(LookupFailed, match="did not answer like"):
        look_up(["FIXME"], service.url, 5)


def test_an_oversized_answer_is_refused(service, monkeypatch):
    monkeypatch.setattr(lookup, "MAX_RESPONSE", 10)
    with pytest.raises(LookupFailed, match="too large"):
        look_up(["FIXME"], service.url, 5)


def test_server_errors_and_unreachable_services_are_reported(service):
    service.failures = [(500, {}, b"")]
    with pytest.raises(LookupFailed, match="HTTP 500"):
        look_up(["FIXME"], service.url, 5)
    with pytest.raises(LookupFailed, match="Cannot reach"):
        look_up(["FIXME"], "http://127.0.0.1:9/", 5)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com", "", "strings"])
def test_only_web_addresses_are_opened(url):
    with pytest.raises(LookupFailed, match="must start with"):
        look_up(["FIXME"], url, 5)
