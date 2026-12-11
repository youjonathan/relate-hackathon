"""The Design screen's large view of one version (src/gatekeeper/app/design-zoom.js with screen-design.js, #/design), run in node
through tests/js/app_harness.cjs with stand-in answers. A stage tile (or Enter or Space on it) opens the version large in the kit's
phone; Previous and Next step round the ends; "Back to all versions", Escape and the backdrop close it; "Use this" is the stage's
own button, so the compare view's listener posts it; a safe `try` shows a live, sandboxed page and anything else the picture."""
import json

from test_compare_view import EVIL, PICK_URL, ROUND, compare, item, text
from test_pageserver import run_app
from test_screen_design import ON, SCREEN_DEF, design, pins_answer, press, rnd, staged

FILES = ("pin-layer.js", "compare-view.js", "design-zoom.js", "screen-design.js")
SANDBOX = "allow-scripts allow-forms allow-same-origin"


def run_zoom(steps=(), pins=None, des=None, extra=None):
    answers = {"/api/switches": ON, "/api/pins": pins or pins_answer(), "/api/design": des or design()}
    answers.update(extra or {})
    return run_app({"defaults": False, "hash": "#/design", "answers": answers, "steps": list(steps)}, *FILES)


def tile(n):
    return {"click": {"attrs": {"class": "cv-tile cv-item cv-open", "data-cv-n": str(n)}, "tag": "DIV"}}


def key(k, tag="DIV", attrs=None, **mods):
    return {"keydown": {"key": k, "tag": tag, "attrs": attrs or {}, **mods}}


def tile_key(k, n=2):
    return key(k, attrs={"class": "cv-tile cv-item cv-open", "data-cv-n": str(n)})


def click_dz(what):
    return {"click": {"attrs": {"data-dz": what}, "tag": "BUTTON"}}


def zoom_state(out):
    return out["values"][-1]


STATE = {"eval": f"{SCREEN_DEF}.state().zoom"}


def shown(out):
    s = out["screen"]
    return s[s.index('class="dz-zoom"'):] if 'class="dz-zoom"' in s else ""


def open_at(n, **kw):
    return run_zoom([tile(n), STATE], **staged(**kw))


def test_a_click_on_a_stage_tile_opens_the_version_large_in_the_kit_phone():
    out = open_at(3)
    z = shown(out)
    assert zoom_state(out) == 3 and 'role="dialog" aria-modal="true" aria-label="Version 3: Version 3 title" data-dz-zoom-n="3"' in z
    assert 'class="dz-zoom-back"' in z and '<div class="dz-zoom-title">Version 3 title</div>' in z and "Version 3" in text(z)
    assert '<div class="dz-zoom-phone" data-dz-phone>' in z and out["screen"].count("data-dz-phone") == 6   # the five on the stage and this one
    assert '<img class="dz-zoom-img" alt="" draggable="false" src="/api/pictures/3' + "a" * 63 + '.png">' in z and "<iframe" not in z
    assert 'class="dz-stage"' in out["screen"] and out["screen"].index("dz-stage") < out["screen"].index("dz-zoom")   # the stage stays under it
    assert "3 of 4" in text(z) and "Back to all versions" in text(z)
    assert "emma-claude’s pick" not in text(z)   # version 2 is the advised one
    assert "emma-claude’s pick" in text(shown(open_at(2)))


def test_the_stage_tiles_are_buttons_only_on_the_stage():
    s = run_zoom(**staged())["screen"]
    for n in (1, 2, 3, 4):
        assert f'data-cv-n="{n}" tabindex="0" role="button" aria-label="Look closer at version {n}: Version {n} title"' in s
    assert s.count('tabindex="0" role="button"') == 4 and "cv-now" in s
    evil = run_zoom(**staged(items=[item(1, title=EVIL), item(2)]))["screen"]
    assert "<img src=x" not in evil and "&lt;img src=x" in evil
    for opts in ("{}", "{compact: true}"):
        out = run_app({"defaults": False, "hash": "", "answers": {}, "steps": [{"eval": f"App.compare.html({json.dumps(compare())}, {opts})"}]}, "compare-view.js")
        assert "tabindex" not in out["values"][-1] and 'role="button"' not in out["values"][-1]


def test_enter_and_space_on_a_focused_tile_open_it_but_a_button_or_fold_inside_does_not():
    for k in ("Enter", " "):
        out = run_zoom([tile_key(k, 4), STATE], **staged())
        assert zoom_state(out) == 4 and 'data-dz-zoom-n="4"' in out["screen"], k
    out = run_zoom([key("a", attrs={"class": "cv-tile cv-item", "data-cv-n": "2"}), STATE], **staged())
    assert zoom_state(out) is None and "dz-zoom" not in out["screen"]
    use = {"click": {"attrs": {"class": "btn sm pri cv-pick", "data-cv-pick": "2"}, "tag": "BUTTON"}}
    for target in ({"attrs": {"class": "cv-files"}, "tag": "SUMMARY"}, {"attrs": {"class": "cv-note"}, "tag": "A"}, use["click"]):
        out = run_zoom([{"click": target}, STATE], **staged())
        assert zoom_state(out) is None, target
    btn = run_zoom([key("Enter", tag="BUTTON", attrs={"class": "cv-pick"}), STATE], **staged())
    assert zoom_state(btn) is None


def test_previous_and_next_and_the_arrow_keys_step_round_the_ends():
    out = run_zoom([tile(4), click_dz("zoom-next"), STATE], **staged())
    assert zoom_state(out) == 1 and "1 of 4" in text(shown(out)) and 'data-dz-zoom-n="1"' in out["screen"]
    out = run_zoom([tile(1), click_dz("zoom-prev"), STATE], **staged())
    assert zoom_state(out) == 4 and "4 of 4" in text(shown(out))
    out = run_zoom([tile(2), key("ArrowRight"), key("ArrowRight"), key("ArrowLeft"), STATE], **staged())
    assert zoom_state(out) == 3 and "3 of 4" in text(shown(out))
    z = shown(open_at(2))
    assert '<button type="button" class="btn sm" data-dz="zoom-prev" aria-label="Previous version">Previous</button>' in z
    assert '<button type="button" class="btn sm" data-dz="zoom-next" aria-label="Next version">Next</button>' in z and "2 of 4" in text(z)
    for tag in ("TEXTAREA", "INPUT", "IFRAME"):   # a text field or the live page keeps its arrow keys
        assert zoom_state(run_zoom([tile(2), key("ArrowRight", tag=tag), STATE], **staged())) == 2, tag
    one = run_zoom([tile(1), STATE], **staged(items=[item(1)]))
    assert 'data-dz="zoom-next" aria-label="Next version" disabled' in one["screen"]


def test_back_escape_and_the_backdrop_close_it():
    for how in (click_dz("zoom-close"), key("Escape"), key("Escape", tag="BODY"),
                {"click": {"attrs": {"class": "dz-zoom-back", "data-dz": "zoom-close"}, "tag": "DIV"}}):
        out = run_zoom([tile(3), how, STATE], **staged())
        assert zoom_state(out) is None and "dz-zoom" not in out["screen"] and "dz-stage" in out["screen"], how
    assert 'data-dz="zoom-close">Back to all versions</button>' in shown(open_at(1))
    # Escape does nothing while it is closed
    assert "dz-zoom" not in run_zoom([key("Escape")], **staged())["screen"]


def draw_into_recorder(before):
    """Run `before` (JS, with d = the screen def), then draw the screen into a fake panel and list what got focus."""
    expr = ("(function () { var d = App.screenDef('design'), rec = [], real = App.redraw;"
            " function mk(q) { return {focus: function () { rec.push(q); }, disabled: false, querySelector: mk2, hasAttribute: function () { return false; }}; }"
            " function mk2(q) { return mk(q); }"
            " var fake = {_html: '', addEventListener: function () {}, querySelector: mk2};"
            " App.redraw = function () {}; " + before + "; App.redraw = real;"
            " d.draw(fake, {ver: {id: d.state().verId}}); return rec; })()")
    return expr


def test_focus_goes_to_back_on_open_and_returns_to_the_tile_on_close():
    opened = run_zoom([{"eval": draw_into_recorder("d.zoom(3)")}], **staged())
    assert opened["values"][-1] == ['button[data-dz="zoom-close"]']   # the button, and nothing else, takes focus
    closed = run_zoom([{"eval": draw_into_recorder("d.zoom(3); d.zoom(null)")}], **staged())
    assert closed["values"][-1][-1] == '.cv-item[data-cv-n="3"]'
    stepped = run_zoom([{"eval": draw_into_recorder("d.zoom(3)")}, {"eval": draw_into_recorder("")}], **staged())
    assert stepped["values"][-1] == ['button[data-dz="zoom-close"]']   # a redraw while open puts focus back inside the view


def draw_with_focus_outside(inside):
    """Draw the open view into a fake panel while document.activeElement is `inside` the view or not; list what got focus."""
    expr = ("(function () { var d = App.screenDef('design'), rec = [], real = App.redraw, out = {nodeType: 1};"
            " function mk(q) { return {focus: function () { rec.push(q); }, disabled: false, querySelector: mk, hasAttribute: function () { return false; },"
            " contains: function (x) { return " + ("true" if inside else "false") + "; }}; }"
            " var fake = {_html: '', addEventListener: function () {}, querySelector: mk};"
            " document.activeElement = out; App.redraw = function () {}; d.zoom(3); App.redraw = real;"
            " d.draw(fake, {ver: {id: d.state().verId}}); return rec; })()")
    return expr


def test_when_the_button_did_not_take_focus_the_view_itself_does():
    kept = run_zoom([{"eval": draw_with_focus_outside(True)}], **staged())
    assert kept["values"][-1] == ['button[data-dz="zoom-close"]']
    lost = run_zoom([{"eval": draw_with_focus_outside(False)}], **staged())
    assert lost["values"][-1] == ['button[data-dz="zoom-close"]', ".dz-zoom"]   # the page kept focus on the body: the view (tabindex -1) takes it


def test_the_view_root_can_hold_focus_and_the_keys_reach_it_from_the_body():
    assert 'class="dz-zoom" tabindex="-1" role="dialog"' in shown(open_at(2))
    for tag in ("DIV", "BODY", "IMG"):   # after a click on the picture, the title or the side text
        out = run_zoom([tile(2), key("ArrowRight", tag=tag), STATE], **staged())
        assert zoom_state(out) == 3, tag
        out = run_zoom([tile(2), key("Escape", tag=tag), STATE], **staged())
        assert zoom_state(out) is None, tag
    # the document listener is on while the view is open and off once it is closed or the screen is left
    on = run_zoom([tile(2), {"eval": f"{SCREEN_DEF}.state().docOn"}], **staged())
    assert on["values"][-1] is True
    off = run_zoom([tile(2), key("Escape"), {"eval": f"{SCREEN_DEF}.state().docOn"}], **staged())
    assert off["values"][-1] is False
    never = run_zoom([{"eval": f"{SCREEN_DEF}.state().docOn"}], **staged())
    assert never["values"][-1] is False


def test_tab_and_shift_tab_stay_inside_the_view():
    out = run_zoom([{"eval": """(function () {
      var f = function (n) { return {n: n, focus: function () { this.hit = true; }}; }, a = f('a'), b = f('b'), c = f('c'), out = [];
      var root = {querySelectorAll: function () { return [a, b, c]; }, contains: function (x) { return x === a || x === b || x === c; }};
      function ev(shift) { return {key: 'Tab', shiftKey: shift, preventDefault: function () { this.p = true; }}; }
      var e1 = ev(false), e2 = ev(true), e3 = ev(false), e4 = ev(false), e5 = ev(true);
      out.push([App.designZoom.trapTab(e1, root, c), e1.p, c.hit, a.hit]);   // Tab on the last goes to the first
      a.hit = c.hit = false;
      out.push([App.designZoom.trapTab(e2, root, a), e2.p, c.hit]);   // Shift+Tab on the first goes to the last
      a.hit = c.hit = false;
      out.push([App.designZoom.trapTab(e3, root, b), !!e3.p]);   // inside, the browser moves focus
      out.push([App.designZoom.trapTab(e4, root, {n: 'outside'}), e4.p, a.hit]);   // outside comes in at the first
      b.hit = false;
      out.push([App.designZoom.trapTab(e5, root, null), e5.p, c.hit]);
      c.hit = false; a.hit = false;
      var e6 = ev(true), e7 = ev(false);
      out.push([App.designZoom.trapTab(e6, root, root), e6.p, c.hit]);   // the view's own focus: Shift+Tab goes to the last, not out of the view
      out.push([App.designZoom.trapTab(e7, root, root), e7.p, a.hit]);
      return out; })()"""}], **staged())
    v = out["values"][-1]
    assert v[0] == [True, True, None, True] and v[1] == [True, True, True] and v[2] == [False, False]
    assert v[3] == [True, True, True] and v[4] == [True, True, True]
    assert v[5] == [True, True, True] and v[6] == [True, True, True]
    # the screen hands the Tab key to it while the view is open: here the trap is called with the page's focus (none) and moves it in
    seen = run_zoom([tile(2), {"eval": "(function () { window.__tab = []; var real = App.designZoom.trapTab;"
                                       " App.designZoom.trapTab = function (e, r, a) { window.__tab.push(e.key + ':' + (r ? 'root' : 'none')); return real(e, r, a); }; })()"},
                     key("Tab"), {"eval": "window.__tab"}], **staged())
    assert seen["values"][-1] and all(t.startswith("Tab:") for t in seen["values"][-1])   # the Tab key reached the trap


def test_use_this_in_the_large_view_is_the_stages_own_button_and_a_pick_closes_the_view():
    z = shown(open_at(2))
    use = f'<button type="button" class="btn sm pri cv-pick" data-cv-pick="2" data-cv-id="{ROUND}" data-cv-url="{PICK_URL}">Use this</button>'
    assert use in z and use in run_zoom(**staged())["screen"].split('class="dz-zoom"')[0]   # the very same markup as the stage's
    assert f'<div class="dz-zoom-use" data-cv="{ROUND}">' in z
    picked = compare(items=[item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")],
                     pick={"n": 2, "words": "", "by": "emma", "at": "x"}, can_pick=True)
    kw = staged()
    kw["extra"] = {f"/api/design/{ROUND}": [{"round": rnd("ready"), "compare": compare()}, {"round": rnd("picked"), "compare": picked}],
                   PICK_URL: {"pick": "designpick-x", "message": "m1"}, "/api/design": [design([rnd("ready")]), design([rnd("picked")])]}
    kw.pop("des")
    click = {"click": {"attrs": {"data-cv-pick": "2", "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    out = run_zoom([tile(2), click, STATE], **kw)
    assert [json.loads(p["body"]) for p in out["posted"] if p["path"] == PICK_URL] == [{"n": 2}]
    assert zoom_state(out) is None and "dz-zoom" not in out["screen"] and "cv-picked" in out["screen"]
    # once a pick is made the view has no "Use this", only the mark
    done = run_zoom([tile(2)], **dict(staged("picked"), extra={f"/api/design/{ROUND}": {"round": rnd("picked"), "compare": picked}}))
    assert "Picked" in text(shown(done)) and "dz-zoom-use" not in done["screen"]


def test_a_refusal_shows_in_the_view_and_the_button_is_off_while_it_waits():
    click = {"click": {"attrs": {"data-cv-pick": "2", "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    kw = staged()
    kw["extra"] = {**kw["extra"], PICK_URL: {"$status": 409, "$body": {"reason": "Somebody else picked first."}}}
    out = run_zoom([tile(2), click, STATE], **kw)
    z = shown(out)
    assert zoom_state(out) == 2 and "Somebody else picked first." in text(z) and 'class="dz-zoom-err' in z


def test_a_safe_try_address_shows_a_live_sandboxed_page_and_anything_else_the_picture():
    items = [item(1, **{"try": "/some/page"}), item(2, **{"try": "javascript:alert(1)"}), item(3, **{"try": "https://example.org/x?a=1&b=2"}), item(4, url="")]
    kw = staged(items=items)
    one = shown(run_zoom([tile(1)], **kw))
    assert f'<iframe class="dz-zoom-live" sandbox="{SANDBOX}" referrerpolicy="no-referrer" title=' in one and 'src="/some/page"></iframe>' in one
    assert "dz-zoom-img" not in one
    two = shown(run_zoom([tile(2)], **kw))
    assert "<iframe" not in two and "javascript:" not in two and 'class="dz-zoom-img"' in two
    three = shown(run_zoom([tile(3)], **kw))
    assert 'src="https://example.org/x?a=1&amp;b=2"' in three
    four = shown(run_zoom([tile(4)], **kw))
    assert "No picture was taken." in text(four) and "<img" not in four and "<iframe" not in four
    assert run_app({"defaults": False, "hash": "", "answers": {}, "steps": [{"eval": "App.designZoom.SANDBOX"}]}, "design-zoom.js")["values"][-1] == SANDBOX


def test_the_view_is_cleared_when_the_stage_goes_away_and_not_kept_by_a_new_screen():
    out = run_zoom([tile(2), {"eval": f"{SCREEN_DEF}.zoom(9)"}, STATE], **staged())
    assert zoom_state(out) == 2   # a version that is not there opens nothing
    gone = run_zoom([tile(2), press("back"), STATE], **staged())   # the round leaves the stage while the view is open
    assert zoom_state(gone) is None and "dz-zoom" not in gone["screen"] and 'class="dz-pic"' in gone["screen"]
    away = run_zoom([tile(2), {"hash": "#/graph"}, {"eval": f"{SCREEN_DEF}.state()"}], **staged())
    assert away["values"][-1] is None
