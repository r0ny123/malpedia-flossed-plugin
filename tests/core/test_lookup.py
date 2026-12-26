import csv
import gzip
import json
import socket
import threading
import time
import tracemalloc
from http.client import HTTPConnection
from itertools import chain
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from malpedia_flossed_plugin.core import lookup
from malpedia_flossed_plugin.core.lookup import LookupFailed, look_up

KNOWN = "PRAGMA foreign_keys=OFF;"


@pytest.fixture
def clock(monkeypatch):
    """Lets the waits for a rate limit pass 50 times faster."""
    wait = lookup.Stop.wait
    monkeypatch.setattr(lookup.Stop, "wait", lambda stop, time: wait(stop, time / 50))
    clock = SimpleNamespace(monotonic=lambda: 50 * time.monotonic(), time=time.time)
    monkeypatch.setattr(lookup, "time", clock)
    return clock.monotonic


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
    held.answer = lambda body: b'{"data": [{"matched": true, "string": "FIXME"}]}'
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


@pytest.mark.parametrize("end", [None, -8])
def test_compressed_answers_are_read_to_the_end(service, end):
    body = b'{"data": [{"matched": false, "string": "FIXME"}]}'
    members = gzip.compress(body[:9]) + gzip.compress(body[9:])
    service.failures = [(200, {"Content-Encoding": "gzip"}, members[:end])]
    if end is None:
        assert look_up(["FIXME"], service.url, 5) == {}
    else:
        with pytest.raises(LookupFailed, match="end-of-stream"):
            look_up(["FIXME"], service.url, 5)


def test_a_smaller_body_limit_halves_the_batch(service):
    service.max_body = 40
    assert set(look_up(["a" * 30, "b" * 30, "FIXME"], service.url, 5)) == {"FIXME"}
    with pytest.raises(LookupFailed, match="413"):
        look_up(["a" * 50], service.url, 5)


def test_a_short_rate_limit_is_waited_out(service, monkeypatch, clock):
    monkeypatch.setattr(lookup, "ATTEMPTS", 2)
    service.failures = [(429, {"Retry-After": "0"}, b"")] * lookup.ATTEMPTS
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    service.failures = [(429, {"Retry-After": "5"}, b"")] * (lookup.ATTEMPTS + 1)
    with pytest.raises(LookupFailed, match="429"):
        look_up(["FIXME"], service.url, 5)
    refused = clock()
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    assert clock() - refused >= 5


def test_the_waits_for_a_rate_limit_grow(service, monkeypatch):
    waits = []
    monkeypatch.setattr(lookup, "time", SimpleNamespace(monotonic=lambda: sum(waits)))
    monkeypatch.setattr(lookup.Stop, "check", lambda stop, wait=0: waits.append(wait))
    service.failures = [(429, {"Retry-After": "5"}, b"")] * 5
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    assert [wait for wait in waits if wait] == [6, 7, 8, 9, 10]


def test_a_longer_rate_limit_also_holds_who_already_waits(clock):
    turns, starts = lookup.Turns(), []

    def wait():
        turns.wait(lookup.Stop(lambda: False))
        starts.append(clock())

    turns.refused(10)
    thread = threading.Thread(target=wait)
    thread.start()
    time.sleep(0.05)
    until = clock() + 14
    turns.refused(14)
    thread.join(5)
    assert starts[0] >= until


def test_a_rate_limit_may_name_a_date(service):
    service.failures = [(429, {"Retry-After": "Thu, 24 Dec 2026 00:00:00 GMT"}, b"")]
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}


def test_a_rate_limit_does_not_hold_up_another_service(service, monkeypatch):
    waiting, release = threading.Event(), threading.Event()
    send = lookup._send

    def held(body, url, timeout):
        if url == "http://busy":
            if not waiting.is_set():
                waiting.set()
                raise HTTPError(url, 429, "", {"Retry-After": "0"}, None)
            release.wait(5)
        return send(body, service.url, timeout)

    monkeypatch.setattr(lookup, "_send", held)
    busy = threading.Thread(target=look_up, args=(["FIXME"], "http://busy", 5))
    busy.start()
    waiting.wait(5)
    service.failures = [(429, {"Retry-After": "0"}, b"")]
    start = time.monotonic()
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    assert time.monotonic() - start < 2
    release.set()
    busy.join(5)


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
        b'{"data": [{"matched": true, "string": "FIXME", "families": "alpha"}]}',
        b'{"data": [{"matched": true, "string": "FIXME", "tags": {"tag": 1}}]}',
        b'{"data": [{"matched": "false", "string": "FIXME"}]}',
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


def test_answers_out_of_order_are_refused(service):
    hits = [f'{{"matched": true, "string": "{text}", "families": []}}' for text in ("b", "a")]
    service.failures = [(200, {}, f'{{"data": [{",".join(hits)}]}}'.encode())]
    with pytest.raises(LookupFailed, match="did not answer like"):
        look_up(["a", "b"], service.url, 5)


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
        body = body.content
        held.sent.append(body)
        held.on_send(body)
        release.wait(5)
        return held.answer(body)

    def finish():
        release.set()
        for thread in set(threading.enumerate()) - before:
            thread.join(5)

    held.answer = lambda body: b'{"data": [{"matched": false, "string": %s}]}' % body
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


def test_no_batch_follows_an_error(held):
    def refuse(body):
        if body == b'"20"':
            raise OSError("refused")

    held.release.set()
    held.on_send = refuse
    with pytest.raises(LookupFailed, match="refused"):
        look_up([str(number) for number in range(400)], "http://service", 5)
    held.finish()
    assert len(held.sent) < 100


def test_a_cancelled_lookup_ends_and_sends_no_more(held):
    start = time.monotonic()
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up([str(number) for number in range(50)], "http://service", 5, lambda: bool(held.sent))
    assert time.monotonic() - start < 2
    held.finish()
    assert len(held.sent) <= lookup.CONNECTIONS


def test_a_cancelled_lookup_does_not_halve_a_refused_batch(held, monkeypatch):
    def refuse(body):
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


@pytest.mark.parametrize("status", [200, 413, 429])
def test_a_cancel_during_the_last_request_counts(monkeypatch, status):
    cancelled, waiting, sent = threading.Event(), threading.Event(), []
    join = threading.Thread.join

    def joining(*arguments):
        waiting.set()
        join(*arguments)

    def send(body, url, *arguments):
        sent.append(body)
        waiting.wait(5)
        cancelled.set()
        if status != 200:
            raise HTTPError(url, status, "", {"Retry-After": "0"}, None)
        return b'{"data": [{"matched": false, "string": "a"}, {"matched": false, "string": "b"}]}'

    monkeypatch.setattr(threading.Thread, "join", joining)
    monkeypatch.setattr(lookup, "_send", send)
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(["a", "b"], "http://service", 5, cancelled.is_set)
    assert len(sent) == 1


@pytest.mark.parametrize(("step", "sent_before"), [("connect", 0), ("send", 1)])
def test_a_cancel_keeps_the_strings_back(service, monkeypatch, step, sent_before):
    cancelled, sent, send = threading.Event(), [], HTTPConnection.send
    monkeypatch.setattr(
        HTTPConnection, "send", lambda *arguments: send(*arguments) or sent.append(arguments)
    )
    original = getattr(HTTPConnection, step)

    def slow(*arguments):
        original(*arguments)
        cancelled.set()
        time.sleep(0.2)

    monkeypatch.setattr(HTTPConnection, step, slow)
    before = set(threading.enumerate())
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(["FIXME"], service.url, 5, cancelled.is_set)
    for thread in set(threading.enumerate()) - before:
        thread.join(1)
    assert len(sent) == sent_before


def test_a_rate_limit_also_holds_a_request_that_is_connecting(service, monkeypatch, clock):
    refused, sent = [], []
    connect, send = HTTPConnection.connect, HTTPConnection.send

    def connecting(connection):
        connect(connection)
        if not refused:
            lookup._turns[service.url].refused(5)
            refused.append(clock())
            connection.sock.shutdown(socket.SHUT_RDWR)  # idle for too long

    def sending(connection, data):
        send(connection, data)  # connects first
        sent.append(clock())

    monkeypatch.setattr(HTTPConnection, "connect", connecting)
    monkeypatch.setattr(HTTPConnection, "send", sending)
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    assert sent[0] - refused[0] >= 5 - 0.1


def test_a_stuck_request_does_not_hold_up_the_next_lookup(service, monkeypatch, clock):
    stuck, release, send = threading.Event(), threading.Event(), lookup._send

    def held(body, url, timeout):
        if body.content == b'"stuck"' and not service.failures:
            stuck.set()
            release.wait(5)
        return send(body, url, timeout)

    monkeypatch.setattr(lookup, "_send", held)
    service.failures = [(429, {"Retry-After": "0"}, b"")]
    first = threading.Thread(target=look_up, args=(["stuck"], service.url, 5))
    first.start()
    assert stuck.wait(5)
    service.failures = [(429, {"Retry-After": "0"}, b"")]
    start = time.monotonic()
    assert set(look_up(["FIXME"], service.url, 5)) == {"FIXME"}
    assert time.monotonic() - start < 3
    release.set()
    first.join(5)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_a_service_on_this_machine_needs_no_proxy(service, monkeypatch, host):
    monkeypatch.setenv("http_proxy", service.url)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with pytest.raises(LookupFailed, match="Cannot reach"):
        look_up(["FIXME"], f"http://{host}:9/", 5)
    assert not service.requests


def test_a_proxy_set_later_is_used(service, monkeypatch):
    look_up(["FIXME"], service.url, 5)
    monkeypatch.setenv("http_proxy", service.url)
    assert set(look_up(["FIXME"], "http://flossed.invalid/", 5)) == {"FIXME"}


def test_nothing_is_sent_after_cancelling(held):
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up(["FIXME"], "http://service", 5, lambda: True)
    held.finish()
    assert not held.sent
    # as when Binary Ninja's analysis, which finds the strings, was still running
    with pytest.raises(LookupFailed, match="Cancelled"):
        look_up([], "http://service", 5, lambda: True)


@pytest.mark.parametrize(
    ("platform", "folder", "loads"),
    [("darwin", "/certs", True), ("linux", None, True), ("linux", "/certs", False)],
)
def test_a_python_without_certificates_gets_them(monkeypatch, tmp_path, platform, folder, loads):
    loaded, bundle = [], tmp_path / "bundle.pem"
    bundle.touch()
    context = SimpleNamespace(get_ca_certs=lambda: [], load_verify_locations=loaded.append)
    monkeypatch.setattr(lookup.ssl, "create_default_context", lambda: context)
    paths = SimpleNamespace(capath=folder)
    monkeypatch.setattr(lookup.ssl, "get_default_verify_paths", lambda: paths)
    monkeypatch.setattr(lookup.sys, "platform", platform)
    monkeypatch.setattr(lookup, "BUNDLES", (str(tmp_path / "none"), str(bundle), str(bundle)))
    lookup._context.__wrapped__()
    assert loaded == [str(bundle)] * loads


def test_requests_not_sent_yet_respect_a_rate_limit(monkeypatch, clock):
    refused, starts = threading.Event(), {}

    def send(body, url, timeout):
        field = b"".join(body).decode().strip().strip('"')
        starts.setdefault(field, []).append(clock())
        if field == "first" and not refused.is_set():
            refused.set()
            raise HTTPError(url, 429, "", {"Retry-After": "5"}, None)
        refused.wait(5)
        time.sleep(0.02)
        return json.dumps({"data": [{"string": field, "matched": False}]}).encode()

    monkeypatch.setattr(lookup, "CONNECTIONS", 2)
    monkeypatch.setattr(lookup, "MAX_BATCH", 1)
    monkeypatch.setattr(lookup, "_send", send)
    assert look_up(["first", "second", "third"], "http://limited", 5) == {}
    later = sorted([starts["first"][1], starts["third"][0]])
    assert later[0] - starts["first"][0] >= 5
    assert later[1] - later[0] >= 5


@pytest.mark.parametrize("families", [None, [], ["a"]])
def test_a_match_with_another_number_of_families_is_refused(service, families):
    entry = {"string": "FIXME", "matched": True, "families": families, "family_count": 2}
    body = json.dumps({"data": [entry]}).encode()
    service.failures = [(200, {}, body)]
    with pytest.raises(LookupFailed):
        look_up(["FIXME"], service.url, 5)


@pytest.mark.parametrize(
    ("answer", "entry"),
    [
        ({"status": "failed"}, {"matched": False}),
        ({}, {"matched": False, "families": ["a"]}),
        ({}, {"matched": True, "families": ["a"], "family_count": True}),
        ({}, {"matched": True, "families": ["a", "a"], "family_count": 2}),
        ({}, {"matched": True, "families": ["a", "a"]}),
    ],
)
def test_an_answer_that_contradicts_itself_is_refused(service, answer, entry):
    body = json.dumps({**answer, "data": [{"string": "FIXME", **entry}]}).encode()
    service.failures = [(200, {}, body), (200, {}, b"[]")]
    for _ in range(2):
        with pytest.raises(LookupFailed, match="did not answer like"):
            look_up(["FIXME"], service.url, 5)


@pytest.mark.parametrize("coding", ["GZip", "x-gzip"])
def test_the_name_of_the_compression_is_read_like_a_browser_does(service, coding):
    entry = {"string": "FIXME", "matched": True, "families": ["a"]}
    body = gzip.compress(json.dumps({"data": [entry]}).encode())
    service.failures = [(200, {"Content-Encoding": coding}, body)]
    assert look_up(["FIXME"], service.url, 5)["FIXME"].families == ("a",)
