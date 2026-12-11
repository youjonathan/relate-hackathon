"""The Rights screen (src/gatekeeper/app/screen-rights.js), run in node through tests/js/app_harness.cjs with stand-in
answers in the shape of GET /api/rights and POST /api/rights/drafts. The routes are tested with the server
(tests/test_rights_screen.py); here the answers are made up, and App.signDraft is a stand-in that records its calls."""

import copy
import json
import re

import pytest

from test_pageserver import run_app
from test_team_calls import LINE_KEYS, STARTER

SCREEN = "screen-rights.js"
EVIL = "<img src=x onerror=alert(1)>"
SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""
FIXED = {"idea", "judgment", "plan"}   # a stand-in's choice of fixed lines: the server says which, the screen only shows it


def rights_answer(source="starter", signed_by="", who=None, fixed=FIXED, words=None):
    lines = [{"key": ln["key"], "who": (who or {}).get(ln["key"], ln["who"]), "words": (words or {}).get(ln["key"], ln["words"]),
              "kinds": ln["kinds"], "fixed": ln["key"] in fixed} for ln in STARTER["lines"]]
    classes = [{"key": c["key"], "who": c["who"], "line": c["line"]} for c in STARTER["classes"]]
    return {"ok": True, "source": source, "id": "" if source == "starter" else "rights-laptop-1", "at": "", "signed_by": signed_by,
            "lines": lines, "classes": classes}


def draft_for(line, who):
    lines = [f"{ln['key']}|{who if ln['key'] == line else ln['who']}|{','.join(ln['kinds'])}|{ln['words']}" for ln in STARTER["lines"]]
    return {"ok": True, "id": "rights-laptop-ab12cd34", "statement": json.dumps({"what": "rights", "lines": lines})}


def created(body):   # the server answers a new draft with 201
    return {"$status": 201, "$body": body}


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def spec(ans=None, steps=(), switches=None, extra=None):
    answers = {"/api/switches": {"team_calls": True} if switches is None else switches,
               "/api/rights": rights_answer() if ans is None else ans}
    answers.update(extra or {})
    return {"hash": "#/rights", "answers": answers, "steps": list(steps)}


def run(stub, ans=None, steps=(), **kw):
    return run_app(spec(ans, steps, **kw), SCREEN, stub)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def press(line, who):
    return {"click": {"attrs": {"data-rt": "set", "data-line": line, "data-who": who}, "tag": "BUTTON"}}


def rows(html):
    return re.findall(r'<li class="rt-row" data-key="([^"]+)">(.*?)</li>', html, re.S)


def buttons(row):
    return re.findall(r'<button type="button" class="rt-b( on)?" aria-pressed="(true|false)"( disabled)? data-rt="set" data-line="[^"]+" data-who="(\w+)">', row)


def test_it_renders_the_14_lines_in_order_with_the_records_words_and_a_three_way_switch_each(stub):
    out = run(stub)
    got = rows(out["screen"])
    assert [k for k, _ in got] == LINE_KEYS and len(got) == 14
    for (key, row), line in zip(got, STARTER["lines"]):
        words = re.search(r'<div class="rt-words">(.*?)</div>', row, re.S).group(1)
        assert text(words) == line["words"], key
        assert [(b[3], b[1]) for b in buttons(row)] == [("person", "true" if line["who"] == "person" else "false"),
                                                        ("draft", "true" if line["who"] == "draft" else "false"),
                                                        ("ai", "true" if line["who"] == "ai" else "false")]
    assert 'role="group"' in out["screen"] and out["posted"] == []


def test_the_words_are_shown_exactly_and_never_as_markup(stub):
    words = {"taste": EVIL + " « keep ’ & words »"}
    out = run(stub, rights_answer(words=words))
    assert EVIL not in out["screen"] and "&lt;img src=x onerror=alert(1)&gt;" in out["screen"]
    [(_, row)] = [r for r in rows(out["screen"]) if r[0] == "taste"]
    assert text(re.search(r'<div class="rt-words">(.*?)</div>', row, re.S).group(1)) == words["taste"]


def test_a_fixed_line_shows_person_and_cannot_be_changed_and_says_why(stub):
    out = run(stub)
    by = dict(rows(out["screen"]))
    for key in FIXED:
        bs = buttons(by[key])
        assert all(b[2] for b in bs), key   # every button is disabled
        assert [b[3] for b in bs if b[1] == "true"] == ["person"]
        assert "rt-note" in by[key]
    assert "rt-note" not in by["taste"] and not any(b[2] for b in buttons(by["taste"]))
    # a press on a fixed line (should a stale page send one) makes no draft
    out = run(stub, steps=[press("idea", "ai")])
    assert out["posted"] == []


def test_a_press_makes_the_draft_then_confirms_it_through_sign_draft_and_reads_the_rights_again(stub):
    after = rights_answer("signed", "jonathan", who={"taste": "ai"})
    ans = [rights_answer(), after]
    extra = {"/api/rights/drafts": created(draft_for("taste", "ai"))}
    steps = [press("taste", "ai"), {"eval": "window.signCalls"}]
    out = run_app(spec(ans, steps, extra=extra) | {"answers": {**spec(ans, steps, extra=extra)["answers"], "/api/rights": ans}}, SCREEN, stub)
    assert [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/rights/drafts"] == [{"line": "taste", "who": "ai"}]
    calls = out["steps"][-1]["value"]
    assert calls == [["rights-laptop-ab12cd34", draft_for("taste", "ai")["statement"]]]
    assert out["fetched"].count("/api/rights") == 2   # the read, then the read again after the confirm
    by = dict(rows(out["screen"]))
    assert [b[3] for b in buttons(by["taste"]) if b[1] == "true"] == ["ai"]
    assert "confirmed by jonathan" in text(out["screen"])


def test_until_it_is_confirmed_the_switch_shows_the_value_in_force(stub):
    slow = "window.signAnswer = { ok: false, reason: 'Not confirmed: the passkey was cancelled.' };"
    extra = {"/api/rights/drafts": created(draft_for("taste", "ai"))}
    out = run_app(spec(steps=[{"eval": slow}, press("taste", "ai")], extra=extra), SCREEN, stub)
    by = dict(rows(out["screen"]))
    assert [b[3] for b in buttons(by["taste"]) if b[1] == "true"] == ["person"]
    assert "Not confirmed: the passkey was cancelled." in text(by["taste"])
    assert out["fetched"].count("/api/rights") == 1


def test_a_refusal_shows_its_one_line_under_that_line_only(stub):
    refused = {"$status": 422, "$body": {"ok": False, "reason": "this line stays with a person"}}
    out = run_app(spec(steps=[press("taste", "ai")], extra={"/api/rights/drafts": refused}), SCREEN, stub)
    by = dict(rows(out["screen"]))
    assert "this line stays with a person" in text(by["taste"])
    assert not any("rt-foot" in row for key, row in by.items() if key != "taste")
    assert out["steps"][-1]["screen"].count("rt-foot") == 1


def test_a_draft_that_is_not_the_one_asked_for_is_not_confirmed(stub):
    wrong = draft_for("taste", "draft")   # asked for ai
    out = run_app(spec(steps=[press("taste", "ai"), {"eval": "window.signCalls"}], extra={"/api/rights/drafts": created(wrong)}), SCREEN, stub)
    assert out["steps"][-1]["value"] == []
    assert "not what you asked for" in text(dict(rows(out["screen"]))["taste"])


def test_the_source_line_says_starter_or_signed_and_by_whom(stub):
    assert "These are the starting rules. No one has confirmed them yet." in text(run(stub)["screen"])
    signed = text(run(stub, rights_answer("signed", "jonathan"))["screen"])
    assert "confirmed by jonathan." in signed and "starting rules" not in signed
    assert "A confirmed record is in force." in text(run(stub, rights_answer("signed"))["screen"])


def test_the_four_action_classes_are_shown_read_only_below_the_lines_with_their_who(stub):
    out = run(stub)
    classes = re.findall(r'<li class="rt-class" data-class="(\w+)"><span class="rt-ckey">\w+</span><span class="rt-cwho t2">(\w+)</span></li>', out["screen"])
    assert [k for k, _ in classes] == [c["key"] for c in STARTER["classes"]] and len(classes) == 4
    assert out["screen"].index("rt-lines") < out["screen"].index("rt-classes")
    classes_html = out["screen"][out["screen"].index("rt-classes"):]
    assert "data-rt" not in classes_html and "<button" not in classes_html


def test_the_side_bar_entry_and_the_address_are_there_with_the_switch_on_and_absent_with_it_off(stub):
    on = run(stub)
    assert 'class="ni act" data-go="#/rights"' in on["sb"] and on["hash"] == "#/rights"
    off = run_app(spec(switches={"team_calls": False}), SCREEN, stub)
    assert 'data-go="#/rights"' not in off["sb"]
    assert "rt-wrap" not in off["screen"] and off["fetched"].count("/api/rights") == 0


def test_a_bad_first_answer_shows_one_quiet_line_not_a_blank_screen(stub):
    for bad in ({"$status": 500, "$body": {"ok": False}}, {"$fail": True}):
        out = run(stub, bad)
        assert "rt-row" not in out["screen"] and "could not be read" in text(out["screen"])
