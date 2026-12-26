"""Client for the malpedia-flossed web service."""

import gc
import gzip
import json
import os
import re
import ssl
import sys
import threading
import time
import zlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from functools import cache, partial
from http.client import HTTPException
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

# the service's CSV reader refuses fields over 128 KiB, its nginx bodies over 10 MiB
MAX_FIELD = 131_072
# the public service answers several requests at once sooner than a large one, but
# allows each address only 200 a day before it slows them down
CONNECTIONS = 6
MIN_BATCH = 100_000
MAX_BATCH = 500_000
# the largest batch of common strings gets 50 MB
MAX_RESPONSE = 1 << 26
MAX_WAIT = 10
ATTEMPTS = 5
# where macOS, Fedora, openSUSE and others keep certificates
BUNDLES = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
)

_collector = threading.Lock()


class LookupFailed(Exception):
    pass


class Stop(threading.Event):
    def __init__(self, is_cancelled: Callable[[], bool]):
        super().__init__()
        self._is_cancelled = is_cancelled

    def check(self, wait: float = 0) -> None:
        if self.wait(wait) or self._is_cancelled():
            raise LookupFailed("Cancelled")


class Body(NamedTuple):
    """Takes the ways to stop and to wait for a turn along to the connection."""

    content: bytes
    stop: Stop
    turn: int
    wait: Callable[[int], int]

    def __iter__(self) -> Iterator[bytes]:
        self.stop.check()
        yield self.content


class Turns:
    """Lets the requests to a service that limits them start one after the other."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next = self._pause = 0.0
        self._refusals = 0

    def wait(self, stop: Stop, turn: int | None = None) -> int:
        """Return a turn, which lasts until the service refuses a request."""
        wait = 0.0
        while True:
            stop.check(wait)
            with self._lock:
                if turn == self._refusals:
                    return turn
                now = time.monotonic()
                if self._next > now:
                    wait = self._next - now
                    continue
                if now < self._next + self._pause:
                    self._next = now + self._pause
                else:
                    self._pause = 0.0
                return self._refusals

    def refused(self, pause: float, turn: int | None = None) -> None:
        with self._lock:
            # who waited for the turn has waited too little
            least = self._pause + 1 if turn == self._refusals > 0 else self._pause
            self._pause = max(least, pause)
            self._next = time.monotonic() + self._pause
            self._refusals += 1


_turns: dict[str, Turns] = {}


class Match(NamedTuple):
    families: tuple[str, ...]
    tags: tuple[str, ...]
    methods: tuple[str, ...]
    encodings: tuple[str, ...]


@contextmanager
def paused_gc() -> Iterator[None]:
    """Collecting garbage among this many new objects would double the time."""
    with _collector:
        enabled = gc.isenabled()
        gc.disable()
        try:
            yield
        finally:
            if enabled:
                gc.enable()


def look_up(
    strings: Iterable[str],
    url: str,
    timeout: float,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> dict[str, Match]:
    """Return the matches of the strings, all different, that the collection contains."""
    if not url.lower().startswith(("http://", "https://")):
        raise LookupFailed(f"The service URL must start with http:// or https://, not {url!r}.")
    batches = _batches(list(strings))
    matches: dict[str, Match] = {}
    errors = []
    pending = iter(batches)
    stop = Stop(is_cancelled)

    def work():
        try:
            for batch, fields in pending:
                matches.update(_query(batch, fields, url, timeout, stop))
        except Exception as error:
            errors.append(error)
            stop.set()

    # daemons, because a host that quits must not wait for the network
    threads = [threading.Thread(target=work, daemon=True) for _ in batches[:CONNECTIONS]]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive() and not errors and not is_cancelled():
                thread.join(0.1)
    finally:
        stop.set()
    if is_cancelled():
        raise LookupFailed("Cancelled")
    if errors:
        raise errors[0]
    return matches


def _batches(strings: list[str]) -> list[tuple[list[str], list[str]]]:
    fields = ['"' + string.replace('"', '""') + '"' for string in strings]
    limit = min(MAX_BATCH, max(MIN_BATCH, sum(map(len, fields)) // CONNECTIONS + 1))
    batches, start, size = [], 0, 0
    for end, field in enumerate(fields, 1):
        size += len(field)
        if size >= limit or end == len(fields):
            batches.append((strings[start:end], fields[start:end]))
            start, size = end, 0
    return batches


def _query(
    batch: list[str], fields: list[str], url: str, timeout: float, stop: Stop
) -> dict[str, Match]:
    try:
        content = _post(",".join(fields).encode("ascii"), url, timeout, stop)
    except HTTPError as error:
        if error.code == 413 and len(batch) > 1:
            middle = len(batch) // 2
            first = _query(batch[:middle], fields[:middle], url, timeout, stop)
            return first | _query(batch[middle:], fields[middle:], url, timeout, stop)
        raise LookupFailed(_explain(error)) from error
    except (OSError, EOFError, HTTPException, ValueError, zlib.error) as error:
        reason = getattr(error, "reason", None) or error
        raise LookupFailed(f"Cannot reach {url}: {reason}") from error
    try:
        with paused_gc():
            matches = {}
            answer = json.loads(content)
            if answer.get("status", "successful") != "successful":
                raise ValueError("no success")
            for string, entry in zip(batch, answer["data"], strict=True):
                if entry["string"] != string:
                    raise ValueError("an answer to another string")
                if entry["matched"] is True:
                    matches[string] = _match(entry)
                elif entry["matched"] is not False or entry.get("families"):
                    raise ValueError("neither a match nor none")
            return matches
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError) as error:
        raise LookupFailed(f"{url} did not answer like a malpedia-flossed service.") from error


def _post(body: bytes, url: str, timeout: float, stop: Stop) -> bytes:
    turns = _turns.setdefault(url, Turns())
    for attempt in range(ATTEMPTS + 1):
        turn = turns.wait(stop)
        try:
            return _send(Body(body, stop, turn, partial(turns.wait, stop)), url, timeout)
        except HTTPError as error:
            if not _is_short_limit(error):
                raise
            # services that count whole seconds may ask for a little less than they need
            turns.refused(1.2 * _retry_after(error), turn)
            if attempt == ATTEMPTS:
                raise


class _NoRedirect(HTTPRedirectHandler):
    """A redirected POST would lose the strings and could lead anywhere."""

    def redirect_request(self, *arguments):
        return None


class _StopOnceConnected:
    def do_open(self, http_class, request, **arguments):
        def make(*address, **options):
            connection = http_class(*address, **options)
            connect = connection.connect

            def connect_and_check():
                connect()
                turn = request.data.turn
                # the service may have closed a connection that waited for the next turn
                while (now := request.data.wait(turn)) != turn:
                    turn = now
                    connection.sock.close()
                    connect()

            connection.connect = connect_and_check
            return connection

        return super().do_open(make, request, **arguments)


class _HTTP(_StopOnceConnected, HTTPHandler):
    pass


class _HTTPS(_StopOnceConnected, HTTPSHandler):
    pass


class _NoLocalProxy(ProxyHandler):
    """Strings for a service on this machine must not leave it."""

    def proxy_open(self, request, proxy, scheme):
        hostname = urlsplit(request.full_url).hostname or ""
        if re.fullmatch(r"(localhost|127\.[\d.]+|::1)\.?", hostname):
            return None
        return super().proxy_open(request, proxy, scheme)


@cache
def _context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    has_folder = sys.platform != "darwin" and ssl.get_default_verify_paths().capath
    if not has_folder and not context.get_ca_certs():
        # Python from python.org has none until the user runs its installer script, and the one
        # in Binary Ninja for Linux looks where Debian keeps them
        for bundle in filter(os.path.exists, BUNDLES):
            context.load_verify_locations(bundle)
            break
    return context


def _opener():
    return build_opener(_NoRedirect, _NoLocalProxy, _HTTP, _HTTPS(context=_context()))


def _send(body: Body, url: str, timeout: float) -> bytes:
    headers = {
        "Accept-Encoding": "gzip",
        "Content-Length": str(len(body.content)),
        "Content-Type": "text/csv",
        "User-Agent": "malpedia-flossed-plugin",
    }
    opener = _opener()
    body.stop.check()
    with opener.open(Request(url, body, headers), timeout=timeout) as response:
        if response.headers.get("Content-Encoding", "").strip().lower() in ("gzip", "x-gzip"):
            response = gzip.GzipFile(fileobj=response)
        content = response.read(MAX_RESPONSE + 1)
    if len(content) > MAX_RESPONSE:
        raise ValueError("the answer is too large")
    return content


def _is_short_limit(error: HTTPError) -> bool:
    wait = _retry_after(error)
    return error.code == 429 and wait is not None and wait <= MAX_WAIT


def _retry_after(error: HTTPError) -> float | None:
    value = error.headers.get("Retry-After", "")
    try:
        wait = float(value) if value.isdigit() else _seconds_until(value)
        return max(0.0, wait)
    except (OverflowError, TypeError, ValueError):
        return None


def _seconds_until(date: str) -> float:
    return parsedate_to_datetime(date).timestamp() - time.time()


def _explain(error: HTTPError) -> str:
    if error.code == 429:
        wait = _retry_after(error)
        when = "later" if wait is None else f"in {wait:.0f} s"
        return f"The service's rate limit is used up (HTTP 429). Try again {when}."
    if error.code == 413:
        return "The service refuses a string for its size (HTTP 413)."
    return f"The service answered with HTTP {error.code}."


def _match(entry: dict) -> Match:
    match = Match(*(_names(entry.get(key)) for key in Match._fields))
    count = entry.get("family_count", len(match.families))
    if type(count) is not int or not count == len(match.families) == len(set(match.families)):
        raise ValueError("another number of families than announced")
    return match


def _names(values: list[str] | None) -> tuple[str, ...]:
    if values is None:
        return ()
    if type(values) is not list:
        raise TypeError("names are no list")
    "".join(values)  # raises a TypeError if the service sent anything but strings
    return tuple(values)
