"""The judgment cards (src/gatekeeper/app/app.js `App.judgeCards`) in the three places they appear: the Research screen's
"Your turn", New change's "Before the cut" and the Event screen's "Before the write-up" (docs/app-screens.md). Run in node
through tests/js/app_harness.cjs on made-up answers in the shape of GET /api/research's `scorecard`."""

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


def go(a, steps=(), on=True, extra=None, files=()):
    answers = {"/api/research": a, "/api/switches": {"research": on}}
    answers.update(extra or {})
    return run_app({"hash": "#/research", "answers": answers, "steps": list(steps), "person": "jonathan"}, *files, "screen-research.js")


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


# ---- moment 1: the Research screen ----

def test_your_turn_shows_with_a_report_and_waiting_lines_and_counts_them():
    s = go(research([USE, CRE, FN]))["screen"]
    t = text(s)
    assert "Your turn 2 questions wait for the team" in t and s.count('class="jc-card"') == 2
    assert "1 question waits for the team" in text(go(research([USE, FN]))["screen"])
    assert s.index('id="rs-turn"') < s.index('id="rs-sc"') < s.index('id="rs-crew"')   # the questions lead the main column; the scorecard and the crew sit in the right column


def test_your_turn_is_absent_without_a_report_without_waiting_lines_and_with_the_switch_off():
    assert "Your turn" not in go(research([USE], runs=[]))["screen"]
    assert "Your turn" not in go(research([USE], runs=[dict(RUN, report=None)]))["screen"]
    done = line("l-use", "Usefulness", "judgment", judgment=YES)
    assert "Your turn" not in go(research([done, FN]))["screen"]
    assert "Your turn" not in go(research([USE]), on=False)["screen"]
    # only the newest run counts
    assert "Your turn" not in go(research([USE], runs=[dict(RUN, report=None), RUN]))["screen"]


def test_a_card_has_the_line_its_words_the_evidence_in_four_groups_the_question_the_choices_a_box_and_confirm():
    s = go(research([USE]))["screen"]
    t = text(s)
    assert "Usefulness" in t and "20 points" in t and "Usefulness (20 points): the contest's words." in t
    for group in ("For", "Against", "About", "Rival entries"):
        assert group in t
    for nid in ("n1", "n2", "n3", "n4"):
        assert 'data-go="#/research/' + nid + '"' in s
    assert "History win" in t and "Closest rival." in t and "Would people use this?" in t
    for a in ("Yes", "No", "Unsure"):
        assert 'data-answer="' + a.lower() + '"' in s
    assert 'data-jf="l-use"' in s and 'data-jc="confirm"' in s and 'class="btn pri off"' in s


def test_a_question_with_none_from_the_server_is_the_default():
    bare = line("l-use", "Usefulness", "judgment", waiting=True, question=None)
    assert "Is this actually usefulness?" in text(go(research([bare]))["screen"])


def test_confirm_needs_an_answer_and_words_and_posts_nothing_without_them(stub):
    out = go(research([USE]), [confirm("l-use"), pick("l-use", "yes"), confirm("l-use")], files=[stub])
    assert out["posted"] == []
    out = go(research([USE]), [words("l-use", "   "), pick("l-use", "yes"), confirm("l-use")], files=[stub])
    assert out["posted"] == []
    assert 'class="btn pri off"' in out["steps"][1]["screen"] and 'class="btn pri"' not in out["steps"][1]["screen"]


def test_confirm_posts_the_draft_with_all_the_evidence_sorted_and_the_card_then_signs_it_through_app_signdraft(stub):
    out = go(research([USE]), [pick("l-use", "yes"), words("l-use", "Yes, they would."), confirm("l-use"), {"eval": "window.signCalls"}],
             extra=drafted(), files=[stub])
    assert posts(out) == [("/api/judgments/drafts", {"line": "l-use", "answer": "yes", "words": "Yes, they would.", "evidence": ["n1", "n2", "n3", "n4"], "card": "card-1"})]
    assert out["values"][-1] == [["judgment-laptop-abc", statement()]]
    s = out["steps"][-1]["screen"]
    assert "Yes, they would." in text(s) and 'data-jc="confirm"' not in s   # folded to the answer


def test_a_current_judgment_is_replaced_and_a_line_with_no_card_sends_no_card_key(stub):
    cur = dict(YES, id="judgment-old", answer="no")
    stale = line("l-cre", "Creativity", "judgment", points=10, waiting=True, judgment=cur, evidence={"for": [], "against": [], "about": [], "rivals": []})
    out = go(research([stale]), [pick("l-cre", "unsure"), words("l-cre", "Not sure."), confirm("l-cre")],
             extra=drafted(line_id="l-cre", answer="unsure", w="Not sure.", evidence=(), replaces="judgment-old"), files=[stub])
    assert posts(out) == [("/api/judgments/drafts", {"line": "l-cre", "answer": "unsure", "words": "Not sure.", "evidence": [], "replaces": "judgment-old"})]


def test_a_refusal_is_shown_and_nothing_is_signed(stub):
    extra = {"/api/judgments/drafts": {"$status": 422, "$body": {"ok": False, "reason": "that line is not in the event"}}}
    out = go(research([USE]), [pick("l-use", "yes"), words("l-use", "ok"), confirm("l-use"), {"eval": "window.signCalls"}], extra=extra, files=[stub])
    assert "that line is not in the event" in text(out["steps"][2]["screen"]) and out["values"][-1] == []


def test_a_draft_that_is_not_the_answer_shown_is_not_signed(stub):
    out = go(research([USE]), [pick("l-use", "yes"), words("l-use", "Yes, they would."), confirm("l-use"), {"eval": "window.signCalls"}],
             extra=drafted(answer="no"), files=[stub])
    assert "the server’s draft is not the answer shown" in text(out["steps"][2]["screen"]) and out["values"][-1] == []


def test_a_person_without_a_passkey_is_told_so(stub):
    steps = [{"eval": "window.signAnswer = { ok: false, passkey: true, reason: 'person slip missing' }"}, pick("l-use", "yes"), words("l-use", "Yes, they would."), confirm("l-use")]
    out = go(research([USE]), steps, extra=drafted(), files=[stub])
    assert "You have no admitted passkey on this page" in text(out["steps"][-1]["screen"])


def test_after_a_signed_no_the_card_offers_open_in_new_change_once_the_server_reads_it_back(stub):
    no = dict(YES, id="judgment-laptop-abc", answer="no", words="Nobody would.", evidence=[{"id": "n1", "title": "Nobody asked"}])
    after = research([line("l-use", "Usefulness", "judgment", judgment=no, evidence=EVIDENCE)])
    before = research([USE])
    out = run_app({"hash": "#/research", "person": "jonathan", "answers": {"/api/research": [before, after], "/api/switches": {"research": True}, **drafted(answer="no", w="Nobody would.")},
                   "steps": [pick("l-use", "no"), words("l-use", "Nobody would."), confirm("l-use"), {"fire": 3000}]}, stub, "screen-research.js")
    s = out["steps"][-1]["screen"]
    assert "Open in New change" in s and 'data-go="#/new/judgment/judgment-laptop-abc"' in s
    pending = go(before, [pick("l-use", "no"), words("l-use", "Nobody would."), confirm("l-use")], extra=drafted(answer="no", w="Nobody would."), files=[stub])
    assert "Open in New change" not in pending["steps"][-1]["screen"] and "Confirmed. This page reads it back" in text(pending["steps"][-1]["screen"])


def test_an_answered_card_can_be_changed_and_one_answered_this_visit_keeps_the_section(stub):
    out = go(research([USE]), [pick("l-use", "yes"), words("l-use", "Yes, they would."), confirm("l-use")], extra=drafted(), files=[stub])
    assert "All questions answered" in text(out["steps"][-1]["screen"])


def old_answer(answer="yes", words_="People would use it.", **kw):
    return line("l-use", "Usefulness", "judgment", judgment=dict(YES, id="judgment-old", answer=answer, words=words_), evidence=EVIDENCE, **kw)


def reopen(line_id):
    return {"click": {"attrs": {"data-jc": "reopen", "data-line": line_id}}}


def test_an_answer_from_an_earlier_visit_is_changed_from_its_how_we_know_fold_and_confirm_replaces_it(stub):
    answered = research([old_answer(), FN])
    s = go(answered)["screen"]
    fold = s[s.index('data-fold="know:l-use"'):]
    assert 'data-jc="reopen" data-line="l-use"' in fold[:fold.index("</details>")] and "Change my answer" in text(s)
    assert "Your turn" not in s and 'data-jf="l-use"' not in s   # nothing is open until the person asks
    out = go(answered, [reopen("l-use"), pick("l-use", "no"), confirm("l-use")], extra=drafted(answer="no", w="People would use it.", replaces="judgment-old", evidence=("n1", "n2", "n3", "n4")), files=[stub])
    opened = out["steps"][0]["screen"]
    assert 'data-jf="l-use"' in opened and "People would use it.</textarea>" in opened and "Change an answer" in text(opened) and 'class="jc-card"' in opened
    assert posts(out)[0][1]["replaces"] == "judgment-old" and posts(out)[0][1]["answer"] == "no"


def test_changing_an_answer_works_with_no_crew_report_and_a_no_offers_open_in_new_change():
    no = old_answer(answer="no", words_="Nobody would.")
    s = go(research([no], runs=[]))["screen"]
    assert 'data-go="#/new/judgment/judgment-old"' in s and "Open in New change" in text(s)
    assert 'data-jf="l-use"' in go(research([no], runs=[]), [reopen("l-use")])["steps"][0]["screen"]
    assert "Open in New change" not in go(research([old_answer()]))["screen"]


def test_a_line_waiting_on_newer_evidence_has_its_card_and_no_change_button_in_the_fold():
    s = go(research([old_answer(waiting=True)]))["screen"]
    assert 'data-jf="l-use"' in s and s.count('data-jc="reopen"') == 0


def test_everything_from_the_server_is_escaped_in_the_cards():
    evil = line("l-use", BAD, "judgment", waiting=True, question=BAD, words=BAD,
                evidence={"for": [{"id": "n1", "title": BAD, "summary": BAD}], "against": [], "about": [], "rivals": []})
    s = go(research([evil]))["screen"]
    assert "<img" not in s and s.count("&lt;img src=x onerror=alert(1)&gt;") >= 5
    folded = line("l-use", "Usefulness", "judgment", judgment=dict(YES, words=BAD, by=BAD))
    s = go(research([folded]), [{"click": {"attrs": {"data-jc": "reopen", "data-line": "l-use"}}}])["steps"][-1]["screen"]
    assert "<img" not in s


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


def test_before_the_write_up_is_one_line_that_says_where_the_waiting_questions_are_and_counts_them():
    done = line("l-cre", "Creativity", "judgment", points=10, judgment=YES)
    s = event_run([USE, done, REL, FN])["screen"]
    t = text(s)
    assert "Before the write-up 2 questions wait for you in Talk\u2019s waiting things." in t
    assert "Research" not in t and 'data-go="#/research"' not in s and s.count('id="ev-write"') == 1   # no pointer to Research any more
    assert 'class="jc-card' not in s and "Evidence" not in t[t.index("Before the write-up"):]
    one = text(event_run([USE, done])["screen"])
    assert "1 question waits for you in Talk\u2019s waiting things." in one
    every = text(event_run([done])["screen"])
    assert "Nothing is waiting for you. Every answer is above, beside its line." in every


def test_before_the_write_up_is_absent_with_the_switch_off_or_no_judgment_lines_and_no_research_is_asked_off():
    out = event_run([USE], on=False)
    assert "Before the write-up" not in out["screen"] and "/api/research" not in out["fetched"]
    assert "Before the write-up" not in event_run([FN])["screen"]


def test_the_event_screen_draws_no_card_and_no_research_words_with_the_switch_off():
    off = event_run([USE], on=False)["screen"]
    assert "Research" not in text(off) and 'data-go="#/research"' not in off and "ev-ptr" not in off
