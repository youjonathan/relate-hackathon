"""The live frame's seam (src/gatekeeper/productlive.py, liveroutes.py, liveterm.py, docs/product-live.md): the switch is shipped
off, switched off (or with `product_drawn` off) every live address answers like an unknown one, switched on each address reaches
its module, the page's policy and the vendored terminal files change only with the switch, the constants are the contract, and
the page server stays one request at a time while a terminal session runs in a thread of its own and ends when the server closes."""

import base64
import json
import os
import socket
import socketserver
from pathlib import Path

import pytest

from gatekeeper import liveroutes, liveterm, pageserver, productlive, switches
from test_pagedata import make_copy
from test_pins_routes import Page

APP = Path(pageserver.__file__).parent / "app"
OLD_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
              "font-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
VENDOR = {"xterm.js": "text/javascript", "xterm.css": "text/css", "LICENSE": "text/plain", "SOURCE.md": "text/plain"}


@pytest.fixture
def copy(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def on(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_live,product_drawn")
    page = Page(copy)
    yield page
    page.stop()


@pytest.fixture
def live_only(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_live")
    page = Page(copy)
    yield page
    page.stop()


def upgrade(page, headers=None):
    return page.request("GET", "/api/product/live/term", headers={"Upgrade": "websocket", "Connection": "Upgrade", **(headers or {})})


def assert_unknown(page):
    for path in ("/api/product/live", "/api/product/live/picture.png"):
        want = page.request("GET", "/api/nothing-here" + path[4:])
        got = page.request("GET", path)
        assert got[0] == 404 and got[0] == want[0] and got[2] == want[2], path
    want = page.request("POST", "/api/nothing-here/live/run", {})
    got = page.request("POST", "/api/product/live/run", {})
    assert got[0] == 405 and got[0] == want[0] and got[2] == want[2]
    assert upgrade(page)[0] == 404
    assert page.request("GET", "/")[1]["Content-Security-Policy"] == OLD_POLICY
    assert page.request("GET", "/app/vendor/xterm/xterm.js")[0] in (200, 404)


def test_the_switch_is_shipped_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert shipped["product_live"] is False
    assert pageserver.switches()["product_live"] is False


def test_switched_off_every_live_address_answers_like_an_unknown_one(copy, product_live_off):
    page = Page(copy)
    try:
        assert pageserver.switches()["product_live"] is False
        assert_unknown(page)
    finally:
        page.stop()


def test_with_product_drawn_off_the_live_switch_changes_nothing(copy, monkeypatch, product_drawn_off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_live")
    page = Page(copy)
    try:
        assert pageserver.switches()["product_live"] is True and pageserver.switches()["product_drawn"] is False
        assert_unknown(page)
    finally:
        page.stop()


def test_switched_on_the_read_reaches_the_live_routes(on):
    status, _, body = on.request("GET", "/api/product/live?version=version-laptop-v1")
    unknown = on.request("GET", "/api/nothing-here/live")
    assert status != 405
    if status == 200:
        assert isinstance(body, dict)
    else:   # the routes' own answer carries a reason, the unknown address's does not
        assert (status, body) != (unknown[0], unknown[2])
        assert isinstance(body, dict) and body.get("reason")
    status, _, _ = on.request("POST", "/api/product/live/run", {})
    assert status != 405


def test_the_terminal_path_reaches_the_terminal_with_the_token_and_logs_no_token(on, monkeypatch, capsys):
    calls = []

    def fake(handler, runner, token):
        calls.append((handler, runner, token))
        body = b"teapot"
        handler.send_response(418)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    monkeypatch.setattr(liveterm, "handle", fake)
    token = on.server.live_token
    status, _, _ = upgrade(on, {"Sec-WebSocket-Protocol": f"an-live, an-token.{token}"})
    assert status == 418 and len(calls) == 1
    assert calls[0][2] == token and calls[0][1] is on.server.live.runner
    seen = capsys.readouterr()
    assert token not in seen.out and token not in seen.err
    assert "/api/product/live/term" in seen.out
    # without the upgrade header it is a plain 404 and the terminal is not reached
    assert on.request("GET", "/api/product/live/term")[0] == 404 and len(calls) == 1


def test_the_page_policy_changes_only_when_the_live_frame_is_on(on, copy, monkeypatch):
    policy = on.request("GET", "/")[1]["Content-Security-Policy"]
    assert "frame-src http://127.0.0.1:*" in policy
    assert f"connect-src 'self' ws://localhost:{on.port}" in policy
    assert pageserver.page_policy(on.port, False) == OLD_POLICY == pageserver.PAGE_POLICY
    assert pageserver.page_policy(on.port, True) == policy
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")
    off = Page(copy)
    try:
        got = off.request("GET", "/")[1]["Content-Security-Policy"]
        assert got == OLD_POLICY and "frame-src" not in got and "ws://" not in got
    finally:
        off.stop()


def test_the_vendored_terminal_files_serve_with_their_types_and_bytes(on):
    for name, kind in VENDOR.items():
        status, headers, body = on.request("GET", f"/app/vendor/xterm/{name}")
        raw = body if isinstance(body, bytes) else (APP / "vendor" / "xterm" / name).read_bytes()
        assert status == 200, name
        assert headers["Content-Type"].split(";")[0] == kind, name
        assert raw == (APP / "vendor" / "xterm" / name).read_bytes(), name
        assert (APP / "vendor" / "xterm" / name).stat().st_size > 0


def test_the_constants_are_the_contract():
    assert productlive.SWITCH == "product_live"
    assert productlive.KINDS == ("website", "cli", "phone-web", "desktop-web")
    assert productlive.SHOWS == {"website": "live-website", "cli": "live-cli", "phone-web": "live-phone-web", "desktop-web": "live-desktop-web"}
    assert productlive.LINES == {"live-website": "Live: website", "live-cli": "Live: command-line tool",
                                 "live-phone-web": "Live: phone app's web build", "live-desktop-web": "Live: desktop app's page"}
    assert productlive.NATIVE_LINE == "Live (web build): features that need the desktop app won't respond here"
    assert productlive.FRAME_OF == {"website": "browser", "cli": "terminal", "phone-web": "phone", "desktop-web": "desktop"}
    assert productlive.SIZES == {"phone": (393, 852), "android": (412, 915), "tablet": (820, 1180), "browser": (1280, 800),
                                 "desktop": (1200, 750), "windows": (1200, 750)}
    assert productlive.IDLE_SECONDS == 600
    assert productlive.OVERRIDE_FILE == ".all-nighter/product.toml"
    assert liveroutes.match_get("/api/product/live") == ("read", None)
    assert liveroutes.match_get("/api/product/live/term") is None


def open_terminal(page):
    """The upgrade the way the page does it; returns the socket after the 101."""
    sock = socket.create_connection(("127.0.0.1", page.port), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET /api/product/live/term HTTP/1.1\r\nHost: localhost:{page.port}\r\nOrigin: http://localhost:{page.port}\r\n"
                  f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                  f"Sec-WebSocket-Protocol: an-live, an-token.{page.server.live_token}\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(4096)
        assert chunk
        head += chunk
    assert head.startswith(b"HTTP/1.1 101")
    return sock


def test_the_page_server_is_one_request_at_a_time():
    assert not issubclass(pageserver.PageServer, socketserver.ThreadingMixIn)


def test_an_open_terminal_does_not_block_a_normal_request_and_ends_when_the_server_closes(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_live,product_drawn")
    seen = []

    def serve(self):   # a session that does nothing until it is ended
        seen.append(self)
        self.dead.wait(30)

    monkeypatch.setattr(liveterm.Session, "serve", serve)
    page = Page(copy)
    stopped = False
    try:
        sock = open_terminal(page)
        status, _, body = page.request("GET", "/api/switches")   # the handler returned: the server serves on
        assert status == 200 and isinstance(body, dict)
        assert len(seen) == 1 and not seen[0].dead.is_set()   # the server's own close of the request did not end it
        page.stop()
        stopped = True
        assert seen[0].dead.is_set()
        sock.settimeout(10)
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        assert data[:1] == bytes([0x88])   # the close frame, then the end
        sock.close()
    finally:
        if not stopped:
            page.stop()
