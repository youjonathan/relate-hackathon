"""The Research screen's kept-on-this-laptop notes (#/research, `rs-local`), run in node through tests/js/app_harness.cjs
on made-up answers in the shape of GET /api/research (docs/research.md)."""

import copy
import json
import re

from test_pageserver import run_app
from test_screen_research import ANS, NOTE, SCREEN, text

BAD = "<img src=x onerror=alert(1)>"
KEPT = dict(copy.deepcopy(NOTE), id="researchnote-laptop-k1", title="What the judge said", local=True, cited_by=[], flags=[],
            replaces=None, replaced_by=None)


def ans(*notes):
    return dict(ANS, notes=list(notes))


def run(a, steps=(), extra=None):
    answers = {"/api/research": a, "/api/switches": {"research": True}}
    answers.update(extra or {})
    return run_app({"hash": "#/research", "answers": answers, "steps": list(steps)}, SCREEN)


def click(action, note=None):
    attrs = {"data-rs": action}
    if note:
        attrs["data-note"] = note
    return {"click": {"attrs": attrs}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def test_a_kept_note_is_marked_with_its_links_and_a_share_button_and_a_shared_note_is_not():
    s = run(ans(KEPT, NOTE))["screen"]
    t = text(s)
    assert "Kept on this laptop: names people" in t and "Share with the team" in t
    assert s.count("rs-lmark") == 1 and s.count('data-rs="share-ask"') == 1   # only the kept note
    assert "Usefulness" in t and "Background saver" in t   # its intended links
    assert 'data-rs="share-go"' not in s


def test_one_confirm_then_the_request_carries_the_note_id_and_the_screen_refreshes():
    after = ans(dict(NOTE, id="note-new", title="What the judge said"))
    extra = {"/api/research/share": {"$status": 200, "$body": {"ok": True}}, "/api/research": [ans(KEPT), after]}
    out = run(ans(KEPT), [click("share-ask", KEPT["id"])], extra=extra)
    assert out["posted"] == []
    s = out["steps"][-1]["screen"]
    assert "This note names people. Share it with everyone on the team?" in text(s) and 'data-rs="share-go"' in s
    out = run(ans(KEPT), [click("share-ask", KEPT["id"]), click("share-go", KEPT["id"])], extra=extra)
    assert posts(out) == [("/api/research/share", {"note": KEPT["id"]})]
    assert "Kept on this laptop" not in text(out["steps"][-1]["screen"])


def test_cancel_sends_nothing():
    out = run(ans(KEPT), [click("share-ask", KEPT["id"]), click("share-cancel")])
    assert out["posted"] == [] and 'data-rs="share-go"' not in out["steps"][-1]["screen"]


def test_a_refusal_shows_its_plain_reason_and_the_note_stays():
    why = "That note is not kept on this laptop."
    extra = {"/api/research/share": {"$status": 409, "$body": {"ok": False, "reason": why}}}
    out = run(ans(KEPT), [click("share-ask", KEPT["id"]), click("share-go", KEPT["id"])], extra=extra)
    s = out["steps"][-1]["screen"]
    assert why in text(s) and "Kept on this laptop" in text(s) and 'data-rs="share-ask"' in s


def test_text_from_the_server_is_escaped():
    s = run(ans(dict(KEPT, id=BAD, title=BAD)))["screen"]
    assert BAD not in s and "&lt;img" in s
