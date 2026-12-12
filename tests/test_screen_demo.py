"""The Demo screen (docs/demo-check.md, "The Demo screen"), run in node through tests/js/app_harness.cjs with
stand-in answers in the shape of the app's contract: GET /api/demo gives `{ok, idea, demo, parts, person}`, where
`demo` is the "state" part of `demostate.demo_and_cut` (steps, deadline, files, cannot_see). The routes themselves
are tested with the server; here the answers are made up."""

import copy
import json
import re

import pytest

from test_pageserver import run_app

SCREEN = "screen-demo.js"
UNDER = []
WORKED_NO_PROJECT = "no new work and no file touched for the first time under this step, and, in the change log since the run, no change that drops a part under it, adds a part under its parts or adds a need from a part under it (this laptop's files were not compared)"
WORKED_PROJECT = "no new work and no file touched for the first time under this step, and, in the change log since the run, no change that drops a part under it, adds a part under its parts or adds a need from a part under it; and no recorded file under it newer than the run in the project's working folders on this laptop (in a linked working folder, newer than that folder's own creation too)"
LOG = "the change log"
FILE_TIME = "on this laptop, by the file's modification time"
CANNOT = ["Edits to recorded files made on other laptops.", "Whether the demo really still works."]
PARTS = [{"id": "c-bgs", "title": "Background saver"}, {"id": "c-hist", "title": "History"},
         {"id": "c-auth", "title": "Auth"}, {"id": "c-alert", "title": "Copy alerts"}]


def part(pid):
    return next(p for p in PARTS if p["id"] == pid)


def step(number, sid, text, state, parts=("c-bgs",), run=None, reasons=(), changes=(), worked_means=WORKED_NO_PROJECT, **kw):
    return dict({"number": number, "id": sid, "text": text, "parts": [part(p) for p in parts], "state": state,
                 "rank": 0 if state == "broken by a cut" else 1, "reasons": list(reasons), "run": run, "changes": list(changes),
                 "under": UNDER, "files_missing": [], "worked_means": worked_means}, **kw)


RUN1 = {"id": "run-1", "who": "jonathan", "at": "2026-11-28T11:20:00Z"}
BROKEN_REASON = {"part": part("c-bgs"), "within": part("c-alert"), "needed": None, "via": [], "cut_part": part("c-bgs"), "nested": True,
                 "version": {"id": "version-v2", "signer": "matthew", "at": "2026-11-28T11:30:00Z"}, "culprit": part("c-alert")}
NEEDED_REASON = {"part": part("c-hist"), "within": None, "needed": part("c-auth"), "via": [part("c-bgs")], "cut_part": part("c-auth"),
                 "nested": False, "version": {"id": "version-v2", "signer": "matthew", "at": "2026-11-28T11:30:00Z"}, "culprit": part("c-auth")}
STEPS = [
    step(3, "s3", "See an alert for a copy", "broken by a cut", parts=("c-alert",), reasons=[BROKEN_REASON]),
    step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1),
    step(2, "s2", "See the history", "run it again", parts=("c-hist",), run=RUN1, changes=[
        {"kind": "new work", "source": LOG, "work": "w1", "work_title": "History API", "part": part("c-hist"), "who": "agent-emma", "agent_name": "emma-claude", "recorded_through": "laptop", "at": "2026-11-28T11:25:00Z"},
        {"kind": "new file", "source": LOG, "work": "w1", "work_title": "History API", "file_id": "f1", "file": "src/store.py", "who": "agent-emma", "agent_name": "emma-claude", "recorded_through": "laptop", "at": "2026-11-28T11:26:00Z"},
        {"kind": "file changed on this laptop", "source": FILE_TIME, "file": "src/match.py", "folder": "/work/app-wt", "at": "2026-11-28T11:27:00Z", "run_at": "2026-11-28T11:20:00Z"}]),
    step(4, "s4", "Open the reports", "never run", parts=("c-auth",)),
]
DEADLINE = {"at": "2026-12-05T17:00:00Z", "hours_left": 129.3, "minutes_left": 7758, "seconds_left": 465480, "passed": False,
            "span": "129.3 hours", "line": "Deadline 2026-12-05T17:00:00Z: 129.3 hours left."}


def answer(steps=None, deadline=DEADLINE, compared=False, person="jonathan", demo=True, parts=None, **kw):
    steps = copy.deepcopy(STEPS if steps is None else steps)
    files = {"compared": True, "line": "This laptop's files were compared with the run times, in /work/shop."} if compared else \
        {"compared": False, "line": "This laptop's files were not compared: no project folder was given."}
    d = {"idea": "idea-1", "demo": {"id": "demo-1", "at": "2026-11-28T11:10:00Z", "signer": "jonathan"}, "deadline": deadline,
         "steps": steps, "files": files, "cannot_see": CANNOT, "queries": [], "reads": 1, "other_sources": [], "project": None}
    d.update(kw)
    return {"ok": True, "idea": "idea-1", "demo": d if demo else None, "deadline": deadline,   # GET /api/demo's own deadline, in every state
            "parts": PARTS if parts is None else parts, "person": person}


def spec(ans=None, steps=(), person="jonathan", **extra):
    out = {"hash": "#/demo", "person": person, "answers": {"/api/demo": answer() if ans is None else ans, "/api/switches": {"talk": True}},
           "steps": list(steps), "talkScreen": True}   # Talk on: the links go to Talk's change block
    out.update(extra)
    return out


def run(ans=None, steps=(), **kw):
    return run_app(spec(ans, steps, **kw), SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def step_rows(html):
    """Each step's block of HTML, in the order shown."""
    return re.findall(r'<div class="dm-step dm-rs[^"]*" data-step="[^"]*">.*?(?=<div class="dm-step dm-rs|</div></div><aside)', html, re.S)


def run_open(ans=None, steps=(), **kw):
    """The screen with every step opened by a click on its line (the details of a step are behind that click)."""
    a = answer() if ans is None else ans
    ids = [st["id"] for st in sorted(a["demo"]["steps"], key=lambda x: (x["rank"], x["number"]))] if a.get("demo") else []
    return run(a, [click("step-toggle", id=i) for i in ids] + list(steps), **kw)


def click(action, **attrs):
    return {"click": {"attrs": dict({"data-dm": action}, **{"data-" + k: v for k, v in attrs.items()})}}


def type_into(field, value):
    return {"input": {"attrs": {"data-f": field}, "value": value}}


# a stand-in for App.signDraft that records its calls (the real one is tested with the frame)
SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def run_signing(spec_, stub):
    return run_app(spec_, stub, SCREEN)


# ---- the frame ----

def test_the_screen_is_the_demo_route_and_lights_the_demo_row():
    out = run()
    assert out["hash"] == "#/demo"
    assert re.findall(r'class="ni act" data-go="(#/\w+)"', out["sb"]) == ["#/demo"]
    assert text(out["tb"]).startswith("Demo Edit the steps")
    assert out["fetched"].count("/api/demo") == 1
    assert "Can we demo right now?" in out["screen"]


def test_nothing_is_drawn_before_the_first_answer():
    out = run_app({"hash": "#/demo", "answers": {}}, SCREEN)
    assert out["screen"] == "" and "Edit the steps" not in out["tb"]


def test_the_idea_is_asked_for_by_its_id_once_it_is_known():
    ver = {"id": "v1", "sentence": "x", "idea": "Clipboard", "idea_id": "idea-1", "signer": "jonathan", "at": "2026-11-28T11:00:00Z",
           "current": True, "replaces": []}
    out = run_app({"hash": "#/demo", "answers": {"/api/changes": {"changes": [ver]}, "/api/demo?idea=idea-1": answer(),
                                                  "/api/graph?version=v1": {"version": "v1", "items": [], "links": [], "parts": {}, "paths": []}}}, SCREEN)
    assert "/api/demo?idea=idea-1" in out["fetched"] and "Paste from the keyboard row" in out["screen"]


# ---- the states ----

def test_broken_steps_come_first_then_the_rest_in_the_demos_order_with_each_state_in_words():
    rows = step_rows(run()["screen"])
    assert [re.search(r'data-step="([^"]+)"', r).group(1) for r in rows] == ["s3", "s1", "s2", "s4"]
    states = [re.search(r'dm-st">.*?</span>([^<]+)</span>', r).group(1) for r in rows]
    assert states == ["Broken by a cut", "Worked", "Run it again", "Never run"]
    # a state is a word and a dot of its own shape, not colour alone
    assert 'class="dot stop"' in rows[0] and 'class="dot go"' in rows[1]
    assert 'class="dot hollow attn"' in rows[2] and 'class="dot hollow"' in rows[3]


def test_an_answer_not_in_rank_order_is_shown_broken_first_anyway():
    shuffled = answer(steps=list(reversed(STEPS)))
    rows = step_rows(run(shuffled)["screen"])
    assert [re.search(r'data-step="([^"]+)"', r).group(1) for r in rows] == ["s3", "s1", "s2", "s4"]


def test_a_broken_step_says_which_part_which_cut_part_who_cut_it_and_when():
    out = run_open(answer(steps=[STEPS[0]]))
    row = text(step_rows(out["screen"])[0])
    assert "Broken by a cut" in row
    assert ("The step shows “Copy alerts”, inside its part “Background saver”. “Background saver” was cut, "
            "and “Copy alerts” is nested under it, by Matthew at 28 Nov, 11:30 in a change.") in row
    assert "I ran it and it worked" not in row   # a broken step cannot be run


def test_a_step_broken_through_a_need_names_the_needed_part_and_the_parts_between():
    row = text(step_rows(run_open(answer(steps=[step(1, "s1", "See the tables", "broken by a cut", parts=("c-hist",), reasons=[NEEDED_REASON])]))["screen"])[0])
    assert "The step shows its part “History”, which needs “Auth” (through “Background saver”). “Auth” was cut, by Matthew at 28 Nov, 11:30" in row


def test_a_broken_step_with_no_version_that_cut_it_says_only_what_the_answer_says():
    reason = dict(NEEDED_REASON, cut_part=None, version=None)
    row = text(step_rows(run_open(answer(steps=[step(1, "s1", "x", "broken by a cut", parts=("c-hist",), reasons=[reason])]))["screen"])[0])
    assert "“Auth” is no longer in the product." in row and " by " not in row.split("Auth” is no longer")[1]


def test_the_version_that_cut_a_part_links_to_its_page_when_the_page_knows_it():
    ver = {"id": "version-v2", "sentence": "x", "idea": "Clipboard", "signer": "matthew", "at": "2026-11-28T11:30:00Z", "current": True, "replaces": []}
    out = run_app({"hash": "#/demo", "answers": {"/api/demo": answer(steps=[STEPS[0]]), "/api/changes": {"changes": [ver]}},
                   "steps": [click("step-toggle", id="s3")]}, SCREEN)
    assert 'data-go="#/change/version-v2">v1</span>' in out["screen"]


def test_a_never_run_step_says_nobody_signed_it_and_can_be_run():
    row = step_rows(run_open()["screen"])[3]
    assert "Never run" in text(row) and "Nobody has confirmed that this step ran and worked." in text(row)
    assert 'data-dm="ran" data-id="s4" role="button" tabindex="0"' in row   # reachable by keyboard


def test_a_worked_step_says_who_when_and_what_worked_means_without_a_project_folder():
    row = text(step_rows(run_open()["screen"])[1])
    assert "Confirmed as worked by Jonathan at 28 Nov, 11:20." in row
    assert "Worked means" not in row   # it is in the right column, behind a click


def test_what_worked_means_is_in_the_right_column_behind_a_click():
    closed = text(run()["screen"])
    assert "What “worked” means" in closed and WORKED_NO_PROJECT not in closed
    opened = run(steps=[click("worked-toggle")])["screen"]
    assert WORKED_NO_PROJECT + "." in text(opened[opened.index("<aside"):])


def test_a_worked_step_with_a_project_folder_says_that_files_were_compared():
    ans = answer(steps=[step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1, worked_means=WORKED_PROJECT)], compared=True)
    out = run(ans)
    out = run(ans, steps=[click("worked-toggle")])
    assert "no recorded file under it newer than the run in the project's working folders" in text(out["screen"])
    assert "This laptop's files were compared with the run times, in /work/shop." in text(out["screen"])
    assert "were not compared" not in text(out["screen"])


def test_the_not_compared_line_is_shown_once_when_no_project_folder_was_given():
    out = run()
    assert text(out["screen"]).count("This laptop's files were not compared: no project folder was given.") == 1


def test_a_run_it_again_step_lists_each_change_with_its_source_said_plainly():
    row = text(step_rows(run_open()["screen"])[2])
    assert "Last confirmed as worked by Jonathan at 28 Nov, 11:20. Since then:" in row
    assert "New work “History API” on “History”, taken by emma-claude at 28 Nov, 11:25. (from the change log)" in row
    assert "A file touched for the first time, src/store.py, in work “History API”, by emma-claude at 28 Nov, 11:26. (from the change log)" in row
    assert ("The file src/match.py was changed on this laptop in /work/app-wt at 28 Nov, 11:27, after the run at 28 Nov, 11:20. "
            "(from this laptop's files, by each file's modification time)") in row


def test_the_signed_changes_under_a_step_are_told_with_who_and_which_part():
    changes = [{"kind": "part dropped", "source": LOG, "version": "version-v2", "who": "matthew", "at": "2026-11-28T11:30:00Z",
                "part": part("c-alert"), "cut_part": part("c-bgs"), "nested": True},
               {"kind": "part added", "source": LOG, "version": "version-v2", "who": "matthew", "at": "2026-11-28T11:30:00Z",
                "part": {"id": "x", "title": "Slot"}, "parent": part("c-bgs")},
               {"kind": "need added", "source": LOG, "version": "version-v2", "who": "matthew", "at": "2026-11-28T11:30:00Z",
                "part": part("c-hist"), "needed": part("c-auth")},
               {"kind": "no record", "source": LOG, "at": "2026-11-28T11:20:00Z",
                "what": "the run's own record is not in this copy's change log, so what changed since cannot be told"}]
    row = text(step_rows(run_open(answer(steps=[step(1, "s1", "x", "run it again", run=RUN1, changes=changes)]))["screen"])[0])
    assert "Matthew dropped “Copy alerts” (nested under “Background saver”, which was dropped) in a change at 28 Nov, 11:30." in row
    assert "Matthew added “Slot” under “Background saver”" in row and "Matthew made “History” need “Auth”" in row
    assert "so what changed since cannot be told (28 Nov, 11:20)" in row


def test_work_with_no_recorded_agent_is_not_given_the_helpers_identity_as_its_agent():
    item = {"kind": "new work", "source": LOG, "work": "w9", "part": part("c-hist"), "who": None, "recorded_through": "laptop-helper", "at": "2026-11-28T11:25:00Z"}
    row = text(step_rows(run_open(answer(steps=[step(1, "s1", "x", "run it again", run=RUN1, changes=[item])]))["screen"])[0])
    assert "w9" not in row and "(name not read yet)" in row   # no title was read: said so, not the id
    assert "taken by no recorded agent (no TOOK link says who took it; it was recorded through this copy’s helper identity laptop-helper)" in row


def test_recorded_files_missing_from_the_project_folder_are_named():
    s = step(1, "s1", "x", "worked", run=RUN1, files_missing=["gone.py"])
    assert "Recorded files that are in none of the project's working folders: gone.py." in text(run_open(answer(steps=[s]))["screen"])


def test_what_this_cannot_see_is_folded_away_in_the_right_column_and_lists_the_answers_lines():
    out = run()
    m = re.search(r'<div class="dm-fold"><div class="dm-fh" data-dm="see-toggle"[^>]*aria-expanded="false">.*?What this cannot see</div></div>', out["screen"], re.S)
    assert m and CANNOT[0] not in out["screen"]   # closed
    opened = run(steps=[click("see-toggle")])
    assert [text(x) for x in re.findall(r'<span class="dm-lt">(.*?)</span>', opened["screen"])] == CANNOT
    assert CANNOT[0] in text(opened["screen"][opened["screen"].index("<aside"):])


def test_the_answer_leads_worked_out_from_the_states_of_the_steps():
    out = run()["screen"]
    assert "Not yet: 1 step broken by a cut, 1 to run again, 1 never run. 1 worked." in text(out)
    assert out.index("dm-answer") < out.index("dm-dl") < out.index("dm-list")
    assert "Of 4 steps" not in text(out)
    three = [dict(st, state="broken by a cut", rank=0) for st in STEPS[:2]] + [STEPS[3]]
    assert "Not yet: 2 steps broken by a cut, 1 never run." in text(run(answer(steps=three))["screen"])
    ok = [step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), step(2, "s2", "See it", "worked", run=RUN1)]
    assert "Yes: every step worked." in text(run(answer(steps=ok))["screen"])


def test_each_step_is_one_line_with_a_short_reason_and_its_details_open_with_a_click():
    out = run()["screen"]
    t = text(out)
    for why in ["Background saver was cut at 11:30.", "Jonathan ran it at 11:20.", "Changed since the run at 11:20.", "Nobody has run it yet."]:
        assert why in t, why
    assert "The step shows" not in t and "I ran it and it worked" not in t and "Since then" not in t   # all behind the click
    assert 'role="button"' in step_rows(out)[0] and 'aria-expanded="false"' in step_rows(out)[0]
    opened = run(steps=[click("step-toggle", id="s2")])["screen"]
    rows = step_rows(opened)
    assert 'aria-expanded="true"' in rows[2] and "Since then" in text(rows[2]) and "Since then" not in text(rows[0])
    again = run(steps=[click("step-toggle", id="s2"), click("step-toggle", id="s2")])["screen"]
    assert "Since then" not in text(again)


def test_a_run_missing_from_the_change_log_does_not_say_what_changed():
    lost = step(2, "s2", "See the history", "run it again", parts=("c-hist",), run=RUN1, changes=[
        {"kind": "no record", "source": LOG, "at": RUN1["at"], "what": "the run's own record is not in this copy's change log, so what changed since cannot be told"}])
    t = text(run(answer(steps=[lost]))["screen"])
    assert "Run at 11:20; changes since are not known." in t and "Changed since the run" not in t


def test_the_check_s_small_print_is_in_the_right_column():
    out = run()["screen"]
    side = out[out.index("<aside"):]
    assert "About this check" in side and "Steps confirmed by Jonathan at 28 Nov, 11:10." in text(side)
    assert "This laptop's files were not compared: no project folder was given." in text(side)
    assert "Steps confirmed by" not in out[:out.index("<aside")]


# ---- the deadline ----

def dl(span, passed, seconds, **kw):
    return dict({"at": "2026-12-05T17:00:00Z", "hours_left": 0.0, "minutes_left": 0, "seconds_left": seconds,
                 "passed": passed, "span": span, "line": "x"}, **kw)


def test_the_deadline_line_is_the_servers_line_in_all_three_sources():
    ev = dict(DEADLINE, source="event", line="Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left.")
    assert "Deadline Dec 11, 2026 @ 6:00pm PST: 326.5 hours left." in text(run(answer(deadline=ev))["screen"])   # the UTC text is left off
    own = dict(DEADLINE, source="demo")
    assert DEADLINE["line"] in text(run(answer(deadline=own))["screen"])
    none = {"at": None, "hours_left": None, "source": None, "line": "No deadline is set."}
    t = text(run(answer(deadline=none))["screen"])
    assert "No deadline is set." in t and "for this demo" not in t
    passed = dl("2.5 hours", True, -9000, source="event", line="The deadline passed 2.5 hours ago.")
    assert "The deadline passed 2.5 hours ago." in text(run(answer(deadline=passed))["screen"])


def open_editor_with(deadline):
    return run_app(spec(answer(deadline=deadline), [click("edit")]), SCREEN)


def test_the_editor_hides_its_deadline_field_when_the_event_sets_it_and_keeps_it_otherwise():
    ev = dict(DEADLINE, source="event")
    t = open_editor_with(ev)["screen"]
    assert 'id="dm-deadline"' not in t and "ed-deadline-clear" not in t
    assert "The deadline is the event's" in t and 'data-go="#/event"' in t
    for src in ("demo", None):
        t = open_editor_with(dict(DEADLINE, source=src))["screen"]
        assert 'id="dm-deadline"' in t and "ed-deadline-clear" in t and "the event's" not in t


EVENT_LINE = "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."


def test_an_event_and_no_demo_still_shows_the_deadline_line_and_asks_no_deadline():
    ev = dict(DEADLINE, source="event", line=EVENT_LINE)
    out = run(answer(demo=False, deadline=ev))
    assert EVENT_LINE in text(out["screen"]) and "No demo steps yet" in text(out["screen"])
    first = run(answer(demo=False, deadline=ev), steps=[click("start-write")])["screen"]
    assert 'id="dm-deadline"' not in first and "ed-deadline-clear" not in first
    assert "The deadline is the event's, so it is not asked here." in text(first) and 'data-go="#/event"' in first
    s = spec(answer(demo=False, deadline=ev))
    s["answers"]["/api/demo/drafts"] = DRAFT_ANSWER
    k = keys(run_app(dict(s, steps=[click("start-write")]), SCREEN)["screen"])[0]
    s["steps"] = [click("start-write"), type_into("text:" + k, "Open it"),
                  {"input": {"attrs": {"data-f": "addpart:" + k}, "value": "c-bgs"}}, click("ed-review")]
    assert draft_body(run_app(s, SCREEN))["deadline"] == ""


def test_with_no_event_and_no_demo_the_first_editor_keeps_its_deadline_field():
    none = {"at": None, "hours_left": None, "source": None, "line": "No deadline is set."}
    out = run(answer(demo=False, deadline=none))
    assert "No deadline is set." in text(out["screen"])
    first = run(answer(demo=False, deadline=none), steps=[click("start-write")])["screen"]
    assert 'id="dm-deadline"' in first and "the event's" not in first


def test_an_event_deadline_is_sent_as_empty_from_the_editor():
    s = spec(answer(deadline=dict(DEADLINE, source="event")))
    s["answers"]["/api/demo/drafts"] = DRAFT_ANSWER
    s["steps"] = [click("edit"), click("ed-review")]
    assert draft_body(run_app(s, SCREEN))["deadline"] == ""


# ---- "I ran it and it worked" ----

def runs_spec(extra=None, draft=None, passkey=None, person="jonathan", ans=None):
    answers = {"/api/demo": answer() if ans is None else ans,
               "/api/demo/runs": draft or {"$status": 201, "$body": {"ok": True, "id": "run-laptop-r9", "statement": '{"copy":"laptop","person":"jonathan","result":"worked","run":"run-laptop-r9","step":"s4","what":"demo run"}'}}}
    if passkey is not None:
        answers["/api/passkey"] = passkey
    return dict(spec(person=person), answers=dict({"/api/switches": {"talk": True}, **answers}, **(extra or {})))


ADMITTED = {"ok": True, "person": "jonathan", "state": "admitted", "fingerprint": "AAAA-BBBB", "slip_origin": None}


def test_enter_and_space_on_i_ran_it_press_it(stub):
    for key in ("Enter", " "):
        s = runs_spec(passkey=ADMITTED)
        s["steps"] = [{"keydown": {"key": key, "attrs": {"data-dm": "ran", "data-id": "s4"}}}]
        out = run_signing(s, stub)
        assert [p["body"] for p in out["posted"] if p["path"] == "/api/demo/runs"] == ['{"step":"s4"}'], key


def test_every_button_of_the_run_panel_is_a_keyboard_stop_and_enter_presses_it(stub):
    s = runs_spec(passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4")]
    panel = run_signing(s, stub)["screen"]
    run = panel[panel.index('class="dm-run"'):]
    assert 'data-dm="run-sign" role="button" tabindex="0"' in run and 'data-dm="run-cancel" role="button" tabindex="0"' in run
    s["steps"] = [click("ran", id="s4"), {"keydown": {"key": "Enter", "attrs": {"data-dm": "run-cancel"}}}]
    assert 'class="dm-run"' not in run_signing(s, stub)["screen"]   # Enter on Cancel closes it


def test_pressing_i_ran_it_makes_the_run_draft_and_shows_the_exact_statement(stub):
    s = runs_spec(passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4")]
    out = run_signing(s, stub)
    assert [p for p in out["posted"] if p["path"] == "/api/demo/runs"] == [{"path": "/api/demo/runs", "body": '{"step":"s4"}'}]
    panel = out["screen"]
    assert "Your passkey will confirm exactly this text." in text(panel)
    assert "Jonathan says: “Open the reports” was run and it worked." in text(panel)
    assert text(re.search(r'<div class="dm-code">(.*?)</div>', panel, re.S).group(1)) == s["answers"]["/api/demo/runs"]["$body"]["statement"]
    assert 'data-dm="run-sign"' in panel and "Confirm as Jonathan" in text(panel)


def test_signing_the_run_calls_app_sign_draft_with_the_draft_and_the_shown_statement_then_waits_for_the_next_read(stub):
    s = runs_spec(passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4"), click("run-sign"), {"eval": "window.signCalls"}]
    out = run_signing(s, stub)
    statement = s["answers"]["/api/demo/runs"]["$body"]["statement"]
    assert out["values"][-1] == [["run-laptop-r9", statement]]
    assert "Confirmed. This step shows Worked after the next read" in text(out["screen"])
    assert out["fetched"].count("/api/demo") >= 2   # it reads the answer again at once


def test_the_signed_line_goes_when_the_next_read_shows_the_step_as_worked(stub):
    now_worked = copy.deepcopy(STEPS)
    now_worked[3] = step(4, "s4", "Open the reports", "worked", parts=("c-auth",), run={"id": "run-laptop-r9", "who": "jonathan", "at": "2026-11-28T12:00:00Z"})
    s = runs_spec(passkey=ADMITTED)
    s["answers"]["/api/demo"] = [answer(), answer(steps=now_worked)]   # the first read, then the read after the signing
    s["steps"] = [click("ran", id="s4"), click("run-sign")]
    out = run_signing(s, stub)
    rows = step_rows(out["screen"])
    assert "Worked" in text(rows[-1]) and "Open the reports" in text(rows[-1])
    assert "Confirmed. This step shows Worked" not in text(out["screen"])


def test_a_signing_that_fails_shows_the_plain_reason_and_keeps_the_statement(stub):
    s = runs_spec(passkey=ADMITTED)
    s["steps"] = [{"eval": "window.signAnswer = { ok: false, reason: 'Not confirmed: the passkey was not used.', passkey: false }"},
                  click("ran", id="s4"), click("run-sign")]
    out = run_signing(s, stub)
    assert "Not confirmed: the passkey was not used." in text(out["screen"]) and 'data-dm="run-sign"' in out["screen"]


def test_a_person_with_no_admitted_passkey_is_sent_to_talk_with_one_line_and_nothing_is_drafted(stub):
    for state in ("none", "waiting"):
        s = runs_spec(passkey={"ok": True, "person": "jonathan", "state": state, "fingerprint": None, "slip_origin": None})
        s["steps"] = [click("ran", id="s4")]
        out = run_signing(s, stub)
        assert not [p for p in out["posted"] if p["path"] == "/api/demo/runs"]
        assert "You have no admitted passkey on this page, so nothing can be confirmed yet. Make one in Talk; this step stays as it is." in text(out["screen"])
        assert 'class="lk dm-link" data-go="#/talk/change">Open Talk</span>' in out["screen"] and "#/new" not in out["screen"]
    nobody = runs_spec(passkey=ADMITTED, person=None, ans=answer(person=None))
    nobody["steps"] = [click("ran", id="s4")]
    gone = run_signing(nobody, stub)
    assert not [p for p in gone["posted"] if p["path"] == "/api/demo/runs"]
    assert "No one is set to confirm changes on this laptop" in text(gone["screen"]) and "You have no admitted passkey on this page" in text(gone["screen"])


def test_a_challenge_refused_for_the_persons_slip_sends_them_to_new_change_too(stub):
    s = runs_spec(passkey=ADMITTED)
    s["steps"] = [{"eval": "window.signAnswer = { ok: false, reason: 'no person slip for jonathan', passkey: true }"}, click("ran", id="s4"), click("run-sign")]
    out = run_signing(s, stub)
    assert "You have no admitted passkey on this page" in text(out["screen"]) and "run-sign" not in out["screen"]


def test_a_refused_run_draft_shows_the_servers_reason():
    s = runs_spec(draft={"$status": 503, "$body": {"ok": False, "reason": "no person is set on this laptop"}}, passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4")]
    out = run_app(s, SCREEN)
    assert "no person is set on this laptop" in text(out["screen"]) and "run-sign" not in out["screen"]


def test_a_statement_for_another_step_than_the_one_pressed_cannot_be_signed(stub):
    other = {"$status": 201, "$body": {"ok": True, "id": "run-laptop-r9", "statement": '{"person":"jonathan","run":"run-laptop-r9","step":"s1","what":"demo run","result":"worked","copy":"laptop"}'}}
    s = runs_spec(draft=other, passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4"), click("run-sign"), {"eval": "window.signCalls"}]
    out = run_signing(s, stub)
    assert out["values"][-1] == [] and "the statement is for another step than the one pressed" in text(out["screen"])


# ---- untrusted text ----

EVIL = '<img src=x onerror="alert(1)">'


def test_text_from_the_graph_and_from_helpers_is_never_markup():
    bad_part = {"id": "c-evil", "title": EVIL}
    s = step(1, "s1", EVIL + " step", "run it again", parts=("c-bgs",), run=dict(RUN1, who=EVIL), changes=[
        {"kind": "new work", "source": LOG, "work": EVIL, "work_title": EVIL, "part": bad_part, "who": EVIL, "agent_name": EVIL, "recorded_through": EVIL, "at": "2026-11-28T11:25:00Z"},
        {"kind": "new file", "source": LOG, "work": EVIL, "work_title": EVIL, "file_id": "f", "file": EVIL, "who": EVIL, "agent_name": EVIL, "recorded_through": "x", "at": "2026-11-28T11:25:00Z"},
        {"kind": "file changed on this laptop", "source": EVIL, "file": EVIL, "at": "2026-11-28T11:27:00Z"}], files_missing=[EVIL])
    s["parts"] = [bad_part]
    broken = step(2, "s2", "b", "broken by a cut", reasons=[dict(BROKEN_REASON, part=bad_part, within=bad_part, culprit=bad_part, cut_part=bad_part,
                                                               version={"id": EVIL, "signer": EVIL, "at": "2026-11-28T11:30:00Z"})])
    worked = step(3, "s3", "w", "worked", run=dict(RUN1, who=EVIL), worked_means=EVIL)
    ans = answer(steps=[s, broken, worked], person=EVIL, cannot_see=[EVIL], files={"compared": False, "line": EVIL})
    ans["demo"]["demo"]["signer"] = EVIL
    ans["parts"] = [bad_part]
    out = run(ans)
    assert "<img" not in out["screen"] and "&lt;img" in out["screen"]
    out = run(ans, steps=[click("edit")])   # the editor too: step text, part titles, the select's options
    assert "<img" not in out["screen"] and "&lt;img" in out["screen"]
    assert "<img src=x" not in out["sb"] and "<img src=x" not in out["tb"]   # the brand mark is the side bar's one real <img>


def test_the_statement_and_the_names_in_a_run_panel_are_text_too(stub):
    stmt = '{"person":"' + "x<b>y" + '","result":"worked","run":"r","step":"s4","what":"demo run"}'
    s = runs_spec(draft={"$status": 201, "$body": {"ok": True, "id": "r", "statement": stmt}}, passkey=ADMITTED)
    s["steps"] = [click("ran", id="s4")]
    out = run_signing(s, stub)
    assert "<b>y" not in out["screen"] and "x&lt;b&gt;y" in out["screen"]


# ---- the empty state ----

def test_with_no_demo_yet_the_screen_says_what_demo_steps_are_and_offers_to_write_them():
    out = run(answer(demo=False))
    t = text(out["screen"])
    assert "No demo steps yet" in t and "Demo steps are the few things a person does, in order" in t
    assert 'data-dm="start-write"' in out["screen"] and "Write the demo steps" in t
    assert "Edit the steps" not in out["tb"] and "Can we demo right now?" not in t


def test_writing_the_first_demo_opens_the_editor_with_one_blank_step():
    out = run(answer(demo=False), steps=[click("start-write")])
    t = text(out["screen"])
    assert "Edit the demo steps" in t and out["screen"].count('data-f="text:') == 1
    assert "New step: it starts as “Never run”." in t


# ---- writing the steps ----

def edit_spec(extra_steps=(), ans=None):
    return spec(ans, steps=[click("edit"), *extra_steps])


def keys(html):
    return re.findall(r'data-f="text:(\d+)"', html)


def test_the_editor_opens_with_the_steps_in_the_demos_order_each_unchanged():
    out = run_app(edit_spec(), SCREEN)
    t = text(out["screen"])
    assert out["screen"].count('data-f="text:') == 4
    assert [re.search(r'>([^<]*)</textarea>', b).group(1) for b in re.findall(r'<textarea.*?</textarea>', out["screen"])] == [
        "Paste from the keyboard row", "See the history", "See an alert for a copy", "Open the reports"]
    assert t.count("Unchanged: this step keeps its runs.") == 4
    assert "A step you leave as it is keeps its runs. Change its words or its parts and it becomes a new step, which starts as “Never run”." in t


def draft_body(out):
    return json.loads(next(p for p in out["posted"] if p["path"] == "/api/demo/drafts")["body"])


DRAFT_ANSWER = {"$status": 201, "$body": {"ok": True, "id": "demo-laptop-d2", "statement": "{}"}}


def test_the_editor_keeps_an_unchanged_steps_id_and_gives_a_changed_one_none():
    ans = spec()
    ans["answers"]["/api/demo/drafts"] = DRAFT_ANSWER
    ks = {}
    out = run_app(dict(ans, steps=[click("edit")]), SCREEN)
    ks = keys(out["screen"])   # the steps' keys, in the demo's order: 1 2 3 4
    s = dict(ans, steps=[click("edit"),
                         type_into("text:" + ks[1], "See the history and the pins"),   # step 2: new words
                         {"input": {"attrs": {"data-f": "addpart:" + ks[2]}, "value": "c-bgs"}},   # step 3: another part
                         click("ed-review")])
    out = run_app(s, SCREEN)
    body = draft_body(out)
    assert body["steps"] == [
        {"text": "Paste from the keyboard row", "parts": ["c-bgs"], "id": "s1"},
        {"text": "See the history and the pins", "parts": ["c-hist"]},
        {"text": "See an alert for a copy", "parts": ["c-alert", "c-bgs"]},
        {"text": "Open the reports", "parts": ["c-auth"], "id": "s4"}]
    assert body["deadline"] == "2026-12-05T17:00:00Z"   # untouched: sent as it was
    t = text(out["steps"][2]["screen"])
    assert "Changed: this becomes a new step and starts as “Never run”." in t and t.count("Unchanged: this step keeps its runs.") == 2


def test_a_changed_step_put_back_is_the_same_step_again():
    s = spec()
    out = run_app(dict(s, steps=[click("edit")]), SCREEN)
    k = keys(out["screen"])[0]
    s["steps"] = [click("edit"), type_into("text:" + k, "Something else"), click("ed-undo", key=k), {"eval": "App.screenDef('demo').payload().steps[0]"}]
    out = run_app(s, SCREEN)
    assert out["values"][-1] == {"text": "Paste from the keyboard row", "parts": ["c-bgs"], "id": "s1"}


def test_the_editor_adds_orders_and_removes_steps_and_picks_parts_from_the_answer():
    s = spec()
    s["answers"]["/api/demo/drafts"] = DRAFT_ANSWER
    first = run_app(dict(s, steps=[click("edit")]), SCREEN)
    ks = keys(first["screen"])
    s["steps"] = [click("edit"), click("ed-add"), click("ed-rm", key=ks[3]), click("ed-up", key=ks[1]), click("ed-down", key=ks[0]), {"eval": "1"}]
    out = run_app(s, SCREEN)
    html = out["screen"]
    order = [b for b in re.findall(r'<textarea.*?</textarea>', html)]
    assert len(order) == 4 and re.search(r'>([^<]*)</textarea>', order[0]).group(1) == "See the history"
    assert re.search(r'>([^<]*)</textarea>', order[2]).group(1) == "Paste from the keyboard row"
    # the new step is blank, so it cannot be reviewed yet; the select offers the parts of the answer not yet chosen
    options = re.findall(r'<option value="([^"]*)">', html)
    assert "c-bgs" in options and options.count("") == 4
    s["steps"] += [click("ed-review")]
    out = run_app(s, SCREEN)
    assert "Step 4 has no words yet." in text(out["screen"]) and not [p for p in out["posted"] if p["path"] == "/api/demo/drafts"]


def test_the_editor_asks_for_words_and_at_least_one_part_before_it_will_review():
    s = spec(answer(demo=False))
    s["steps"] = [click("start-write"), click("ed-review")]
    assert "Step 1 has no words yet." in text(run_app(s, SCREEN)["screen"])
    k = keys(run_app(dict(s, steps=[click("start-write")]), SCREEN)["screen"])[0]
    s["steps"] = [click("start-write"), type_into("text:" + k, "Open the app"), click("ed-review")]
    assert "Step 1 shows no part yet. Pick at least one." in text(run_app(s, SCREEN)["screen"])


def test_a_new_demo_is_sent_with_only_new_steps_and_the_deadline_in_utc():
    s = spec(answer(demo=False))
    s["answers"]["/api/demo/drafts"] = DRAFT_ANSWER
    k = keys(run_app(dict(s, steps=[click("start-write")]), SCREEN)["screen"])[0]
    s["steps"] = [click("start-write"), type_into("text:" + k, "Open the app"), {"input": {"attrs": {"data-f": "addpart:" + k}, "value": "c-bgs"}},
                  {"input": {"attrs": {"data-f": "deadline"}, "value": "2026-12-05T09:30"}}, click("ed-review")]
    out = run_app(s, SCREEN)   # the harness runs in UTC, so the local time is the UTC time
    assert draft_body(out) == {"steps": [{"text": "Open the app", "parts": ["c-bgs"]}], "deadline": "2026-12-05T09:30:00Z"}
    s["steps"] = s["steps"][:-1] + [click("ed-deadline-clear"), click("ed-review")]
    assert draft_body(run_app(s, SCREEN))["deadline"] == ""


STATEMENT = json.dumps({"what": "demo steps", "person": "jonathan", "copy": "laptop", "demo": "demo-laptop-d2", "idea": "idea-1", "replaces": "demo-1",
                        "deadline": "2026-12-06T10:00:00Z",
                        "steps": ["s1|c-bgs|Paste from the keyboard row", "demostep-laptop-n1|c-hist,c-auth|Pick a | bar, then go"]},
                       sort_keys=True, separators=(",", ":"))


def review_spec(statement=STATEMENT, sign_answer=None):
    s = spec()
    s["answers"]["/api/demo/drafts"] = {"$status": 201, "$body": {"ok": True, "id": "demo-laptop-d2", "statement": statement}}
    k = keys(run_app(dict(s, steps=[click("edit")]), SCREEN)["screen"])
    s["steps"] = [click("edit"), click("ed-review")]
    return s


def test_reviewing_shows_the_statement_read_back_and_the_exact_text(stub):
    out = run_signing(review_spec(), stub)
    t = text(out["screen"])
    assert "You are about to confirm" in t and "Jonathan confirms these demo steps, in this order:" in t
    assert "Paste from the keyboard row Same step, keeps its runs" in t
    assert "Pick a | bar, then go New step, starts as Never run" in t and "History" in t and "Auth" in t   # the words may hold a bar
    assert "Deadline: 6 Dec, 10:00 (2026-12-06T10:00:00Z)." in t
    assert text(re.search(r'<div class="dm-code">(.*?)</div>', out["screen"], re.S).group(1)) == STATEMENT
    assert "Confirm as Jonathan" in t


def test_signing_the_steps_calls_app_sign_draft_then_goes_back_to_the_read_view(stub):
    s = review_spec()
    s["steps"] += [click("ed-sign"), {"eval": "window.signCalls"}]
    out = run_signing(s, stub)
    assert out["values"][-1] == [["demo-laptop-d2", STATEMENT]]
    assert "Can we demo right now?" in out["screen"] and "Edit the demo steps" not in out["screen"]
    assert out["fetched"].count("/api/demo") >= 2


def test_a_refused_signing_of_the_steps_keeps_the_review_and_says_why(stub):
    s = review_spec()
    s["steps"] = s["steps"][:2] + [{"eval": "window.signAnswer = { ok: false, reason: 'the steps name a part that is not live', passkey: false }"}, click("ed-sign")]
    out = run_signing(s, stub)
    assert "You are about to confirm" in out["screen"] and "the steps name a part that is not live" in text(out["screen"])
    s["steps"][2] = {"eval": "window.signAnswer = { ok: false, reason: 'no person slip', passkey: true }"}
    out = run_signing(s, stub)
    assert "You have no admitted passkey on this page" in text(out["screen"]) and 'data-go="#/talk/change"' in out["screen"]


def test_a_statement_this_page_cannot_read_is_shown_but_never_signed(stub):
    s = review_spec(statement="not json")
    s["steps"] += [click("ed-sign"), {"eval": "window.signCalls"}]
    out = run_signing(s, stub)
    assert "This page could not read the statement, so nothing can be confirmed." in text(out["screen"])
    assert out["values"][-1] == [] and text(re.search(r'<div class="dm-code">(.*?)</div>', out["screen"], re.S).group(1)) == "not json"


def test_a_refused_steps_draft_shows_the_reason_and_stays_in_the_editor():
    s = spec()
    s["answers"]["/api/demo/drafts"] = {"$status": 409, "$body": {"ok": False, "reason": "a step shows a part that is not live"}}
    s["steps"] = [click("edit"), click("ed-review")]
    out = run_app(s, SCREEN)
    assert "a step shows a part that is not live" in text(out["screen"]) and "Edit the demo steps" in text(out["screen"])


def test_cancelling_and_going_back_keep_what_was_typed_or_drop_the_edit(stub):
    s = review_spec()
    s["steps"] += [click("ed-back")]
    out = run_signing(s, stub)
    assert "Edit the demo steps" in text(out["screen"])
    s["steps"] += [click("ed-cancel")]
    out = run_signing(s, stub)
    assert "Can we demo right now?" in out["screen"]
    esc_out = run_signing(dict(s, steps=[click("edit"), {"keydown": {"key": "Escape"}}]), stub)
    assert "Can we demo right now?" in esc_out["screen"]


def test_leaving_the_screen_stops_the_reads_and_removes_its_listeners():
    out = run_app(spec(steps=[{"hash": "#/graph"}, {"fire": 3000}]), SCREEN)
    assert out["fetched"].count("/api/demo") == 1   # the timer set for the next read does nothing once the screen is left
    assert out["errors"] == []
