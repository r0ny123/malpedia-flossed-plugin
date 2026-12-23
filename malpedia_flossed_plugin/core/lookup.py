"""Client for the malpedia-flossed web service."""

import gc
import json
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from http.client import HTTPException
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# the service's nginx refuses bodies over 10 MiB, its CSV reader fields over 128 KiB
MAX_BODY = 9_500_000
MAX_FIELD = 131_072
MAX_RESPONSE = 1 << 28
MAX_WAIT = 10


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
    enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()


def look_up(strings: Iterable[str], url: str, timeout: float) -> dict[str, Match]:
    """Return the matches of the strings, all different, that the collection contains."""
    if urlsplit(url).scheme not in ("http", "https"):
        raise LookupFailed(f"The service URL must start with http:// or https://, not {url!r}.")
    matches: dict[str, Match] = {}
    for batch, fields in _batches(strings):
        matches |= _query(batch, fields, url, timeout)
    return matches


def _batches(strings: Iterable[str]) -> Iterator[tuple[list[str], list[str]]]:
    batch, fields, size = [], [], 0
    for string in strings:
        if len(string) > MAX_FIELD:
            continue
        field = '"' + string.replace('"', '""') + '"'
        if batch and size + len(field) >= MAX_BODY:
            yield batch, fields
            batch, fields, size = [], [], 0
        batch.append(string)
        fields.append(field)
        size += len(field) + 1
    if batch:
        yield batch, fields


def _query(batch: list[str], fields: list[str], url: str, timeout: float) -> dict[str, Match]:
    try:
        content = _post(",".join(fields).encode("ascii"), url, timeout)
    except HTTPError as error:
        if error.code == 413 and len(batch) > 1:
            middle = len(batch) // 2
            first = _query(batch[:middle], fields[:middle], url, timeout)
            return first | _query(batch[middle:], fields[middle:], url, timeout)
        raise LookupFailed(_explain(error)) from error
    except (OSError, HTTPException, ValueError) as error:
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


def _post(body: bytes, url: str, timeout: float, may_wait: bool = True) -> bytes:
    headers = {"Content-Type": "text/csv", "User-Agent": "malpedia-flossed-plugin"}
    try:
        with urlopen(Request(url, body, headers), timeout=timeout) as response:
            content = response.read(MAX_RESPONSE + 1)
    except HTTPError as error:
        wait = _retry_after(error)
        if not may_wait or error.code != 429 or wait is None or wait > MAX_WAIT:
            raise
        error.close()
        time.sleep(wait)
        return _post(body, url, timeout, may_wait=False)
    if len(content) > MAX_RESPONSE:
        raise ValueError("the answer is too large")
    return content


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
