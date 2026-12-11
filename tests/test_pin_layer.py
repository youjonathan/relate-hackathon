"""The pin layer (src/gatekeeper/app/pin-layer.js, `App.pins`), run in node against a small made-up page: the marks as
fractions of the picture, a click that makes a point, a drag that makes a box, the numbering, and the helpers (`url`,
`imageFrom`, `upload`, `drawCopy`). The Pins screen is tested in tests/test_screen_pins.py."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"
HASH = "c" * 64

DRIVER = r"""
const fs = require('fs'), vm = require('vm');
const code = fs.readFileSync(process.argv[2], 'utf8');
const cases = JSON.parse(process.argv[3]);
const winL = {};
function makeEl() {
  const e = { className: '', style: {}, _html: '', listeners: {}, kids: {}, sets: 0, left: 100, top: 50, width: 400, height: 200,
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
    removeEventListener(t, f) { e.listeners[t] = (e.listeners[t] || []).filter((g) => g !== f); },
    getBoundingClientRect() { return { left: e.left, top: e.top, width: e.width, height: e.height }; },
    querySelector(sel) { return e.kids[sel] || null; } };
  Object.defineProperty(e, 'innerHTML', { get() { return e._html; }, set(v) {
    e._html = v; e.sets += 1; e.kids = {};
    if (v) { e.kids['.pl2-marks'] = { innerHTML: '', sets: 0 }; e.kids['.pl2-rubber'] = { style: {} }; }
  } });
  return e;
}
const win = { addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); }, removeEventListener(t, f) { winL[t] = (winL[t] || []).filter((g) => g !== f); } };
const posts = [];
const ctx = { window: win, document: {}, Promise, JSON, Math, Number, String, Array, Object, isFinite, RegExp, Error,
  fetch(url, o) { posts.push({ url, type: o.headers['Content-Type'], body: o.body }); const a = ctx.answer;
    return Promise.resolve({ ok: a.status < 400, status: a.status, text: () => Promise.resolve(JSON.stringify(a.body)) }); } };
ctx.window.App = {};
vm.createContext(ctx);
vm.runInContext(code, ctx);
const pins = ctx.window.App.pins;
const target = (attrs) => ({ closest: (sel) => (attrs && sel === '[data-pin]' ? { getAttribute: () => attrs['data-pin'] } : null) });
function fire(el, type, o) { (el.listeners[type] || []).slice().forEach((f) => f(Object.assign({ target: target(null), button: 0, preventDefault() {} }, o))); }
function fireWin(type, o) { (winL[type] || []).slice().forEach((f) => f(Object.assign({ preventDefault() {} }, o))); }
(async () => {
  const out = {};
  const picture = { hash: 'c'.repeat(64), ext: 'png', width: 800, height: 600 };
  // the marks
  {
    const el = makeEl(); const seen = [];
    const l = pins.layer(el, { picture, pins: [
      { id: 'p1', n: 1, x: 0.4213, y: 0.5, w: 0, h: 0, words: 'Point', state: 'open' },
      { id: 'p2', n: 2, x: 0.1, y: 0.2, w: 0.3, h: 0.25, words: 'Box', state: 'done' },
      { id: 'p3', n: 3, x: 0, y: 1, w: 0, h: 0, words: 'Edge', state: 'wont' },
      { id: 'p4', n: 4, x: 1, y: 1, w: 0, h: 0, words: 'Heard', state: 'heard' }], selected: 'p2', onSelect: (id) => seen.push(id) });
    out.html = el.kids['.pl2-marks'].innerHTML; out.shell = el._html; out.cls = el.className;
    fire(el, 'click', { target: target({ 'data-pin': 'p1' }) });
    fire(el, 'click', { target: target(null) });
    out.selected = seen;
    l.update({ picture, pins: [{ id: 'p1', n: 1, x: 0.5, y: 0.5, w: 0, h: 0, words: 'Moved', state: 'open' }], selected: 'p1' });
    out.after = el.kids['.pl2-marks'].innerHTML; out.sets = el.sets;
    l.update({ picture, pins: [{ id: 'p1', n: 1, x: 0.5, y: 0.5, w: 0, h: 0, words: 'Moved', state: 'open' }], selected: 'p1' });
    out.sets2 = el.sets;
    out.evil = null;
    l.update({ picture, pins: [{ id: '"><b>', n: 1, x: 0.5, y: 0.5, w: 0, h: 0, words: '"><img src=x>', state: 'open' }] });
    out.evil = el.kids['.pl2-marks'].innerHTML;
    l.destroy();
    out.destroyed = [el._html, Object.keys(el.listeners).map((k) => el.listeners[k].length).join(',')];
  }
  // a row's small picture: its own pin marked, the others faint; a box at the very top puts its tag below the corner
  {
    const el = makeEl();
    pins.layer(el, { picture, faint: true, selected: 'p1', pins: [
      { id: 'p1', n: 1, x: 0.4, y: 0.5, w: 0, h: 0, words: '', state: 'open' },
      { id: 'p2', n: 2, x: 0.1, y: 0.02, w: 0.3, h: 0.25, words: '', state: 'open' }] });
    out.faint = el.kids['.pl2-marks'].innerHTML;
  }
  // a press and a release
  function gesture(mode, from, to, extra) {
    const el = makeEl(); const added = [];
    const l = pins.layer(el, { picture, pins: [], mode, onAdd: (b) => added.push(b) });
    fire(el, 'pointerdown', Object.assign({ clientX: from[0], clientY: from[1] }, extra || {}));
    const during = (winL.pointermove || []).length + ',' + (winL.pointerup || []).length;
    if (to.length > 2) fireWin('pointermove', { clientX: to[0], clientY: to[1] });
    fireWin('pointerup', { clientX: to[0], clientY: to[1] });
    const rubber = el.kids['.pl2-rubber'].style.display;
    const after = (winL.pointermove || []).length + ',' + (winL.pointerup || []).length;
    l.destroy();
    return { added, during, after, rubber };
  }
  out.point = gesture('add', [200, 100], [200, 100]);
  out.wobble = gesture('add', [200, 100], [203, 102]);
  out.box = gesture('add', [100, 50], [300, 150]);
  out.boxBack = gesture('add', [300, 150], [100, 50]);
  out.boxClamp = gesture('add', [400, 100], [900, 400]);
  out.view = gesture('view', [200, 100], [300, 150]);
  out.right = gesture('add', [200, 100], [200, 100], { button: 2 });
  out.onMark = gesture('add', [200, 100], [200, 100], { target: target({ 'data-pin': 'p1' }) });
  // the helpers
  out.url = [pins.url(picture), pins.url({ hash: 'x', ext: 'png' }), pins.url({ hash: 'c'.repeat(64), ext: 'gif' }), pins.url(null)];
  const png = { type: 'image/png' }, txt = { type: 'text/plain' }, jpg = { type: 'image/jpeg' };
  const item = (f) => ({ kind: 'file', type: f.type, getAsFile: () => f });
  out.from = [
    pins.imageFrom({ clipboardData: { items: [{ kind: 'string', type: 'text/plain' }, item(png)] } }) === png,
    pins.imageFrom({ clipboardData: { items: [item(txt)] } }),
    pins.imageFrom({ dataTransfer: { files: [txt, jpg] } }) === jpg,
    pins.imageFrom({ dataTransfer: { files: [{ type: 'image/gif' }] } }),
    pins.imageFrom({}), pins.imageFrom(null)];
  ctx.answer = { status: 200, body: { hash: 'c'.repeat(64), ext: 'png', width: 5, height: 6 } };
  out.up = await pins.upload(png);
  ctx.answer = { status: 413, body: { ok: false, reason: 'that picture is too big' } };
  out.upErr = await pins.upload(png).then(() => 'resolved', (e) => e.message);
  ctx.answer = { status: 500, body: null };
  out.upErr2 = await pins.upload(png).then(() => 'resolved', (e) => e.message);
  out.posts = posts.map((p) => [p.url, p.type, p.body === png]);
  out.copy = await pins.drawCopy(picture, [{ id: 'p1', n: 1, x: 0.5, y: 0.5, w: 0, h: 0, state: 'open' }]);
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here")
    d = tmp_path_factory.mktemp("layer")
    f = d / "driver.js"
    f.write_text(DRIVER, encoding="utf-8")
    run = subprocess.run([node, str(f), str(APP / "pin-layer.js"), "[]"], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_marks_sit_at_fractions_of_the_picture(out):
    h = out["html"]
    assert 'left:42.13%;top:50%"' in h                                   # a point, at its fractions
    assert 'left:10%;top:20%;width:30%;height:25%' in h                  # a box, with its size
    assert 'left:0%;top:100%' in h and 'left:100%;top:100%' in h        # the corners hold
    assert re.search(r'class="pl2-mark pl2-pt pl2-s-open"[^>]*data-pin="p1"', h)
    assert re.search(r'class="pl2-mark pl2-box pl2-s-done pl2-sel"[^>]*data-pin="p2"', h)
    assert "pl2-s-wont" in h and "pl2-s-heard" in h
    assert 'src="/api/pictures/' + HASH + '.png"' in out["shell"]
    assert "pl2-wrap" in out["cls"] and "pl2-add" not in out["cls"]


def test_each_mark_carries_its_number_and_its_words(out):
    h = out["html"]
    for n in "1234":
        assert f'<span class="pl2-n">{n}</span>' in h
    assert h.index('data-pin="p1"') < h.index('data-pin="p2"') < h.index('data-pin="p3"') < h.index('data-pin="p4"')
    assert 'title="Box"' in h


def test_pressing_a_mark_selects_it_and_a_press_elsewhere_does_not(out):
    assert out["selected"] == ["p1"]


def test_update_redraws_only_what_changed_and_escapes_text(out):
    assert 'left:50%;top:50%' in out["after"] and "pl2-sel" in out["after"] and "p2" not in out["after"]
    assert out["sets2"] == out["sets"]   # the same options draw nothing again
    assert "<b>" not in out["evil"] and "<img" not in out["evil"] and "&quot;&gt;&lt;img" in out["evil"]


def test_destroy_clears_the_picture_and_the_listeners(out):
    assert out["destroyed"][0] == ""
    assert set(out["destroyed"][1].split(",")) == {"0"}


def test_a_click_makes_a_point_in_fractions(out):
    assert out["point"]["added"] == [{"x": 0.25, "y": 0.25, "w": 0, "h": 0}]
    assert out["point"]["during"] == "1,1" and out["point"]["after"] == "0,0"   # listens on the window only during the press
    assert out["wobble"]["added"] == [{"x": 0.25, "y": 0.25, "w": 0, "h": 0}]   # a few pixels is still a click


def test_a_drag_makes_a_box_whichever_way_it_goes(out):
    assert out["box"]["added"] == [{"x": 0, "y": 0, "w": 0.5, "h": 0.5}]
    assert out["boxBack"]["added"] == out["box"]["added"]
    assert out["box"]["rubber"] == "none"
    assert out["boxClamp"]["added"] == [{"x": 0.75, "y": 0.25, "w": 0.25, "h": 0.75}]   # held inside the picture


def test_only_add_mode_primary_button_and_empty_spots_make_pins(out):
    assert out["view"]["added"] == []
    assert out["right"]["added"] == []
    assert out["onMark"]["added"] == []


def test_url_is_the_pictures_file_or_empty(out):
    assert out["url"] == [f"/api/pictures/{HASH}.png", "", "", ""]


def test_image_from_takes_the_first_png_or_jpeg_of_a_paste_or_drop(out):
    assert out["from"] == [True, None, True, None, None, None]


def test_upload_sends_the_raw_blob_and_rejects_with_the_servers_reason(out):
    assert out["up"] == {"hash": HASH, "ext": "png", "width": 5, "height": 6}
    assert out["upErr"] == "that picture is too big"
    assert out["upErr2"] == "The server answered 500."
    assert out["posts"][0] == ["/api/pictures", "image/png", True]


def test_draw_copy_answers_null_without_a_canvas(out):
    assert out["copy"] is None


def test_a_faint_layer_draws_the_selected_mark_plain_and_the_rest_pale(out):
    h = out["faint"]
    assert re.search(r'class="pl2-mark pl2-pt pl2-s-open pl2-sel"[^>]*data-pin="p1"', h)
    assert re.search(r'class="pl2-mark pl2-box pl2-s-open pl2-faint pl2-tag-low"[^>]*data-pin="p2"', h)
    assert "pl2-faint" not in out["html"]   # a layer that is not faint never fades a mark


def test_a_box_is_an_outline_with_its_tag_outside_and_nothing_tinted_inside():
    css = (APP / "pin-layer.css").read_text(encoding="utf-8")
    box = re.search(r"\.pl2-box\{([^}]*)\}", css).group(1)
    assert "background:none" in box
    assert "bottom:100%" in re.search(r"\.pl2-box \.pl2-n\{([^}]*)\}", css).group(1)
    assert "rgba" not in re.search(r"\.pl2-rubber\{([^}]*)\}", css).group(1)
