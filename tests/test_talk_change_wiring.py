"""A change is made in Talk (docs/talk.md, docs/app-screens.md "A change, made in Talk"): the hooks around the change block
(App.changeBlock, built in screen-new.js and stood in here by a small recorder). talk-chat.js draws a host for the block under
the person's newest drafted message and after the last message on #/talk/change[/<key>], and calls attach(host, key, ctx) once
the list is drawn; its empty state and the dock's cannot-ask line offer one quiet line that goes to #/talk/change; the dock
hands the frame's ctx to the chat. Run in node through tests/js/app_harness.cjs."""
import copy
import json
import re

from test_pageserver import run_app
from test_screen_talk_dock import DOCK, TALK, feed as dock_feed, go as dock_go, msg as dock_msg

CHAT = "talk-chat.js"
BLOCK = ("window.__attached = []; App.changeBlock = { attach: function (h, k, c) { window.__attached.push([h.id, k, c ? c.route : null, c && c.params ? c.params : null]); },"
         " forget: function () {}, open: function () { return false; } };")
LINE = 'href="#/talk/change">Write a change yourself</a>'


def msg(id, text, **over):
    m = {"id": id, "from": "agent", "by": "", "at": "2026-12-11T10:05:00Z", "text": text, "to": "", "status": "ready", "note": "",
         "rests_on": [], "buttons": [], "edit": None}
    m.update(over)
    return m


def feed(*messages, can_ask=True):
    return {"person": "jonathan", "can_ask": can_ask, "cannot_ask": "", "decided": {"count": 0, "line": "", "link": ""},
            "team": {"who": "Everyone sees this", "unread": 0, "messages": copy.deepcopy(list(messages))},
            "you": {"who": "Only you see this", "unread": 0, "messages": []}}


def draw(f, params=(), route="talk", block=True):
    ctx = {"route": route, "params": list(params)}
    first = (BLOCK if block else "window.__attached = [];") + (
        "App.talkChat(document.getElementById('scr'), 'team', %s, function () { return new Promise(function () {}); }, %s); 1" % (json.dumps(f), json.dumps(ctx)))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}}, "steps": [{"eval": first}, {"eval": "window.__attached"}]}, CHAT)
    return out["steps"][0]["els"]["scr"], out["steps"][1]["value"], out


DRAFT1 = msg("t1:draft", "Drafted change: Pins move into the row.", change="suggested/s1")
DRAFT2 = msg("t2:draft", "Drafted change: Drop the wide view.", change="suggested/s2")


def test_a_drafted_message_has_its_sentence_and_one_host_and_the_block_is_attached_with_its_key_and_ctx():
    html, attached, _ = draw(feed(DRAFT1))
    assert "Drafted change: Pins move into the row." in html and html.count('class="tc-change"') == 1
    assert attached == [["tc-change-team-0", "suggested/s1", "talk", []]]
    assert "Write a change yourself" not in html


def test_only_the_newest_drafted_message_gets_the_block():
    html, attached, _ = draw(feed(DRAFT1, msg("m3", "Anything else?"), DRAFT2, msg("m4", "Done.")))
    assert "Pins move into the row." in html and "Drop the wide view." in html and html.count('class="tc-change"') == 1
    assert [a[1] for a in attached] == ["suggested/s2"]
    assert html.index("Drop the wide view.") < html.index('class="tc-change"') < html.index("Done.")


def test_a_block_opened_by_hand_is_drawn_after_the_last_message():
    html, attached, _ = draw(feed(msg("m1", "Hello."), msg("m2", "The last line.")), params=["change", "judgment", "j1"])
    assert html.index("The last line.") < html.index('class="tc-change"') and html.count('class="tc-change"') == 1
    assert [a[1] for a in attached] == ["judgment/j1"] and attached[0][3] == ["change", "judgment", "j1"]
    html, attached, _ = draw(feed(msg("m1", "Hello.")), params=["change"])   # an empty block, filled by hand
    assert [a[1] for a in attached] == [""] and LINE not in html


def test_the_same_key_opened_by_hand_and_drafted_draws_one_block_and_two_keys_draw_two():
    _, attached, _ = draw(feed(DRAFT1), params=["change", "suggested", "s1"])
    assert [a[1] for a in attached] == ["suggested/s1"]
    _, attached, _ = draw(feed(DRAFT1), params=["change", "plan", "p1"])
    assert sorted(a[1] for a in attached) == ["plan/p1", "suggested/s1"]


def test_a_screen_other_than_talk_never_opens_a_block_by_hand():
    html, attached, _ = draw(feed(msg("m1", "Hello.")), params=["change", "suggested", "s1"], route="change")
    assert attached == [] and "tc-change" not in html


def test_without_the_engine_the_chat_still_draws():
    html, attached, out = draw(feed(DRAFT1), block=False)
    assert "Drafted change: Pins move into the row." in html and out["errors"] == [] and attached == []


def test_a_conversation_with_no_messages_offers_one_quiet_line_to_write_a_change():
    html, attached, _ = draw(feed())
    assert LINE in html and 'class="tc-lk"' in html and "<button" not in html and attached == []
    html, _, _ = draw(feed(msg("m1", "Hello.")))
    assert "Write a change yourself" not in html


def test_the_dock_hands_the_frames_ctx_to_the_chat_and_a_changed_address_draws_the_chat_again(tmp_path):
    keep = ("window.__chat = []; App.talkChat = function (el, conv, feed, onReply, ctx) { window.__chat.push([ctx ? ctx.route : null, ctx ? ctx.params : null]);"
            " el.innerHTML = '<div class=\"tc-stand-in\">' + conv + '</div>'; };")
    out = dock_go(tmp_path, dock_feed(), hash="#/talk", chat=True, held=keep,
                  steps=[{"hash": "#/talk/change/suggested/s1"}, {"eval": "window.__chat.slice(-1)[0]"}])
    assert out["steps"][-1]["value"] == ["talk", ["change", "suggested", "s1"]]
    panel = dock_go(tmp_path, dock_feed(), hash="#/product", chat=True, held=keep, steps=[{"eval": "window.__chat.slice(-1)[0]"}])
    assert panel["steps"][-1]["value"][0] == "product"


def test_where_the_assistant_cannot_answer_the_dock_offers_the_same_quiet_line(tmp_path):
    foot = dock_go(tmp_path, dock_feed(can_ask=False))["els"]["td-foot"]
    assert LINE in foot and "textarea" not in foot and "<button" not in foot
    assert LINE not in dock_go(tmp_path, dock_feed())["els"]["td-foot"]


def test_the_dock_hands_the_blocks_the_context_again_on_a_draw_that_does_not_redraw_the_list():
    ctx = {"route": "talk", "params": []}
    first = (BLOCK + "App.talkChat(document.getElementById('scr'), 'team', %s, function () { return new Promise(function () {}); }, %s);"
             " App.talkChat.changes(document.getElementById('scr'), %s); 1") % (json.dumps(feed(DRAFT1)), json.dumps(ctx), json.dumps(ctx))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}}, "steps": [{"eval": first}, {"eval": "window.__attached"}]}, CHAT)
    assert [a[1] for a in out["steps"][1]["value"]] == ["suggested/s1", "suggested/s1"]


FAKE_LIST = r"""
window.__log = [];
window.__host = { id: 'tc-change-team-0', children: [], appendChild: function (c) { c.parentNode = window.__host; window.__host.children.push(c); return c; },
  removeChild: function (c) { window.__host.children = window.__host.children.filter(function (x) { return x !== c; }); c.parentNode = null; return c; } };
window.__field = { attrs: { 'data-f': 'sentence' }, selectionStart: 3, selectionEnd: 5,
  getAttribute: function (k) { return k in window.__field.attrs ? window.__field.attrs[k] : null; },
  focus: function () { document.activeElement = window.__field; window.__log.push('focus'); },
  setSelectionRange: function (a, b) { window.__field.selectionStart = a; window.__field.selectionEnd = b; } };
window.__cb = { parentNode: null, contains: function (n) { return n === window.__field; },
  querySelector: function (sel) { return sel === '[data-f="sentence"]' ? window.__field : null; } };
window.__list = { listeners: {}, scrollTop: 0, scrollHeight: 900, clientHeight: 400, _html: '',
  addEventListener: function () {},
  querySelector: function (sel) { return sel === '#tc-change-team-0' ? window.__host : null; },
  querySelectorAll: function (sel) { return sel === '.cb' && window.__cb.parentNode ? [window.__cb] : []; } };
Object.defineProperty(window.__list, 'innerHTML', { get: function () { return window.__list._html; }, set: function (v) {
  window.__log.push('write:' + (window.__cb.parentNode === null ? 'cb-out' : 'cb-in'));
  window.__list._html = v; window.__host.children = []; document.activeElement = null; } });
App.changeBlock = { attach: function (h, k) { if (window.__cb.parentNode !== h) h.appendChild(window.__cb); }, forget: function () {}, open: function () { return false; } };
window.__draw = function (f) { App.talkChat(window.__list, 'team', f, function () { return new Promise(function () {}); }, { route: 'talk', params: [] }); return 1; };
1
"""


def test_a_redraw_of_the_list_keeps_the_focus_caret_and_scroll_of_the_field_typed_in_a_block():
    again = feed(DRAFT1, msg("m9", "A new line arrived."))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}}, "steps": [
        {"eval": FAKE_LIST}, {"eval": "window.__draw(%s)" % json.dumps(feed(DRAFT1))},
        {"eval": "document.activeElement = window.__field; window.__field.selectionStart = 2; window.__field.selectionEnd = 7; window.__list.scrollTop = 120; window.__log = []; 1"},
        {"eval": "window.__draw(%s)" % json.dumps(again)},
        {"eval": "({ log: window.__log, focused: document.activeElement === window.__field, s: [window.__field.selectionStart, window.__field.selectionEnd], top: window.__list.scrollTop, inHost: window.__cb.parentNode === window.__host })"}]}, CHAT)
    state = out["steps"][-1]["value"]
    assert state["log"][0] == "write:cb-out"                       # the block was taken out before the list was written
    assert state == {"log": ["write:cb-out", "focus"], "focused": True, "s": [2, 7], "top": 120, "inHost": True}
