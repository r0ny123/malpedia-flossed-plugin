import csv
import gzip
import threading
import time
import tracemalloc
from itertools import chain
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import HTTPSHandler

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


@pytest.mark.parametrize(
    ("smallest", "largest", "requests"), [(1000, 5000, 1), (1, 5000, 6), (1, 60, 8)]
)
def test_large_input_is_split(service, monkeypatch, smallest, largest, requests):
    monkeypatch.setattr(lookup, "MIN_BATCH", smallest)
    monkeypatch.setattr(lookup, "MAX_BATCH", largest)
    strings = [f'string "{number:02}"' for number in range(30)]
    assert set(look_up([*strings, "FIXME", KNOWN], service.url, 5)) == {"FIXME", KNOWN}
    assert len(service.requests) == requests
    sent = [next(csv.reader([request])) for request in service.requests]
    assert sorted(chain(*sent)) == sorted([*strings, "FIXME", KNOWN])


def test_one_failed_request_fails_the_lookup(service, monkeypatch):
    monkeypatch.setattr(lookup, "MIN_BATCH", 1)
    service.failures = [(500, {}, b"")]
    with pytest.raises(LookupFailed, match="HTTP 500"):
        look_up([str(number) for number in range(50)], service.url, 5)


def test_matches_found_before_an_error_are_not_returned(held):
    def refuse(body):
        if body == b'"last"':
            raise OSError("refused")

    held.release.set()
    held.on_send = refuse
    held.answer = lambda: b'{"data": [{"matched": true, "string": "FIXME"}]}'
    with pytest.raises(LookupFailed, match="refused"):
        look_up(["FIXME", "last"], "http://service", 5)


def test_compressed_answers(service, monkeypatch):
    body = b'{"data": [{"matched": true, "string": "FIXME", "families": ["win.zeus"]}]}'
    headers = {"Content-Encoding": "gzip"}
    service.failures = [(200, headers, gzip.compress(body)), (200, headers, body)]
    assert look_up(["FIXME"], service.url, 5)["FIXME"].families == ("win.zeus",)
    with pytest.raises(LookupFailed):
        look_up(["FIXME"], service.url, 5)
    monkeypatch.setattr(lookup, "MAX_RESPONSE", 10_000)
    service.failures = [(200, headers, gzip.compress(b" " * 5_000_000))]
    tracemalloc.start()
    with pytest.raises(LookupFailed, match="too large"):
        look_up(["FIXME"], service.url, 5)
    assert tracemalloc.get_traced_memory()[1] < 1_000_000
    tracemalloc.stop()


def test_a_smaller_body_limit_halves_the_batch(service):
    service.max_body = 40
    assert set(look_up(["a" * 30, "b" * 30, "FIXME"], service.url, 5)) == {"FIXME"}
    with pytest.raises(LookupFailed, match="413"):
        look_up(["a" * 50], service.url, 5)


def test_a_short_rate_limit_is_waited_out(service):
    service.failures = [(429, {"Retry-After": "0"}, b"")] * lookup.ATTEMPTS
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    service.failures = [(429, {"Retry-After": "0"}, b"")] * (lookup.ATTEMPTS + 1)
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
        b'{"data": [{"matched": true, "string": "FIXME", "families": [1]}]}',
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


def test_a_match_for_another_string_is_ignored(service):
    body = b'{"data": [{"matched": true, "string": "other", "families": ["win.zeus"]}]}'
    service.failures = [(200, {}, body)]
    assert look_up(["FIXME"], service.url, 5) == {}


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_refused(service, status):
    service.failures = [(status, {"Location": service.url}, b"")]
    with pytest.raises(LookupFailed, match=f"HTTP {status}"):
        look_up(["FIXME"], service.url, 5)
    assert len(service.requests) == 1


def test_a_malformed_address_is_reported():
    with pytest.raises(LookupFailed, match="Cannot reach"):
        look_up(["FIXME"], "http://[::1/api/query", 5)


@pytest.fixture
def held(monkeypatch):
    """Requests wait until the test releases them and joins their threads."""
    monkeypatch.setattr(lookup, "MIN_BATCH", 1)
    monkeypatch.setattr(lookup, "MAX_BATCH", 1)
    release, before = threading.Event(), set(threading.enumerate())
    held = SimpleNamespace(sent=[], release=release, on_send=lambda body: None, answer=None)

    def send(body, *arguments):
        held.sent.append(body)
        held.on_send(body)
        release.wait(5)
        return held.answer()

    def finish():
        release.set()
        for thread in set(threading.enumerate()) - before:
            thread.join(5)

    held.answer = lambda: b'{"data": [{"matched": false}]}'
    held.finish = finish
    monkeypatch.setattr(lookup, "_send", send)
    return held


def test_the_first_error_ends_the_lookup(held):
    def refuse(body):
        if body == b'"0"':
            raise OSError("refused")

    held.on_send = refuse
    start = time.monotonic()
    with pytest.raises(LookupFailed, match="refused"):
        look_up([str(number) for number in range(50)], "http://service", 5)
    assert time.monotonic() - start < 2
    held.finish()
    assert len(held.sent) <= lookup.CONNECTIONS


def test_a_cancelled_lookup_ends_and_sends_no_more(held):
    start = time.monotonic()
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up([str(number) for number in range(50)], "http://service", 5, lambda: bool(held.sent))
    assert time.monotonic() - start < 2
    held.finish()
    assert len(held.sent) <= lookup.CONNECTIONS


def test_a_cancelled_lookup_does_not_halve_a_refused_batch(held, monkeypatch):
    def refuse():
        raise HTTPError("http://service", 413, "", {}, None)

    monkeypatch.setattr(lookup, "MAX_BATCH", 5000)
    monkeypatch.setattr(lookup, "MIN_BATCH", 5000)
    held.answer = refuse
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up([str(number) for number in range(50)], "http://service", 5, lambda: bool(held.sent))
    held.finish()
    assert len(held.sent) == 1


def test_cancelling_ends_the_wait_for_a_rate_limit(service, monkeypatch):
    service.failures = [(429, {"Retry-After": "1"}, b"")]
    before = set(threading.enumerate())
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(["FIXME"], service.url, 5, lambda: bool(service.requests))
    for thread in set(threading.enumerate()) - before:
        if "work" in thread.name:
            thread.join(5)
            assert not thread.is_alive()
    assert len(service.requests) == 1


def test_no_batch_follows_a_cancel(held):
    held.release.set()
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(
            [str(number) for number in range(200)],
            "http://service",
            5,
            lambda: len(held.sent) >= lookup.CONNECTIONS,
        )
    held.finish()
    assert len(held.sent) < 2 * lookup.CONNECTIONS


def test_nothing_is_sent_after_cancelling(held):
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(["FIXME"], "http://service", 5, lambda: True)
    held.finish()
    assert not held.sent
    # as when Binary Ninja's analysis, which finds the strings, was still running
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up([], "http://service", 5, lambda: True)


def test_macos_gets_certificates(monkeypatch, tmp_path):
    loaded = []
    context = SimpleNamespace(get_ca_certs=lambda: [], load_verify_locations=loaded.append)
    monkeypatch.setattr(lookup.ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(lookup, "HTTPSHandler", lambda context: HTTPSHandler())
    monkeypatch.setattr(lookup.sys, "platform", "darwin")
    lookup._opener.__wrapped__()
    assert loaded == ["/etc/ssl/cert.pem"]
