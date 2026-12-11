"""The picture store (src/gatekeeper/pictures.py, docs/pins.md): PNG and JPEG kept under their sha256 with the width and
height read from the bytes; every refusal in plain words with its status; reading back only a valid file by a valid name,
never through a link; recording a stored picture through a real running `up`; the page server's three picture routes with
the switch on. Clipboard's people are Jonathan, Matthew and Emma."""

import hashlib
import http.client
import os
import struct
import zlib

import pytest

from gatekeeper import pictures, pins
from gatekeeper.appwrites import WriteError
from test_changes import JONATHAN
from test_hooks import CHOICE_MATCH
from test_pins_routes import Page
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_talk_messages_records import query, with_agents, world  # noqa: F401  (fixtures)


def png(width=3, height=2, shade=0):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + bytes([shade, 0, 0]) * width for _ in range(height))
    return (pictures.PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def jpeg(width=5, height=4, shade=0):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    app = b"\xff\xe0" + struct.pack(">H", 4) + b"JF"
    return b"\xff\xd8" + app + sof + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00" + bytes([shade]) + b"\xff\xd9"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def refusal(fn, *args):
    with pytest.raises(WriteError) as e:
        fn(*args)
    assert "\n" not in e.value.reason and "Traceback" not in e.value.reason
    return e.value.status, e.value.reason


# ---- the store ----------------------------------------------------------------------------------

def test_a_png_and_a_jpeg_are_kept_under_their_hash_with_their_sides(tmp_path):
    a, b = png(30, 20), jpeg(640, 480)
    assert pictures.store_upload(tmp_path, a, "image/png") == {"hash": sha(a), "ext": "png", "width": 30, "height": 20}
    assert pictures.store_upload(tmp_path, b, "image/jpeg; charset=x") == {"hash": sha(b), "ext": "jpg", "width": 640, "height": 480}
    assert (tmp_path / "pictures" / f"{sha(a)}.png").read_bytes() == a
    assert pictures.store_bytes(tmp_path, a) == pictures.store_upload(tmp_path, a, "image/png")   # twice is once
    assert sorted(p.name for p in (tmp_path / "pictures").iterdir()) == sorted([f"{sha(a)}.png", f"{sha(b)}.jpg"])


def test_what_is_not_a_good_png_or_jpeg_is_refused_with_its_status(tmp_path):
    gif = b"GIF89a" + b"\x00" * 40
    assert refusal(pictures.store_upload, tmp_path, gif, "image/png")[0] == 415
    assert refusal(pictures.store_upload, tmp_path, png(), "image/jpeg")[0] == 415   # a PNG named jpg
    assert refusal(pictures.store_upload, tmp_path, jpeg(), "image/png")[0] == 415
    assert refusal(pictures.store_upload, tmp_path, png(), "text/plain")[0] == 415
    assert refusal(pictures.store_bytes, tmp_path, png(), "jpg")[0] == 415
    assert refusal(pictures.store_upload, tmp_path, png()[:-20], "image/png")[0] == 422   # cut short
    assert refusal(pictures.store_upload, tmp_path, jpeg()[:-6], "image/jpeg")[0] == 422
    assert refusal(pictures.store_upload, tmp_path, pictures.PNG_SIGNATURE + b"junk", "image/png")[0] == 422
    status, why = refusal(pictures.store_upload, tmp_path, png(0, 5), "image/png")
    assert status == 422 and "10000" in why
    assert refusal(pictures.store_upload, tmp_path, png(10001, 5), "image/png")[0] == 422
    assert refusal(pictures.store_upload, tmp_path, jpeg(5, 0), "image/jpeg")[0] == 422
    assert refusal(pictures.store_upload, tmp_path, png() + b"\x00" * pins.MAX_PICTURE_BYTES, "image/png")[0] == 413
    assert not (tmp_path / "pictures").exists() or list((tmp_path / "pictures").iterdir()) == []


def test_read_file_gives_back_only_a_valid_file_by_a_valid_name(tmp_path):
    a = png()
    got = pictures.store_bytes(tmp_path, a)
    name = f"{got['hash']}.png"
    assert pictures.read_file(tmp_path, name) == (a, "image/png")
    assert pictures.path_of(tmp_path, got["hash"], "png") == tmp_path / "pictures" / name
    assert pictures.path_of(tmp_path, got["hash"], "jpg") is None
    for bad in ("../x.png", f"{got['hash']}.gif", f"{got['hash'].upper()}.png", name + "x", "abc.png", "", f"/{name}",
                f"{got['hash']}.jpg", f"{'0' * 64}.png"):
        assert pictures.read_file(tmp_path, bad) is None, bad
    # tampered: the same name, other bytes
    (tmp_path / "pictures" / name).write_bytes(png(9, 9))
    assert pictures.read_file(tmp_path, name) is None
    # a link under a good name is never followed
    other = png(7, 7)
    (tmp_path / "elsewhere.png").write_bytes(other)
    linked = f"{sha(other)}.png"
    os.symlink(tmp_path / "elsewhere.png", tmp_path / "pictures" / linked)
    assert pictures.read_file(tmp_path, linked) is None
    # a stored name over a tampered file is made good again by storing the real bytes
    pictures.store_bytes(tmp_path, a)
    assert pictures.read_file(tmp_path, name) == (a, "image/png")


def test_a_pictures_folder_that_is_a_link_is_not_used(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    a = png()
    (real / f"{sha(a)}.png").write_bytes(a)
    copy = tmp_path / "copy"
    copy.mkdir()
    os.symlink(real, copy / "pictures")
    assert pictures.read_file(copy, f"{sha(a)}.png") is None
    assert refusal(pictures.store_bytes, copy, a)[0] == 409


# ---- recording, with a real `up` ---------------------------------------------------------------

def test_a_stored_picture_is_recorded_as_a_picture_with_the_sides_read_from_the_file(world, ups):
    with_agents(world, ups)
    got = pictures.store_bytes(world.laptop, png(120, 80))
    body = {"hash": got["hash"], "ext": "png", "source": "pasted", "part": CHOICE_MATCH}
    answer = pictures.record_route(world.laptop, JONATHAN, body)
    assert answer["picture"].startswith("picture-laptop-")
    [row] = query(world.laptop, "MATCH (p:Picture {id: $i})-[:ABOUT]->(c:Choice) RETURN p.hash AS h, p.width AS w, p.height AS ht, "
                                "p.source AS s, p.by AS by, c.id AS c", i=answer["picture"])
    assert row == {"h": got["hash"], "w": "120", "ht": "80", "s": "pasted", "by": JONATHAN, "c": CHOICE_MATCH}
    # refusals, one plain line each, nothing recorded
    assert refusal(pictures.record_route, world.laptop, JONATHAN, {"hash": "0" * 64, "ext": "png", "source": "pasted"})[0] == 422
    assert refusal(pictures.record_route, world.laptop, JONATHAN, {**body, "source": "nowhere"})[0] == 422
    assert refusal(pictures.record_route, world.laptop, JONATHAN, {**body, "part": "choice-laptop-nothing"})[0] == 422
    assert refusal(pictures.record_route, world.laptop, JONATHAN, {**body, "seconds": 3})[0] == 422   # only a video frame has a time
    assert refusal(pictures.record_route, world.laptop, JONATHAN, ["x"])[0] == 422
    assert len(query(world.laptop, "MATCH (p:Picture) RETURN p.id AS i")) == 1


def test_the_page_server_stores_serves_and_records_a_picture(world, ups, monkeypatch):
    up_a, _ = with_agents(world, ups)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    page = Page(world.laptop, person=JONATHAN)
    try:
        a = png(40, 30)
        status, _, got = page.request("POST", "/api/pictures", a, {"Content-Type": "image/png"})
        assert status == 200 and got == {"hash": sha(a), "ext": "png", "width": 40, "height": 30}
        status, headers, raw = page.request("GET", f"/api/pictures/{sha(a)}.png")
        assert status == 200 and raw == a and headers["Content-Type"] == "image/png"
        assert headers["Cache-Control"] == "no-store" and headers["X-Content-Type-Options"] == "nosniff"
        assert page.request("GET", f"/api/pictures/{sha(a)}.jpg")[0] == 404
        assert page.request("GET", f"/api/pictures/{'1' * 64}.png")[0] == 404
        status, _, answer = page.request("POST", "/api/pictures/record", {"hash": sha(a), "ext": "png", "source": "pasted"})
        assert status == 200 and answer["picture"].startswith("picture-laptop-")
        # refusals over the wire
        status, _, answer = page.request("POST", "/api/pictures", png()[:-9], {"Content-Type": "image/png"})
        assert status == 422 and answer["ok"] is False and answer["reason"] == pictures.BROKEN
        status, _, answer = page.request("POST", "/api/pictures", png(), {"Content-Type": "image/jpeg"})
        assert status == 415 and answer["reason"] == pictures.WRONG_TYPE
        status, _, answer = page.request("POST", "/api/pictures", b"GIF89a" + b"\0" * 30, {"Content-Type": "image/png"})
        assert status == 415 and answer["reason"] == pictures.NOT_A_TYPE
        c = http.client.HTTPConnection("127.0.0.1", page.port, timeout=60)   # too long is told by Content-Length
        c.putrequest("POST", "/api/pictures", skip_host=True)
        for k, v in {"Host": f"localhost:{page.port}", "Origin": f"http://localhost:{page.port}", "Content-Type": "image/png",
                     "Content-Length": str(pins.MAX_PICTURE_BYTES + 1)}.items():
            c.putheader(k, v)
        c.endheaders()
        assert c.getresponse().status == 413
        c.close()
        status, _, answer = page.request("POST", "/api/pictures/record", {"hash": "2" * 64, "ext": "png", "source": "pasted"})
        assert status == 422 and answer["reason"] == pictures.NOT_HERE
    finally:
        page.stop()
