"""The "AI decided" feed on the Product screen and the Overturn box (src/gatekeeper/app/screen-product.js, app.js
`App.overturns`), run in node through tests/js/app_harness.cjs on made-up answers in the shape of docs/decided.md
(`GET /api/decided`) and the switch `decided`."""

import json
import re

import pytest

from test_pageserver import run_app
from test_screen_product import SCREEN, answers_after, text

SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""
HELPER = {"agent": "agent-laptop-89abcdef01234567", "name": "project 1a2b3c4d", "program": "claude-code", "laptop": "laptop"}
LEFT = {"id": "decided-laptop-0123456789abcdef", "type": "left out", "chose": "the account check", "why": "Copies pass to the laptop only",
        "over": "Laptop link with an account check", "at": "2026-12-05T18:04:09Z", "helper": HELPER,
        "task": {"work": "work-laptop-1a2b3c4d", "title": "laptop link"}, "overturned": None}
CHOSE = {"id": "decided-laptop-fedcba9876543210", "type": "choice", "chose": "plain files", "why": "Nothing to install",
         "over": "a database", "at": "2026-12-05T17:50:00Z", "helper": HELPER, "task": None, "overturned": None}
QUIET = {"work": "work-laptop-5e6f7a8b", "title": "pins", "at": "2026-12-05T17:40:00Z", "files": 3, "helper": HELPER}


def feed(decided=(LEFT, CHOSE), quiet=(QUIET,), **kw):
    return dict({"copy": "laptop", "since": None, "count": len(decided), "left_out": sum(1 for d in decided if d["type"] == "left out"),
                 "decided": list(decided), "no_choices_logged": list(quiet), "note": "x"}, **kw)


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def go(decided=None, on=True, steps=(), extra=None, files=(), after=None):
    answers = dict(after or answers_after())
    answers["/api/switches"] = {"decided": on}
    if decided is not None:
        answers["/api/decided"] = decided
    answers.update(extra or {})
    return run_app({"defaults": False, "hash": "#/product", "answers": answers, "steps": list(steps), "person": "jonathan"}, *files, SCREEN)


def draft(target=LEFT["id"], w="Put the link back."):
    return {"/api/overturns/drafts": {"$status": 201, "$body": {"ok": True, "id": "overturn-laptop-abc", "statement": json.dumps(
        {"what": "overturn", "person": "jonathan", "copy": "laptop", "overturn": "overturn-laptop-abc", "target": target, "words": w}, sort_keys=True)}}}


def open_(target):
    return {"click": {"attrs": {"data-ov": "open", "data-target": target}}}


def type_(target, value):
    return {"input": {"attrs": {"data-jf": "ov:" + target}, "value": value}}


def confirm(target):
    return {"click": {"attrs": {"data-ov": "confirm", "data-target": target}}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def test_the_switch_off_leaves_product_exactly_as_it_is_and_never_asks():
    off = go(feed(), on=False)
    plain = run_app({"defaults": False, "hash": "#/product", "answers": answers_after(), "person": "jonathan"}, SCREEN)
    assert off["screen"] == plain["screen"] and "AI decided" not in off["screen"]
    assert "/api/decided" not in off["fetched"]
    assert "AI decided" not in go(feed(), on=False)["screen"]


def test_the_feed_is_headed_with_how_many_since_the_person_last_looked_and_lists_left_out_first_as_served():
    out = go(feed())
    s = out["screen"]
    assert "/api/decided" in out["fetched"]
    assert "AI decided, 2 since you last looked" in text(s)
    assert s.index("Left out</span> the account check") < s.index("Chose plain files")
    t = text(s)
    assert "Left out the account check. Why: Copies pass to the laptop only. Asked for: Laptop link with an account check." in t
    assert "Left out: " not in t   # the tag says it once
    assert "Claude Code · laptop link" in t and "Chose plain files. Why: Nothing to install. Over: a database." in t
    assert "no task" not in t and "project 1a2b3c4d" not in t   # no task: left out; a bare id never shows as the helper's name


def test_works_with_no_choice_logged_come_after_quietly():
    s = go(feed())["screen"]
    t = text(s)
    assert t.index("Chose plain files") < t.index("Work with no choice logged") < t.index("pins", t.index("Work with no choice logged"))
    assert 'class="pr-dq"' in s and "3 files" in t
    row = re.search(r'<div class="pr-dqr s12 t3">(.*?)</div>', s).group(1)
    assert re.findall(r"<span class=\"(pr-dq\w+)\"", row) == ["pr-dqp", "pr-dqh2", "pr-dqf", "pr-dqt"]   # part, helper, files, time


def test_the_feed_sits_between_the_statement_and_the_parts():
    s = go(feed())["screen"]
    assert s.index("As of") < s.index("AI decided") < s.index("In it now")


def test_an_empty_feed_says_so_in_one_quiet_line():
    t = text(go(feed(decided=(), quiet=()))["screen"])
    assert "AI decided, 0 since you last looked" in t and "No choices have been logged yet." in t


def test_a_copy_with_no_code_says_the_log_comes_with_the_next_build():
    s = go({"no_code": True, "decided": [], "no_choices_logged": []})["screen"]
    assert "The helpers’ choice log comes with the next build." in s and "since you last looked" not in s
    assert 'data-ov=' not in s


def test_a_failed_read_shows_nothing_and_no_error():
    out = go({"$status": 500, "$body": {}})
    assert "AI decided" not in out["screen"] and out["errors"] == []


def test_every_text_is_escaped():
    bad = dict(LEFT, chose="<img src=x onerror=alert(1)>", why="<b>x</b>", over="", task={"work": "w", "title": "<script>1</script>"})
    s = go(feed(decided=(bad,), quiet=()))["screen"]
    assert "<img" not in s and "<script>1" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s


def test_each_line_offers_overturn_and_it_opens_a_small_box_with_confirm_and_no_pop_up(stub):
    out = go(feed(), steps=[open_(LEFT["id"])], files=[stub])
    before, after = go(feed(), files=[stub])["screen"], out["screen"]
    assert before.count('data-ov="open"') == 2
    assert after.count('data-ov="open"') == 1 and 'maxlength="300"' in after and ">Confirm</button>" in after and ">Cancel</button>" in after
    assert '<button type="button" class="btn sm" data-ov="open"' in before
    assert 'class="btn sm pri off"' in after   # nothing typed: Confirm waits
    feed_html = after[after.index('class="pr-dec"'):after.index('class="o1h"')]
    assert "dialog" not in feed_html and "modal" not in feed_html.lower() and "sign" not in text(feed_html).lower()


def test_confirm_posts_the_draft_and_confirms_it_through_app_signdraft(stub):
    steps = [open_(LEFT["id"]), type_(LEFT["id"], "Put the link back."), confirm(LEFT["id"]), {"eval": "window.signCalls"}]
    out = go(feed(), steps=steps, extra=draft(), files=[stub])
    assert posts(out) == [("/api/overturns/drafts", {"target": LEFT["id"], "words": "Put the link back."})]
    assert out["values"][-1] == [["overturn-laptop-abc", draft()["/api/overturns/drafts"]["$body"]["statement"]]]
    s = out["steps"][-1]["screen"]
    assert "Overturned: “Put the link back.”" in text(s) and 'data-ov="confirm"' not in s


def test_confirm_with_no_words_or_too_many_posts_nothing_and_the_box_keeps_300(stub):
    out = go(feed(), steps=[open_(LEFT["id"]), confirm(LEFT["id"]), type_(LEFT["id"], "   "), confirm(LEFT["id"])], extra=draft(), files=[stub])
    assert out["posted"] == []
    out = go(feed(), steps=[open_(LEFT["id"]), type_(LEFT["id"], "x" * 400), {"eval": "document.querySelectorAll ? 1 : 1"}], files=[stub])
    assert "x" * 300 in out["screen"] and "x" * 301 not in out["screen"]


def test_new_lines_in_the_words_become_spaces(stub):
    out = go(feed(), steps=[open_(LEFT["id"]), type_(LEFT["id"], "one\ntwo"), confirm(LEFT["id"])], extra=draft(w="one two"), files=[stub])
    assert posts(out) == [("/api/overturns/drafts", {"target": LEFT["id"], "words": "one two"})]


def test_a_refusal_is_shown_and_nothing_is_confirmed(stub):
    extra = {"/api/overturns/drafts": {"$status": 422, "$body": {"ok": False, "reason": "that line is not in the record"}}}
    out = go(feed(), steps=[open_(LEFT["id"]), type_(LEFT["id"], "no"), confirm(LEFT["id"]), {"eval": "window.signCalls"}], extra=extra, files=[stub])
    assert "that line is not in the record" in text(out["steps"][-2]["screen"]) and out["values"][-1] == []


def test_a_draft_that_is_not_what_was_written_is_not_confirmed(stub):
    out = go(feed(), steps=[open_(LEFT["id"]), type_(LEFT["id"], "Put the link back."), confirm(LEFT["id"]), {"eval": "window.signCalls"}],
             extra=draft(target=CHOSE["id"]), files=[stub])
    assert "the server’s draft is not what you wrote" in text(out["steps"][-2]["screen"]) and out["values"][-1] == []


def test_a_person_without_a_passkey_is_told_so_and_cancel_closes_the_box(stub):
    steps = [{"eval": "window.signAnswer = { ok: false, passkey: true, reason: 'person slip missing' }"}, open_(LEFT["id"]),
             type_(LEFT["id"], "no"), confirm(LEFT["id"])]
    out = go(feed(), steps=steps, extra=draft(w="no"), files=[stub])
    assert "You have no admitted passkey on this page" in text(out["steps"][-1]["screen"])
    out = go(feed(), steps=[open_(LEFT["id"]), {"click": {"attrs": {"data-ov": "cancel", "data-target": LEFT["id"]}}}], files=[stub])
    assert out["screen"].count('data-ov="open"') == 2 and "maxlength" not in out["screen"]


def test_an_overturned_line_shows_the_words_who_and_when_and_no_overturn_button():
    done = dict(LEFT, overturned={"id": "overturn-laptop-abc", "words": "Put the link back.", "by": "jonathan", "at": "2026-12-05T18:30:00Z"})
    s = go(feed(decided=(done, CHOSE)))["screen"]
    assert re.search(r"Overturned by Jonathan at \d\d:\d\d: “Put the link back\.”", text(s))
    assert s.count('data-ov="open"') == 1 and 'data-target="' + LEFT["id"] + '"' not in s


def test_the_overturned_words_are_escaped():
    done = dict(LEFT, overturned={"id": "o", "words": "<b>hi</b>", "by": "jonathan", "at": "2026-12-05T18:30:00Z"})
    s = go(feed(decided=(done,), quiet=()))["screen"]
    assert "<b>hi" not in s and "&lt;b&gt;hi&lt;/b&gt;" in s


def test_the_feed_is_read_again_every_five_seconds():
    out = go(feed(), steps=[{"fire": 5000}])
    assert out["fetched"].count("/api/decided") >= 2
