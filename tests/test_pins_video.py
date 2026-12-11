"""Pinning a video frame (src/gatekeeper/video/routes.py `POST /api/video/frame` and `POST /api/video/file/<make>/frame`,
the picks page's pin part in make.py; docs/pins.md, docs/video.md). The picture store (`pictures.store_bytes`) is written
elsewhere, so a fake that writes `<copy>/pictures/<sha256>.<ext>` and answers `{"hash","ext","width","height"}` stands in,
and so does `pins.record_picture` (it needs a running gatekeeper). A real tiny video is made by ffmpeg. No real `claude`,
no browser. Clipboard's people are Jonathan, Matthew and Emma."""

import hashlib
import shutil
import subprocess

import pytest

from gatekeeper import pictures, pins
from gatekeeper.video import check, make
from test_demo_state import clock, world  # noqa: F401  (fixtures)
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)
from test_video_make import standin, team  # noqa: F401  (fixtures)
from test_video_routes import Page, stand_in_only  # noqa: F401  (stand_in_only is autouse there)

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so there is no video to take a frame from")

JPEG = b"\xff\xd8\xff\xe0"


@pytest.fixture
def recorded(monkeypatch):
    """The fakes: the store writes the file, the record keeps what it was given; `calls` lists every record."""
    calls = []

    def store_bytes(copy, data):
        sha = hashlib.sha256(data).hexdigest()
        ext = "png" if data.startswith(b"\x89PNG") else "jpg"
        folder = pictures_dir(copy)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{sha}.{ext}").write_bytes(data)
        return {"hash": sha, "ext": ext, "width": 960, "height": 540}

    def record_picture(copy, **kw):
        calls.append(kw)
        return f"picture-copy-{len(calls):016x}"

    monkeypatch.setattr(pictures, "store_bytes", store_bytes, raising=False)
    monkeypatch.setattr(pins, "record_picture", record_picture)
    return calls


def pictures_dir(copy):
    from pathlib import Path
    return Path(copy) / "pictures"


def tiny_video(path, seconds=3):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=duration={seconds}:size=320x180:rate=10", "-pix_fmt", "yuv420p", str(path)], check=True)


@pytest.fixture
def both(team, monkeypatch, recorded):  # noqa: F811
    """A page server with `video` and `pins` on, a make with one cut and a check with one frame."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video,pins")
    project, copy = team
    tiny_video(make.makes_dir(copy) / "make-1" / "cut-1.mp4")
    frames = check.checks_dir(copy) / "check-1" / "frames"
    frames.mkdir(parents=True)
    (frames / "t=0001.00.jpg").write_bytes(JPEG + b"one")
    (make.makes_dir(copy) / "make-1" / "picks").mkdir()
    (make.makes_dir(copy) / "make-1" / "picks" / "M1-screen.jpg").write_bytes(JPEG + b"still")
    p = Page(copy, project)
    yield p, copy
    p.stop()


def test_a_cut_frame_becomes_a_picture_with_its_time(both, recorded):
    page, copy = both
    status, got = page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 1.4})
    assert status == 200 and got == {"picture": "picture-copy-0000000000000001"}
    (call,) = recorded
    assert call["source"] == "video-frame" and call["seconds"] == 1 and call["by"] == "jonathan"
    assert call["ext"] == "jpg" and (pictures_dir(copy) / f"{call['hash']}.jpg").is_file()
    frames = page.get("/api/video")[1]["frames"]
    assert [(f["picture"], f["folder"], f["cut"], f["seconds"]) for f in frames] == [(got["picture"], "make-1", 1, 1.4)]


def test_the_same_frame_twice_is_one_picture(both, recorded):
    page, _ = both
    first = page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 2})[1]
    second = page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 2})[1]
    assert first == second and len(recorded) == 1


def test_a_check_frame_takes_its_time_from_its_name(both, recorded):
    page, _ = both
    status, got = page.post("/api/video/frame", {"folder": "check-1", "name": "t=0001.00.jpg"})
    assert status == 200 and recorded[0]["seconds"] == 1
    frame = page.get("/api/video")[1]["frames"][0]
    assert (frame["folder"], frame["name"], frame["cut"], frame["picture"]) == ("check-1", "t=0001.00.jpg", None, got["picture"])


def test_a_still_of_the_picks_page_is_pinned_and_found_again(both, recorded):
    page, _ = both
    assert page.get("/api/video/file/make-1/pinned") == (200, {})
    status, got = page.post("/api/video/file/make-1/frame", {"moment": "M1", "option": "screen"})
    assert status == 200 and recorded[0]["source"] == "video-frame" and recorded[0]["seconds"] is None
    assert page.get("/api/video/file/make-1/pinned") == (200, {"M1:screen": got["picture"]})
    assert page.post("/api/video/file/make-1/frame", {"moment": "M1", "option": "plain"})[0] == 404
    assert page.post("/api/video/file/check-1/frame", {"moment": "M1", "option": "screen"})[0] == 404


@pytest.mark.parametrize("body,status", [
    ({"folder": "make-1", "cut": 1, "seconds": 99}, 422),            # past the end
    ({"folder": "make-1", "cut": 1}, 422),                            # no time
    ({"folder": "make-1", "cut": 1, "seconds": True}, 422),
    ({"folder": "make-1", "cut": 1, "seconds": -1}, 422),
    ({"folder": "make-1", "cut": 7, "seconds": 1}, 404),              # no such cut
    ({"folder": "make-1", "seconds": 1}, 422),                        # neither cut nor name
    ({"folder": "make-1", "cut": "1", "seconds": 1}, 422),
    ({"folder": "nope", "cut": 1, "seconds": 1}, 404),
    ({"folder": "../x", "cut": 1, "seconds": 1}, 404),
    ({"folder": "check-1", "cut": 1, "seconds": 1}, 404),             # a check has no cut
    ({"folder": "check-1", "name": "t=0009.00.jpg"}, 404),
    ({"folder": "check-1", "name": "../frames/t=0001.00.jpg"}, 404),
    ({"folder": "check-1", "name": "t=0001.00.jpg", "cut": 1}, 422),
    ({"folder": "make-1", "cut": 1, "seconds": 1, "extra": 1}, 422),
])
def test_refusals_record_nothing(both, recorded, body, status):
    page, _ = both
    got, said = page.post("/api/video/frame", body)
    assert got == status and said["ok"] is False and recorded == []


def test_a_refusal_from_the_record_is_a_plain_422(both, monkeypatch):
    page, _ = both

    def refuse(copy, **kw):
        raise pins.PinsError("This laptop's helper slip does not allow pins yet; ./start offers a newer one.")
    monkeypatch.setattr(pins, "record_picture", refuse)
    status, got = page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 1})
    assert status == 422 and "does not allow pins" in got["reason"]
    assert "frames" in page.get("/api/video")[1] and page.get("/api/video")[1]["frames"] == []


def test_the_store_not_built_yet_answers_501(both, monkeypatch):
    page, _ = both
    monkeypatch.delattr(pictures, "store_bytes", raising=False)
    status, got = page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 1})
    assert (status, got) == (501, {"error": "not built yet"})


def test_no_person_is_a_503(team, monkeypatch, recorded):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video,pins")
    project, copy = team
    tiny_video(make.makes_dir(copy) / "make-1" / "cut-1.mp4")
    page = Page(copy, project, person=None)
    try:
        assert page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 1})[0] == 503
    finally:
        page.stop()


# ---- the switch combinations ----

def route_calls(page):
    return [page.post("/api/video/frame", {"folder": "make-1", "cut": 1, "seconds": 1})[0],
            page.post("/api/video/file/make-1/frame", {"moment": "M1", "option": "screen"})[0],
            page.get("/api/video/file/make-1/pinned")[0]]


def seeded(team, monkeypatch, switches):
    monkeypatch.setenv("RELATE_SWITCHES_ON", switches)
    project, copy = team
    tiny_video(make.makes_dir(copy) / "make-1" / "cut-1.mp4")
    (make.makes_dir(copy) / "make-1" / "picks").mkdir()
    (make.makes_dir(copy) / "make-1" / "picks" / "M1-screen.jpg").write_bytes(JPEG)
    return Page(copy, project)


def test_with_pins_off_the_video_routes_are_as_before(team, monkeypatch, recorded, pins_off):  # noqa: F811
    page = seeded(team, monkeypatch, "video")
    try:
        assert route_calls(page)[0] in (404, 405) and route_calls(page)[1:] == [405, 404]
        assert "frames" not in page.get("/api/video")[1] and recorded == []
    finally:
        page.stop()


def test_with_video_off_every_address_is_unknown(team, monkeypatch, recorded):  # noqa: F811
    page = seeded(team, monkeypatch, "pins")
    try:
        assert route_calls(page) == [405, 405, 404] and recorded == []
        assert page.get("/api/video")[0] == 404
    finally:
        page.stop()


def test_the_picks_page_pins_only_where_the_page_server_serves_it():
    text = make.PICKS_PAGE
    assert 'fetch("pinned")' in text and 'fetch("frame"' in text and "stand-in words (picks page)" in text
    assert text.index("if (!here) return;") < text.index('fetch("pinned")')   # opened as a file: no pin part at all
    assert "http" not in text.replace("http-equiv", "")   # no outside address
