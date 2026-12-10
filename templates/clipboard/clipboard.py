"""Clipboard's laptop companion.

Watches the laptop's clipboard, keeps what it sees in History (store.py), and serves the copies to the phone over
the local network. No account: a pairing code, printed at start, goes in the `X-Pairing-Code` header of every request.

    python clipboard.py [--port 8791] [--store DIR] [--no-watch] [--code CODE]

API (JSON): GET /copies, GET /row?n=3, POST /copies {"text", "device"}, POST /pins/<id>, DELETE /pins/<id>,
GET /search?q=words.
"""

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pins
from search import search_pins
from store import MAX_TEXT, History

DEFAULT_PORT = 8791
CODE_ALPHABET = "ABCDEFGHJKMNPQRTUVWXYZ346789"  # no 0/O, 1/I/L, 2/Z-like, 5/S or 8/B mix-ups
CODE_LENGTH = 6
MAX_BODY = MAX_TEXT * 4 + 1024  # the biggest request body taken, in bytes


class BadRequest(Exception):
    """A request the companion refuses: carries the HTTP status and the words."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def make_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def clipboard_reader():
    """A function that reads the laptop's clipboard text, or None when this laptop has no tool for it."""
    if sys.platform == "darwin":
        cmd = ["pbpaste"]
    elif sys.platform.startswith("win"):
        cmd = ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]
    elif shutil.which("wl-paste"):
        cmd = ["wl-paste", "--no-newline"]
    elif shutil.which("xclip"):
        cmd = ["xclip", "-selection", "clipboard", "-o"]
    else:
        return None
    if shutil.which(cmd[0]) is None:
        return None

    def read() -> str:
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return ""
        return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else ""
    return read


class Companion:
    """The history, the clipboard watcher and the HTTP server together."""

    def __init__(self, history: History, code: str | None = None, host: str = "0.0.0.0", port: int = DEFAULT_PORT,
                 reader=None, poll: float = 1.0):
        self.history = history
        self.code = code or make_code()
        self.reader = reader
        self.poll = poll
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.server = ThreadingHTTPServer((host, port), self._handler())
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self._serving = False

    def start(self, watch: bool = True) -> None:
        self._serving = True
        self._spawn(self.server.serve_forever)
        if watch and self.reader:
            self._spawn(self._watch)

    def _spawn(self, fn) -> None:
        t = threading.Thread(target=fn, daemon=True)
        t.start()
        self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        if self._serving:  # shutdown() waits for serve_forever, which never ran if the companion was not started
            self.server.shutdown()
            self._serving = False
        self.server.server_close()
        for t in self._threads:
            t.join(timeout=5)

    def _watch(self) -> None:
        """Poll the clipboard; a text that differs from the last one seen is saved as a copy from the laptop."""
        last = self.reader()  # what was already there at start is not a new copy
        while not self._stop.wait(self.poll):
            try:
                text = self.reader()
            except Exception:
                continue
            if text and text != last:
                last = text
                self.history.add(text, "laptop")

    def _handler(self):
        companion = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def _send(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self._cors()
                self.end_headers()
                self.wfile.write(data)

            def _cors(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "X-Pairing-Code, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _route(self, method: str) -> None:
                sent = self.headers.get("X-Pairing-Code", "").encode("utf-8", "replace")  # bytes: any header text compares
                if not secrets.compare_digest(sent, companion.code.encode("utf-8")):
                    return self._send(401, {"error": "wrong pairing code"})
                url = urlparse(self.path)
                query = parse_qs(url.query)
                h = companion.history
                try:
                    if method == "GET" and url.path == "/copies":
                        return self._send(200, {"copies": h.copies()})
                    if method == "GET" and url.path == "/row":
                        try:
                            n = int(query.get("n", ["3"])[0])
                        except ValueError:
                            return self._send(400, {"error": "n must be a number"})
                        return self._send(200, {"row": [pins.public(r) for r in pins.row(h.full_copies(), n)]})
                    if method == "GET" and url.path == "/search":
                        found = search_pins(h.full_copies(), query.get("q", [""])[0])
                        return self._send(200, {"copies": [pins.public(r) for r in found]})
                    if method == "POST" and url.path == "/copies":
                        body = self._body()
                        if not isinstance(body, dict):
                            return self._send(400, {"error": "body must be a JSON object"})
                        device = body.get("device", "phone")
                        if device not in ("phone", "laptop"):
                            return self._send(400, {"error": "device must be phone or laptop"})
                        return self._send(200, h.add(body.get("text"), device))
                    if url.path.startswith("/pins/") and method in ("POST", "DELETE"):
                        copy_id = url.path[len("/pins/"):]
                        act = pins.pin if method == "POST" else pins.unpin
                        return self._send(200, {"copy": act(h, copy_id)})
                except BadRequest as e:
                    self.close_connection = True  # the body was not read, so this connection cannot be reused
                    return self._send(e.status, {"error": str(e)})
                except KeyError:
                    return self._send(404, {"error": "no such copy"})
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                self._send(404, {"error": "not found"})

            def _body(self):
                raw = self.headers.get("Content-Length")
                if raw is None:
                    raise BadRequest(411, "Content-Length is needed")
                try:
                    length = int(raw)
                except ValueError:
                    raise BadRequest(400, "Content-Length must be a number")
                if length < 0:
                    raise BadRequest(400, "Content-Length must not be negative")
                if length > MAX_BODY:
                    raise BadRequest(413, "the body is too big")
                try:
                    return json.loads(self.rfile.read(length) or b"null")
                except (ValueError, RecursionError):  # not JSON, not UTF-8, or nested too deep
                    return None

            def do_GET(self) -> None:
                self._route("GET")

            def do_POST(self) -> None:
                self._route("POST")

            def do_DELETE(self) -> None:
                self._route("DELETE")

        return Handler


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Clipboard's laptop companion")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="0 picks a free port")
    ap.add_argument("--store", default=None, help="the history folder (default ~/.clipboard-store)")
    ap.add_argument("--no-watch", action="store_true", help="serve only; do not watch the laptop clipboard")
    ap.add_argument("--code", default=None, help="a pairing code to use (default: a random one)")
    args = ap.parse_args(argv)
    reader = None if args.no_watch else clipboard_reader()
    history = History(args.store)
    companion = Companion(history, args.code, port=args.port, reader=reader)
    print(f"Clipboard laptop companion listening on port {companion.port}", flush=True)
    print(f"Pairing code: {companion.code}", flush=True)
    if args.no_watch:
        print("Not watching the clipboard (--no-watch); serving only.", flush=True)
    elif reader is None:
        print("This laptop has no clipboard tool (wl-paste or xclip); it cannot watch, and still serves.", flush=True)
    companion.start(watch=not args.no_watch)
    try:
        while True:
            threading.Event().wait(3600)
    except KeyboardInterrupt:
        pass
    finally:
        companion.stop()
        history.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
