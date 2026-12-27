import csv
import io
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from malpedia_flossed_plugin.core import lookup
from malpedia_flossed_plugin.core.config import FlossedConfig

ROOT = Path(__file__).parents[1]

COLLECTION = json.loads((ROOT / "tests" / "collection.json").read_text(encoding="utf-8"))


class Service(BaseHTTPRequestHandler):
    """Answers like flossed-falcon, or with the next (status, headers, body) in failures."""

    def do_POST(self):
        content = self.rfile.read(int(self.headers["Content-Length"])).decode("ascii")
        self.server.requests.append(content)
        if self.server.failures:
            self._answer(*self.server.failures.pop(0))
        elif len(content) > self.server.max_body:
            self._answer(413, {}, b"")
        else:
            fields = next(csv.reader(io.StringIO(content.strip())))
            data = [
                {**COLLECTION[field], "matched": True}
                if field in COLLECTION
                else {"matched": False, "string": field}
                for field in fields
            ]
            body = json.dumps({"status": "successful", "data": data}).encode()
            self._answer(200, {}, body)

    def _answer(self, status, headers, body):
        self.send_response(status)
        for name, value in {**headers, "Content-Length": len(body)}.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    # the server asks for the name of the host, which takes 35 s on GitHub's Macs
    monkeypatch.setattr(socket, "getfqdn", str)
    # an earlier service, on the same port by chance, may have set a rate limit
    monkeypatch.setattr(lookup, "_turns", {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    server.requests, server.failures, server.max_body = [], [], 10 * 1024 * 1024
    server.url = f"http://127.0.0.1:{server.server_port}/api/query"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def stuck():
    """A service that takes connections and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server


@pytest.fixture
def config(service):
    return FlossedConfig({"service_url": service.url, "request_timeout": "5"}.__getitem__)
