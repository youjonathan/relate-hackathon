"""A picture pasted or dropped on the Talk dock (src/gatekeeper/app/talk-dock.js, the switches `talk` and `pins`): it is
uploaded (`App.pins.upload`), recorded (`POST /api/pictures/record`, source `pasted`, no part) and opens `#/pins/<picture
id>`. Run in node through tests/js/app_harness.cjs with a fake `App.pins` (pin-layer.js is another piece) and the page's
own paste, drop and dragover listeners caught as they are added."""
import json

from test_screen_talk_dock import CHAT, DOCK, STUB, TALK, feed, go, posts

CATCH = """
window.__doc = {};
var __add = document.addEventListener;
document.addEventListener = function (t, f) { (window.__doc[t] = window.__doc[t] || []).push(f); return __add.apply(document, arguments); };
"""
FAKE = """
window.__uploaded = []; window.__prevented = 0;
App.pins = {
  imageFrom: function (e) { return e.blob || null; },
  upload: function (b) { window.__uploaded.push(b); return b === 'bad' ? Promise.reject(new Error('That picture is too big.')) : Promise.resolve({ hash: 'ab'.repeat(32), ext: 'png', width: 8, height: 6 }); }
};
window.__fire = function (type, extra) {
  var e = Object.assign({ target: { closest: function () { return {}; } }, preventDefault: function () { window.__prevented++; } }, extra || {});
  (window.__doc[type] || []).forEach(function (f) { f(e); });
};
"""
SWITCHES = {"talk": True, "pins": True}
RECORDED = {"/api/pictures/record": {"picture": "picture-jonathan-0123456789abcdef"}}


def run(tmp_path, steps, switches=SWITCHES, extra=None, fake=FAKE):
    return go(tmp_path, feed(), steps=steps, held=CATCH + fake, extra={"/api/switches": switches, **(extra or {})})


def fire(type, **extra):
    return {"eval": "window.__fire(%s, %s), [window.__prevented, window.__uploaded.length, location.hash]" % (json.dumps(type), json.dumps(extra))}


def test_a_pasted_picture_is_uploaded_recorded_as_pasted_and_opens_the_pins_screen(tmp_path):
    out = run(tmp_path, [fire("paste", blob="shot"), {"eval": "[window.__uploaded, location.hash]"}], extra=RECORDED)
    assert out["steps"][0]["value"][0] == 1   # the paste was ours: the text box is not given the picture
    [(path, body)] = posts(out)
    assert path == "/api/pictures/record" and body == {"hash": "ab" * 32, "ext": "png", "source": "pasted"}   # no part
    assert out["steps"][-1]["value"] == [["shot"], "#/pins/picture-jonathan-0123456789abcdef"]


def test_a_dropped_picture_does_the_same(tmp_path):
    out = run(tmp_path, [fire("drop", blob="shot"), {"eval": "location.hash"}], extra=RECORDED)
    assert out["steps"][-1]["value"] == "#/pins/picture-jonathan-0123456789abcdef"


def test_a_paste_with_no_picture_is_left_alone(tmp_path):
    out = run(tmp_path, [fire("paste")])
    assert out["steps"][0]["value"] == [0, 0, "#/product"] and posts(out) == []


def test_a_paste_outside_the_dock_is_left_alone(tmp_path):
    out = run(tmp_path, [{"eval": "window.__fire('paste', { blob: 'shot', target: { closest: function () { return null; } } }), [window.__prevented, window.__uploaded.length]"}])
    assert out["steps"][0]["value"] == [0, 0] and posts(out) == []


def test_a_dragged_file_may_be_dropped_on_the_dock(tmp_path):
    out = run(tmp_path, [{"eval": "window.__fire('dragover', { dataTransfer: { types: ['Files'] } }), window.__prevented"},
                         {"eval": "window.__fire('dragover', { dataTransfer: { types: ['text/plain'] } }), window.__prevented"}])
    assert [s["value"] for s in out["steps"][:2]] == [1, 1]


def test_with_the_switch_off_nothing_is_taken(tmp_path):
    out = run(tmp_path, [fire("paste", blob="shot")], switches={"talk": True})
    assert out["steps"][0]["value"] == [0, 0, "#/product"] and posts(out) == []


def test_an_upload_that_fails_says_why_in_the_box_and_goes_nowhere(tmp_path):
    out = run(tmp_path, [fire("paste", blob="bad"), {"eval": "location.hash"}])
    assert out["steps"][-1]["value"] == "#/product" and posts(out) == []
    assert "That picture is too big." in out["els"]["td-foot"]


def test_a_refused_record_says_the_servers_reason(tmp_path):
    out = run(tmp_path, [fire("paste", blob="shot"), {"eval": "location.hash"}],
              extra={"/api/pictures/record": {"$status": 409, "$body": {"ok": False, "reason": "This copy cannot keep pictures yet."}}})
    assert out["steps"][-1]["value"] == "#/product" and "This copy cannot keep pictures yet." in out["els"]["td-foot"]


def test_with_no_pin_layer_yet_nothing_is_taken(tmp_path):
    out = run(tmp_path, [{"eval": "window.__fire('paste', { blob: 'shot' }), location.hash"}], fake="window.__fire = function (t, e) { (window.__doc[t] || []).forEach(function (f) { f(Object.assign({ target: { closest: function () { return {}; } }, preventDefault: function () {} }, e)); }); };")
    assert out["steps"][0]["value"] == "#/product" and posts(out) == []
