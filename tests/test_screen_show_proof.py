"""Proof details sit behind a "Show proof" button on the research screens (docs/app-screens.md, "Show proof"): the Research
screen's scorecard check lines, note cards and crew report, the judgment cards' evidence, and a change's "Based on". The
screens run in node through tests/js/app_harness.cjs on made-up answers."""

import copy
import re

from test_pageserver import run_app
from test_screen_change import V2, change2, run_screen, spec
from test_screen_research import NOTE, SHA
from test_screen_scorecard import CHECK, LINES, ans, line

SCREEN = "screen-research.js"
BTN = {"click": {"attrs": {"data-pf": "note:note-1"}, "tag": "BUTTON"}}


def text(html):
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r" ([,.])", r"\1", t)


def run(a, steps=()):
    return run_app({"hash": "#/research", "answers": {"/api/research": a, "/api/switches": {"research": True}}, "steps": list(steps)}, SCREEN)


def notes_ans(**kw):
    a = {"kinds": True, "command": "x", "notes": [copy.deepcopy(NOTE)], "queries": [], "runs": []}
    a.update(kw)
    return a


def test_a_note_card_shows_its_source_as_a_short_name_and_no_address_hash_or_id_until_proof_is_opened():
    s = run(notes_ans())["screen"]
    t = text(s)
    assert "example.com" in t and "read on 2026-12-05" in t and "Show proof" in t
    assert "https://example.com/talk" not in s and SHA not in s and SHA[:12] not in s
    assert "fingerprint" not in t and "page saved" not in t and "note-1" not in text(s.replace('id="rs-n-note-1"', "").replace('data-note="note-1"', ""))
    assert re.search(r'<button type="button" class="pf-btn" data-pf="note:note-1" aria-expanded="false">Show proof</button>', s)


def test_pressing_show_proof_opens_the_address_the_whole_fingerprint_the_page_state_and_the_id_and_again_closes_it():
    out = run(notes_ans(), steps=[BTN, BTN])
    opened, closed = out["steps"][0]["screen"], out["steps"][1]["screen"]
    t = text(opened)
    assert 'aria-expanded="true"' in opened and "Hide proof" in t
    assert 'href="https://example.com/talk"' in opened and SHA in opened
    assert "saved on this laptop" in t and "note-1" in t
    assert "https://example.com/talk" not in closed and SHA not in closed and "Show proof" in closed


def test_a_pasted_page_and_a_crew_note_are_named_in_plain_words():
    pasted = dict(copy.deepcopy(NOTE), id="n-p", address="", saved=False)
    crew = dict(copy.deepcopy(NOTE), id="n-c", address="crew:judge", sha256="", read=None)
    s = run(notes_ans(notes=[pasted, crew]))["screen"]
    t = text(s)
    assert "pasted page" in t and "the crew’s own argument" in t
    assert "crew:judge" not in s


def test_an_address_that_is_not_web_is_text_in_proof_and_nothing_is_escaped_wrongly():
    bad = dict(copy.deepcopy(NOTE), address="javascript:alert(1)", title="<img src=x onerror=alert(1)>")
    out = run(notes_ans(notes=[bad]), steps=[BTN])
    s = out["steps"][0]["screen"]
    assert "<img" not in s and 'href="javascript' not in s and "javascript:alert(1)" in s


def test_a_check_line_keeps_its_score_and_what_was_found_and_hides_the_proof_until_asked():
    chk = dict(CHECK, proof="demo/run.txt, lines 3 to 8; its sha256 is " + SHA)
    lines = [line("l-fn", "Functionality", "checkable", check=chk)]
    s = run(ans(lines))["screen"]
    opened = run(ans(lines), steps=[{"click": {"attrs": {"data-pf": "check:l-fn"}, "tag": "BUTTON"}}])["screen"]
    t = text(s)
    assert "15 of 20" in t and "Found: The demo runs end to end." in t and "Show proof" in t
    assert "demo/run.txt" not in s and SHA not in s and "Proof:" not in t and "check-1" not in s
    assert "demo/run.txt, lines 3 to 8" in opened and SHA in opened and "check-1" in opened


def test_the_runners_line_of_a_crew_report_sits_behind_show_proof_and_the_rest_of_the_text_stays():
    runner = "Checked by the runner: 2 suggestions and 1 mark kept; 0 dropped (an id not in this run, or not valid)."
    rep = {"id": "report-1", "at": "2026-12-05T12:10:00Z", "stopped_by": "saturation", "text": "The idea holds up.\n" + runner,
           "suggestions": [], "marks": []}
    a = notes_ans(crew={"can_start": False, "why_not": "x", "defaults": {}, "jobs": []},
                  runs=[{"id": "run-1", "at": "2026-12-05T11:00:00Z", "running": False, "here": True, "notes": 3, "jobs": [], "report": rep}])
    s = run(a)["screen"]
    opened = run(a, steps=[{"click": {"attrs": {"data-pf": "report:report-1"}, "tag": "BUTTON"}}])["screen"]
    assert "The idea holds up." in text(s) and "Checked by the runner" not in s and "Show proof" in s
    assert runner in text(opened).replace("&#39;", "'")


def test_judgment_card_evidence_keeps_title_and_summary_and_hides_source_details_behind_a_button():
    ev = {"for": [{"id": "n1", "title": "Volunteers answer texts", "summary": "A post about older volunteers.",
                   "address": "https://relate.devpost.com/x", "sha256": SHA, "saved": False}], "against": [], "about": [], "rivals": []}
    a = ans([line("l-use", "Usefulness", "judgment", waiting=True, evidence=ev)])
    a["runs"] = [{"id": "run-1", "at": "2026-12-05T11:00:00Z", "running": False, "here": True, "notes": 3, "jobs": [],
                  "report": {"id": "report-1", "at": "2026-12-05T12:10:00Z", "stopped_by": "saturation", "text": "x", "suggestions": [], "marks": []}}]
    s = run(a)["screen"]
    t = text(s)
    assert "Volunteers answer texts" in t and "A post about older volunteers." in t and "relate.devpost.com" in t
    assert "https://relate.devpost.com/x" not in s and SHA not in s and "Show proof" in t
    key = "ev:l-use:n1"
    opened = run(a, steps=[{"click": {"attrs": {"data-pf": key}, "tag": "BUTTON"}}])["screen"]
    assert "https://relate.devpost.com/x" in opened and SHA in opened and "not on this laptop" in text(opened)


def test_an_evidence_item_with_no_source_details_has_no_button():
    s = run(ans(copy.deepcopy(LINES)))["screen"]
    assert "ev:" not in s


def test_a_change_page_shows_based_on_with_a_short_source_and_a_proof_button_that_does_not_open_the_note():
    based = [{"id": "note-1", "title": "One thing working beat a pile of features", "summary": "A judge said so.",
              "address": "https://example.com/talk?x=1", "read": "2026-12-05", "flags": []}]
    answer = dict(change2(), based_on=based)
    key = "based:note-1"
    sp = spec(answer=answer, extra={"/api/switches": {"research": True}})
    s = run_screen(sp)["screen"]
    sp["steps"] = [{"click": {"attrs": {"data-pf": key}, "tag": "BUTTON"}}]
    out = run_screen(sp)
    opened = out["screen"]
    assert "example.com, read on 2026-12-05" in text(s) and "Show proof" in s
    assert "https://example.com/talk?x=1" not in s and "note-1</span>" not in s
    assert "https://example.com/talk?x=1" in opened and "note-1" in text(opened)
    assert out["steps"][0]["hash"] == "#/change/" + V2
