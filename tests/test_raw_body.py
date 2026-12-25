"""A hook speaks a binary protocol: bytes out as they are, bytes back one character each."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from sourcelib.net.scraper import ScraperFetcher

pytest.importorskip("scraper")

EVERY_BYTE = bytes(range(256))


class Echo(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", self.headers["Content-Type"])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def echo(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    server = HTTPServer(("127.0.0.1", 0), Echo)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


def test_bytes_survive_the_round_trip(echo):
    fetcher = ScraperFetcher()
    try:
        answer = fetcher.fetch(
            "POST",
            echo,
            headers={"Content-Type": "application/grpc-web+proto"},
            data=EVERY_BYTE,
            encoding="latin-1",
        )
    finally:
        fetcher.close()
    assert answer.text.encode("latin-1") == EVERY_BYTE
