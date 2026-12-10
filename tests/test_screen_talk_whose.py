"""The Talk screen's team call, its "Ask the team" button, what All-Nighter decided and its written-down problem
(src/gatekeeper/app/screen-talk.js), run in node on made-up answers in the server's shape."""
import json
import re

from test_screen_product import text
from test_screen_talk import TID, go, click, posts, talk, turn

ASK = {"title": "Which sign-up way first?", "options": ["Text", "Email"], "under": "", "idea": "idea-maya-1"}
CALL = {"class": "taste", "label": "Taste, shown on the real thing, and never as a verdict", "ask": ASK}
QPATH = "/api/questions/drafts"
DRAFT = {"$status": 201, "$body": {"ok": True, "id": "version-laptop-draft", "statement": json.dumps({"what": "change"})}}
SIGN_OK = {"eval": "window.__signed = []; App.signDraft = function (id, st) { window.__signed.push([id, st]); " \
          "return Promise.resolve({ ok: true, outcome: {} }); }; 1"}
GET_SIGNED = {"eval": "window.__signed"}


def screen(**over):
    return go(talk(turn(**over)))["screen"]


def test_each_part_shows_when_its_key_is_set_and_not_otherwise():
    for over in ({}, {"team_call": None, "decided": None, "decided_problem": ""}):
        s = text(screen(**over))
        for w in ("The team’s call", "Ask the team", "Decided by", "Why:", "could not be written down"):
            assert w not in s
    s = text(screen(team_call={"class": "taste", "label": "Taste, shown on the real thing, and never as a verdict", "ask": None}))
    assert "The team’s call: Taste." in s and "Ask the team" not in s
    s = text(screen(decided={"chose": "Text first", "why": "Most volunteers have phones.", "line": "x"}))
    assert "Decided by All-Nighter: Text first. Anyone on the team can overturn it." in s and "Why: Most volunteers have phones." in s
    s = text(screen(decided_problem="The log is full."))
    assert "All-Nighter’s choice could not be written down: The log is full." in s


def test_the_ask_block_shows_title_options_and_button():
    s = screen(team_call=CALL)
    t = text(s)
    assert "Which sign-up way first?" in t and "Text" in t and "Email" in t and s.count('data-tk="askteam"') == 1
    assert "Ask the team" in t


def test_the_click_posts_the_draft_confirms_it_and_shows_the_success_line():
    asked = "Q" * 300
    out = go(talk(turn(team_call=CALL, asked=asked)), extra={QPATH: DRAFT},
             steps=[SIGN_OK, click("askteam", turn=TID), GET_SIGNED])
    assert posts(out)[0][0] == QPATH
    body = [b for p, b in posts(out) if p == QPATH][0]
    assert body == {"talk_turn": TID, "ask": {"title": ASK["title"], "options": ASK["options"], "under": ""}, "idea": "idea-maya-1",
                    "sentence": "Open question: " + ASK["title"], "reason": "Asked in Talk: “" + "Q" * 200 + "”"}
    assert out["steps"][-1]["value"][0][0] == "version-laptop-draft"
    s = out["screen"]
    assert "Asked the team: “Which sign-up way first?”." in text(s) and 'data-tk="askteam"' not in s


def test_a_422_shows_the_servers_line_and_the_button_comes_back():
    out = go(talk(turn(team_call=CALL)), extra={QPATH: {"$status": 422, "$body": {"ok": False, "reason": "No such idea."}}},
             steps=[click("askteam", turn=TID)])
    s = out["screen"]
    assert "The question could not be asked: No such idea." in text(s) and s.count('data-tk="askteam"') == 1
    assert "Asked the team" not in text(s)


def test_a_refused_confirm_shows_its_line_and_the_button_comes_back():
    stub = {"eval": "App.signDraft = function () { return Promise.resolve({ ok: false, reason: 'Not confirmed: nope.' }); }; 1"}
    s = go(talk(turn(team_call=CALL)), extra={QPATH: DRAFT}, steps=[stub, click("askteam", turn=TID)])["screen"]
    assert "The question could not be asked: Not confirmed: nope." in text(s) and s.count('data-tk="askteam"') == 1


def test_the_button_waits_while_the_post_is_out(tmp_path):
    stub = tmp_path / "screen-ask-stub.js"
    stub.write_text("App.post = function () { return new Promise(function () {}); };", encoding="utf-8")
    s = go(talk(turn(team_call=CALL)), steps=[click("askteam", turn=TID)], files=[stub])["screen"]
    assert "Asking…" in text(s) and 'class="btn sm off" data-tk="askteam"' in s


def test_texts_are_escaped_and_no_word_signed_is_shown():
    bad = dict(ASK, title="<b>t</b>", options=["<i>o</i>"])
    s = screen(team_call={"class": "taste", "label": "<u>L</u>", "ask": bad}, decided={"chose": "<b>c</b>", "why": "<i>w</i>", "line": ""},
               decided_problem="<s>p</s>")
    for tag in ("<b>t", "<i>o", "<u>L", "<b>c", "<i>w", "<s>p"):
        assert tag not in s
    assert "&lt;b&gt;t" in s
    assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", text(s), re.I)
