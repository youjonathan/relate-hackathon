"""The question page (#/question/<id> and #/question/new), run in node through tests/js/app_harness.cjs on made-up
answers in the shape of GET /api/questions and POST /api/questions/drafts (docs/question-screen.md)."""

import copy
import json
import re

from test_pageserver import run_app

SCREEN = "screen-question.js"
QID = "question-laptop-1a2b3c4d"
O1, O2 = "option-laptop-aaaa1111", "option-laptop-bbbb2222"
N1, N2 = "researchnote-laptop-n1", "researchnote-laptop-n2"
V1 = "version-laptop-q7x2k9ab"   # the harness's drawn version
EV1 = {"note": N1, "title": "User interview: never switches keyboards", "summary": "s", "stance": "supports",
       "added_by": "emma", "at": "2026-12-06T10:40:00Z", "about_people": False}
EV2 = {"note": N2, "title": "Email opens are low", "summary": "s", "stance": "contradicts",
       "added_by": "emma", "at": "2026-12-06T10:41:00Z", "about_people": False}
WORK = {"work": "work-1", "title": "Build keyboard paste", "agent": "agent-matthew", "agent_name": "matthew-claude",
        "program": "claude-code", "laptop": "matthew-laptop", "files": 2, "heard_pick": None}
CLAIM_BASE = "PYTHONPATH='/x/src' /x/.venv/bin/python -m gatekeeper.hooks claim --copy /home/x/team/copy --option "
CLAIM1 = f'{CLAIM_BASE}{O1} "Build Keyboard row paste"'
CLAIM2 = f'{CLAIM_BASE}{O2} "Build Share sheet paste"'
OPEN_Q = {
    "id": QID, "title": "Which paste flow?", "at": "2026-12-06T10:30:00Z", "asked_by": "jonathan", "asked_in": V1,
    "under": {"id": "choice-1", "title": "Paste"}, "state": "open",
    "options": [
        {"id": O1, "title": "Keyboard row paste", "at": "2026-12-06T10:30:00Z", "offered_in": V1, "state": "open",
         "evidence": [EV1], "work": [WORK], "branch": "option/which-paste-flow-1a2b/keyboard-row-paste",
         "folder": "/home/x/options/q/keyboard-row-paste", "claim": CLAIM1},
        {"id": O2, "title": "Share sheet paste", "at": "2026-12-06T10:30:00Z", "offered_in": V1, "state": "open",
         "evidence": [EV2], "work": [], "claim": CLAIM2}],
    "pick": None, "picks": 0}


def picked_q(rested="evidence", picks=1, heard=(True, False)):
    q = copy.deepcopy(OPEN_Q)
    q["state"] = "picked"
    q["picks"] = picks
    q["options"][0].update(state="picked", work=[dict(WORK, heard_pick=heard[0])])
    q["options"][1].update(state="set aside", work=[dict(WORK, work="work-2", agent="agent-emma", agent_name="emma-codex",
                                                           program="codex", laptop="emma-laptop", heard_pick=heard[1])])
    q["pick"] = {"id": "pick-laptop-1", "option": O1, "option_title": "Keyboard row paste",
                 "became": {"id": "choice-9", "title": "Keyboard paste part"}, "rested": rested,
                 "rested_on": [{"note": N1, "title": "User interview: never switches keyboards"}] if rested == "evidence" else [],
                 "by": "jonathan", "at": "2026-12-06T11:02:00Z", "version": "version-laptop-pick"}
    return q


def ans(q=OPEN_Q, can_build=False, **more):
    return dict({"switched_on": True, "can_build": can_build, "questions": [q], "open": 1, "settled": 0}, **more)


ON = {"/api/switches": {"questions": True}}
GRAPH = {"version": V1, "items": [{"id": "choice-1", "name": "Paste"}, {"id": "choice-2", "name": "Background saver"},
                                  {"id": "choice-3", "name": "Gone"}],
         "links": [], "parts": {"choice-1": "kept", "choice-2": "new", "choice-3": "dropped"}, "paths": []}


def run(a=None, hash_="#/question/" + QID, steps=(), **extra):
    answers = dict(ON, **{"/api/questions": a if a is not None else ans()})
    answers.update(extra.pop("answers", {}))
    spec = {"hash": hash_, "answers": answers, "steps": list(steps)}
    spec.update(extra)
    return run_app(spec, SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def click(qu, **attrs):
    return {"click": {"attrs": dict({"data-qu": qu}, **attrs)}}


def typed(field, value):
    return {"input": {"attrs": {"data-jf": field}, "value": value}}


STUB_SIGN = {"eval": "window.__signed = []; App.signDraft = function (id, st) { window.__signed.push([id, st]); " \
             "return Promise.resolve({ ok: true, outcome: {} }); }; 1"}
FAIL_SIGN = {"eval": "App.signDraft = function (id, st) { return Promise.resolve({ ok: false, reason: 'Not confirmed: nope.' }); }; 1"}
GET_SIGNED = {"eval": "window.__signed"}


def pick_statement(opt=O1):
    return json.dumps({"what": "change", "picks": [QID + "|" + opt + "|choice-new|evidence"]})


def drafts_ok(statement):
    return {"$status": 201, "$body": {"ok": True, "id": "version-laptop-draft", "statement": statement}}


def open_panel(*more, opt=O1, **kw):
    return run(steps=[click("pick-open", **{"data-option": opt}), *more], **kw)


# ---- 1. switch off ----
def test_switched_off_there_is_no_request_and_the_frame_draws_its_own_line():
    for switches in ({"questions": False}, {}, {"$fail": True}):
        for hash_ in ("#/question/" + QID, "#/question/new"):
            out = run_app({"hash": hash_, "answers": {"/api/switches": switches, "/api/questions": ans()},
                           "steps": [{"interval": True}, {"fire": 5000}]}, SCREEN)
            assert not [p for p in out["fetched"] if p.startswith("/api/questions")], (switches, hash_)
            assert out["posted"] == []
            assert "qu-wrap" not in out["screen"], (switches, hash_)
            # the address opens what an unknown address opens
            unknown = run_app({"hash": "#/nothing-here", "answers": {"/api/switches": switches}, "steps": [{"interval": True}]}, SCREEN)
            assert out["screen"] == unknown["screen"] and "This screen is not built yet." not in out["screen"], (switches, hash_)


def test_the_switch_turning_off_stops_the_reads():
    answers = {"/api/switches": [{"questions": True}, {"questions": False}], "/api/questions": ans()}
    out = run_app({"hash": "#/question/" + QID, "answers": answers, "steps": [{"fire": 2000}, {"fire": 5000}, {"fire": 5000}]}, SCREEN)
    n = len([p for p in out["fetched"] if p == "/api/questions"])
    assert n == 1, out["fetched"]
    assert "qu-wrap" not in out["steps"][-1]["screen"]


# ---- 2. switch on: what each state draws ----
def test_an_open_question_with_two_options():
    out = run()
    s, t = out["screen"], text(out["screen"])
    assert "/api/questions" in out["fetched"]
    assert "Which paste flow?" in t and "Jonathan asked at 10:30" in t
    assert f'data-go="#/change/{V1}"' in s
    assert "About Paste" in t
    assert t.index("Keyboard row paste") < t.index("Share sheet paste")
    assert t.count("Open") >= 2 and "Pick this" in t and s.count('data-qu="pick-open"') == 2
    assert "supports" in t and "contradicts" in t and "User interview: never switches keyboards" in t
    assert f'data-go="#/research/{N1}"' in s and f'data-go="#/research/{N2}"' in s
    assert "matthew-claude" in t and "Claude Code" in t and "matthew-laptop" in t
    assert "option/which-paste-flow-1a2b/keyboard-row-paste" in t and "/home/x/options/q/keyboard-row-paste" in t
    assert "heard the pick" not in t and "not heard yet" not in t
    assert "Build each option on its own branch" in t
    assert 'class="ni act" data-go="#/product"' in out["sb"]
    assert 'class="crumb"' in out["tb"] and "Questions" in text(out["tb"]) and "Which paste flow?" in text(out["tb"])


def test_the_crumb_cuts_a_long_title():
    q = dict(OPEN_Q, title="W" * 120)
    tb = text(run(ans(q))["tb"])
    assert "W" * 120 not in tb and "W" * 20 in tb


def test_a_question_that_is_not_here():
    t = text(run(hash_="#/question/question-laptop-nope")["screen"])
    assert "No question with this id here." in t


def test_a_picked_question_with_notes_and_set_aside_options():
    out = run(ans(picked_q()))
    s, t = out["screen"], text(out["screen"])
    assert "Picked: Keyboard row paste, joined the plan as Keyboard paste part in the change Jonathan made at 11:02" in t
    assert 'data-go="#/change/version-laptop-pick"' in s
    assert "Rested on User interview: never switches keyboards" in t and f'data-go="#/research/{N1}"' in s
    assert "Set aside and kept Share sheet paste" in t and "Set aside, kept" in t
    assert "heard the pick" in t and "not heard yet" in t
    assert "Pick this" not in t and 'data-qu="pick-open"' not in s
    assert "Build each option on its own branch" not in t
    assert "was picked" not in t   # one pick: no line about several


def test_heard_the_other_way_round():
    t = text(run(ans(picked_q(heard=(False, True))))["screen"])
    assert t.index("matthew-claude") < t.index("not heard yet") < t.index("emma-codex") < t.index("heard the pick")


def test_a_pick_that_rested_on_notes_this_laptop_does_not_hold_says_so_and_is_not_a_best_call():
    q = picked_q()
    q["pick"]["rested_on"] = []
    t = text(run(ans(q))["screen"])
    assert "Rested on notes this laptop does not hold" in t and "Best call" not in t and "nothing clear came back" not in t


def test_a_best_call_pick():
    t = text(run(ans(picked_q(rested="best call")))["screen"])
    assert "Best call nothing clear came back" in t and "Rested on" not in t


def test_two_picks_are_told():
    t = text(run(ans(picked_q(picks=2)))["screen"])
    assert "This question was picked 2 times on different laptops; the newest pick counts." in t


def test_everything_from_the_server_is_text():
    bad = "<b>x</b>"
    q = copy.deepcopy(OPEN_Q)
    q["title"] = bad
    q["options"][0]["title"] = bad
    q["options"][0]["evidence"][0]["title"] = bad
    q["options"][0]["work"][0]["agent_name"] = bad
    q["options"][0]["branch"] = bad
    out = run(ans(q))
    assert "<b>x</b>" not in out["screen"] and "&lt;b&gt;x&lt;/b&gt;" in out["screen"]
    assert "<b>x</b>" not in out["tb"]
    panel = run(ans(q), steps=[click("pick-open", **{"data-option": O1})])["screen"]
    assert "<b>x</b>" not in panel


def test_no_wording_of_signing_or_a_pronoun_for_a_person():
    s = run(ans(picked_q()), steps=[])["screen"]
    t = text(s).lower()
    assert not re.search(r"(?<![-\w])sign(ed|ing)?(?![-\w])", t)
    assert not re.search(r"\b(he|she|his|her|him|hers)\b", t)


# ---- 3. the pick panel ----
def test_pick_panel_defaults():
    out = open_panel(graph=None, answers={f"/api/graph?version={V1}": GRAPH})
    s, t = out["screen"], text(out["screen"])
    assert "Joins the plan as" in t and "What the pick rests on" in t
    assert 'data-jf="qu:as" value="Keyboard row paste"' in s
    assert 'data-jf="qu:sentence" value="Keyboard row paste: picked for Which paste flow?"' in s
    assert ">User interview: never switches keyboards</textarea>" in s
    assert re.search(r'data-note="%s" checked' % N1, s) and not re.search(r'data-note="%s" checked' % N2, s)
    assert '<option value="choice-1" selected>Paste</option>' in s   # the question's part, still live
    assert "Background saver" in s and "Gone" not in s and "the whole product" in s
    assert "Nothing clear came back: our best call" in t
    assert 'aria-disabled="true"' not in s.split('data-qu="pick-go"')[0].rsplit("<span", 1)[1]


def test_a_nested_question_part_is_not_chosen_or_listed_for_the_new_part():
    graph = dict(GRAPH, links=[{"from": "choice-2", "to": "choice-1", "link": "PART_OF"},
                               {"from": "choice-1", "to": V1, "link": "PART_OF"}])
    q = copy.deepcopy(OPEN_Q)
    q["under"] = {"id": "choice-2", "title": "Background saver"}
    s = open_panel(graph=None, answers={f"/api/graph?version={V1}": graph, "/api/questions": ans(q)})["screen"]
    panel = s.split('data-jf="qu:under"')[1].split("</select>")[0]
    assert '<option value="" selected>the whole product</option>' in panel
    assert 'value="choice-1"' in panel and 'value="choice-2"' not in panel


def test_the_part_is_the_whole_product_when_the_question_part_is_not_live():
    g = dict(GRAPH, parts={"choice-1": "dropped", "choice-2": "new"})
    s = open_panel(answers={f"/api/graph?version={V1}": g})["screen"]
    assert '<option value="" selected>the whole product</option>' in s


def confirm_btn(s):
    return s.split('data-qu="pick-go"')[0].rsplit("<span", 1)[1]


def test_confirm_needs_exactly_one_of_notes_or_best_call():
    # a note ticked, no best call: on
    assert "off" not in confirm_btn(open_panel()["screen"])
    # neither: off
    out = open_panel(click("tick", **{"data-note": N1}))
    assert "off" in confirm_btn(out["screen"]) and "not both and not neither" in text(out["screen"])
    # best call only: on, reason default says so
    out = open_panel(click("tick", **{"data-note": N1}), click("best"))
    assert "off" not in confirm_btn(out["screen"]) and "Our best call: nothing clear came back</textarea>" in out["screen"]
    # both: off
    out = open_panel(click("best"))
    assert "off" in confirm_btn(out["screen"])
    # an emptied reason: off
    out = open_panel(typed("qu:reason", ""))
    assert "off" in confirm_btn(out["screen"])


def test_a_press_on_confirm_while_off_posts_nothing():
    out = open_panel(click("tick", **{"data-note": N1}), click("pick-go"))
    assert out["posted"] == []


def test_confirm_posts_the_shape_and_confirms_the_answers_draft():
    d = drafts_ok(pick_statement())
    out = open_panel(STUB_SIGN, typed("qu:as", "Keyboard row"), typed("qu:under", "choice-2"), click("pick-go"), GET_SIGNED,
                     answers={"/api/questions/drafts": d, f"/api/graph?version={V1}": GRAPH})
    assert out["posted"] == [{"path": "/api/questions/drafts", "body": out["posted"][0]["body"]}]
    assert json.loads(out["posted"][0]["body"]) == {
        "pick": {"question": QID, "option": O1, "as": "Keyboard row", "under": "choice-2", "rested_on": [N1], "best_call": False},
        "sentence": "Keyboard row paste: picked for Which paste flow?", "reason": "User interview: never switches keyboards"}
    assert out["steps"][-1]["value"] == [["version-laptop-draft", d["$body"]["statement"]]]
    assert "Confirmed. Every AI helper hears it at its next step." in text(out["screen"])
    assert 'data-qu="pick-go"' not in out["screen"]


def test_a_best_call_posts_no_notes():
    out = open_panel(STUB_SIGN, click("tick", **{"data-note": N1}), click("best"), click("pick-go"),
                     answers={"/api/questions/drafts": drafts_ok(pick_statement())})
    body = json.loads(out["posted"][0]["body"])
    assert body["pick"]["rested_on"] == [] and body["pick"]["best_call"] is True
    assert body["reason"] == "Our best call: nothing clear came back"
    assert body["pick"]["under"] == ""


def test_notes_from_every_option_are_sent_sorted():
    out = open_panel(STUB_SIGN, click("tick", **{"data-note": N2}), click("pick-go"),
                     answers={"/api/questions/drafts": drafts_ok(pick_statement())})
    assert json.loads(out["posted"][0]["body"])["pick"]["rested_on"] == [N1, N2]
    assert 'data-note="%s"' % N2 in out["screen"] or "Confirmed." in out["screen"]


def test_a_refusal_is_shown_in_plain_words_and_nothing_is_confirmed():
    r = {"$status": 422, "$body": {"ok": False, "reason": "this question already has a pick"}}
    out = open_panel(STUB_SIGN, click("pick-go"), GET_SIGNED, answers={"/api/questions/drafts": r})
    assert "this question already has a pick" in text(out["screen"])
    assert out["steps"][-1]["value"] == [] and "Confirmed." not in out["screen"]
    r = {"$status": 409, "$body": {"ok": False, "reason": "questions are switched off on this laptop: switches.json"}}
    out = open_panel(STUB_SIGN, click("pick-go"), answers={"/api/questions/drafts": r})
    assert "questions are switched off on this laptop" in text(out["screen"])


def test_a_refused_confirm_is_shown():
    out = open_panel(FAIL_SIGN, click("pick-go"), answers={"/api/questions/drafts": drafts_ok(pick_statement())})
    assert "Not confirmed: nope." in text(out["screen"]) and "Confirmed. Every" not in out["screen"]


def test_a_draft_that_is_not_the_pick_shown_is_not_confirmed():
    out = open_panel(STUB_SIGN, click("pick-go"), GET_SIGNED, answers={"/api/questions/drafts": drafts_ok(pick_statement(O2))})
    assert out["steps"][-1]["value"] == [] and "not what was shown" in text(out["screen"])


def test_cancel_closes_the_panel():
    out = open_panel(click("pick-cancel"))
    assert "Joins the plan as" not in out["screen"]


# ---- 4. asking ----
def ask_steps(title="Which paste flow?", a="Keyboard", b="Share sheet", reason="Not decided"):
    return [typed("qu:ask-title", title), typed("qu:ask-opt-0", a), typed("qu:ask-opt-1", b), typed("qu:ask-reason", reason)]


def ask(*more, **kw):
    return run(hash_="#/question/new", steps=[*more], **kw)


def test_the_ask_form_draws():
    out = ask(answers={f"/api/graph?version={V1}": GRAPH})
    s, t = out["screen"], text(out["screen"])
    assert "Ask the team a question" in t and "Add another option" in t and "About" in t
    assert 'data-jf="qu:ask-opt-0"' in s and 'data-jf="qu:ask-opt-1"' in s and 'data-jf="qu:ask-opt-2"' not in s
    assert "the whole product" in s and "Background saver" in s and "Gone" not in s
    assert "Ask a question" in text(out["tb"])


def test_the_sentence_follows_the_title():
    s = ask(typed("qu:ask-title", "Which flow?"))["screen"]
    assert 'data-jf="qu:ask-sentence" value="Open question: Which flow?"' in s


def test_the_page_refuses_before_posting():
    cases = [
        (ask_steps(title=""), "Write the question first."),
        (ask_steps(b=""), "at least two options"),
        (ask_steps(a="", b=""), "at least two options"),
        (ask_steps(a="Keyboard", b=" keyboard "), "twice"),
        (ask_steps(reason=""), "Say why"),
    ]
    for steps, words in cases:
        out = ask(*steps, click("ask-go"))
        assert words in text(out["screen"]), (steps, text(out["screen"]))
        assert out["posted"] == [], steps


def test_the_ask_posts_the_shape_confirms_and_goes_to_the_new_question():
    new_id = "question-laptop-ffff0000"
    st = json.dumps({"what": "change", "asks": [new_id + "|choice-2|Which paste flow?"]})
    newq = dict(copy.deepcopy(OPEN_Q), id=new_id)
    answers = {"/api/questions": [ans(OPEN_Q), ans(OPEN_Q), {"questions": [newq, OPEN_Q]}],
               "/api/questions/drafts": drafts_ok(st), f"/api/graph?version={V1}": GRAPH,
               "/api/changes": {"changes": [{"id": V1, "sentence": "s", "idea": "Clipboard", "idea_id": "idea-laptop-i1",
                                             "signer": "jonathan", "at": "2026-11-28T12:00:00Z", "current": True, "replaces": []}]}}
    out = ask(STUB_SIGN, *ask_steps(), typed("qu:ask-under", "choice-2"), click("add-opt"), typed("qu:ask-opt-2", "Menu bar"),
              click("ask-go"), {"fire": 5000}, {"fire": 5000}, GET_SIGNED, answers=answers)
    assert json.loads(out["posted"][0]["body"]) == {
        "ask": {"title": "Which paste flow?", "under": "choice-2", "options": ["Keyboard", "Share sheet", "Menu bar"]},
        "sentence": "Open question: Which paste flow?", "reason": "Not decided", "idea": "idea-laptop-i1"}
    assert out["steps"][-1]["value"] == [["version-laptop-draft", st]]
    assert out["hash"] == "#/question/" + new_id
    assert "No question with this id here." not in text(out["screen"]) and "Which paste flow?" in out["screen"]


def test_it_waits_for_the_read_to_hold_the_new_question():
    new_id = "question-laptop-ffff0000"
    st = json.dumps({"what": "change", "asks": [new_id + "|" + "|T"]})
    out = ask(STUB_SIGN, *ask_steps(), click("ask-go"), answers={"/api/questions": ans(OPEN_Q), "/api/questions/drafts": drafts_ok(st)})
    assert out["hash"] == "#/question/new" and "Confirmed. Every AI helper hears it at its next step." in text(out["screen"])


def test_an_ask_refusal_and_option_limits():
    r = {"$status": 422, "$body": {"ok": False, "reason": "the idea has two current versions"}}
    out = ask(STUB_SIGN, *ask_steps(), click("ask-go"), answers={"/api/questions/drafts": r})
    assert "the idea has two current versions" in text(out["screen"])
    out = ask(*[click("add-opt")] * 14)
    assert out["screen"].count('data-jf="qu:ask-opt-') == 12 and "Add another option" not in out["screen"]
    out = ask(click("add-opt"), click("del-opt", **{"data-i": "2"}))
    assert 'data-jf="qu:ask-opt-2"' not in out["screen"]


# ---- 5. building ----
def test_without_can_build_each_option_has_its_claim_line_and_a_copy_button():
    out = run(ans(can_build=False, copy_dir="/home/x/team/copy"))
    s, t = out["screen"], text(out["screen"])
    assert CLAIM1 in t and CLAIM2 in t       # the server's whole line, as it is
    assert s.count('data-qu="copy"') == 2 and 'data-qu="build"' not in s
    out3 = run(ans(can_build=False), steps=[click("copy", **{"data-option": O1})])
    assert "Copied" in out3["screen"]


def test_an_option_without_a_claim_line_draws_no_claim_block():
    q = copy.deepcopy(OPEN_Q)
    for o in q["options"]:
        del o["claim"]
    s = run(ans(q, can_build=False, copy_dir="/home/x/team/copy"))["screen"]
    assert 'data-qu="copy"' not in s and "claim" not in text(s)


def test_with_can_build_the_button_posts_to_the_right_path():
    recs = [{"option": O1, "branch": "option/x/text", "folder": "/f/text"}, {"option": O2, "branch": "option/x/email", "folder": "/f/email"}]
    out = run(ans(can_build=True), steps=[click("build")],
              answers={f"/api/questions/{QID}/build": {"$status": 202, "$body": {"ok": True, "records": recs}}})
    assert out["posted"][0]["path"] == f"/api/questions/{QID}/build"
    t = text(out["screen"])
    assert "option/x/text" in t and "/f/email" in t and "claim --copy" not in t
    assert "Keyboard row paste \u00b7 option/x/text \u00b7 /f/text" in t and "Share sheet paste \u00b7 option/x/email" in t
    r = {"$status": 422, "$body": {"ok": False, "reason": "the page server was started without --project, so it cannot make branches"}}
    out = run(ans(can_build=True), steps=[click("build")], answers={f"/api/questions/{QID}/build": r})
    assert "started without --project" in text(out["screen"])


def test_the_build_button_is_not_drawn_without_can_build():
    s = run(ans(can_build=False))["screen"]
    assert 'data-qu="build"' not in s
