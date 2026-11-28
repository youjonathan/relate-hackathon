"""A small local server that hands out the page's data as JSON (docs/page-data.md).

Run from the repo root:
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N]

Listens on 127.0.0.1 only and answers GET. It refuses a request whose Host or Origin is not
this server's own page address. It reads through Relate's live read-only server and writes
nothing. It prints one line per request and shuts the Relate server down on Ctrl-C and on exit.
"""

import argparse
import json
import signal
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from .pagedata import NotFound, PageData, PageDataError

DEFAULT_PORT = 8770
ADDRESSES = ["/api/copies", "/api/changes", "/api/changes/<id>", "/api/helpers", "/api/graph"]
HOME = ("The app's screens are not built yet. Addresses that answer JSON: "
        + ", ".join(ADDRESSES) + " (graph takes ?version=<id>).\n")


def log(text: str) -> None:
    print(text, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "page-data"

    def log_message(self, format, *args):  # one line per request is printed by _send
        pass

    def _allowed(self) -> bool:
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin == f"http://localhost:{port}"

    def _send(self, code: int, body: bytes, kind: str = "application/json", extra: dict | None = None) -> None:
        log(f"{self.command} {self.path} -> {code}")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj, extra: dict | None = None) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra=extra)

    def _gate(self) -> bool:
        """True when the request may go on; otherwise the refusal has been sent."""
        if not self._allowed():
            self._json(403, {"ok": False, "reason": "the request's Host or Origin is not this server's own address"})
            return False
        if self.command != "GET":
            self._json(405, {"ok": False, "reason": "this server only answers GET"}, extra={"Allow": "GET"})
            return False
        return True

    def do_GET(self):
        if not self._gate():
            return
        url = urlsplit(self.path)
        path = url.path.rstrip("/") or "/"
        data: PageData = self.server.data
        try:
            if path == "/":
                self._send(200, HOME.encode("utf-8"), "text/plain")
            elif path == "/api/copies":
                self._json(200, data.copies())
            elif path == "/api/changes":
                self._json(200, data.changes())
            elif path.startswith("/api/changes/"):
                self._json(200, data.change(path[len("/api/changes/"):]))
            elif path == "/api/helpers":
                self._json(200, data.helpers())
            elif path == "/api/graph":
                versions = parse_qs(url.query).get("version")
                self._json(200, data.graph(versions[0] if versions else None))
            else:
                self._json(404, {"ok": False, "reason": "not found"})
        except NotFound as e:
            self._json(404, {"ok": False, "reason": str(e)})
        except PageDataError as e:
            log(f"{self.command} {self.path} could not be answered: {e}")
            self._json(503, {"ok": False, "reason": f"the read-only server could not answer: {e}"})
        except Exception as e:  # never leave a request without an answer
            log(f"{self.command} {self.path} failed: {type(e).__name__}: {e}")
            self._json(500, {"ok": False, "reason": "the server hit an unexpected error; see its output"})

    def __getattr__(self, name):
        """Every method other than GET (HEAD, TRACE, CONNECT, made-up ones) gets the 405 after the Host check."""
        if name.startswith("do_"):
            return self.do_GET
        raise AttributeError(name)


def make_server(copy_dir, port: int = DEFAULT_PORT) -> HTTPServer:
    data = PageData(copy_dir)
    try:
        server = HTTPServer(("127.0.0.1", port), Handler)
    except BaseException:
        data.close()
        raise
    server.data = data
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The page's data as JSON (localhost only).")
    parser.add_argument("dir", help="the copy folder")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        server = make_server(args.dir, args.port)
    except (PageDataError, OSError) as e:
        print(f"cannot start: {e}", file=sys.stderr)
        return 1
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    port = server.server_address[1]
    log(f"listening on http://localhost:{port}/ (press Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("stopped")
    finally:
        server.server_close()
        server.data.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
