"""Serves the touch screen to this device only.

It listens on 127.0.0.1. Other apps on the same device can reach that address, so every
call also needs a random key that is printed at start-up, and the Host header is checked.
"""

import asyncio
import json
import secrets
import signal
import threading
from collections.abc import Callable, Coroutine
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from roadbench.app import App
from roadbench.core.errors import PolicyDenied, RoadbenchError

UI = Path(__file__).parent / "ui"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/codes.json": ("codes.json", "application/json"),
    "/500.woff2": ("barlow-semi-condensed-latin-500-normal.woff2", "font/woff2"),
    "/700.woff2": ("barlow-semi-condensed-latin-700-normal.woff2", "font/woff2"),
}
MAX_BODY = 4096
CALL_SECONDS = 150
Body = dict[str, Any]
Action = Callable[[App, Body], Coroutine[Any, Any, Body]]

GET: dict[str, Action] = {
    "/api/state": lambda a, b: a.state(),
    "/api/live": lambda a, b: a.live([int(p) for p in b.get("pids", "").split(",") if p]),
    "/api/saved": lambda a, b: a.saved(),
}
POST: dict[str, Action] = {
    "/api/connect": lambda a, b: a.connect(
        str(b["link"]), str(b.get("vehicle", "")), str(b.get("fault", "none"))),
    "/api/disconnect": lambda a, b: a.disconnect(),
    "/api/scan": lambda a, b: a.scan(),
    "/api/record": lambda a, b: a.record(b["on"] is True),
    "/api/clear/prepare": lambda a, b: a.prepare_clear(),
    "/api/clear": lambda a, b: a.clear(str(b["confirm"])),
    "/api/save": lambda a, b: a.save_report(),
    "/api/poweroff": lambda a, b: a.power_off(),
}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.key = secrets.token_urlsafe(24)
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/#{self.key}"

    def call(self, action: Action, body: Body) -> Body:
        return asyncio.run_coroutine_threadsafe(action(self.app, body), self.loop
                                                ).result(CALL_SECONDS)


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path in STATIC and self._host_ok():
            name, kind = STATIC[url.path]
            self._send(200, kind, (UI / name).read_bytes())
            return
        self._api(GET, url.path, lambda: {k: v[0] for k, v in parse_qs(url.query).items()})

    def do_POST(self) -> None:
        self._api(POST, self.path, self._json)

    def _host_ok(self) -> bool:
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _json(self) -> Body:
        size = int(self.headers.get("Content-Length", 0))
        if not 0 <= size <= MAX_BODY:
            raise ValueError("request is too large")
        data = json.loads(self.rfile.read(size) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("expected an object")
        return data

    def _api(self, routes: dict[str, Action], path: str, read: Callable[[], Body]) -> None:
        key = self.headers.get("X-Key", "")
        if not self._host_ok() or not secrets.compare_digest(key.encode(),
                                                             self.server.key.encode()):
            self._reply(403, {"error": "Open the address printed by roadbench ui."})
        elif path not in routes:
            self._reply(404, {"error": "not found"})
        else:
            try:
                self._reply(200, self.server.call(routes[path], read()))
            except PolicyDenied as e:
                self._reply(409, {"error": str(e)})
            except RoadbenchError as e:
                self._reply(502, {"error": str(e)})
            except (KeyError, ValueError):
                self._reply(400, {"error": "bad request"})
            except TimeoutError:
                self._reply(504, {"error": "the vehicle took too long to answer"})
            except OSError as e:
                self._reply(500, {"error": f"storage problem: {e.strerror}"})

    def _reply(self, status: int, body: Body) -> None:
        self._send(status, "application/json", json.dumps(body).encode())

    def _send(self, status: int, kind: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        """Stay quiet; requests can contain nothing worth logging."""


def serve(root: Path, port: int, usb_fd: int | None = None, url_file: Path | None = None
          ) -> None:
    server = Server(App(root, usb_fd), port)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # systemd stops us this way
    if url_file is not None:  # for the handheld's own browser
        draft = url_file.with_suffix(".new")
        draft.touch(mode=0o600)
        draft.write_text(server.url, encoding="utf-8")
        draft.replace(url_file)
    print(f"Open this on this device:\n\n  {server.url}\n\nPress Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.call(lambda a, b: a.disconnect(), {})  # hand the cable back cleanly
        server.server_close()
