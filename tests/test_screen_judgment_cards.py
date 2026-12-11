"""The judgment cards (src/gatekeeper/app/app.js `App.judgeCards`) in the places they appear: New change's "Before the cut" and the Event screen's "Before the
write-up" (docs/app-screens.md, docs/talk.md). Run in node through tests/js/app_harness.cjs on made-up answers in the shape of
GET /api/research's `scorecard` and of GET /api/talk/chat."""

import json
import re

import pytest

from test_pageserver import run_app
from test_screen_event import answer as event_answer
from test_screen_scorecard import BAD, CHECK, YES, ans, line, text

SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""
VER = "version-laptop-q7x2k9ab"
EVIDENCE = {"for": [{"id": "n2", "title": "History win", "summary": "One thing working beat a pile."}],
            "against": [{"id": "n1", "title": "Nobody asked", "summary": "No one wanted it."}],
            "about": [{"id": "n4", "title": "A talk", "summary": "A judge's talk."}],
            "rivals": [{"id": "n3", "title": "Rival entry", "summary": "Closest rival."}]}
USE = line("l-use", "Usefulness", "judgment", waiting=True, evidence=EVIDENCE, card={"id": "card-1", "question": "Would people use this?", "at": "2026-12-05T11:00:00Z"},
           question="Would people use this?")
CRE = line("l-cre", "Creativity", "judgment", points=10, waiting=True, question="Is this actually creative?")
REL = line("l-rel", "Relate", "mixed", waiting=True)
FN = line("l-fn", "Functionality", "checkable", check=CHECK)
RUN = {"id": "run-1", "at": "2026-12-05T11:00:00Z", "idea": "idea-1", "report": {"id": "report-1", "at": "2026-12-05T12:00:00Z", "stopped_by": "saturation",
                                                                                      "text": "t", "suggestions": [], "marks": []}}


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def research(lines, runs=(RUN,), **kw):
    return ans(lines, runs=list(runs), **kw)


def pick(line_id, answer):
    return {"click": {"attrs": {"data-jc": "pick", "data-line": line_id, "data-answer": answer}}}


def words(line_id, value):
    return {"input": {"attrs": {"data-jf": line_id}, "value": value}}


def confirm(line_id):
    return {"click": {"attrs": {"data-jc": "confirm", "data-line": line_id}}}


def statement(line_id="l-use", answer="yes", w="Yes, they would.", evidence=("n1", "n2", "n3", "n4"), replaces=""):
    return json.dumps({"what": "judgment", "person": "jonathan", "copy": "laptop", "judgment": "judgment-laptop-abc", "line": line_id, "answer": answer,
                       "words": w, "evidence": list(evidence), "replaces": replaces}, sort_keys=True)


def drafted(**kw):
    return {"/api/judgments/drafts": {"$status": 201, "$body": {"ok": True, "id": "judgment-laptop-abc", "statement": statement(**kw)}}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


# ---- moment 2: New change's review ----

def new_answers(lines, on=True, notes=()):
    graph = {"version": VER, "items": [{"id": "c1", "name": "Account sign-in", "kind": "Choice"}], "parts": {"c1": "kept"},
             "links": [{"link": "PART_OF", "from": "c1", "to": VER}], "paths": []}
    st = {"what": "change", "person": "jonathan", "sentence": "Cut it", "reason": "Why", "replaces": VER, "goes": ["c1"], "stays": [], "adds": []}
    return {"/api/research": research(lines, notes=list(notes)), "/api/switches": {"research": on},
            "/api/graph?version=" + VER: graph, "/api/passkey": {"person": "jonathan", "state": "admitted", "fingerprint": None, "slip_origin": None},
            "/api/drafts": {"$status": 201, "$body": {"id": "draft-1", "statement": json.dumps(dict(st, **({} if on else {})))}},
            "/api/drafts/draft-1/preview": {"$status": 200, "$body": {"preview": {"agents": []}}}}


def drop_steps(goes=True):
    s = [{"input": {"attrs": {"data-f": "sentence"}, "value": "Cut it"}}, {"input": {"attrs": {"data-f": "reason"}, "value": "Why"}}]
    if goes:
        s.append({"click": {"attrs": {"data-nw": "drop", "data-id": "c1"}}})
    return s + [{"click": {"attrs": {"data-nw": "review"}}}]


def new(a, steps, files=()):
    return run_app({"hash": "#/new", "person": "jonathan", "answers": a, "steps": steps}, *files, "screen-new.js")


def test_before_the_cut_shows_the_cards_when_the_draft_drops_a_part_and_one_waits():
    out = new(new_answers([USE, CRE, FN]), drop_steps())
    s = out["screen"]
    assert "You are about to confirm" in s and "Before the cut" in text(s) and s.count('class="jc-card"') == 2
    assert "Would people use this?" in text(s) and 'data-nw="sign"' in s   # signing is not blocked


def test_before_the_cut_is_absent_when_nothing_is_dropped_nothing_waits_or_the_switch_is_off():
    a = new_answers([USE])
    a["/api/drafts"]["$body"]["statement"] = json.dumps({"what": "change", "person": "jonathan", "sentence": "x", "reason": "y", "replaces": VER, "goes": [], "stays": ["c1"], "adds": []})
    assert "Before the cut" not in new(a, drop_steps(goes=False))["screen"]
    done = line("l-use", "Usefulness", "judgment", judgment=YES)
    assert "Before the cut" not in new(new_answers([done, FN]), drop_steps())["screen"]
    assert "Before the cut" not in new(new_answers([USE], on=False), drop_steps())["screen"]


def test_a_card_in_the_review_signs_without_touching_the_change(stub):
    steps = drop_steps() + [pick("l-use", "yes"), words("l-use", "Yes, they would."), confirm("l-use"), {"eval": "window.signCalls.length"}]
    a = new_answers([USE])
    a.update(drafted())
    out = new(a, steps, files=[stub])
    assert out["values"][-1] == 1
    assert [p["path"] for p in out["posted"]].count("/api/judgments/drafts") == 1 and "/api/drafts/draft-1/sign" not in [p["path"] for p in out["posted"]]


def test_open_in_new_change_prefills_the_reason_and_ticks_the_evidence_notes():
    no = dict(YES, id="judgment-9", answer="no", words="Nobody would use it.", evidence=[{"id": "n1", "title": "Nobody asked"}])
    notes = [{"id": "n1", "title": "Nobody asked", "summary": "No one wanted it."}, {"id": "n2", "title": "Other", "summary": "s"}]
    a = new_answers([line("l-use", "Usefulness", "judgment", judgment=no)], notes=notes)
    out = run_app({"hash": "#/new/judgment/judgment-9", "person": "jonathan", "answers": a}, "screen-new.js")
    s = out["screen"]
    assert ">Nobody would use it.</textarea>" in s and "Started from your “no” on Usefulness" in text(s)
    assert s.count('aria-checked="true"') == 1 and "Nobody asked" in s and 'data-nw="based"' in s
    assert 'data-f="sentence"' in s and "></textarea>" in s   # the sentence stays the person's to write


def test_a_judgment_that_is_not_a_no_or_not_there_says_so_and_fills_nothing():
    yes = dict(YES, id="judgment-9")
    a = new_answers([line("l-use", "Usefulness", "judgment", judgment=yes)])
    s = run_app({"hash": "#/new/judgment/judgment-9", "person": "jonathan", "answers": a}, "screen-new.js")["screen"]
    assert "not in the research record any more" in text(s)
    off = run_app({"hash": "#/new/judgment/judgment-9", "person": "jonathan", "answers": new_answers([line("l-use", "Usefulness", "judgment", judgment=dict(YES, id="judgment-9", answer="no"))], on=False)}, "screen-new.js")["screen"]
    assert "Started from your" not in off and "not in the research record" not in off


# ---- moment 3: the Event screen ----

def event_run(lines, steps=(), on=True, extra=None, files=()):
    answers = {"/api/event": event_answer(), "/api/assistant": {"source": "none", "model": "m", "relay_host": None},
               "/api/research": research(lines), "/api/switches": {"research": on}}
    answers.update(extra or {})
    return run_app({"hash": "#/event", "person": "jonathan", "answers": answers, "steps": list(steps)}, *files, "screen-event.js")


def test_before_the_write_up_is_one_line_that_counts_the_lines_with_no_answer_and_points_nowhere():
    done = line("l-cre", "Creativity", "judgment", points=10, judgment=YES)
    s = event_run([USE, done, REL, FN])["screen"]
    t = text(s)
    assert "Before the write-up 2 lines have no answer from you yet." in t and "Talk" not in t and "data-go=\"#/talk" not in s
    assert "Research" not in t and 'data-go="#/research"' not in s and s.count('id="ev-write"') == 1   # no pointer to Research any more
    assert 'class="jc-card' not in s and "Evidence" not in t[t.index("Before the write-up"):]
    one = text(event_run([USE, done])["screen"])
    assert "1 line has no answer from you yet." in one
    every = text(event_run([done])["screen"])
    assert "Nothing is waiting for you. Every answer is above, beside its line." in every


def test_before_the_write_up_is_absent_with_the_switch_off_or_no_judgment_lines_and_no_research_is_asked_off():
    out = event_run([USE], on=False)
    assert "Before the write-up" not in out["screen"] and "/api/research" not in out["fetched"]
    assert "Before the write-up" not in event_run([FN])["screen"]


def test_the_event_screen_draws_no_card_and_no_research_words_with_the_switch_off():
    off = event_run([USE], on=False)["screen"]
    assert "Research" not in text(off) and 'data-go="#/research"' not in off and "ev-ptr" not in off
