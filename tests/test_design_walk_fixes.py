"""What a walk through the Design screen (#/design) found, run in node through tests/js/app_harness.cjs: the round-2 box is empty
after a send, the top line says a round is being made, a round that follows a version shows that version's picture, the compare view
keeps its pictures across a redraw (Talk's dock), and the Pins screen's card never collapses while the picture loads."""
import json
from pathlib import Path

from test_compare_view import PICK_URL, ROUND, compare, item
from test_pageserver import run_app
from test_screen_design import FILES, SCREEN_DEF, design, nxt, pic, pin, pins_answer, press, rnd, run, staged, step_pic, text, words
from test_screen_pins import HASH, KEYBOARD, PICTURE
from test_screen_pins_options import ON, VIEW, run as run_pins
from test_screen_pins import LAYER, SCREEN, answer

VER2 = "picture-emma-laptop-0000000000000002"
HASH_V2 = "2" * 64
APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"

FAKE_BOX = """(function () {
  var el = document.getElementById('scr'), orig = el.querySelector;
  window.__ta = { value: '' };
  el.querySelector = function (q) { return /dz-next-t/.test(q) ? window.__ta : orig.call(el, q); };
  return 1;
})()"""


# ---- A: the round-2 box is empty after a send ----
def test_the_round_two_box_is_empty_after_a_successful_send():
    kw = staged()
    typed = {"eval": "window.__ta.value = 'make the keys bigger'"}
    out = run([{"eval": FAKE_BOX}, typed, nxt("make the keys bigger"), press("next"), {"eval": f"[{SCREEN_DEF}.state().next, window.__ta.value]"}],
              pins=kw["pins"], des=kw["des"], extra={**kw["extra"], "/api/pins": [kw["pins"], {**kw["pins"], "pin": "pin-b", "to": []}]})
    assert [p for p in out["posted"] if p["path"] == "/api/pins"], "the send did not go out"
    assert out["values"][-1] == ["", ""]


# ---- B: while a round is being made the top line says so ----
def test_while_a_round_is_made_the_top_line_says_so_and_the_old_hint_is_gone():
    s = run(pins=pins_answer([pin("pin-a", words="ugly", to=["agent-emma"])]), des=design([rnd("waiting")]))["screen"]
    t = text(s)
    assert "Click the spot that should change." not in t and t.count("emma-claude is making 4 versions") == 1
    assert s.index("emma-claude is making 4 versions") < s.index("dz-box") and "dz-working" not in s
    quiet = run()["screen"]
    assert text(quiet).count("Click the spot that should change.") == 1 and "dz-hint-work" not in quiet


# ---- C: a round that follows a version shows that version's picture ----
def round_two(pictures, state="waiting"):
    first = rnd("picked")
    second = rnd(state, picture=VER2, pin_id="pin-b", n=1, rid="designround-2", after="designversion-2", at="2026-12-10T12:00:00Z")
    pins = pins_answer([pin("pin-a", words="ugly", state="done"), pin("pin-b", words="make the keys bigger", picture=VER2, to=["agent-emma"])], pictures=pictures)
    return dict(pins=pins, des=design([second, first]))


def test_a_waiting_round_two_shows_the_version_it_was_pinned_on_with_the_marker_on_it():
    ver = pic(VER2, HASH_V2, source="design-version", at="2026-12-10T11:30:00Z")
    out = run(**round_two([step_pic(), ver]))
    s = out["screen"]
    assert f'data-dz-pic="{VER2}"' in s and f"/api/pictures/{HASH_V2}.png" in s and f"/api/pictures/{HASH}.png" not in s
    assert s.count("dz-marker") == 1 and "emma-claude is making 4 versions" in text(s) and 4000 in out["pending"]


def test_a_round_two_whose_version_picture_is_not_here_yet_keeps_the_product_with_the_marker():
    s = run(**round_two([step_pic()]))["screen"]
    assert f'data-dz-pic="{PICTURE}"' in s and s.count("dz-marker") == 1 and "emma-claude is making 4 versions" in text(s)


def test_a_click_on_the_version_picture_pins_on_it():
    ver = pic(VER2, HASH_V2, source="design-version", at="2026-12-10T11:30:00Z")
    kw = round_two([step_pic(), ver])
    kw["extra"] = {"/api/pins": [kw["pins"], {**kw["pins"], "pin": "pin-c", "to": []}]}
    out = run([{"eval": "clearTimeout = function () {}"}, {"eval": f"{SCREEN_DEF}.onPoint(0.3, 0.3)"}, words("bigger"), press("change")], **kw)   # the harness has no clearTimeout
    sent = [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/pins"]
    assert [b["picture"] for b in sent] == [VER2]


# ---- D: the compare view keeps its pictures across a redraw ----
KEEP = """(function () {
  function mk(id, src) {
    var a = { src: src, cls: 'cv-img', style: 'aspect-ratio:1' };
    return { id: id, parentNode: null, getAttribute: function (n) { return n === 'src' ? a.src : n === 'style' ? a.style : null; },
      setAttribute: function (n, v) { a.style = v; }, removeAttribute: function () { a.style = null; },
      get className() { return a.cls; }, set className(v) { a.cls = v; } };
  }
  var parent = { replaceChild: function (add, gone) { root.imgs[root.imgs.indexOf(gone)] = add; add.parentNode = parent; } };
  var root = { imgs: [mk('old-now', '/p/1.png'), mk('old-v1', '/p/1.png'), mk('old-v2', '/p/2.png')],
    querySelectorAll: function (q) { return q === 'img.cv-img' ? root.imgs.slice() : []; } };
  root.imgs.forEach(function (i) { i.parentNode = parent; });
  var out = {};
  App.compare.keepPics(root, function () {
    root.imgs = [mk('new-now', '/p/1.png'), mk('new-v1', '/p/1.png'), mk('new-v2', '/p/2.png'), mk('new-v3', '/p/3.png')];
    root.imgs.forEach(function (i) { i.parentNode = parent; });
  });
  return root.imgs.map(function (i) { return i.id; });
})()"""


def test_keep_pics_puts_the_pictures_already_drawn_back_in_place_of_the_fresh_ones():
    out = run_app({"hash": "#/", "steps": [{"eval": KEEP}]}, VIEW)
    assert out["values"][-1] == ["old-now", "old-v1", "old-v2", "new-v3"]


def test_talks_chat_redraws_through_keep_pics():
    src = (APP / "talk-chat.js").read_text()
    assert "App.compare.keepPics(el, function () { el.innerHTML = all; })" in src


# ---- E: the pin card on the Pins screen never collapses ----
def test_the_big_picture_holder_has_the_pictures_width_before_it_loads_and_the_stage_a_floor():
    s = run_pins(answer([pin("pin-a")]), files=(LAYER, VIEW, SCREEN))["screen"]
    assert 'id="pn-big" style="width:min(100%,800px)"' in s
    css = (APP / "screen-pins.css").read_text()
    assert ".pn-stage{" in css and "min-width:min(100%,288px)" in css.split(".pn-stage{")[1].split("}")[0]


# ---- the stage after "Use this" ----
def pick_run(compares):
    picked = compare(items=[item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")],
                     pick={"n": 2, "words": "", "by": "emma", "at": "x"}, can_pick=True)
    click = {"click": {"attrs": {"data-cv-pick": "2", "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    kw = staged()
    answers = {"ready": {"round": rnd("ready"), "compare": compare()}, "picked": {"round": rnd("picked"), "compare": picked}}
    extra = {**kw["extra"], f"/api/design/{ROUND}": [answers[c] for c in compares], PICK_URL: {"pick": "designpick-x", "message": "m1"},
             "/api/design": [design([rnd("ready")]), design([rnd("picked")])]}
    return run([click], pins=kw["pins"], des=kw["des"], extra=extra)


def test_after_a_pick_the_stage_marks_the_picked_version_and_dims_the_others():
    s = pick_run(["ready", "picked"])["screen"]
    assert s.count("cv-picked") >= 1 and s.count('class="cv-state cv-state-picked s12">Picked<') == 1 and s.count("cv-state-kept") == 3
    assert "Sent to emma-claude to build" in text(s)


def test_the_stage_does_not_say_sent_while_its_tiles_still_offer_use_this():
    # the round is read as picked before the versions' own answer is: the old tiles must not sit under the "Sent to" line
    s = pick_run(["ready", "ready"])["screen"]
    assert "cv-picked" not in s and "Sent to emma-claude to build" not in text(s)
