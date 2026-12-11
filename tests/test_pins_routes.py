"""The page server's pins routes (src/gatekeeper/pinroutes.py, wired in pageserver.py; docs/pins.md): switched off every pins
address answers like an unknown address (GET 404, POST 405); switched on, each route reaches its module and answers as
that module does; the raw picture upload checks the page's Origin, the type and the size; a page opened with no
person answers 503 to every pins POST."""

import http.client
import json
import struct
import threading
import zlib

import pytest

from gatekeeper import pageserver, pictures, pins
from test_pagedata import make_copy

HASH = "ab" * 32
GETS = ("/api/pins", f"/api/pictures/{HASH}.png", f"/api/pictures/{HASH}.jpg", "/api/pins/capture/abc")
POSTS = (("/api/pictures", b"x"), ("/api/pictures/record", {}), ("/api/pins", {}), ("/api/pins/pin-a-1/reply", {}),
         ("/api/pins/pin-a-1/state", {}), ("/api/pins/capture", {}))


class Page:
    """One page server in this process, in a thread."""

    def __init__(self, copy, person="jonathan"):
        self.server = pageserver.make_server(copy, 0, person)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def request(self, method, path, body=None, headers=None, origin=True):
        """`(status, headers, parsed or raw body)`; a dict body is sent as JSON, bytes as they are."""
        h = {"Host": f"localhost:{self.port}", **(headers or {})}
        if origin and method == "POST":
            h.setdefault("Origin", f"http://localhost:{self.port}")
        if isinstance(body, dict):
            body, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.putrequest(method, path, skip_host=True)
        for k, v in h.items():
            c.putheader(k, v)
        if method == "POST":
            c.putheader("Content-Length", str(len(body or b"") if "Content-Length" not in h else h["Content-Length"]))
        c.endheaders()
        if body:
            c.send(body)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, dict(r.getheaders()), json.loads(raw)
        except ValueError:
            return r.status, dict(r.getheaders()), raw

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.data.close()


@pytest.fixture
def copy(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def on(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    page = Page(copy)
    yield page
    page.stop()


@pytest.fixture
def no_person(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    page = Page(copy, person=None)
    yield page
    page.stop()


def png(width=3, height=2):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + bytes([0, 0, 0]) * width for _ in range(height))
    return (pictures.PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def post(page, path, body):
    headers = {"Content-Type": "image/png"} if path == "/api/pictures" else None
    return page.request("POST", path, body, headers)


def test_switched_off_every_pins_address_answers_like_an_unknown_one(copy, pins_off):
    page = Page(copy)
    try:
        assert pageserver.switches()["pins"] is False
        for path in GETS:
            want = page.request("GET", "/api/nothing-here" + path[4:])
            got = page.request("GET", path)
            assert got[0] == 404 and got[0] == want[0] and got[2] == want[2], path
        for path, body in POSTS:
            want = post(page, "/api/nothing-here" + path[4:], body)
            got = post(page, path, body)
            assert got[0] == 405 and got[0] == want[0] and got[2] == want[2], path
    finally:
        page.stop()


def test_the_shipped_switch_is_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert pageserver.switches()["pins"] is False


def test_switched_on_every_route_reaches_its_module_and_none_answers_501(on):
    assert on.request("GET", "/api/pins")[0] == 200   # the read
    for path in GETS[1:]:   # a picture file and a capture nobody started
        status, _, body = on.request("GET", path)
        assert status == 404 and body["ok"] is False and isinstance(body["reason"], str), path
    for path, body in POSTS:   # a bare body or a copy with no `up` is refused by the module in plain words, never as a stub
        status, _, answer = post(on, path, body)
        assert 400 <= status < 500 and status != 405 and answer["ok"] is False and isinstance(answer["reason"], str), (path, status, answer)


def test_a_picture_that_is_not_the_right_shape_is_refused_before_it_is_kept(on):
    ok = {"Content-Type": "image/png"}
    assert on.request("POST", "/api/pictures", b"x", ok, origin=False)[0] == 403
    assert on.request("POST", "/api/pictures", b"x", {"Content-Type": "text/plain"})[0] == 415
    assert on.request("POST", "/api/pictures", b"x", {"Content-Type": "application/json"})[0] == 415
    assert on.request("POST", "/api/pictures", b"x", {"Content-Type": "image/gif"})[0] == 415
    assert on.request("POST", "/api/pictures", b"", ok)[0] == 400
    assert on.request("POST", "/api/pictures", b"x", {"Content-Type": "image/jpeg"})[0] == 415   # the bytes are not a picture
    assert on.request("POST", "/api/pictures", b"x" * 2_000_000, ok)[0] == 415   # over the 1 MB of any other write, under the picture limit: read, then refused as no picture
    status, _, kept = on.request("POST", "/api/pictures", png(), ok)   # a real picture is kept and answered by its hash
    assert status == 200 and kept["ext"] == "png" and len(kept["hash"]) == 64 and (kept["width"], kept["height"]) == (3, 2)
    # a picture's size is told by Content-Length, and a body over the limit is not read
    c = http.client.HTTPConnection("127.0.0.1", on.port, timeout=60)
    c.putrequest("POST", "/api/pictures", skip_host=True)
    for k, v in {"Host": f"localhost:{on.port}", "Origin": f"http://localhost:{on.port}", "Content-Type": "image/png",
                 "Content-Length": str(pins.MAX_PICTURE_BYTES + 1)}.items():
        c.putheader(k, v)
    c.endheaders()
    r = c.getresponse()
    assert r.status == 413 and r.getheader("Connection") == "close"
    c.close()
    # no Content-Length at all
    c = http.client.HTTPConnection("127.0.0.1", on.port, timeout=60)
    c.putrequest("POST", "/api/pictures", skip_host=True)
    for k, v in {"Host": f"localhost:{on.port}", "Origin": f"http://localhost:{on.port}", "Content-Type": "image/png"}.items():
        c.putheader(k, v)
    c.endheaders()
    assert c.getresponse().status == 411
    c.close()


def test_other_writes_keep_the_one_megabyte_limit(on):
    c = http.client.HTTPConnection("127.0.0.1", on.port, timeout=60)
    c.putrequest("POST", "/api/pins", skip_host=True)
    for k, v in {"Host": f"localhost:{on.port}", "Origin": f"http://localhost:{on.port}",
                 "Content-Type": "application/json", "Content-Length": str(pageserver.MAX_BODY + 1)}.items():
        c.putheader(k, v)
    c.endheaders()
    assert c.getresponse().status == 413
    c.close()


def test_the_json_writes_need_the_pages_origin_and_a_json_body(on):
    assert on.request("POST", "/api/pins", {}, origin=False)[0] == 403
    assert on.request("POST", "/api/pins", b"{}", {"Content-Type": "text/plain"})[0] == 415
    assert on.request("POST", "/api/pins", b"[1]", {"Content-Type": "application/json"})[0] == 400


def test_a_page_with_no_person_answers_503_to_every_pins_post(no_person):
    for path, body in POSTS:
        status, _, answer = post(no_person, path, body)
        assert status == 503 and answer["ok"] is False, path
    assert no_person.request("GET", "/api/pins")[0] == 200   # a read needs no person


def test_a_pin_id_that_is_not_an_id_is_not_found(on):
    assert post(on, "/api/pins/Not%20An%20Id/reply", {})[0] == 404
