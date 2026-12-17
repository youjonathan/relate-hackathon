"""The first plan screen (docs/first-plan.md), run in node through tests/js/app_harness.cjs with stand-in answers in the
shape of GET /api/first-plan, POST /api/talk and GET /api/talk/<id>. The routes are tested with the server
(tests/test_firstplan.py); here the answers are made up. It drives node, so it skips where node is not on the path."""

import json
import re

from test_pageserver import run_app

SCREEN = "screen-firstplan.js"
ASKED = "We are building Pocket Planner. Pocket Planner lets a family plan the week together.\n\nIt is a website (a web app)."
INFO = {"ok": True, "name": "Pocket Planner", "sentence": "Pocket Planner lets a family plan the week together.", "kind": "website",
        "team": [{"github": "emma-example", "person": "Emma"}, {"github": "matthew-example", "person": "Matthew"}],
        "event_lines": [], "asked": ASKED, "assistant": True}
TURN = "talkturn-jonathan-0123456789abcdef"
READY = {"id": TURN, "status": "ready", "reason": "", "draft": {"id": "suggestion-1", "status": "ready", "first": True}}
ON = {"app_setup": True, "talk": True}


def spec(info=None, switches=None, steps=(), **answers):
    ans = {"/api/first-plan": INFO if info is None else info, "/api/switches": ON if switches is None else switches}
    ans.update(answers)
    return {"hash": "#/first-plan", "noChange": True, "talkScreen": True, "answers": ans, "steps": list(steps)}


def run(*a, **kw):
    return run_app(spec(*a, **kw), SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def posted_to(out, path):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == path]


def test_switched_off_the_address_opens_what_an_unknown_address_opens():
    for switches in ({}, {"app_setup": False, "talk": True}):
        out = run(switches=switches)
        assert "fp-" not in out["screen"] and "/api/first-plan" not in out["fetched"]
        assert posted_to(out, "/api/talk") == []


def test_it_shows_the_name_and_sentence_and_asks_talk_with_the_words_the_server_made():
    out = run(**{"/api/talk": {"$status": 202, "$body": {"ok": True, "id": TURN}}, f"/api/suggestions": {"suggestions": []},
                 f"/api/talk/{TURN}": {**READY, "status": "writing", "draft": None}})
    t = text(out["screen"])
    assert "Pocket Planner" in t and "Pocket Planner lets a family plan the week together." in t and "A website" in t
    assert "Drafting a first plan from your sentence" in t
    assert posted_to(out, "/api/talk") == [{"asked": ASKED}]


def test_when_the_draft_is_ready_the_plan_draft_screen_opens():
    out = run(steps=[{"fire": 1000}], **{"/api/talk": {"$status": 202, "$body": {"ok": True, "id": TURN}},
              "/api/suggestions": {"suggestions": []},
              f"/api/talk/{TURN}": [{**READY, "status": "writing", "draft": None}, READY]})
    assert out["steps"][0]["hash"] == "#/talk/change/plan/suggestion-1"
    assert len(posted_to(out, "/api/talk")) == 1


def test_a_draft_made_from_these_words_before_is_opened_not_asked_again():
    first = ASKED.split("\n")[0]
    out = run(**{"/api/suggestions": {"suggestions": [
        {"id": "suggestion-0", "status": "ready", "version": "", "first_line": "We are building Something else. x"},
        {"id": "suggestion-9", "status": "ready", "version": "", "first_line": first}]}})
    assert out["hash"] == "#/talk/change/plan/suggestion-9" and posted_to(out, "/api/talk") == []


def test_with_no_assistant_it_says_so_in_one_line_and_offers_an_empty_change_in_talk():
    out = run(info={**INFO, "assistant": False}, steps=[{"click": {"attrs": {"data-fp": "hand"}}}])
    assert out["posted"] == [] and out["hash"] == "#/talk/change"
    off = run(info={**INFO, "assistant": False}, switches={"app_setup": True}, steps=[{"click": {"attrs": {"data-fp": "hand"}}}])
    assert off["hash"] == "#/new"   # Talk off: the old screen stays the place to write
    # the line was on screen before the click
    before = run(info={**INFO, "assistant": False})
    t = text(before["screen"])
    assert "No assistant is connected, so the plan is not drafted. Write the parts yourself." in t and "Write the plan" in t
    assert before["hash"] == "#/first-plan" and posted_to(before, "/api/talk") == []


def test_a_server_that_will_not_draft_says_why_in_one_line():
    out = run(**{"/api/talk": {"$status": 404, "$body": {"ok": False, "reason": "not found"}}, "/api/suggestions": {"suggestions": []}})
    assert "Drafting is switched off here. Write the parts yourself." in text(out["screen"])
    out = run(**{"/api/talk": {"$status": 429, "$body": {"ok": False, "reason": "questions are already being answered"}}, "/api/suggestions": {"suggestions": []}})
    assert "questions are already being answered" in text(out["screen"])
    failed = {**READY, "status": "failed", "reason": "All-Nighter could not answer. Try again in a minute.", "draft": None}
    out = run(**{"/api/talk": {"$status": 202, "$body": {"ok": True, "id": TURN}}, "/api/suggestions": {"suggestions": []}, f"/api/talk/{TURN}": failed})
    t = text(out["screen"])
    assert "All-Nighter could not answer. Try again in a minute." in t and "Write the plan" in t and out["hash"] == "#/first-plan"
    answered_false = {**READY, "draft": None, "draft_problem": "The drafted plan could not be used: the plan has 1 to 20 parts."}
    out = run(**{"/api/talk": {"$status": 202, "$body": {"ok": True, "id": TURN}}, "/api/suggestions": {"suggestions": []}, f"/api/talk/{TURN}": answered_false})
    assert "the plan has 1 to 20 parts" in text(out["screen"])


def test_once_a_first_version_exists_the_address_goes_to_talk_or_product():
    for switches, want in ((ON, "#/talk"), ({"app_setup": True}, "#/product")):
        s = spec(switches=switches)
        s["noChange"] = False
        out = run_app(s, SCREEN)
        assert out["hash"] == want and posted_to(out, "/api/talk") == []


def test_the_team_has_an_invite_button_only_where_the_app_can_invite():
    plain = run(info={**INFO, "assistant": False})
    t = text(plain["screen"])
    assert "Your team" in t and "Emma" in t and "Matthew" in t and "emma-example" in t
    assert 'data-fp="invite"' not in plain["screen"]
    steps = [{"eval": "window.invites = []; window.relateDesktop = { invite: function (a) { window.invites.push(a); return Promise.resolve({ ok: true, state: { phase: 'invite', line: 'join CODE-1 --github emma-example --person emma', installLine: null } }); } }; App.redraw(); 1"},
             {"click": {"attrs": {"data-fp": "invite", "data-github": "emma-example"}}}]
    out = run(info={**INFO, "assistant": False}, steps=steps)
    assert "Invite Emma" in text(out["steps"][0]["screen"]) and "Invite Matthew" in text(out["steps"][0]["screen"])
    assert "Invited Emma." in text(out["steps"][1]["screen"])
    assert "Invite Emma" not in text(out["steps"][1]["screen"]) and "Invite Matthew" in text(out["steps"][1]["screen"])
    got = run_app(spec(info={**INFO, "assistant": False}, steps=steps + [{"eval": "window.invites"}]), SCREEN)["values"][-1]
    assert got == [{"github": "emma-example", "person": "emma"}]   # the team name an invite takes: lowercase, hyphens
    assert "Send this line to Emma:" in text(out["steps"][1]["screen"]) and "join CODE-1 --github emma-example --person emma" in text(out["steps"][1]["screen"])


def test_a_refused_invite_says_so_and_the_button_stays():
    steps = [{"eval": "window.relateDesktop = { invite: function () { return Promise.resolve({ ok: false, reason: 'The person is not on GitHub.' }); } }; App.redraw(); 1"},
             {"click": {"attrs": {"data-fp": "invite", "data-github": "emma-example"}}}]
    out = run(info={**INFO, "assistant": False}, steps=steps)
    t = text(out["steps"][1]["screen"])
    assert "The person is not on GitHub." in t and "Invite Emma" in t


def test_an_invite_answer_without_ok_true_is_a_failure():
    # the app answers { ok: true, state } or { ok: false, reason } (desktop/inviterun.js); anything else is not "Invited"
    steps = [{"eval": "window.relateDesktop = { invite: function () { return Promise.resolve({}); } }; App.redraw(); 1"},
             {"click": {"attrs": {"data-fp": "invite", "data-github": "emma-example"}}}]
    t = text(run(info={**INFO, "assistant": False}, steps=steps)["steps"][1]["screen"])
    assert "Could not invite Emma." in t and "Invited Emma." not in t and "Invite Emma" in t


def test_a_person_name_with_spaces_is_sent_as_a_team_name():
    info = {**INFO, "assistant": False, "team": [{"github": "emma-example", "person": "Emma Example"}]}
    steps = [{"eval": "window.invites = []; window.relateDesktop = { invite: function (a) { window.invites.push(a); return Promise.resolve({ ok: true, state: { line: 'L' } }); } }; App.redraw(); 1"},
             {"click": {"attrs": {"data-fp": "invite", "data-github": "emma-example"}}}, {"eval": "window.invites"}]
    got = run_app(spec(info=info, steps=steps), SCREEN)["values"][-1]
    assert got == [{"github": "emma-example", "person": "emma-example"}]


def test_words_from_the_server_are_set_as_text_not_markup():
    info = {**INFO, "name": "<b>Bold</b> name", "sentence": "<img src=x onerror=1>", "assistant": False}
    out = run(info=info)
    assert "<b>Bold</b>" not in out["screen"] and "&lt;b&gt;Bold&lt;/b&gt;" in out["screen"] and "<img" not in out["screen"]


def test_no_side_bar_row_is_added():
    out = run(info={**INFO, "assistant": False})
    assert "first-plan" not in out["sb"]
