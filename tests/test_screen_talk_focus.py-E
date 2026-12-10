"""A redraw of the docked chat keeps the box the person is typing in (src/gatekeeper/app/talk-chat.js, and talk-dock.js's scroll),
run in node through tests/js/app_harness.cjs. The harness's page has no real boxes, so the test gives the chat an element that
parses its own HTML into fake text boxes (with focus, a caret and a selection) and sets `document.activeElement`: the box the
person is in must be the one in focus after the feed changes, with the same words, caret and scroll."""
import json

from test_talk_chat_screen import feed, msg, reply_btn
from test_pageserver import run_app

CHAT = "talk-chat.js"

FAKE = r"""
window.__make = function () {
  var el = { listeners: {}, scrollTop: 0, scrollHeight: 900, clientHeight: 400, boxes: [], _html: '',
    addEventListener: function (t, f) { (el.listeners[t] = el.listeners[t] || []).push(f); },
    querySelector: function () { return null; },
    querySelectorAll: function () { return el.boxes; } };
  Object.defineProperty(el, 'innerHTML', { get: function () { return el._html; }, set: function (v) {
    el._html = v; el.boxes = []; var re = /<textarea[^>]*data-tc-edit="([^"]*)"[^>]*>([^<]*)<\/textarea>/g, m;
    while ((m = re.exec(v))) (function (key, text) {
      var b = { attrs: { 'data-tc-edit': key }, value: text, selectionStart: text.length, selectionEnd: text.length, focused: false,
        getAttribute: function (n) { return n in b.attrs ? b.attrs[n] : null; },
        focus: function () { b.focused = true; document.activeElement = b; },
        setSelectionRange: function (a, z) { b.selectionStart = a; b.selectionEnd = z; },
        closest: function () { return b; } };
      el.boxes.push(b);
    })(m[1], m[2].replace(/&lt;/g, '<').replace(/&amp;/g, '&'));
  } });
  return el;
};
window.__el = window.__make(); window.__swallow = function () { return new Promise(function () {}); };
"""


def spec_feed(*extra):
    box = msg("h", "Matthew's laptop can take Groundwork. Hand it over?", buttons=[reply_btn("go", "Hand it over")],
              edit={"label": "Brief for the helper", "text": "Write the setup steps.", "max": 2000})
    return feed(box, *extra)


def run(*steps):
    spec = {"defaults": False, "hash": "", "steps": [{"eval": FAKE}, *steps]}
    out = run_app(spec, CHAT)
    return [s.get("value") for s in out["steps"][1:]]


def draw_js(f):
    return "App.talkChat(window.__el, 'team', %s, window.__swallow); 1" % json.dumps(f)


STATE = ("(function () { var b = window.__el.boxes[0], a = document.activeElement; return { focused: !!a && a === b, "
         "count: window.__el.boxes.length, value: b && b.value, s0: b && b.selectionStart, s1: b && b.selectionEnd, "
         "top: window.__el.scrollTop }; })()")


def type_and_place(words, s0, s1):   # the person types, then puts the caret (or a selection) in the middle
    return ("(function () { var b = window.__el.boxes[0]; document.activeElement = b; b.value = %s; "
            "window.__el.listeners.input[0]({ target: b }); b.selectionStart = %d; b.selectionEnd = %d; "
            "window.__el.scrollTop = 120; return 1; })()" % (json.dumps(words), s0, s1))


def test_a_changed_feed_keeps_the_box_the_person_is_typing_in_with_its_words_caret_and_scroll():
    new = msg("n", "A new line arrived.")
    got = run({"eval": draw_js(spec_feed())}, {"eval": type_and_place("Write the setup steps, then run them.", 10, 10)},
              {"eval": draw_js(spec_feed(new))}, {"eval": STATE})
    assert got[3] == {"focused": True, "count": 1, "value": "Write the setup steps, then run them.", "s0": 10, "s1": 10, "top": 120}


def test_a_selection_is_kept_too_and_a_box_nobody_is_in_redraws_freely():
    new = msg("n", "A new line arrived.")
    got = run({"eval": draw_js(spec_feed())}, {"eval": type_and_place("Write the setup steps.", 6, 15)},
              {"eval": draw_js(spec_feed(new))}, {"eval": STATE},
              {"eval": "document.activeElement = null; window.__el.scrollTop = 700; 1"},
              {"eval": draw_js(spec_feed(new, msg("m", "Another.")))}, {"eval": STATE})
    assert (got[3]["s0"], got[3]["s1"], got[3]["focused"]) == (6, 15, True)
    assert got[6]["focused"] is False and got[6]["top"] == 900      # no one was typing: the chat goes to the newest line
