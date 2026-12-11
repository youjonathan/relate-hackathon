"""Demo's content as a section on the Event screen (the switch tabs_seven), run in node through tests/js/app_harness.cjs with
both screens loaded. The harness page is small: elements found by id only, so the section's own element, the focus and the
scroll are stood in for by STUB (set before the first draw). The section is drawn into the slot `#ev-demo-slot`."""

import json

import pytest

import test_screen_demo as dm
import test_screen_event as ev
from test_pageserver import run_app

SCREENS = ("screen-demo.js", "screen-event.js")

# document.createElement gives the section a kept element (the harness has none); the element reports its html as a detached
# one does (the harness's appendChild reads `html` and `kids`); document.activeElement is set by a step; scrollIntoView is noted
STUB = """
window.scrolls = 0; window.focused = []; window.selected = []; window.sectionMode = %s;
Object.defineProperty(Object.prototype, 'scrollIntoView', { configurable: true, value: function () { window.scrolls++; } });
var field = { getAttribute: function (k) { return k === 'data-f' ? 'deadline' : null; }, selectionStart: 2, selectionEnd: 4,
  focus: function () { window.focused.push('deadline'); document.activeElement = field; }, setSelectionRange: function (a, b) { window.selected.push([a, b]); } };
window.field = field;
var setHtml = App.util.setHtml;   // a page replaced under the focus drops it, as a browser does
App.util.setHtml = function (el, h) { if (el.id === 'scr' && el._html !== h) document.activeElement = null; return setHtml(el, h); };
var made = null;
document.createElement = function () {
  made = { innerHTML: '', _html: '', kids: {}, className: '', get html() { return this.innerHTML; },
    querySelector: function (s) { return s === '[data-f="deadline"]' ? field : null; }, contains: function (n) { return n === field; } };
  return made;
};
if (window.sectionMode) {
  var d = App.screenDef('event'), was = d.draw;
  d.draw = function (el, ctx) { ctx.section = 'demo'; return was(el, ctx); };
}
"""


def stub_file(tmp_path, section=True):
    f = tmp_path / "screen-section-stub.js"
    f.write_text(STUB % ("true" if section else "false"))
    return f


def spec(on=True, steps=(), ans=None):
    s = ev.spec()
    s["answers"]["/api/switches"] = {"tabs_seven": on}
    s["answers"]["/api/demo"] = dm.answer() if ans is None else ans
    s["steps"] = list(steps)
    return s


def go(on=True, steps=(), tmp_path=None, section=True, ans=None):
    extra = [stub_file(tmp_path, section)] if tmp_path else []
    return run_app(spec(on, steps, ans), *SCREENS, *extra)


def slot(o):
    return o["els"].get("ev-demo-slot", "")


def test_on_event_shows_demo_heading_answer_and_steps():
    o = go()
    t = dm.text(slot(o))
    assert 'id="ev-demo-slot"' in o["screen"]
    assert "Can we demo right now?" in t
    assert "Not yet:" in t or "Yes: every step worked." in t
    for st in dm.STEPS:
        assert st["text"] in t
    assert "About this check" in t
    assert "Deadline 2026-12-05T17:00:00Z: 129.3 hours left." in t
    assert "Edit the steps" in t   # on Event the top bar is Event's own, so the editor's button is in the section


def test_on_all_good_answer_reads_yes():
    good = dm.answer(steps=[dm.step(1, "s1", "Paste from the keyboard row", "worked", run=dm.RUN1)])
    assert "Yes: every step worked." in dm.text(slot(go(ans=good)))


def test_demo_actions_work_through_event():
    o = go(steps=[dm.click("step-toggle", id="s2")])
    assert dm.text(slot(go())) != dm.text(slot(o))   # opening a step shows its details
    assert "dm-open" in slot(o) or "History API" in dm.text(slot(o))
    o = go(steps=[dm.click("step-toggle", id="s2"), dm.click("ran", id="s1")])
    assert 'class="dm-run' in slot(o) or "dm-run" in slot(o)
    o = go(steps=[dm.click("edit")])
    assert "ed-review" in slot(o) or "data-dm=\"ed-add\"" in slot(o)


def test_open_step_stays_open_when_event_redraws():
    o = go(steps=[dm.click("step-toggle", id="s2"), ev.click("see-toggle")])
    assert "History API" in dm.text(slot(o))


def test_event_redraw_keeps_the_focused_field(tmp_path):
    steps = [{"eval": "document.activeElement = window.field"}, ev.click("see-toggle"), {"eval": "JSON.stringify([window.focused, window.selected])"}]
    o = go(steps=steps, tmp_path=tmp_path, section=False)
    assert json.loads(o["values"][-1]) == [["deadline"], [[2, 4]]]
    # the section's html is the same kept element's: Event's redraw did not rebuild it
    assert "Can we demo right now?" in dm.text(slot(o))


def test_section_demo_scrolls_once(tmp_path):
    o = go(steps=[ev.click("see-toggle"), ev.click("see-toggle"), {"interval": True}, {"eval": "window.scrolls"}], tmp_path=tmp_path, section=True)
    assert o["values"][-1] == 1


def test_no_section_scroll_when_not_opened_from_demo(tmp_path):
    o = go(steps=[ev.click("see-toggle"), {"eval": "window.scrolls"}], tmp_path=tmp_path, section=False)
    assert o["values"][-1] == 0


def test_one_click_acts_in_one_screen():
    # Event's buttons are data-ev, Demo's data-dm: a Demo click is not Event's, and Event's see-toggle (same name) does not open Demo's fold
    base = go()
    o = go(steps=[dm.click("see-toggle")])
    assert dm.text(slot(o)) != dm.text(slot(base))
    assert dm.text(o["screen"].replace(slot(o), "")) == dm.text(base["screen"].replace(slot(base), ""))
    o = go(steps=[ev.click("see-toggle")])
    assert dm.text(slot(o)) == dm.text(slot(base))


def test_switch_off_event_and_demo_as_today():
    o = go(on=False)
    assert "ev-demo-slot" not in o["screen"] and "Can we demo right now?" not in o["screen"]
    assert "/api/demo" not in o["fetched"]
    plain = run_app(dict(ev.spec(), answers=dict(ev.spec()["answers"], **{"/api/switches": {}})), "screen-event.js")
    assert o["screen"] == plain["screen"]
    d = run_app(dict(dm.spec(), answers=dict(dm.spec()["answers"], **{"/api/switches": {"tabs_seven": False}})), "screen-demo.js")
    assert "Can we demo right now?" in d["screen"]


NO_ONE = "No one is set to confirm changes on this laptop"


def no_signer(on=True, event_=ev.EVENT, **kw):
    s = ev.spec(ev.answer(event_=event_, person=None, **kw), person=None)
    s["answers"]["/api/switches"] = {"tabs_seven": on}
    s["answers"]["/api/demo"] = dm.answer(person=None)
    return s


def test_with_no_signer_the_note_stands_once_on_event_with_the_demo_section():
    o = run_app(no_signer(), *SCREENS)
    assert 'id="ev-demo-slot"' in o["screen"] and "Can we demo right now?" in dm.text(slot(o))
    assert dm.text(o["screen"]).count(NO_ONE) == 1
    assert NO_ONE not in dm.text(slot(o))


def test_with_no_signer_the_section_keeps_its_note_when_event_shows_none():
    o = run_app(no_signer(event_=None), *SCREENS)   # no event yet: Event's empty page has no such note
    assert NO_ONE not in dm.text(o["screen"])   # the section's own element is kept apart from Event's html (the slot), so the note shows there only
    assert dm.text(slot(o)).count(NO_ONE) == 1


def test_with_no_signer_and_the_switch_off_each_screen_keeps_its_note():
    o = run_app(no_signer(on=False), *SCREENS)
    assert dm.text(o["screen"]).count(NO_ONE) == 1 and "ev-demo-slot" not in o["screen"]
    d = run_app(dict(dm.spec(person=None), answers={"/api/demo": dm.answer(person=None), "/api/switches": {"tabs_seven": False}}), "screen-demo.js")
    assert dm.text(d["screen"]).count(NO_ONE) == 1


def marks_spec(on, tmp_path):
    s = ev.spec(ev.answer(steps=[]))
    s["answers"]["/api/switches"] = {"tabs_seven": on}
    s["answers"]["/api/demo"] = dm.answer()
    s["steps"] = [ev.click("marks"), ev.click("mk-demo"), {"interval": True}, {"eval": "window.scrolls"}]
    return run_app(s, *SCREENS, stub_file(tmp_path, section=False))


def test_open_demo_link_in_the_marks_editor_scrolls_to_the_demo_section(tmp_path):
    o = marks_spec(True, tmp_path)
    editor = o["steps"][0]["screen"]
    assert "What answers what" in editor and 'data-ev="mk-demo">Demo steps</span>' in editor and 'data-go="#/demo"' not in editor
    assert "What answers what" not in o["screen"] and "Can we demo right now?" in dm.text(slot(o))   # the editor is closed, the section shows
    assert o["values"][-1] == 1 and o["hash"] == "#/event"


def test_open_demo_link_with_the_switch_off_is_as_before(tmp_path):
    o = marks_spec(False, tmp_path)
    editor = o["steps"][0]["screen"]
    assert 'data-go="#/demo">Open Demo</span>' in editor and "mk-demo" not in editor
    assert "What answers what" in o["screen"] and o["values"][-1] == 0
