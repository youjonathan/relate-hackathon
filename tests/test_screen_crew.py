"""The Research screen's crew panel (#/research, `rs-crew`), run in node through tests/js/app_harness.cjs on made-up
answers in the shape of GET /api/research's `crew` and `runs` (docs/page-data.md)."""

import copy
import json
import re

from test_pageserver import run_app

SCREEN = "screen-research.js"
BAD = "<img src=x onerror=alert(1)>"
DEFAULTS = {"minutes": 30, "cap_usd": 10, "rounds": 4, "saturation": 2, "model": "sonnet"}
CREW = {"can_start": True, "why_not": None, "defaults": DEFAULTS, "jobs": ["rules", "field", "problem", "review-1", "review-2", "judge"]}
REPORT = {"id": "report-1", "at": "2026-12-05T12:10:00Z", "stopped_by": "saturation", "text": "The idea holds up.\nThe judge scored it 14 of 20.",
          "suggestions": [{"sentence": "Cut Account sign-in", "reason": "Nobody wants it", "goes": [{"id": "c-acct", "title": "Account sign-in"}],
                           "based_on": [{"id": "note-1", "title": "A note"}]},
                          {"sentence": "Keep it small", "reason": "", "goes": [], "based_on": []}],
          "marks": [{"thing": {"id": "c-bgs", "kind": "Choice", "name": "Background saver"}, "target": {"id": "line-1", "kind": "ScoringLine", "name": "Usefulness"},
                     "why": "It is the main screen."}]}
JOBS = [{"name": "rules", "status": "done", "checklist": [{"item": "The event's pages read", "done": True}, {"item": "Each judge looked up", "done": True}]},
        {"name": "field", "status": "running", "checklist": [{"item": "The gallery read", "done": False}]},
        {"name": "problem", "status": "sat out", "checklist": []},
        {"name": "judge", "status": "failed", "checklist": [{"item": "Every scoring line scored", "done": False}]}]


def a_run(**kw):
    r = {"id": "run-1", "at": "2026-12-05T11:00:00Z", "idea": "idea-1", "version": "version-1", "started_by": "jonathan",
         "rules": dict(DEFAULTS), "running": False, "here": True, "cost_usd": None, "round": None, "jobs": [], "notes": 3, "report": None}
    r.update(kw)
    return r


def ans(runs=(), crew=CREW):
    return {"kinds": True, "command": "x", "notes": [], "queries": [], "crew": crew, "runs": list(runs)}


def run(a, steps=(), on=True, extra=None):
    answers = {"/api/research": a, "/api/switches": {"research": on}}
    answers.update(extra or {})
    return run_app({"hash": "#/research", "answers": answers, "steps": list(steps)}, SCREEN)


def text(html):
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r" ([,.])", r"\1", t)


def click(action):
    return {"click": {"attrs": {"data-rs": action}}}


def typed(field, value):
    return {"input": {"attrs": {"data-rf": field}, "value": value}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


STARTED = {"/api/research/crew": {"$status": 202, "$body": {"run": "run-2", "pid": 123}}}


# ---- no run ----

def test_no_run_shows_the_start_with_the_rules_and_jobs_before_anything_is_sent():
    out = run(ans())
    s = out["screen"]
    t = text(s)
    assert 'id="rs-crew"' in s and "Research and challenge this idea" in t
    assert 'data-rs="crew-ask"' in s and 'data-rs="crew-go"' not in s
    for word in ("30 minutes", "$10", "4 rounds", "Rules and judges", "Stand-in judge", "Reviewer 1"):
        assert word in t, word
    assert out["posted"] == []


def test_the_start_asks_once_naming_the_stop_rules_and_the_persons_own_usage_then_posts_no_overrides():
    out = run(ans(), [click("crew-ask")], extra=STARTED)
    s = out["steps"][0]["screen"]
    t = text(s)
    assert "Start the crew?" in t and "your own Claude Code login" in t and "uses your Claude Code usage" in t
    assert "30 minutes" in t and "$10" in t and "4 rounds" in t and "2 rounds in a row" in t and "checklist" in t
    assert out["posted"] == [] and 'data-rs="crew-go"' in s and 'data-rs="crew-cancel"' in s
    out = run(ans(), [click("crew-ask"), click("crew-go")], extra=STARTED)
    assert posts(out) == [("/api/research/crew", {})]
    assert "The crew has started." in text(out["steps"][-1]["screen"])


def test_cancel_sends_nothing_and_goes_back():
    out = run(ans(), [click("crew-ask"), click("crew-cancel")], extra=STARTED)
    assert out["posted"] == [] and 'data-rs="crew-ask"' in out["steps"][-1]["screen"]


def test_only_the_rules_the_person_changed_are_sent():
    steps = [typed("minutes", "45"), typed("cap_usd", "10"), typed("rounds", "2"), typed("model", "sonnet"), click("crew-ask")]
    t = text(run(ans(), steps, extra=STARTED)["steps"][-1]["screen"])
    assert "45 minutes" in t and "2 rounds," in t and "$10" in t
    out = run(ans(), steps + [click("crew-go")], extra=STARTED)
    assert posts(out) == [("/api/research/crew", {"minutes": 45, "rounds": 2})]
    out = run(ans(), [typed("model", "opus"), typed("cap_usd", "2.5"), click("crew-ask"), click("crew-go")], extra=STARTED)
    assert posts(out) == [("/api/research/crew", {"model": "opus", "cap_usd": 2.5})]


def test_a_rule_that_is_not_usable_is_said_and_nothing_is_sent():
    out = run(ans(), [typed("minutes", "soon"), click("crew-ask"), click("crew-go")], extra=STARTED)
    assert out["posted"] == [] and "Minutes must be a whole number above zero." in text(out["steps"][-1]["screen"])


def test_409_and_422_show_their_plain_reason():
    for status, why in ((409, "A run is already running on this laptop."), (422, "Claude Code is not signed in on this laptop.")):
        extra = {"/api/research/crew": {"$status": status, "$body": {"ok": False, "reason": why}}}
        out = run(ans(), [click("crew-ask"), click("crew-go")], extra=extra)
        s = out["steps"][-1]["screen"]
        assert why in text(s) and "rs-cwarn" in s, status


def test_a_start_that_cannot_happen_shows_why_and_no_button():
    s = run(ans(crew=dict(CREW, can_start=False, why_not="No idea is signed yet.")))["screen"]
    assert "No idea is signed yet." in text(s) and 'data-rs="crew-ask"' not in s


# ---- running ----

RUNNING = a_run(running=True, cost_usd=1.234, round=2, jobs=JOBS, notes=7)


def test_a_running_run_shows_each_job_its_checklist_the_round_the_cost_the_rules_and_stop():
    out = run(ans([RUNNING]))
    s = out["screen"]
    t = text(s)
    assert "The crew is researching" in t and "Round 2 of 4" in t and "$1.23 of $10 used so far" in t and "7 notes saved so far" in t
    assert "30 minutes" in t and "whichever comes first" in t
    assert 'data-rs="crew-stop"' in s and 'data-rs="crew-ask"' not in s
    assert "The event's pages read, done" in t and "The gallery read, not done" in t
    # a job's state is a word as well as a mark, never colour alone
    for pair in ("Rules and judges done", "Rival entries running", "First-hand accounts sat out", "Stand-in judge failed"):
        assert pair in t, pair
    assert "✓" in s and "☑" in s and "☐" in s


def test_stop_posts_and_says_so():
    out = run(ans([RUNNING]), [click("crew-stop")], extra={"/api/research/crew/stop": {"stopped": True}})
    assert posts(out) == [("/api/research/crew/stop", {})]
    assert "The run is stopping." in text(out["steps"][-1]["screen"])
    out = run(ans([RUNNING]), [click("crew-stop")], extra={"/api/research/crew/stop": {"stopped": False}})
    assert "nothing to stop" in text(out["steps"][-1]["screen"])


def test_the_running_view_follows_the_answers_as_the_app_refreshes():
    a1, a2 = ans([RUNNING]), ans([dict(RUNNING, round=3, cost_usd=2.5)])
    out = run_app({"hash": "#/research", "answers": {"/api/research": [a1, a2], "/api/switches": {"research": True}},
                   "steps": [{"fire": 3000}]}, SCREEN)
    assert "Round 3 of 4" in text(out["steps"][-1]["screen"]) and "$2.5 of $10" in text(out["steps"][-1]["screen"])


def test_a_run_from_another_laptop_shows_its_state_with_no_stop():
    other = a_run(here=False, running=False, started_by="matthew", notes=2)
    s = run(ans([other]))["screen"]
    t = text(s)
    assert "A run started on another laptop" in t and "Matthew started it" in t and "2 notes saved" in t
    assert 'data-rs="crew-stop"' not in s
    both = a_run(here=False, running=True, round=1, jobs=JOBS)
    assert 'data-rs="crew-stop"' not in run(ans([both]))["screen"]


def test_a_run_with_no_report_that_is_not_running_here_says_it_ended():
    s = run(ans([a_run(running=False, jobs=JOBS[:1])]))["screen"]
    assert "ended without a report" in text(s) and 'data-rs="crew-ask"' in s


# ---- the report ----

def test_a_report_shows_its_text_the_rule_that_stopped_it_and_each_suggestion():
    s = run(ans([a_run(report=REPORT)]))["screen"]
    t = text(s)
    assert "The crew’s report" in t and "The idea holds up." in t and "It stopped on: saturation" in t
    assert "Cut Account sign-in" in t and "Nobody wants it" in t and "Drops: Account sign-in" in t and "Based on 1 note" in t
    assert s.count("Open in New change") == 2
    assert 'data-go="#/new/crew/report-1/0"' in s and 'data-go="#/new/crew/report-1/1"' in s
    assert "Review the drafted marks" in s and 'data-go="#/event"' in s and "drafted 1 mark" in t
    assert 'data-rs="crew-ask"' in s and "Research and challenge it again" in t


def test_no_marks_no_review_button_and_no_suggestions_says_so():
    s = run(ans([a_run(report=dict(REPORT, marks=[], suggestions=[]))]))["screen"]
    assert "Review the drafted marks" not in s and "no change to suggest" in text(s)


def test_a_newer_running_run_shows_above_the_last_report():
    s = run(ans([dict(RUNNING, id="run-2"), a_run(report=REPORT)]))["screen"]
    assert s.index("The crew is researching") < s.index("The crew’s report")


# ---- the switch ----

def test_switched_off_the_screen_opens_with_no_crew_panel_and_nothing_is_posted():
    for switches in ({"research": False}, {}, {"$fail": True}):
        out = run_app({"hash": "#/research", "answers": {"/api/research": ans([a_run(report=REPORT)]), "/api/switches": switches}}, SCREEN)
        s = out["screen"]
        assert "One thing" not in s and "No research notes yet" in s, switches
        assert "Research and challenge" not in s and "rs-cp" not in s and "The crew" not in s, switches
        assert out["posted"] == []


# ---- escaping ----

def test_everything_from_the_server_is_escaped():
    rep = dict(REPORT, text=BAD, stopped_by=BAD, suggestions=[{"sentence": BAD, "reason": BAD, "goes": [{"id": "x", "title": BAD}], "based_on": []}])
    r = a_run(report=rep, started_by=BAD)
    for a in (ans([r]), ans([dict(RUNNING, jobs=[{"name": BAD, "status": BAD, "checklist": [{"item": BAD, "done": False}]}], started_by=BAD)]),
              ans([], crew=dict(CREW, can_start=False, why_not=BAD))):
        s = run(a)["screen"]
        assert "<img" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s


# ---- the orchestrator decides (switch `orchestrator_decides`): no fields, one line, the start sends nothing ----

LINE = "It stops at whichever comes first: 20 minutes, 10 dollars of your Claude usage, or 4 rounds (model: sonnet). 20 minutes, so it ends before the deadline at 6:00 PM."
CHOICE = {"minutes": 20, "dollars": 10, "rounds": 4, "model": "sonnet", "why": {"minutes": "20 minutes, so it ends before the deadline at 6:00 PM"}, "line": LINE}
ON = {"/api/switches": {"research": True, "orchestrator_decides": True}}


def test_with_the_switch_on_the_four_fields_are_gone_and_the_line_shows_under_the_one_button():
    out = run(ans(crew=dict(CREW, choice=CHOICE)), extra=ON)
    s = out["screen"]
    assert "data-rf" not in s and 'class="rs-in"' not in s and "Usage cap (dollars)" not in s and "Rounds at most" not in s
    assert s.count('data-rs="crew-ask"') == 1 and LINE in text(s) and s.index('data-rs="crew-ask"') < s.index("rs-chosen")
    assert "Rules and judges" in text(s) and out["posted"] == []


def test_the_start_sends_nothing_for_the_server_to_fill_from_its_own_choice():
    out = run(ans(crew=dict(CREW, choice=CHOICE)), [click("crew-ask")], extra={**ON, **STARTED})
    t = text(out["steps"][0]["screen"])
    assert "Start the crew?" in t and "your own Claude Code login" in t and LINE in t and "data-rf" not in out["steps"][0]["screen"]
    out = run(ans(crew=dict(CREW, choice=CHOICE)), [click("crew-ask"), click("crew-go")], extra={**ON, **STARTED})
    assert posts(out) == [("/api/research/crew", {})]
    assert "The crew has started." in text(out["steps"][-1]["screen"])


def test_the_line_is_escaped_and_a_typed_field_event_changes_nothing():
    out = run(ans(crew=dict(CREW, choice=dict(CHOICE, line=BAD))), [typed("minutes", "45")], extra=ON)
    assert BAD not in out["screen"] and "&lt;img" in out["screen"]
    out = run(ans(crew=dict(CREW, choice=CHOICE)), [typed("minutes", "45"), click("crew-ask"), click("crew-go")], extra={**ON, **STARTED})
    assert posts(out) == [("/api/research/crew", {})]


def test_with_the_switch_off_the_server_gives_no_choice_and_the_fields_stay():
    s = run(ans(), extra={"/api/switches": {"research": True, "orchestrator_decides": False}})["screen"]
    assert s.count("data-rf=") == 4 and "rs-chosen" not in s
