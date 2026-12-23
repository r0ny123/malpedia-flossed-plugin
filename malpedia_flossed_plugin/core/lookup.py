"""Client for the malpedia-flossed web service."""

import gc
import json
import ssl
import sys
import threading
import zlib
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from functools import cache
from http.client import HTTPException
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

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
ATTEMPTS = 3

# a service that limits its requests takes one at a time
_turn = threading.Lock()
_collector = threading.Lock()


class LookupFailed(Exception):
    pass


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
    stop = threading.Event()

    def check():
        if is_cancelled():
            stop.set()
            raise LookupFailed("Cancelled")

    def work():
        try:
            for batch, fields in pending:
                check()
                matches.update(_query(batch, fields, url, timeout, stop))
        except Exception as error:
            errors.append(error)
            stop.set()

    # daemons, because a host that quits must not wait for the network
    threads = [threading.Thread(target=work, daemon=True) for _ in batches[:CONNECTIONS]]
    check()
    for thread in threads:
        thread.start()
    for thread in threads:
        while thread.is_alive() and not errors:
            check()
            thread.join(0.1)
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
    batch: list[str], fields: list[str], url: str, timeout: float, stop: threading.Event
) -> dict[str, Match]:
    try:
        content = _post(",".join(fields).encode("ascii"), url, timeout, stop)
    except HTTPError as error:
        if error.code == 413 and len(batch) > 1:
            middle = len(batch) // 2
            first = _query(batch[:middle], fields[:middle], url, timeout, stop)
            return first | _query(batch[middle:], fields[middle:], url, timeout, stop)
        raise LookupFailed(_explain(error)) from error
    except (OSError, HTTPException, ValueError, zlib.error) as error:
        reason = getattr(error, "reason", None) or error
        raise LookupFailed(f"Cannot reach {url}: {reason}") from error
    try:
        with paused_gc():
            entries = json.loads(content)["data"]
            return {
                string: _match(entry)
                for string, entry in zip(batch, entries, strict=True)
                if entry["matched"] and entry["string"] == string
            }
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise LookupFailed(f"{url} did not answer like a malpedia-flossed service.") from error


def _post(body: bytes, url: str, timeout: float, stop: threading.Event) -> bytes:
    if stop.is_set():
        raise LookupFailed("Cancelled")
    try:
        return _send(body, url, timeout)
    except HTTPError as error:
        if not _is_short_limit(error):
            raise
        wait = _retry_after(error)
    with _turn:
        for attempt in range(1, ATTEMPTS + 1):
            if stop.wait(wait):
                raise LookupFailed("Cancelled")
            try:
                return _send(body, url, timeout)
            except HTTPError as error:
                if attempt == ATTEMPTS or not _is_short_limit(error):
                    raise
                wait = _retry_after(error)


class _NoRedirect(HTTPRedirectHandler):
    """A redirected POST would lose the strings and could lead anywhere."""

    def redirect_request(self, *arguments):
        return None


@cache
def _opener():
    context = ssl.create_default_context()
    if sys.platform == "darwin" and not context.get_ca_certs():
        # Python from python.org has none until the user runs its installer script
        context.load_verify_locations("/etc/ssl/cert.pem")
    return build_opener(_NoRedirect, HTTPSHandler(context=context))


def _send(body: bytes, url: str, timeout: float) -> bytes:
    headers = {
        "Accept-Encoding": "gzip",
        "Content-Type": "text/csv",
        "User-Agent": "malpedia-flossed-plugin",
    }
    with _opener().open(Request(url, body, headers), timeout=timeout) as response:
        content = response.read(MAX_RESPONSE + 1)
        if response.headers["Content-Encoding"] == "gzip":
            content = zlib.decompressobj(31).decompress(content, MAX_RESPONSE + 1)
    if len(content) > MAX_RESPONSE:
        raise ValueError("the answer is too large")
    return content


def _is_short_limit(error: HTTPError) -> bool:
    wait = _retry_after(error)
    return error.code == 429 and wait is not None and wait <= MAX_WAIT


def _retry_after(error: HTTPError) -> float | None:
    try:
        return max(0.0, float(error.headers["Retry-After"]))
    except (TypeError, ValueError):
        return None


def _explain(error: HTTPError) -> str:
    if error.code == 429:
        wait = _retry_after(error)
        when = "later" if wait is None else f"in {wait:.0f} s"
        return f"The service's rate limit is used up (HTTP 429). Try again {when}."
    if error.code == 413:
        return "The service refuses a string for its size (HTTP 413)."
    return f"The service answered with HTTP {error.code}."


def _match(entry: dict) -> Match:
    return Match(*(_names(entry.get(key)) for key in Match._fields))


def _names(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    "".join(values)  # raises a TypeError if the service sent anything but strings
    return tuple(values)
