"""Pinned frames on the Video screen (src/gatekeeper/app/screen-video.js, switches `video` and `pins` both on), run in node
through tests/js/app_harness.cjs on made-up answers in the shape of `GET /api/video` (with its `frames`) and `GET /api/pins`
(docs/pins.md). The server side is tested in test_pins_video.py; no test here starts a browser or a `claude`."""
import hashlib
import json

from test_pageserver import run_app
from test_screen_video import VIDEO, a_check, a_make, a_video, cut_answer, script, text, video_screen, vd
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)

LAYER = "pin-layer.js"
BOTH = {"/api/switches": {"video": True, "pins": True}}
HASH = "a" * 64
PIC = "picture-copy-0000000000000001"
PIC2 = "picture-copy-0000000000000002"
PICTURES = [{"id": PIC, "hash": HASH, "ext": "jpg", "url": f"/api/pictures/{HASH}.jpg", "width": 960, "height": 540, "source": "video-frame", "seconds": "12"},
            {"id": PIC2, "hash": "b" * 64, "ext": "jpg", "url": "", "width": 960, "height": 540, "source": "video-frame", "seconds": "12"}]
PINS = [{"id": "pin-copy-1", "picture": PIC, "n": 1, "x": "0.4213", "y": "0.5", "w": "0", "h": "0", "words": "Make the paste button bigger", "state": "open"},
        {"id": "pin-copy-2", "picture": PIC, "n": 2, "x": "0.1", "y": "0.1", "w": "0.2", "h": "0.2", "words": "Keep this", "state": "done"}]
FRAMES = [{"picture": PIC, "folder": "make-1", "cut": 2, "name": None, "moment": None, "option": None, "seconds": 12.4, "hash": HASH},
          {"picture": PIC2, "folder": "check-1", "cut": None, "name": "f-0012.jpg", "moment": None, "option": None, "seconds": 12.0, "hash": "b" * 64},
          {"picture": "picture-copy-0000000000000003", "folder": "make-1", "cut": 1, "name": None, "moment": None, "option": None, "seconds": 3.0, "hash": "c" * 64}]


def pinned_cut(**over):
    base = dict(frames=FRAMES)
    base.update(over)
    return cut_answer(**base)


def screen(a, steps=(), switches=None, pins=None):
    answers = {"/api/video": a, "/api/switches": switches if switches is not None else BOTH["/api/switches"],
               "/api/pins": pins if pins is not None else {"pictures": PICTURES, "pins": PINS}}
    return run_app({"hash": "#/video", "answers": answers, "steps": list(steps)}, LAYER, VIDEO)


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def test_the_cut_lists_its_own_pinned_frames_with_their_time_and_pins():
    out = screen(pinned_cut())["screen"]
    t = text(out)
    assert 'data-pl="' + PIC + '"' in out and "Pinned frames of this cut" in t and "1 pin" not in t.replace("2 pins", "")
    assert "2 pins" in t and "Pin this frame" in t
    assert out.count('class="vd-pl"') == 1                       # the frame of cut 1 and the check's are not this cut's
    assert 'data-vd="jump" data-at="12.4"' in out or 'data-at="12.4"' in out
    assert 'data-go="#/pins/' + PIC + '"' in out


def test_a_check_notes_pinned_frame_shows_its_marks_and_every_frame_can_be_pinned():
    out = screen(pinned_cut())["screen"]
    assert 'class="vd-frame vd-pl" data-pl="' + PIC2 + '"' in out
    assert out.count('data-vd="pin-note"') == 2                  # both check notes
    assert 'src="/api/video/file/check-1/f-0041.jpg"' in out      # the unpinned note keeps its plain picture


def test_the_layer_gets_the_picture_and_its_marks():
    out = screen(pinned_cut(), [{"eval": """(function () {
      var seen = [], real = App.pins.layer;
      App.pins.layer = function (el, o) { seen.push(o); return { destroy: function () {} }; };
      var node = { getAttribute: function () { return '%s'; } };
      App.screenDef('video').mountLayers({ querySelectorAll: function () { return [node]; } });
      App.pins.layer = real;
      return seen;
    })()""" % PIC}])
    (opts,) = out["values"][-1]
    assert opts["mode"] == "view" and opts["picture"] == {"hash": HASH, "ext": "jpg", "width": 960, "height": 540}
    assert [(p["n"], p["x"], p["w"], p["state"]) for p in opts["pins"]] == [(1, 0.4213, 0, "open"), (2, 0.1, 0.2, "done")]


def test_pin_this_frame_posts_the_players_time_and_opens_the_picture():
    answers = {"/api/video/frame": {"$status": 200, "$body": {"picture": PIC}}}
    s = {"hash": "#/video", "answers": dict({"/api/video": pinned_cut(), "/api/switches": BOTH["/api/switches"],
                                              "/api/pins": {"pictures": PICTURES, "pins": PINS}}, **answers),
         "steps": [{"eval": "document.getElementById('vd-player').currentTime = 12.4"}, vd("pin-frame")]}
    out = run_app(s, LAYER, VIDEO)
    assert posts(out) == [("/api/video/frame", {"folder": "make-1", "cut": 2, "seconds": 12.4})]
    assert out["hash"] == "#/pins/" + PIC


def test_pin_this_frame_of_a_check_note_posts_the_file_and_its_time():
    answers = {"/api/video/frame": {"$status": 200, "$body": {"picture": PIC2}}}
    s = {"hash": "#/video", "answers": dict({"/api/video": pinned_cut(), "/api/switches": BOTH["/api/switches"],
                                              "/api/pins": {"pictures": PICTURES, "pins": PINS}}, **answers),
         "steps": [vd("pin-note", folder="check-1", name="f-0041.jpg", at="41.0", key="check-1:1")]}
    out = run_app(s, LAYER, VIDEO)
    assert posts(out) == [("/api/video/frame", {"folder": "check-1", "name": "f-0041.jpg", "seconds": 41.0})]
    assert out["hash"] == "#/pins/" + PIC2


def test_a_refusal_is_shown_as_the_servers_own_line():
    answers = {"/api/video/frame": {"$status": 422, "$body": {"ok": False, "reason": "that time is past the end of the cut"}}}
    s = {"hash": "#/video", "answers": dict({"/api/video": pinned_cut(), "/api/switches": BOTH["/api/switches"],
                                              "/api/pins": {"pictures": PICTURES, "pins": PINS}}, **answers),
         "steps": [{"eval": "document.getElementById('vd-player').currentTime = 99"}, vd("pin-frame")]}
    out = run_app(s, LAYER, VIDEO)
    assert "that time is past the end of the cut" in text(out["screen"]) and out["hash"] == "#/video"


def test_with_pins_off_the_screen_is_what_it_was_and_asks_nothing_of_pins():
    plain = video_screen(cut_answer())["screen"]
    for switches in ({"video": True}, {"video": True, "pins": False}):
        out = run_app({"hash": "#/video", "answers": {"/api/video": pinned_cut(), "/api/switches": switches, "/api/pins": {"pictures": PICTURES, "pins": PINS}}}, LAYER, VIDEO)
        assert hashlib.sha256(out["screen"].encode()).hexdigest() == hashlib.sha256(plain.encode()).hexdigest()
        assert 'data-pl="' not in out["screen"] and "Pin this frame" not in out["screen"] and "/api/pins" not in out["fetched"]


def test_with_video_off_nothing_is_drawn_or_asked():
    out = run_app({"hash": "#/video", "answers": {"/api/video": pinned_cut(), "/api/switches": {"pins": True}, "/api/pins": {"pictures": [], "pins": []}}}, LAYER, VIDEO)
    # the Graph screen the address falls back to reads /api/pins for its open-pin counts; the video screen asks for nothing
    assert "vd-wrap" not in out["screen"] and "/api/video" not in out["fetched"]


def test_a_cut_with_nothing_pinned_has_the_button_and_no_list():
    out = screen(cut_answer(frames=[]), pins={"pictures": [], "pins": []})["screen"]
    assert "Pin this frame" in text(out) and "Pinned frames of this cut" not in text(out)


def test_a_pinned_frame_whose_file_is_still_syncing_says_it_is_on_its_way_and_draws_no_image():
    away = [dict(p, here=False) for p in PICTURES]
    out = screen(pinned_cut(), pins={"pictures": away, "pins": PINS})["screen"]
    assert out.count("On its way from another laptop") == 2 and 'data-pl="' not in out
    here = [dict(p, here=True) for p in PICTURES]
    ok = screen(pinned_cut(), pins={"pictures": here, "pins": PINS})["screen"]
    assert "On its way" not in text(ok) and 'data-pl="' + PIC + '"' in ok
