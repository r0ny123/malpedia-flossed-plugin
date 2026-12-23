import csv
import gzip
import threading
import time
from itertools import chain
from types import SimpleNamespace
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


def test_compressed_answers(service, monkeypatch):
    body = b'{"data": [{"matched": true, "string": "FIXME", "families": ["win.zeus"]}]}'
    headers = {"Content-Encoding": "gzip"}
    service.failures = [(200, headers, gzip.compress(body)), (200, headers, body)]
    assert look_up(["FIXME"], service.url, 5)["FIXME"].families == ("win.zeus",)
    with pytest.raises(LookupFailed):
        look_up(["FIXME"], service.url, 5)
    monkeypatch.setattr(lookup, "MAX_RESPONSE", 10_000)
    service.failures = [(200, headers, gzip.compress(b" " * 1_000_000))]
    with pytest.raises(LookupFailed, match="too large"):
        look_up(["FIXME"], service.url, 5)


def test_a_field_over_the_csv_limit_is_left_out(service):
    assert set(look_up(["A" * (lookup.MAX_FIELD + 1), "FIXME"], service.url, 5)) == {"FIXME"}
    assert service.requests == ['"FIXME"']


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


def test_the_first_error_ends_the_lookup(service, monkeypatch):
    monkeypatch.setattr(lookup, "MIN_BATCH", 1)
    release = threading.Event()

    def query(batch, *arguments):
        if "0" in batch:
            raise LookupFailed("refused")
        release.wait(5)
        return {}

    monkeypatch.setattr(lookup, "_query", query)
    start = time.monotonic()
    with pytest.raises(LookupFailed, match="refused"):
        look_up([str(number) for number in range(50)], service.url, 5)
    assert time.monotonic() - start < 2
    release.set()


def test_macos_gets_certificates(monkeypatch, tmp_path):
    loaded = []
    context = SimpleNamespace(get_ca_certs=lambda: [], load_verify_locations=loaded.append)
    monkeypatch.setattr(lookup.ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(lookup, "HTTPSHandler", lambda context: HTTPSHandler())
    monkeypatch.setattr(lookup.sys, "platform", "darwin")
    lookup._opener.__wrapped__()
    assert loaded == ["/etc/ssl/cert.pem"]
