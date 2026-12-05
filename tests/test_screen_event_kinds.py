"""The Event screen's editor: a three-way choice for each scoring line (checkable, judgment, mixed), and what the draft request
carries (docs/app-screens.md, "Event"). Run in node through tests/js/app_harness.cjs."""

import json

from test_screen_event import SCREEN, answer, click, run_app, spec, statement, text, type_into

SWITCH = {"/api/switches": {"research": True}, "/api/research": {"kinds": True, "command": "x", "notes": [], "queries": [], "runs": []}}
REFUSE = {"/api/event/drafts": {"$status": 422, "$body": {"ok": False, "reason": "no"}}}


def kind(key, which):
    return click("ln-kind", key=key, kind=which)


def go(steps, on=True, ans=None, extra=None):
    x = dict(REFUSE)
    if on:
        x.update(SWITCH)
    else:
        x["/api/switches"] = {"research": False}
    x.update(extra or {})
    return run_app(spec(ans, steps, extra=x), SCREEN)


def drafts(out):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/event/drafts"]


def test_each_line_has_a_three_way_choice_and_one_plain_line_says_what_each_means():
    s = go([click("edit")])["steps"][-1]["screen"]
    t = text(s)
    assert s.count('data-ev="ln-kind"') == 6 and s.count('role="radiogroup"') == 2
    for word in ("Checkable", "Judgment", "Mixed"):
        assert t.count(word) >= 2
    assert "Checkable: facts the AI can check with proof." in t and "Judgment: taste, the team decides." in t
    assert "Mixed: the AI lists the facts, the team judges." in t
    assert s.count('aria-checked="true"') == 0   # none chosen


def test_a_choice_shows_a_mark_and_a_word_and_pressing_it_again_clears_it():
    out = go([click("edit"), kind(1, "judgment"), kind(1, "mixed"), kind(2, "checkable"), kind(2, "checkable")])
    s = out["steps"][2]["screen"]
    assert s.count('aria-checked="true"') == 1 and "✓" in s and 'data-kind="mixed"' in s
    assert out["steps"][-1]["screen"].count('aria-checked="true"') == 1


def test_the_draft_request_carries_line_kinds_for_the_lines_with_a_choice_only():
    out = go([click("edit"), kind(1, "checkable"), kind(2, "judgment"), kind(2, "judgment"), click("ed-review")])
    body = drafts(out)[0]
    assert body["line_kinds"] == {"line-1": "checkable"}
    assert [l.get("kind") for l in body["lines"]] == ["checkable", None]   # the row carries its kind too; an unchosen row has no key


def test_with_none_chosen_the_request_has_no_line_kinds_key():
    assert "line_kinds" not in drafts(go([click("edit"), click("ed-review")]))[0]


def test_a_new_and_a_changed_line_carry_their_kind_in_the_row():
    out = go([click("edit"), click("ln-add"), kind(5, "mixed"), type_into("lwords:1", "Usefulness (20 points): How useful it is. Plus"), kind(1, "judgment"),
              {"eval": "App.screenDef('event').payload()"}])
    body = out["steps"][-1]["value"]
    lines = body["lines"]
    assert lines[0]["kind"] == "judgment" and "id" not in lines[0] and lines[2]["kind"] == "mixed" and "kind" not in lines[1]
    assert "line_kinds" not in body
    assert "kept once the line is signed" not in text(out["steps"][2]["screen"])


def test_the_choice_is_prefilled_from_the_signed_events_line_kinds_else_none():
    ans = answer()
    ans["line_kinds"] = {"line-1": "judgment", "line-2": "bogus"}
    out = go([click("edit"), click("ed-review")], ans=ans)
    assert drafts(out)[0]["line_kinds"] == {"line-1": "judgment"}
    ans = answer()
    ans["lines"][1]["kind"] = "mixed"
    ans["lines"][1]["tagged"] = True
    assert drafts(go([click("edit"), click("ed-review")], ans=ans))[0]["line_kinds"] == {"line-2": "mixed"}
    ans = answer()
    ans["lines"][1]["kind"] = "judgment"
    ans["lines"][1]["tagged"] = False   # an untagged line is none chosen
    assert "line_kinds" not in drafts(go([click("edit"), click("ed-review")], ans=ans))[0]


def test_switched_off_the_editor_is_as_it_was_and_the_request_has_no_line_kinds():
    ans = answer()
    ans["line_kinds"] = {"line-1": "judgment"}
    out = go([click("edit"), kind(1, "checkable"), click("ed-review")], on=False, ans=ans)
    s = out["steps"][0]["screen"]
    assert "ln-kind" not in s and "Checkable" not in s and "radiogroup" not in s
    assert "line_kinds" not in drafts(out)[0]
    plain = run_app(spec(None, [click("edit")]), SCREEN)["steps"][0]["screen"]
    assert s == plain


def test_the_review_names_each_lines_tag_from_the_statement():
    st = json.loads(statement())
    st["line_kinds"] = ["line-laptop-1|judgment"]
    steps = [click("start-edit"), type_into("paste:a", "Rules\nUsefulness (20 points): How useful it is.\nSubmit\n☐ A short video.\n"), type_into("name", "Rules"),
             type_into("words", "Dec 11, 2026 @ 6:00pm PST"), type_into("utc", "2026-12-12T02:00:00Z"), click("ln-add"),
             type_into("lwords:1", "Usefulness (20 points): How useful it is."), type_into("lname:1", "Usefulness"), type_into("lpoints:1", "20"),
             click("it-add"), type_into("iwords:2", "☐ A short video."), click("ed-review")]
    body = {"ok": True, "id": "event-laptop-1", "statement": json.dumps(st, sort_keys=True), "deadline": "2026-12-12T02:00:00Z", "deadline_words": "x"}
    out = run_app(spec(answer(event_=None), steps, extra={**SWITCH, "/api/event/drafts": {"$status": 201, "$body": body}}), SCREEN)
    assert "Judgment" in text(out["steps"][-1]["screen"]) and "You are about to confirm" in out["steps"][-1]["screen"]


def test_a_suggested_lines_kind_prefills_the_choice():
    ans = answer(event_=None)
    sug = {"ok": True, "status": "ready", "name": "Rules", "deadline": None,
           "lines": [{"name": "Usefulness", "points": 20, "words": "Usefulness (20 points): How useful it is.", "kind": "judgment"}], "items": [], "left_out": []}
    steps = [click("start-edit"), type_into("paste:a", "Rules\nUsefulness (20 points): How useful it is.\n"), click("suggest", key="a"), {"eval": "App.screenDef('event').state().ed.lines[0].kind"}]
    out = run_app(spec(ans, steps, key=True, extra={**SWITCH, "/api/event/suggest": {"$status": 202, "$body": {"ok": True, "id": "s1"}},
                                                    "/api/event/suggest/s1": sug}), SCREEN)
    assert out["values"][-1] == "judgment"
