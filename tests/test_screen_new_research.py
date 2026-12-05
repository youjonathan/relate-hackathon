"""New change: the "Based on" picker and the review's cited notes (tests/test_screen_new.py's driver and canned answers)."""
import json

from test_screen_new import (VER, answers, canon, click, drafted, drafts_posts, run, statement, type_, FILL)

NOTES = [{"id": "note-b", "title": "Second note", "summary": "Backs the text message idea"},
         {"id": "note-a", "title": "First note", "summary": "Backs the calendar"}]
RESEARCH = {"kinds": True, "command": "x", "notes": NOTES, "queries": []}
REFUSE = {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}


def with_research(r=RESEARCH, on=True, **kw):
    a = answers(**kw)
    a["/api/switches"] = {"research": on}
    if r is not None:
        a["/api/research"] = r
    return a


def test_the_picker_lists_the_notes_and_ticked_ids_go_into_the_draft_sorted(tmp_path):
    out = run({"answers": with_research(), "steps": FILL + [click("based", id="note-b"), click("based", id="note-a"),
                                                          click("review")], "posts": REFUSE}, tmp_path)
    assert 'aria-checked="true"' in out["screen"] and "Based on" in out["screen"]
    assert drafts_posts(out)[0]["body"]["based_on"] == ["note-a", "note-b"]


def test_the_picker_shows_title_and_summary(tmp_path):
    out = run({"answers": with_research(), "steps": []}, tmp_path)
    s = out["screen"]
    assert "Second note" in s and "Backs the calendar" in s and s.count('data-nw="based"') == 2
    assert s.count('aria-checked="false"') == 2


def test_none_ticked_sends_no_based_on_key_and_unticking_takes_it_back(tmp_path):
    out = run({"answers": with_research(), "steps": FILL + [click("review")], "posts": REFUSE}, tmp_path)
    assert "based_on" not in drafts_posts(out)[0]["body"]
    out = run({"answers": with_research(), "steps": FILL + [click("based", id="note-a"), click("based", id="note-a"),
                                                          click("review")], "posts": REFUSE}, tmp_path)
    assert "based_on" not in drafts_posts(out)[0]["body"]


def test_no_picker_with_no_notes_kinds_false_or_a_failed_request(tmp_path):
    for r in (dict(RESEARCH, notes=[]), {"kinds": False, "command": "", "notes": [], "queries": []}, None):
        out = run({"answers": with_research(r), "steps": FILL + [click("review")], "posts": REFUSE}, tmp_path)
        assert 'data-nw="based"' not in out["screen"] and "Based on" not in out["screen"]
        assert "based_on" not in drafts_posts(out)[0]["body"]
        assert "What should change" in out["screen"]


def test_the_review_lists_the_cited_notes_titles(tmp_path):
    st = statement(based_on=["note-a", "note-b"])
    text, posts = drafted(st)
    out = run({"answers": with_research(), "steps": FILL + [click("based", id="note-a"), click("based", id="note-b"), click("review")],
               "posts": posts}, tmp_path)
    assert drafts_posts(out)[0]["body"]["based_on"] == ["note-a", "note-b"]
    s = out["screen"]
    assert "You are about to confirm" in s and "Based on" in s and "First note" in s and "Second note" in s


def test_the_review_without_based_on_has_no_section(tmp_path):
    text, posts = drafted(statement())
    out = run({"answers": with_research(), "steps": FILL + [click("review")], "posts": posts}, tmp_path)
    assert "You are about to confirm" in out["screen"] and "Based on" not in out["screen"]


def test_note_text_is_escaped(tmp_path):
    bad = [{"id": "n", "title": "<img src=x onerror=alert(1)>", "summary": "<b>s</b>"}]
    out = run({"answers": with_research(dict(RESEARCH, notes=bad)), "steps": []}, tmp_path)
    assert "<img" not in out["screen"] and "&lt;img" in out["screen"]


def test_switched_off_there_is_no_picker_and_the_draft_request_has_no_based_on(tmp_path):
    for on in (False, None):   # off in the file, and the switch request failing
        a = with_research(on=on)
        if on is None:
            a["/api/switches"] = {"$fail": True}
        out = run({"answers": a, "steps": FILL + [click("review")], "posts": REFUSE}, tmp_path)
        assert 'data-nw="based"' not in out["screen"] and "Based on" not in out["screen"]
        body = drafts_posts(out)[0]["body"]
        assert "based_on" not in body
        off = run({"answers": answers(), "steps": FILL + [click("review")], "posts": REFUSE}, tmp_path)
        assert drafts_posts(off)[0]["body"] == body, "exactly the request the page makes with no research at all"


def test_switched_off_the_review_still_lists_nothing_it_was_not_given(tmp_path):
    text, posts = drafted(statement())
    out = run({"answers": with_research(on=False), "steps": FILL + [click("review")], "posts": posts}, tmp_path)
    assert "You are about to confirm" in out["screen"] and "Based on" not in out["screen"]
