"""The Demo screen with the switch `pins` on (docs/pins.md, "The app"), run in node through tests/js/app_harness.cjs with
stand-in answers: a step that has a picture shows it through `App.pins.layer` with its pins and two buttons, "Pin a note"
(a link to `#/pins/<picture id>`) and "Pin this screen" (asks an address, posts `/api/pins/capture`, shows the status until
done). With the switch off the screen asks for nothing new and draws what it drew before."""

import json

import pytest

from test_pageserver import run_app
from test_screen_demo import SCREEN, answer, click, spec, step_rows, text

PIC = {"id": "picture-laptop-aaaa", "hash": "a" * 64, "ext": "png", "url": "/api/pictures/" + "a" * 64 + ".png", "width": 1440,
       "height": 900, "source": "demo-step", "step": "s1", "step_title": "Paste from the keyboard row", "seconds": "", "address": "",
       "parts": [], "at": "2026-11-28T11:30:00Z", "by": "jonathan"}
NEWER = dict(PIC, id="picture-laptop-bbbb", hash="b" * 64, at="2026-11-28T11:40:00Z")
PIN = {"id": "pin-laptop-cccc", "picture": NEWER["id"], "n": 1, "x": 0.25, "y": 0.5, "w": 0, "h": 0, "words": "move this", "state": "open",
       "replies": [], "to": [], "parts": []}
ELSEWHERE = dict(PIN, id="pin-laptop-dddd", picture=PIC["id"], n=2)
PINS = {"switched_on": True, "can_record": True, "why": "", "pictures": [PIC, NEWER], "pins": [PIN, ELSEWHERE], "counts": {}, "parts": [],
        "helpers": [], "people": []}

# a stand-in for App.pins.layer (the real one is tested with its own screen) that records what it was given
LAYER_STUB = """
window.layerCalls = [];
App.pins = Object.assign(App.pins || {}, { layer: function (el, opts) {
  var call = { id: el.id, opts: JSON.parse(JSON.stringify(opts)), updates: 0, destroyed: false };
  window.layerCalls.push(call);
  return { update: function (o) { call.updates++; call.opts = JSON.parse(JSON.stringify(o)); }, destroy: function () { call.destroyed = true; } };
} });
"""


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "pin-layer-stub.js"
    f.write_text(LAYER_STUB, encoding="utf-8")
    return f


def last_value(out):
    return out["steps"][-1]["value"]


def run_calls(stub_file, **kw):
    s = spec(kw.pop("ans", None) or answer(), [click("step-toggle", id="s1"), *kw.pop("steps", ())])
    s["answers"] = {"/api/switches": {"pins": kw.pop("on", True)}, "/api/demo": answer(), "/api/pins": kw.pop("pins", PINS), **kw.pop("extra", {})}
    s["steps"].append({"eval": "window.layerCalls"})
    return run_app(s, stub_file, SCREEN)


def test_a_step_with_a_picture_shows_the_newest_one_with_its_own_pins_and_both_buttons(stub):
    out = run_calls(stub)
    row = [r for r in step_rows(out["screen"]) if 'data-step="s1"' in r][0]
    assert "dm-pn-pic" in row and 'data-go="#/pins/%s"' % NEWER["id"] in row
    assert "Pin a note" in text(row) and "Pin this screen" in text(row)
    made = last_value(out)
    assert len(made) == 1 and made[0]["opts"]["picture"]["id"] == NEWER["id"]
    assert [p["id"] for p in made[0]["opts"]["pins"]] == [PIN["id"]] and made[0]["opts"]["mode"] == "view"


def test_a_step_with_no_picture_offers_only_pin_this_screen(stub):
    out = run_calls(stub, pins=dict(PINS, pictures=[], pins=[]))
    row = [r for r in step_rows(out["screen"]) if 'data-step="s1"' in r][0]
    assert "Pin this screen" in text(row) and "Pin a note" not in text(row) and "dm-pn-pic" not in row
    assert last_value(out) == []


def test_a_closed_step_draws_no_picture(stub):
    s = spec(answer(), [])
    s["answers"] = {"/api/switches": {"pins": True}, "/api/demo": answer(), "/api/pins": PINS}
    s["steps"].append({"eval": "window.layerCalls"})
    out = run_app(s, stub, SCREEN)
    assert "dm-pn" not in out["screen"] and last_value(out) == []


def test_pin_this_screen_asks_an_address_posts_the_capture_and_shows_the_picture_when_done(stub):
    steps = [click("pin-shot", id="s1"),
             {"input": {"attrs": {"data-f": "pinaddr"}, "value": "http://localhost:5173/paste"}},
             click("pin-go"), {"fire": 1000}, {"fire": 1000}, {"eval": "window.layerCalls.length"}]
    extra = {"/api/pins/capture": {"$status": 202, "$body": {"id": "capture-1"}},
             "/api/pins/capture/capture-1": [{"state": "running"}, {"state": "done", "picture": "picture-laptop-eeee"}]}
    out = run_calls(stub, steps=steps, extra=extra)
    assert "Address of the page" in text(out["steps"][1]["screen"])   # right after the button
    assert "Taking the picture" in text(out["steps"][3]["screen"])    # right after "Take the picture"
    posted = [p for p in out["posted"] if p["path"] == "/api/pins/capture"]
    assert len(posted) == 1 and json.loads(posted[0]["body"]) == {"address": "http://localhost:5173/paste", "step": "s1"}
    assert "/api/pins/capture/capture-1" in out["fetched"] and out["fetched"].count("/api/pins") >= 2   # read again once it is done
    assert "Address of the page" not in text(out["screen"]) and "Taking the picture" not in text(out["screen"])


def test_a_failed_capture_shows_the_reason_and_keeps_the_address(stub):
    steps = [click("pin-shot", id="s1"),
             {"input": {"attrs": {"data-f": "pinaddr"}, "value": "http://localhost:1/x"}}, click("pin-go")]
    extra = {"/api/pins/capture": {"$status": 400, "$body": {"ok": False, "reason": "only the address of a page running on this laptop can be pictured"}}}
    out = run_calls(stub, steps=steps, extra=extra)
    shown = text(out["screen"])
    assert "only the address of a page running on this laptop can be pictured" in shown and "http://localhost:1/x" in out["screen"]


def test_an_empty_address_posts_nothing(stub):
    out = run_calls(stub, steps=[click("pin-shot", id="s1"), click("pin-go")])
    assert [p for p in out["posted"] if p["path"] == "/api/pins/capture"] == []
    assert "Type the address of the page first." in text(out["screen"])


def test_with_the_switch_off_the_screen_is_what_it_was_and_asks_for_no_pins(stub, tmp_path):
    off = run_calls(stub, on=False)
    base = run_app(dict(spec(answer(), [click("step-toggle", id="s1")]), answers={"/api/demo": answer()}), SCREEN)
    assert "dm-pn" not in off["screen"] and "Pin" not in text(off["screen"])
    assert off["screen"] == base["screen"]
    assert "/api/pins" not in off["fetched"] and set(off["fetched"]) - set(base["fetched"]) <= {"/api/switches"}
    assert last_value(off) == []


def test_open_pins_on_an_earlier_picture_are_named_under_the_picture_with_a_link_to_it(stub):
    out = run_calls(stub)
    row = [r for r in step_rows(out["screen"]) if 'data-step="s1"' in r][0]
    assert "1 open pin on an earlier picture" in text(row) and 'data-go="#/pins/%s"' % PIC["id"] in row
    done = run_calls(stub, pins=dict(PINS, pins=[PIN, dict(ELSEWHERE, state="done")]))
    assert "earlier picture" not in text(done["screen"])
    two = run_calls(stub, pins=dict(PINS, pins=[PIN, ELSEWHERE, dict(ELSEWHERE, id="pin-laptop-eeee", n=3)]))
    assert "2 open pins on an earlier picture" in text(two["screen"])


def test_a_picture_whose_file_is_still_syncing_says_so_and_draws_no_image(stub):
    away = dict(PINS, pictures=[PIC, dict(NEWER, here=False)])
    out = run_calls(stub, pins=away)
    row = [r for r in step_rows(out["screen"]) if 'data-step="s1"' in r][0]
    assert "On its way from another laptop" in text(row) and "dm-pn-pic" not in row
    assert last_value(out) == []
