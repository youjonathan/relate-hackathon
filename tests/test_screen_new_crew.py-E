"""New change opened from one of the crew's suggested changes (#/new/crew/<report id>/<n>), through the New change
screen's driver (tests/test_screen_new.py) on made-up answers in the shape of GET /api/research."""
import json
import re

from test_screen_new import answers, click, drafted, drafts_posts, run, type_

NOTES = [{"id": "note-a", "title": "First note", "summary": "Backs the saver"},
         {"id": "note-b", "title": "Second note", "summary": "Backs the keyboard idea"},
         {"id": "note-c", "title": "Third note", "summary": "Not cited"}]
SUGS = [{"sentence": "Cut Account sign-in and Laptop link", "reason": "Nobody wants them",
         "goes": [{"id": "choice-acct", "title": "Account sign-in"}, {"id": "choice-link", "title": "Laptop link"}],
         "based_on": [{"id": "note-b", "title": "Second note"}, {"id": "note-a", "title": "First note"}]},
        {"sentence": "Cut a part that is gone", "reason": "It is old",
         "goes": [{"id": "choice-bgs", "title": "Background saver"}, {"id": "choice-gone", "title": "Old part"}, {"id": "choice-alert", "title": "Copy alerts"}],
         "based_on": [{"id": "note-zzz", "title": "A note that is not listed"}]},
        {"sentence": "Keep everything", "reason": "It works", "goes": [], "based_on": []}]
RESEARCH = {"kinds": True, "command": "x", "notes": NOTES, "queries": [],
            "crew": {"can_start": True, "why_not": None, "defaults": {}, "jobs": []},
            "runs": [{"id": "run-1", "at": "2026-12-05T11:00:00Z", "idea": "idea-1",
                      "report": {"id": "report-1", "at": "2026-12-05T12:00:00Z", "stopped_by": "saturation", "text": "t",
                                 "suggestions": SUGS, "marks": []}}]}
REFUSE = {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}


def crew(n=0, steps=(), on=True, r=RESEARCH, report="report-1"):
    a = answers()
    a["/api/switches"] = {"research": on}
    if r is not None:
        a["/api/research"] = r
    return {"hash": "#/new/crew/%s/%s" % (report, n), "answers": a, "steps": list(steps), "posts": REFUSE}


def field_value(screen, name):
    m = re.search(r'data-f="%s"[^>]*>([^<]*)</textarea>' % name, screen)
    return m.group(1) if m else None


def flat(s):
    return s.replace("’", "'")


def test_the_form_opens_prefilled_with_the_picker_shown(tmp_path):
    s = run(crew(0), tmp_path)["screen"]
    assert field_value(s, "sentence") == "Cut Account sign-in and Laptop link" and field_value(s, "reason") == "Nobody wants them"
    assert s.count('data-nw="based"') == 3 and "Based on" in s and "Drafted from the crew" in s
    assert s.count('aria-checked="true"') == 2   # the two cited notes are ticked
    assert s.count('<span class="on goes" data-nw="drop"') == 2 and 'data-nw="drop" data-id="choice-acct"' in s
    assert "no longer a live part" not in s


def test_untouched_the_request_is_what_the_suggestion_says(tmp_path):
    body = drafts_posts(run(crew(0, [click("review")]), tmp_path))[0]["body"]
    assert body["sentence"] == "Cut Account sign-in and Laptop link" and body["reason"] == "Nobody wants them"
    assert sorted(body["goes"]) == ["choice-acct", "choice-link"] and body["based_on"] == ["note-a", "note-b"]
    assert body["replaces"] == "version-jonathan-aaaa1111" and "idea_title" not in body


def test_the_draft_request_carries_exactly_what_is_shown_after_an_edit(tmp_path):
    steps = [type_("sentence", "Cut Account sign-in and alerts"), click("keep", id="choice-link"), click("drop", id="choice-pins"),
             click("based", id="note-a"), click("based", id="note-c"), click("review")]
    body = drafts_posts(run(crew(0, steps), tmp_path))[0]["body"]
    assert body["sentence"] == "Cut Account sign-in and alerts" and body["reason"] == "Nobody wants them"
    assert sorted(body["goes"]) == ["choice-pins", "choice-acct"]
    assert body["based_on"] == ["note-b", "note-c"]


def test_a_part_that_is_gone_or_nested_is_left_out_with_the_true_line_for_each(tmp_path):
    s = flat(run(crew(1), tmp_path)["screen"])
    # Copy alerts is live but nested under Background saver, which a change cannot drop on its own
    assert "Old part is no longer a live part of the product, so it is left out of this change." in s
    assert "Copy alerts is part of Background saver and is dropped with it, not on its own." in s
    assert s.count("no longer a live part") == 1 and "Copy alerts is no longer" not in s and "Copy alerts are" not in s
    body = drafts_posts(run(crew(1, [click("review")]), tmp_path))[0]["body"]
    assert body["goes"] == ["choice-bgs"] and "based_on" not in body   # the unlisted note is not sent


def test_one_part_missing_says_is(tmp_path):
    r = json.loads(json.dumps(RESEARCH))
    r["runs"][0]["report"]["suggestions"][0]["goes"] = [{"id": "choice-gone", "title": "Old part"}]
    assert "Old part is no longer a live part of the product, so it is left out" in flat(run(crew(0, r=r), tmp_path)["screen"])


def test_the_person_edits_and_signs_through_the_same_review(tmp_path):
    st = {"what": "change of mind", "person": "jonathan", "copy": "jonathan-desk", "version": "version-jonathan-bbbb2222", "idea": "idea-jonathan-1",
          "sentence": "Cut Account sign-in and Laptop link", "reason": "Nobody wants them", "replaces": "version-jonathan-aaaa1111",
          "stays": ["choice-bgs", "choice-pins"], "goes": ["choice-acct", "choice-link"], "adds": [], "based_on": ["note-a", "note-b"]}
    text, posts = drafted(st)
    spec = crew(0, [click("review")])
    spec["posts"] = posts
    s = run(spec, tmp_path)["screen"]
    assert "You are about to confirm" in s and "First note" in s and "Second note" in s


def test_an_unknown_suggestion_or_report_is_said_plainly_and_the_form_is_blank(tmp_path):
    for spec in (crew(9), crew(0, report="report-nope")):
        s = run(spec, tmp_path)["screen"]
        assert "That suggestion is not in the crew" in s and field_value(s, "sentence") == ""
        assert 'data-nw="based"' in s   # the picker is still there for a hand-written change


def test_switched_off_it_is_the_plain_form(tmp_path):
    for on in (False, None):
        spec = crew(0, [click("review")], on=on)
        if on is None:
            spec["answers"]["/api/switches"] = {"$fail": True}
        out = run(spec, tmp_path)
        assert field_value(out["screen"], "sentence") == ""
        assert "Drafted from the crew" not in out["screen"] and 'data-nw="based"' not in out["screen"]
        assert drafts_posts(out) == []   # nothing was filled, so the empty sentence is refused before any draft is sent


def test_server_text_is_escaped(tmp_path):
    bad = "<img src=x onerror=alert(1)>"
    r = json.loads(json.dumps(RESEARCH))
    r["runs"][0]["report"]["suggestions"][0].update(sentence=bad, reason=bad, goes=[{"id": "gone", "title": bad}])
    s = run(crew(0, r=r), tmp_path)["screen"]
    assert "<img" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s
