"""The Event screen's drafted marks (the crew's stand-in judge), run in node through tests/js/app_harness.cjs on made-up
answers in the shape of GET /api/event and GET /api/research (docs/app-screens.md)."""

import copy
import json
import re

import pytest

from gatekeeper import event
from test_pageserver import run_app
from test_screen_event import SCREEN, SIGN_STUB, answer, click, spec, text

BAD = "<img src=x onerror=alert(1)>"


def mark(thing, target, why="It is the main screen.", tn=None, gn=None):
    return {"thing": {"id": thing, "kind": "Choice", "name": tn or thing}, "target": {"id": target, "kind": "ScoringLine", "name": gn or target}, "why": why}


MARKS = [mark("c-cal", "line-1", "Already signed.", "Calendar view", "Usefulness"),
         mark("c-match", "line-2", "Shift tables are the fresh part.", "Shift tables", "Creativity"),
         mark("s2", "item-2", "The step shows the repository.", "See the shift tables", "A link to the repository."),
         mark("c-gone", "line-1", "Gone part.", "Old part", "Usefulness"),
         mark("c-match", "line-2", "A second time.", "Shift tables", "Creativity")]


def report(marks=MARKS, idea="idea-1", rid="report-1"):
    return {"id": "run-" + rid, "at": "2026-12-05T11:00:00Z", "idea": idea, "report": {"id": rid, "at": "2026-12-05T12:00:00Z", "stopped_by": "saturation",
                                                                                       "text": "t", "suggestions": [], "marks": marks}}


def research(*runs):
    return {"kinds": True, "command": "x", "notes": [], "queries": [], "crew": {"can_start": True, "defaults": {}, "jobs": []}, "runs": list(runs)}


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def go(steps=(), res=None, on=True, ans=None, extra=None, files=()):
    x = {"/api/research": research(report()) if res is None else res, "/api/switches": {"research": on}}
    x.update(extra or {})
    return run_app(spec(ans, steps, extra=x), *files, SCREEN)


def toggle(thing, target):
    return click("cm-toggle", key=thing + "|" + target)


def drafted_body(marks, rid="answers-laptop-1"):
    return {"ok": True, "id": rid, "statement": event.build_answers("maya", "laptop", rid, "idea-1", "event-1", marks, "answers-1")}


def test_the_newest_reports_marks_show_unsigned_each_ticked_with_its_why():
    out = go()
    s = out["screen"]
    t = text(s)
    assert "Marks drafted by the crew’s judge" in t and "Not confirmed yet" in t and "Nothing here is confirmed" in t
    assert "“Shift tables” answers or shows “Creativity”" in t and "Shift tables are the fresh part." in t
    assert "“See the shift tables” answers or shows “A link to the repository.”" in t and "The step shows the repository." in t
    assert s.count('role="checkbox"') == 4 and s.count('aria-checked="true"') == 3   # the left-out mark has no tick; the duplicate is shown once
    assert "Already in the confirmed list." in t and "no longer there, so this mark is left out" in t
    assert "Confirm 2 marks" in t and "A second time." not in t
    assert out["fetched"].count("/api/research") >= 1


def test_confirm_drafts_the_ticked_marks_merged_with_the_current_list_and_signs_through_sign_draft(stub):
    merged = [["c-cal", "line-1"], ["c-match", "line-2"], ["s1", "item-1"], ["s2", "item-2"]]
    body = drafted_body([tuple(m) for m in merged])
    out = go([click("cm-confirm"), {"eval": "window.signCalls"}], extra={"/api/answers/drafts": {"$status": 201, "$body": body}}, files=[stub])
    assert [(p["path"], json.loads(p["body"])) for p in out["posted"]] == [("/api/answers/drafts", {"marks": merged, "idea": "idea-1"})]
    assert out["values"][-1] == [["answers-laptop-1", body["statement"]]]
    assert "Confirmed. The ticked marks are now in the answers list." in text(out["steps"][-2]["screen"])


def test_an_unticked_mark_is_left_out_and_no_mark_goes_twice(stub):
    merged = [["c-cal", "line-1"], ["s1", "item-1"], ["s2", "item-2"]]
    body = drafted_body([tuple(m) for m in merged])
    out = go([toggle("c-match", "line-2"), click("cm-confirm"), {"eval": "window.signCalls"}],
             extra={"/api/answers/drafts": {"$status": 201, "$body": body}}, files=[stub])
    assert 'aria-checked="false"' in out["steps"][0]["screen"] and "Confirm 1 mark" in text(out["steps"][0]["screen"])
    assert json.loads(out["posted"][0]["body"])["marks"] == merged
    assert len(out["values"][-1]) == 1
    both = go([toggle("c-match", "line-2"), toggle("s2", "item-2")])
    assert "Nothing new is ticked." in text(both["steps"][-1]["screen"]) and "btn pri off" in both["steps"][-1]["screen"]
    again = go([toggle("c-match", "line-2"), toggle("c-match", "line-2")])
    assert "Confirm 2 marks" in text(again["steps"][-1]["screen"])


def test_a_mark_whose_part_is_gone_cannot_be_ticked():
    out = go([toggle("c-gone", "line-1")])
    assert "Confirm 2 marks" in text(out["steps"][0]["screen"])


def test_nothing_is_shown_with_no_report_no_marks_another_idea_or_the_switch_off():
    cases = [research(), research(report([])), research(report(idea="idea-other")),
             research({"id": "run-9", "at": "2026-12-05T11:00:00Z", "idea": "idea-1", "report": None}),
             {"$fail": True}, {"kinds": False, "runs": []}]
    for res in cases:
        s = go(res=res)["screen"]
        assert "crew" not in text(s) and "Confirm" not in text(s) and "cm-confirm" not in s, res
        assert "Relate Hackathon" in s
    out = go(on=False)
    assert "crew" not in text(out["screen"]) and "/api/research" not in out["fetched"]


def test_switched_off_the_screen_is_exactly_the_screen_without_the_research_answer():
    off = go(on=False)["screen"]
    plain = run_app(spec(None, []), SCREEN)["screen"]
    assert off == plain


def test_the_newest_report_for_the_idea_wins():
    older = report([mark("c-match", "line-2", "Old why")], rid="report-0")
    s = go(res=research(report([mark("s2", "item-2", "New why")], rid="report-2"), older))["screen"]
    assert "New why" in s and "Old why" not in s


def test_a_refusal_is_shown_and_nothing_is_signed(stub):
    out = go([click("cm-confirm"), {"eval": "window.signCalls"}],
             extra={"/api/answers/drafts": {"$status": 409, "$body": {"ok": False, "reason": "no event has been confirmed yet"}}}, files=[stub])
    assert "no event has been confirmed yet" in text(out["steps"][0]["screen"]) and out["values"][-1] == []


def test_a_draft_that_is_not_the_marks_shown_is_not_signed(stub):
    other = drafted_body([("c-cal", "line-1")])
    out = go([click("cm-confirm"), {"eval": "window.signCalls"}], extra={"/api/answers/drafts": {"$status": 201, "$body": other}}, files=[stub])
    assert "the server’s draft is not the marks shown" in text(out["steps"][0]["screen"]) and out["values"][-1] == []


def test_a_person_without_a_passkey_is_told_so(stub):
    merged = [("c-cal", "line-1"), ("c-match", "line-2"), ("s1", "item-1"), ("s2", "item-2")]
    extra = {"/api/answers/drafts": {"$status": 201, "$body": drafted_body(merged)}}
    out = go([{"eval": "window.signAnswer = { ok: false, passkey: true, reason: 'person slip missing' }"}, click("cm-confirm")], extra=extra, files=[stub])
    assert "You have no admitted passkey on this page" in text(out["steps"][-1]["screen"])
    out = go([{"eval": "window.signAnswer = { ok: false, reason: 'Not confirmed: the passkey was not used.' }"}, click("cm-confirm")], extra=extra, files=[stub])
    assert "Not confirmed: the passkey was not used." in text(out["steps"][-1]["screen"])


def test_everything_from_the_server_is_escaped():
    res = research(report([mark("c-match", "line-2", BAD, BAD, BAD)]))
    s = go(res=res)["screen"]
    assert "<img" not in s and s.count("&lt;img src=x onerror=alert(1)&gt;") >= 3


def test_an_earlier_signed_mark_that_no_longer_fits_is_named_before_confirm(stub):
    ans = answer(marks=[["c-cal", "line-1"], ["c-gone", "line-1"], ["s1", "item-1"]])
    out = go(ans=ans)
    t = text(out["screen"])
    assert "1 earlier mark left out of the new list because the part, step, line or item is no longer there: “c-gone” answering or showing “Usefulness”." in t
    assert t.index("left out of the new list") < t.index("Confirm 2 marks")
    body = drafted_body([("c-cal", "line-1"), ("c-match", "line-2"), ("s1", "item-1"), ("s2", "item-2")])
    both = go([click("cm-confirm")], ans=ans, extra={"/api/answers/drafts": {"$status": 201, "$body": body}}, files=[stub])
    assert ["c-gone", "line-1"] not in json.loads(both["posted"][0]["body"])["marks"]


def test_no_left_out_line_when_every_earlier_mark_fits():
    assert "left out of the new list" not in text(go()["screen"])
