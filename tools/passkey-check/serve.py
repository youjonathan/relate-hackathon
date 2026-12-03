"""A bare page to check that a real browser and fingerprint reader make a passkey that
`gatekeeper.passkeys.verify_assertion` accepts.

Run from the repo root: PYTHONPATH=src .venv/bin/python tools/passkey-check/serve.py [--port 8765]
Listens on localhost only. Keeps the public key in memory and writes nothing to disk.
"""

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from gatekeeper.passkeys import (
    PasskeyError,
    b64u_decode,
    canonical_statement,
    is_p256_key,
    key_fingerprint,
    verify_assertion,
)

PAGE = Path(__file__).with_name("index.html")
STATEMENT = canonical_statement({"check": "passkey device check", "person": "jonathan"})
MAX_BODY = 20_000


def log(text: str) -> None:
    print(text, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "passkey-check"

    def log_message(self, format, *args):  # one line per event is printed by the handlers
        pass

    def _allowed(self) -> bool:
        port = self.server.server_address[1]
        if self.headers.get("Host") != f"localhost:{port}":
            return False
        origin = self.headers.get("Origin")
        return origin is None and self.command == "GET" or origin == f"http://localhost:{port}"

    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode("utf-8"))

    def _drain(self) -> None:
        """Read the request's body (up to MAX_BODY) before the refusal is sent: Linux resets a
        connection that is closed with unread data, and the 403 would never arrive. A body
        over the limit is not read; the connection is closed after the answer instead."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return
        if length > MAX_BODY:
            self.close_connection = True
        elif length > 0:
            self.rfile.read(length)

    def _refuse_request(self) -> bool:
        if self._allowed():
            return False
        self._drain()
        log(f"refused {self.command} {self.path}: Host or Origin is not localhost:{self.server.server_address[1]}")
        self._json(403, {"ok": False, "reason": "the request's Host or Origin is not this page"})
        return True

    def do_GET(self):
        if self._refuse_request():
            return
        if self.path == "/":
            self._send(200, PAGE.read_bytes(), "text/html")
        elif self.path == "/statement":
            self._json(200, {"statement": STATEMENT.decode("utf-8")})
        else:
            self._json(404, {"ok": False, "reason": "not found"})

    def do_POST(self):
        if self._refuse_request():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"ok": False, "reason": "the request body is not a small JSON object"})
            return
        if self.path == "/register":
            self._register(body)
        elif self.path == "/verify":
            self._verify(body)
        else:
            self._json(404, {"ok": False, "reason": "not found"})

    def _register(self, body):
        try:
            key = b64u_decode(body.get("public_key"), "public key")
            fingerprint = key_fingerprint(key)
            if not is_p256_key(key):
                raise PasskeyError("the public key is not a P-256 key")
        except PasskeyError as e:
            log(f"register refused: {e}")
            self._json(400, {"ok": False, "reason": str(e)})
            return
        self.server.public_key = key
        log(f"registered a passkey, key fingerprint {fingerprint}")
        self._json(200, {"ok": True, "fingerprint": fingerprint})

    def _verify(self, body):
        key = getattr(self.server, "public_key", None)
        if key is None:
            log("verify refused: no passkey registered yet")
            self._json(400, {"ok": False, "reason": "no passkey has been made yet; press the first button"})
            return
        port = self.server.server_address[1]
        try:
            verify_assertion(STATEMENT, body.get("assertion"), key, {f"http://localhost:{port}"})
        except PasskeyError as e:
            log(f"verify refused: {e}")
            self._json(200, {"ok": False, "reason": str(e)})
            return
        log("verify: the signature matches the statement and the key")
        self._json(200, {"ok": True})


def make_server(port: int) -> HTTPServer:
    server = HTTPServer(("127.0.0.1", port), Handler)
    server.public_key = None
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Passkey device check (localhost only).")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = make_server(args.port)
    port = server.server_address[1]
    log(f"listening on http://localhost:{port}/ (press Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("stopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
