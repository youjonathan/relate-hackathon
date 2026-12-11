"""The Talk dock (src/gatekeeper/app/talk-dock.js, the switch `talk`): the chat as a panel down the right side and wide on
#/talk, run in node through tests/js/app_harness.cjs on a stand-in feed written to the contract of GET /api/talk/chat
(docs: talk-box design, "The feed"). The turns themselves (App.talkChat, talk-chat.js) are another file: a stand-in
records what it was given."""
import json
import re
from pathlib import Path

import pytest

from test_pageserver import run_app
from test_screen_product import SCREEN, answers_after
from talkscreen_util import TALK

DOCK = "talk-dock.js"
APP = Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app"

STUB = """
window.__cls = {}; window.__store = {}; window.clearTimeout = function () {};
document.body = { classList: { add: function (n) { window.__cls[n] = true; }, remove: function (n) { delete window.__cls[n]; } } };
window.localStorage = { getItem: function (k) { return k in window.__store ? window.__store[k] : null; },
                        setItem: function (k, v) { window.__store[k] = String(v); } };
"""
DAY = "window.__store['td-day'] = (function () { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); })();"   # not the first open of the day
TEAM = "window.__store['td-tab-product'] = 'team';"   # the person picked Team on this screen by hand, so the unread You does not open
STORED = "window.__store['td-open'] = '0';"
CHAT = """
window.__chat = [];
App.talkChat = function (el, conv, feed, onReply) {
  window.__chat.push({ conv: conv, n: feed[conv].messages.length, person: feed.person });
  window.__onReply = onReply;
  el.innerHTML = '<div class="tc-stand-in">' + conv + '</div>';
};
"""


def msg(i, text, frm="agent", **over):
    m = {"id": "m%d" % i, "from": frm, "by": "", "at": "2026-12-06T10:%02d:00Z" % i, "text": text, "to": "", "status": "ready",
         "note": "", "rests_on": [], "buttons": [], "edit": None}
    m.update(over)
    return m


def feed(team_unread=0, you_unread=0, can_ask=True, team=None, you=None, **over):
    f = {"person": "jonathan", "can_ask": can_ask, "cannot_ask": "" if can_ask else "Talk is not connected on this laptop.",
         "team": {"who": "Jonathan, Emma and Matthew see this", "unread": team_unread,
                  "messages": team if team is not None else [msg(1, "Keyboard row answers 3 of the 5 scoring lines."), msg(2, "Who takes Keyboard row?")]},
         "you": {"who": "Only you see this", "unread": you_unread,
                 "messages": you if you is not None else [msg(3, "Demo step 3 is yours.")]},
         "decided": {"count": 2, "line": "AI helpers decided 2 things without a person.", "link": "#/product"}}
    f.update(over)
    return f


def stub(tmp_path, *parts):
    p = tmp_path / "dock-stub.js"
    p.write_text("".join(parts) or STUB, encoding="utf-8")
    return p


def go(tmp_path, chat_feed=None, on=True, steps=(), hash="#/product", extra=None, chat=False, stored=False, screens=(SCREEN,), held="", day=DAY):
    answers = dict(answers_after())
    answers["/api/switches"] = {"talk": on}
    if chat_feed is not None:
        answers["/api/talk/chat"] = chat_feed
    answers["/api/talk"] = {"$status": 202, "$body": {"ok": True, "id": "talkturn-jonathan-1"}}
    answers["/api/talk/chat/read"] = {"ok": True}
    answers.update(extra or {})
    files = [stub(tmp_path, STUB, day, STORED if stored else "", CHAT if chat else "", held)]
    return run_app({"defaults": False, "hash": hash, "answers": answers, "steps": list(steps), "person": "jonathan",
                    "meta": {"display-name": "All-Nighter"}}, *screens, *files, TALK, DOCK)


def click(what, **attrs):
    return {"click": {"attrs": dict({"data-td": what}, **{"data-" + k: v for k, v in attrs.items()}), "tag": "BUTTON"}}


def type_(value):
    return {"input": {"attrs": {"data-td": "in"}, "value": value, "tag": "TEXTAREA"}}


CLS = {"eval": "Object.keys(window.__cls).sort()"}
STORE = {"eval": "window.__store['td-open'] || null"}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def dots(html):
    return html.count('class="td-dot"')


# ---- the switch off ----
@pytest.mark.parametrize("switches", [{}, {"talk": False}])
def test_the_switch_off_leaves_the_frame_and_screens_exactly_as_they_are_and_never_asks(tmp_path, switches):
    for hash, screens in (("#/product", [SCREEN]), ("#/event", ["screen-event.js"]), ("#/notes", ["screen-notes.js"])):
        spec = {"defaults": False, "hash": hash, "person": "jonathan", "meta": {"display-name": "All-Nighter"},
                "answers": dict(answers_after(), **{"/api/switches": switches, "/api/talk/chat": feed(1, 1)}),
                "steps": [CLS]}
        plain = run_app(spec, *screens, stub(tmp_path))
        with_dock = run_app(spec, *screens, stub(tmp_path), TALK, DOCK)
        for k in ("sb", "tb", "screen"):
            assert with_dock[k] == plain[k], (switches, hash, k)
        assert not any(p.startswith("/api/talk") for p in with_dock["fetched"])
        assert "td" not in with_dock["els"] and "td-head" not in with_dock["els"]
        assert with_dock["steps"][-1]["value"] == []   # no class on body
        assert with_dock["pending"] == plain["pending"]   # no poll waits


def test_the_switch_turning_off_takes_the_panel_and_its_classes_away_and_the_poll_asks_nothing(tmp_path):
    out = go(tmp_path, feed(), extra={"/api/switches": [{"talk": True}, {"talk": False}]}, steps=[CLS, {"fire": 2000}, CLS, {"fire": 4000}])
    assert out["steps"][0]["value"] == ["td-open"] and out["steps"][2]["value"] == []
    assert out["els"]["td"] == "" and out["fetched"].count("/api/talk/chat") == 1


# ---- the panel ----
def test_the_panel_has_both_tabs_hide_the_box_with_its_send_arrow_and_the_who_line_under_it(tmp_path):
    out = go(tmp_path, feed(), steps=[CLS])
    head, foot = out["els"]["td-head"], out["els"]["td-foot"]
    assert re.search(r'data-tab="team"[^>]*>Team', head) and re.search(r'data-tab="you"[^>]*>You', head)
    assert 'class="td-tab act" role="tab" aria-selected="true" data-td="tab" data-tab="team"' in head
    assert "see this" not in head and 'data-td="hide">Hide</button>' in head   # the head has only the tabs and Hide
    assert '<div class="td-who">Jonathan, Emma and Matthew see this</div>' in foot and foot.index("</div><div class=\"td-who\"") > foot.index("td-box")
    assert 'placeholder="Ask about the plan, or ask for a change"' in foot and 'data-td="ask" aria-label="Ask"><svg' in foot and ">Ask</button>" not in foot
    assert 'placeholder="Ask the team, or ask for research…"' in go(tmp_path, feed(), extra={"/api/switches": {"talk": True, "research": True}})["els"]["td-foot"]
    assert out["steps"][-1]["value"] == ["td-open"]
    assert "/api/talk/chat" in out["fetched"]
    assert "/api/talk" not in out["fetched"] and "/api/talk/next" not in out["fetched"]


def test_until_talk_chat_exists_a_list_of_each_messages_text_stands_in(tmp_path):
    body = go(tmp_path, feed())["els"]["td-body"]
    assert body.count('class="td-ph"') == 2 and "Keyboard row answers 3 of the 5 scoring lines." in body and "Who takes Keyboard row?" in body


def test_talk_chat_is_given_the_conversation_the_feed_and_a_reply_callback(tmp_path):
    out = go(tmp_path, feed(), chat=True, steps=[{"eval": "window.__chat"}, click("tab", tab="you"), {"eval": "window.__chat"}])
    assert out["steps"][0]["value"] == [{"conv": "team", "n": 2, "person": "jonathan"}]
    assert out["steps"][-1]["value"][-1] == {"conv": "you", "n": 1, "person": "jonathan"}
    assert "tc-stand-in" in out["els"]["td-body"] and ">you<" in out["els"]["td-body"]
    # a reply button posts to /api/talk/reply, and the whole feed that comes back is shown
    new = feed(team=[msg(1, "a"), msg(2, "b"), msg(4, "Drafted: emma-claude.")])
    out = go(tmp_path, feed(), chat=True, extra={"/api/talk/reply": {"team": new["team"], "you": new["you"]}},
             steps=[{"eval": "window.__onReply('m2', 'b1', 'brief').then(function (f) { return f.team.messages.length; })"},
                    {"eval": "window.__chat[window.__chat.length - 1]"}])
    assert posts(out) == [("/api/talk/reply", {"message": "m2", "button": "b1", "text": "brief"})]
    assert out["steps"][0]["value"] == 3 and out["steps"][-1]["value"] == {"conv": "team", "n": 3, "person": "jonathan"}
    out = go(tmp_path, feed(), chat=True, extra={"/api/talk/reply": {"$status": 422, "$body": {"ok": False, "reason": "No such button."}}},
             steps=[{"eval": "window.__onReply('m2', 'zz').then(function () { return 'ok'; }, function (e) { return e.message; })"}])
    assert out["steps"][0]["value"] == "No such button." and posts(out) == [("/api/talk/reply", {"message": "m2", "button": "zz"})]


def test_the_dock_is_not_redrawn_while_nothing_changed(tmp_path):
    out = go(tmp_path, feed(), chat=True, steps=[{"interval": True}, {"interval": True}, {"eval": "window.__chat.length"}])
    assert out["steps"][-1]["value"] == 1


# ---- the unread dot ----
def test_a_read_of_you_names_the_news_lines_it_drew_and_a_read_of_team_names_none(tmp_path):
    you = [msg(3, "Demo step 3 is yours."), msg(4, "Thing 4 happened.", id="news:event-4"), msg(5, "and 3 more", id="news:more"),
           msg(6, "Thing 5 happened.", id="news:event-5")]
    out = go(tmp_path, feed(team_unread=1, you_unread=2, you=you), steps=[click("tab", tab="team")])   # You opens first (it has unread lines), so it is read first
    assert posts(out) == [("/api/talk/chat/read", {"conversation": "you", "news": ["news:event-4", "news:more", "news:event-5"]}),
                          ("/api/talk/chat/read", {"conversation": "team"})]


def test_the_dot_is_only_on_an_unread_tab_that_is_not_open(tmp_path):
    out = go(tmp_path, feed(team_unread=1, you_unread=1))   # You has unread lines, so it opens and is read: the dot is on Team
    head = out["els"]["td-head"]
    assert dots(head) == 1 and re.search(r'data-tab="team"[^>]*>Team<i class="td-dot"', head)
    assert 'data-tab="you"' in head and not re.search(r'>You<i class="td-dot"', head)
    assert dots(go(tmp_path, feed())["els"]["td-head"]) == 0
    assert dots(go(tmp_path, feed(team_unread=3))["els"]["td-head"]) == 0   # the open tab is read as it is shown


def test_showing_a_conversation_marks_it_read_and_the_dot_goes_when_it_is_open(tmp_path):
    out = go(tmp_path, feed(team_unread=1, you_unread=2), steps=[click("tab", tab="team")])
    assert posts(out) == [("/api/talk/chat/read", {"conversation": "you", "news": []}), ("/api/talk/chat/read", {"conversation": "team"})]
    assert dots(out["els"]["td-head"]) == 0
    assert re.search(r'class="td-tab act"[^>]*data-tab="team"', out["els"]["td-head"])
    assert "Jonathan, Emma and Matthew see this" in out["els"]["td-foot"]


def test_a_hidden_panel_reads_nothing_and_its_opener_carries_the_dot(tmp_path):
    out = go(tmp_path, feed(you_unread=1), stored=True)
    assert not any(p == "/api/talk/chat/read" for p, _ in posts(out))
    assert out["els"]["td"].count('class="td-dot"') == 1 and "td-opener" in out["els"]["td"]


def test_amber_is_used_once_in_the_dock_css():
    css = (APP / "talk-dock.css").read_text(encoding="utf-8")
    assert css.count("--attn") == 1 and re.search(r"\.td-dot\{[^}]*var\(--attn\)", css)
    assert not re.search(r"#[0-9a-fA-F]{6}\b", css)   # no colour of its own


# ---- hide and the opener ----
def test_hide_folds_the_panel_to_an_opener_and_show_brings_it_back_and_the_choice_is_kept(tmp_path):
    out = go(tmp_path, feed(), steps=[click("hide"), CLS, STORE, click("show"), CLS, STORE])
    s = out["steps"]
    assert 'data-td="show">Talk' in s[0]["els"]["td"] and "td-head" not in s[0]["els"].get("td", "")
    assert s[1]["value"] == ["td-closed-pill"] and s[2]["value"] == "0"   # closed: only td-closed-pill (the top bar keeps room for the opener)
    assert s[4]["value"] == ["td-open"] and s[5]["value"] == "1"
    assert 'data-td="hide"' in out["els"]["td-head"]


def test_a_stored_choice_starts_the_panel_folded(tmp_path):
    out = go(tmp_path, feed(), stored=True, steps=[CLS])
    assert out["steps"][-1]["value"] == ["td-closed-pill"] and "td-opener" in out["els"]["td"]


# ---- the box ----
def ask_steps(text, tab=None):
    return ([click("tab", tab=tab)] if tab else []) + [type_(text), click("ask")]


def test_ask_in_team_posts_everyone_and_in_you_posts_as_today(tmp_path):
    out = go(tmp_path, feed(), steps=ask_steps("Who has Keyboard row?"))
    assert [b for p, b in posts(out) if p == "/api/talk"] == [{"asked": "Who has Keyboard row?", "everyone": True}]
    out = go(tmp_path, feed(), steps=ask_steps("  Change it  ", tab="you"))
    assert [b for p, b in posts(out) if p == "/api/talk"] == [{"asked": "Change it"}]


def test_the_enter_key_asks_and_an_empty_box_asks_nothing_and_the_box_clears_after_202(tmp_path):
    out = go(tmp_path, feed(), steps=[click("ask"), type_("Hello"), {"keydown": {"key": "Enter", "attrs": {"data-td": "in"}}}])
    assert [b for p, b in posts(out) if p == "/api/talk"] == [{"asked": "Hello", "everyone": True}]
    assert out["steps"][-1]["prevented"] is True
    assert "></textarea>" in out["els"]["td-foot"]
    assert out["fetched"].count("/api/talk/chat") >= 2   # read again after the ask


def test_a_refused_ask_shows_the_servers_line_and_keeps_the_words(tmp_path):
    out = go(tmp_path, feed(), extra={"/api/talk": {"$status": 422, "$body": {"ok": False, "reason": "No such idea."}}},
             steps=ask_steps("Who?"))
    assert "No such idea." in out["els"]["td-foot"] and ">Who?</textarea>" in out["els"]["td-foot"]


def test_when_the_feed_says_cannot_ask_its_line_takes_the_boxs_place(tmp_path):
    foot = go(tmp_path, feed(can_ask=False))["els"]["td-foot"]
    assert "Talk is not connected on this laptop." in re.sub(r"<[^>]+>", "", foot) and '<span style="white-space:nowrap">laptop.</span>' in foot
    assert "textarea" not in foot and "td-ask" not in foot


def test_with_app_setup_on_the_box_says_the_servers_step_and_off_it_keeps_the_feeds_line(tmp_path):
    claude = "Talk needs Claude Code on this laptop. Open Terminal, run claude once and sign in. You can still read the chat."
    def foot(step, switches, line=claude):
        f = feed(can_ask=False)
        f["cannot_ask"] = line
        out = go(tmp_path, f, extra={"/api/switches": switches, "/api/assistant": {"source": "none", "model": "m", "relay_host": None, "step": step, **({"install_line": "paste-this-line --now"} if step == "install" else {})}})
        return out["els"]["td-foot"]
    on = {"talk": True, "app_setup": True}
    install = foot("install", on)
    assert "it is not installed" in install and '<code style="font-size:11px"><span style="white-space:nowrap">paste-this-line</span> <span style="white-space:nowrap">--now</span></code>' in install
    assert "Open Terminal, run claude once" not in install and "Then run claude once and sign in." in install
    assert claude in re.sub(r"<[^>]+>", "", foot("signin", on)) and "curl" not in foot("signin", on)
    assert claude in re.sub(r"<[^>]+>", "", foot("install", {"talk": True})) and "curl" not in foot("install", {"talk": True})   # app_setup off: exactly as today
    person = "Talk needs a person for this page. Start the page server with --person NAME."
    assert person in re.sub(r"<[^>]+>", "", foot("install", on, person)) and "curl" not in foot("install", on, person)


def test_texts_from_the_feed_are_escaped(tmp_path):
    f = feed(can_ask=False, team=[msg(1, "<b>x</b>")])
    f["team"]["who"] = "<i>who</i>"
    f["cannot_ask"] = "<u>no</u>"
    out = go(tmp_path, f)
    for tag in ("<b>x", "<i>who", "<u>no"):
        assert tag not in out["els"]["td-head"] + out["els"]["td-body"] + out["els"]["td-foot"]


# ---- scrolling and polling ----
def test_the_chat_scrolls_to_the_newest_once_and_again_only_when_one_arrives(tmp_path):
    longer = feed(team=[msg(1, "a"), msg(2, "b"), msg(5, "new")])
    out = go(tmp_path, [feed(), longer], steps=[{"eval": "App.talkDock.state().scrolled"}, {"fire": 4000},
                                                 {"eval": "App.talkDock.state().scrolled"}, {"fire": 4000},
                                                 {"eval": "App.talkDock.state().scrolled"}])
    assert out["steps"][0]["value"] == 1 and out["steps"][2]["value"] == 2 and out["steps"][4]["value"] == 2
    assert "new" in out["els"]["td-body"]


def test_the_feed_is_read_again_every_few_seconds(tmp_path):
    out = go(tmp_path, feed(), steps=[{"fire": 4000}, {"fire": 4000}])
    assert out["fetched"].count("/api/talk/chat") == 3 and 4000 in out["pending"]


# ---- #/talk ----
def test_the_talk_address_draws_the_same_chat_wide_and_not_the_card_list(tmp_path):
    out = go(tmp_path, feed(team_unread=1), hash="#/talk", steps=[CLS], chat=True)
    assert out["steps"][-1]["value"] == ["td-wide"]
    assert 'td-wide-wrap' in out["screen"] and 'id="td-head"' in out["screen"]
    assert "tk-" not in out["screen"] and "/api/talk" not in out["fetched"]
    assert out["els"]["td"] == "" and "Hide" not in out["els"]["td-head"]
    assert "see this" not in out["els"]["td-head"] and "Jonathan, Emma and Matthew see this" in out["els"]["td-foot"]
    assert "Talk" in out["tb"] and 'data-go="#/talk"' in out["sb"]


def test_leaving_the_talk_address_puts_the_panel_back(tmp_path):
    out = go(tmp_path, feed(), hash="#/talk", steps=[{"hash": "#/product"}, CLS])
    assert out["steps"][-1]["value"] == ["td-open"] and 'data-td="hide"' in out["els"]["td-head"] and "td-wide-wrap" not in out["screen"]
    out = go(tmp_path, feed(), steps=[{"hash": "#/talk"}, CLS, {"hash": "#/product"}, CLS])
    assert out["steps"][1]["value"] == ["td-wide"] and out["steps"][3]["value"] == ["td-open"]


HOLD = """
window.__held = []; window.__hold = true;
var realFetch = window.fetch;
window.fetch = function (p, o) {   // the feed and the read answer only when the test says, so their order is the test's
  var post = !!(o && o.method === 'POST');
  if (window.__hold && ((p === '/api/talk/chat' && !post) || p === '/api/talk/chat/read'))
    return new Promise(function (res) { window.__held.push({ p: p, post: post, go: function () { res(realFetch(p, o)); } }); });
  return realFetch(p, o);
};
"""
LET = {"eval": "window.__held.shift().go()"}


def test_a_poll_answer_begun_before_a_read_finished_keeps_that_conversation_read(tmp_path):
    """The poll's answer was worked out while the server still counted Team as unread; it arrives after the read has
    finished, and the dock keeps Team read: no dot, and no second read posted."""
    steps = [LET,                                  # the first answer arrives: Team is open and unread, so the read is posted (held)
             {"fire": 4000},                       # the next poll begins (held), before the read finishes
             LET,                                  # the read finishes
             LET,                                  # the poll's answer arrives: it still says Team has 2 unread
             click("tab", tab="you"), {"eval": "window.__held.length"}]
    out = go(tmp_path, feed(team_unread=2), steps=steps, held=HOLD)
    assert [p for p in posts(out) if p[0] == "/api/talk/chat/read"] == [("/api/talk/chat/read", {"conversation": "team"})]
    assert out["steps"][-1]["value"] == 0   # nothing is held: no second read was begun
    assert dots(out["els"]["td-head"]) == 0


def test_in_wide_talk_every_translucent_bubble_and_pill_sits_on_the_glass_colour_so_the_moon_cannot_show_through():
    # wide Talk hides the dock's host (and its .td::before glass), so the moon layer of the main card lies right under the chat;
    # a bubble or pill fill with alpha and nothing opaque below it let the moon shine through the words
    css = (APP / "talk-dock.css").read_text(encoding="utf-8")
    glass = re.search(r"\.sky-on \.td::before\{[^}]*?(rgb\(\d+,\d+,\d+\))", css).group(1)
    for sel in (r"\.sky-on \.td-wide-wrap \.tc-b", r"\.sky-on \.td-wide-wrap :is\(\.tc-me,\.tc-other\) \.tc-b",
                r"\.sky-on \.td-wide-wrap \.tc-pill:not\(\.tc-open\)", r"\.sky-on \.td-wide-wrap \.tc-pill:not\(\.tc-open\):hover",
                r"\.sky-on \.td-wide-wrap \.tc-pill\.tc-open", r"\.sky-on \.td-wide-wrap \.tc-pill\.tc-open:hover",
                r"\.sky-on \.td-wide-wrap \.tc-edit-t", r"\.sky-on \.td-wide-wrap \.td-ph"):
        m = re.search(sel + r"\{background:linear-gradient\([^{}]*\),(rgb\(\d+,\d+,\d+\))\}", css)
        assert m, sel
        assert m.group(1) == glass


def test_a_persons_asked_bubble_keeps_the_line_breaks_of_a_pasted_chat():
    css = (APP / "talk-chat.css").read_text(encoding="utf-8")
    assert ".tc-me .tc-b,.tc-other .tc-b{white-space:pre-wrap}" in css
