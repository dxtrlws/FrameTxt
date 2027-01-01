"""A tiny scriptable HTTP server for testing API clients (TMDB, AI providers)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

Handler = Callable[[dict], tuple[int, object]]


class FakeHTTP:
    """routes: {("GET", "/path"): handler}; handler(request) -> (status, json-able or bytes)."""

    def __init__(self, routes: dict[tuple[str, str], Handler]) -> None:
        self.routes = routes
        self.requests: list[dict] = []
        state = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _handle(self, method: str):
                url = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                req = {"method": method, "path": url.path, "query": {k: v[0] for k, v in parse_qs(url.query).items()},
                       "headers": dict(self.headers), "body": body, "raw": raw}
                state.requests.append(req)
                handler = state.routes.get((method, url.path))
                if handler is None:
                    for (m, p), h in state.routes.items():
                        if m == method and p.endswith("*") and url.path.startswith(p[:-1]):
                            handler = h
                            break
                status, payload = handler(req) if handler else (404, {"error": "no route"})
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                kind = "image/png" if data.startswith(bytes([0x89]) + b"PNG") else "image/jpeg"
                if data.startswith(b"<!doctype html>"):
                    kind = "text/html; charset=utf-8"
                self.send_header("Content-Type", kind if isinstance(payload, bytes) else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                self._handle("GET")

            def do_POST(self):  # noqa: N802
                self._handle("POST")

            def do_PUT(self):  # noqa: N802
                self._handle("PUT")

            def do_PATCH(self):  # noqa: N802
                self._handle("PATCH")

            def do_DELETE(self):  # noqa: N802
                self._handle("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> FakeHTTP:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
