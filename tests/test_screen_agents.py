"""The Agents screen (src/gatekeeper/app/screen-agents.js), run in node through tests/js/app_harness.cjs with
stand-in answers in the shape of GET /api/agents and GET /api/agents/<run>/<n>/diff. The routes themselves are
tested with the server; here the answers are made up."""

import copy
import json
import re

from test_pageserver import run_app

SCREEN = "screen-agents.js"
EVIL = "<img src=x onerror=alert(1)>"

PARTS = [
    {"id": "p-cal", "title": "Calendar view", "note": "Shows every shift on a week grid.", "parent": None, "can_start": True,
     "why_not": None, "done_when": {"items": ["Shifts show on the grid", "A week can be changed"], "status": "accepted"}},
    {"id": "p-drag", "title": "Drag to swap", "note": "Drag one shift onto another.", "parent": "p-cal", "can_start": True,
     "why_not": None, "done_when": None},
    {"id": "p-auth", "title": "Sign in", "note": "A long note " + "about signing in " * 12, "parent": None, "can_start": False,
     "why_not": "A person has not signed the note for this part yet.", "done_when": None},
]
PLAN = {"version": {"id": "v1", "sentence": "You paste from the keyboard", "signer": "jonathan", "at": "2026-12-05T10:00:00Z"},
        "fork": False, "parts": PARTS, "not_live": []}


def agent(n=1, run="run-1", part=("p-cal", "Calendar view"), state="running", on_current=True, **kw):
    a = {"key": "%s/%d" % (run, n), "run": run, "n": n, "program": "claude", "program_name": "Claude Code",
         "part": {"id": part[0], "title": part[1]}, "state": state, "state_text": "Working" if state == "running" else "Finished",
         "branch": "agent/%s-%d" % (run, n), "started_at": "2026-12-05T22:0%d:00Z" % n, "ended_at": None,
         "plan": {"on_current": on_current, "line": "On the current plan" if on_current else "Still on the old plan: part Sign in was changed"},
         "output": [{"at": "2026-12-05T22:01:00Z", "kind": "text", "text": "Reading the calendar code"}],
         "waiting": [], "decided": [], "merge": None, "can_merge": False, "merge_why_not": "Its tests have not passed yet."}
    a.update(kw)
    return a


RUN = {"id": "run-1", "running": True, "started_at": "2026-12-05T22:00:00Z", "stopped_at": None, "stop_reason": None,
       "ended_line": None, "until": "2026-12-06T07:00:00Z", "cap": {"kind": "hours", "value": 6}, "cap_text": "6 helper-hours",
       "test": "pytest", "helpers": 2, "parts": [{"id": "p-cal", "title": "Calendar view"}],
       "usage_line": "1.5 of 6 helper-hours used", "integration_branch": "allnighter/run-1", "notes": []}


def answer(agents=(), plan=None, run=None, codex=True, token=False, week=None, **kw):
    a = {"ok": True, "project": "/work/shop", "token_stored": token, "weekly_reading": token if week is None else week, "codex": codex, "plan": copy.deepcopy(PLAN if plan is None else plan),
         "run": run, "agents": copy.deepcopy(list(agents))}
    a.update(kw)
    return a


def spec(ans=None, steps=(), hash_="#/agents", extra=None):
    answers = {"/api/switches": {"overnight": True}, "/api/agents": answer() if ans is None else ans}
    week = answers["/api/agents"].pop("weekly_reading", False) if isinstance(answers["/api/agents"], dict) else False
    answers["/api/agents/weekly"] = {"$status": 202, "$body": {"ok": True, "id": "week-1", "status": "done", "weekly_reading": week}}
    answers.update(extra or {})
    return {"hash": hash_, "answers": answers, "steps": list(steps)}


def run(ans=None, steps=(), **kw):
    return run_app(spec(ans, steps, **kw), SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def act(action, **attrs):
    return {"click": {"attrs": dict({"data-ag": action}, **{"data-" + k: v for k, v in attrs.items()})}}


def type_into(field, value):
    return {"input": {"attrs": {"data-f": field}, "value": value}}


def pick(part_id):
    return act("pick", part=part_id)


def posts(out, path):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == path]


def button(html, label):
    return re.search(r'<span class="btn[^"]*"([^>]*)>' + re.escape(label) + r"</span>", html)


# ---- the frame ----

def test_the_screen_is_the_agents_route_with_its_side_bar_row_lit_and_its_top_bar():
    out = run()
    assert out["hash"] == "#/agents"
    assert 'class="ni act" data-go="#/agents"' in out["sb"]
    assert text(out["tb"]) == "Agents Pull an all-nighter"
    assert 'class="btn pri" data-ag="open-panel"' in out["tb"]
    assert out["fetched"].count("/api/agents") == 1


def test_a_bad_first_answer_shows_one_quiet_line_not_a_blank_screen():
    line = "The Agents screen could not be read just now."
    assert text(run_app({"hash": "#/agents", "answers": {"/api/switches": {"overnight": True}}}, SCREEN)["screen"]) == line
    assert text(run({"$status": 500, "$body": {"ok": False}})["screen"]) == line
    assert text(run({"$fail": True})["screen"]) == line


def test_a_later_failure_keeps_the_last_good_answer():
    for bad in ({"$fail": True}, {"$status": 500, "$body": {"ok": False}}):
        out = run_app(spec([answer(agents=[agent()]), bad], steps=[{"fire": 2000}, {"fire": 2000}]), SCREEN)
        t = text(out["screen"])
        assert "Reading the calendar code" in t and "could not be read" not in t


def test_the_answer_is_read_again_every_two_seconds():
    out = run(steps=[{"fire": 2000}, {"fire": 2000}])
    assert out["fetched"].count("/api/agents") >= 3


def test_no_project_shows_its_reason_in_one_quiet_box_and_nothing_else():
    ans = {"$status": 409, "$body": {"ok": False, "reason": "No project is open: start the page with --project."}}
    out = run(ans)
    assert text(out["screen"]) == "No project is open: start the page with --project."
    assert "Pull an all-nighter" not in out["tb"] and "Start" not in out["screen"]


# ---- the parts of the plan ----

def test_each_part_shows_its_title_note_pill_and_start_buttons_with_nested_parts_under_their_parent():
    html = run()["screen"]
    assert html.index("Calendar view") < html.index("Drag to swap") < html.index("Sign in")
    assert 'class="ag-kids"' in html and html.index("ag-kids") < html.index("Drag to swap")
    t = text(html)
    assert "Shows every shift on a week grid." in t
    assert t.count("Start Claude Code") == 2 and t.count("Start Codex") == 2
    assert "Can start" in t
    assert "A person has not signed the note for this part yet." in t   # why_not, for the part that cannot start
    assert "A long note about signing in about signing in" in t and "…" in t   # the note is cut short
    assert 'data-part="p-auth"' not in html   # no Start button for a part that cannot start


def test_codex_buttons_show_only_when_codex_is_offered():
    t = text(run(answer(codex=False))["screen"])
    assert "Start Claude Code" in t and "Start Codex" not in t


FORK = {"version": None, "fork": True, "parts": [], "not_live": [],
        "versions": [{"id": "v1", "sentence": "You paste from the keyboard", "signer": "jonathan", "at": "2026-12-05T10:00:00Z"},
                     {"id": "v2", "sentence": "You paste from an app", "signer": "dev", "at": "2026-12-05T11:00:00Z"}]}


def test_a_plan_with_two_current_versions_says_so_names_both_and_shows_no_start_button():
    out = run(answer(plan=FORK))
    t = text(out["screen"])
    assert "This plan has two current versions: a person must pick one before agents can start." in t
    assert "You paste from the keyboard" in t and "jonathan" in t and "You paste from an app" in t and "dev" in t
    assert "No plan is confirmed yet" not in t
    assert "Start Claude Code" not in t and "Start Codex" not in t and 'data-ag="start"' not in out["screen"]


def test_plan_error_shows_as_one_quiet_line_above_the_parts():
    plan = {"version": None, "fork": False, "parts": [], "not_live": []}
    t = text(run(answer(plan=plan, plan_error="The plan file could not be read."))["screen"])
    assert "The plan file could not be read." in t and "No plan is confirmed yet" not in t
    html = run(answer(plan_error="The plan file could not be read."))["screen"]
    assert html.index("The plan file could not be read.") < html.index("Calendar view")


def test_a_part_that_needs_other_parts_says_so_quietly():
    plan = copy.deepcopy(PLAN)
    plan["parts"][1]["needs"] = [{"id": "p-cal", "title": "Calendar view"}, {"id": "p-auth", "title": "Sign in"}]
    t = text(run(answer(plan=plan))["screen"])
    assert "Needs Calendar view, Sign in" in t
    assert "Needs" not in text(run()["screen"])


def test_no_signed_plan_says_so():
    plan = {"version": None, "fork": False, "parts": [], "not_live": []}
    t = text(run(answer(plan=plan))["screen"])
    assert "No plan is confirmed yet." in t and "Start Claude Code" not in t


# ---- the run strip ----

def test_a_running_run_shows_the_stop_time_the_cap_and_the_usage_line():
    t = text(run(answer(run=RUN))["screen"])
    assert "All-Nighter is running: it stops at 07:00, at the cap of 6 helper-hours. Used so far: 1.5 of 6 helper-hours used." in t
    t = text(run(answer(run=dict(RUN, usage_line=None)))["screen"])
    assert "All-Nighter is running: it stops at 07:00, at the cap of 6 helper-hours." in t and "Used so far" not in t


def test_an_ended_run_shows_its_ended_line_and_no_run_shows_nothing():
    ended = dict(RUN, running=False, ended_line="All-Nighter ended at 06:40: the stop time came.")
    assert "All-Nighter ended at 06:40: the stop time came." in text(run(answer(run=ended))["screen"])
    assert "ag-strip" not in run(answer(run=None))["screen"]
    assert "ag-strip" not in run(answer(run=dict(RUN, running=False, ended_line=None)))["screen"]


# ---- the agents ----

def test_no_agents_yet_says_so():
    assert "No agents yet. Start one on a part, or pull an all-nighter." in text(run()["screen"])


def two_parts():
    return [agent(1), agent(2, state="done", on_current=False),
            agent(1, run="run-2", part=("p-drag", "Drag to swap"), program="codex", program_name="Codex")]


def test_agents_are_grouped_by_part_newest_first_with_state_and_plan_line():
    html = run(answer(agents=two_parts()))["screen"]
    groups = re.findall(r'<div class="ag-group">.*?(?=<div class="ag-group">|$)', html, re.S)
    assert len(groups) == 2
    assert "Calendar view" in text(groups[0]) and "Drag to swap" in text(groups[1])
    assert text(groups[0]).index("Finished") < text(groups[0]).index("Working")   # agent 2 started later, so it is first
    assert "2 agents" in text(groups[0]) and "1 agent" in text(groups[1])
    assert "Codex" in text(groups[1])
    assert re.search(r'<span class="dot go"></span><span class="t2">On the current plan</span>', html)
    assert re.search(r'<span class="attn">Still on the old plan: part Sign in was changed</span>', html)


def test_waiting_questions_and_decided_lines_show_with_left_out_marked():
    a = agent(waiting=[{"id": "q1", "question": "Which login should it use?", "why_person": "Only a person can pick a product choice.",
                        "source": "claude", "call": "ask"}],
              decided=[{"at": "2026-12-05T22:05:00Z", "chose": "Use a week grid", "why": "It is the plan's own word", "over": "a list", "left_out": False},
                       {"at": "2026-12-05T22:06:00Z", "chose": "Skip the print view", "why": "Not asked for", "over": None, "left_out": True}])
    card = run(answer(agents=[a]))["screen"]
    t = text(card)
    assert "Waiting for you" in t and "Which login should it use?" in t and "Only a person can pick a product choice." in t
    assert "Decided" in t and "Use a week grid over a list" in t and "It is the plan's own word" in t
    assert t.count("Left out") == 1 and t.index("Left out") < t.index("Skip the print view")
    assert "Waiting for you" not in text(run(answer(agents=[agent()]))["screen"])


def test_output_lines_show_in_a_box_with_errors_in_their_own_class():
    a = agent(output=[{"at": "x", "kind": "text", "text": "Reading files"}, {"at": "x", "kind": "tool", "text": "Edit app.py"},
                      {"at": "x", "kind": "error", "text": "Tests failed"}])
    html = run(answer(agents=[a]))["screen"]
    assert '<div class="ag-out" data-out="run-1/1">' in html
    assert re.search(r'<div class="ag-l ag-k-error">Tests failed</div>', html)
    assert re.search(r'<div class="ag-l ag-k-text">Reading files</div>', html)


def test_text_from_the_server_is_shown_as_text_not_markup():
    a = agent(output=[{"at": "x", "kind": "text", "text": EVIL}],
              waiting=[{"id": "q", "question": EVIL, "why_person": EVIL, "source": "s", "call": "c"}],
              decided=[{"at": "x", "chose": EVIL, "why": EVIL, "over": EVIL, "left_out": False}], branch=EVIL)
    plan = copy.deepcopy(PLAN)
    plan["parts"][0]["note"] = EVIL
    plan["parts"][0]["title"] = EVIL
    html = run(answer(agents=[a], plan=plan))["screen"]
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html


# ---- merge ----

def test_merge_is_on_only_when_it_can_merge_and_otherwise_says_why():
    on = run(answer(agents=[agent(can_merge=True, merge_why_not=None)]))["screen"]
    assert 'data-ag="merge" data-key="run-1/1"' in on
    off_html = run(answer(agents=[agent()]))["screen"]
    assert "data-ag=\"merge\"" not in off_html
    assert re.search(r'<span class="btn sm off">Merge</span>', off_html)
    assert "Its tests have not passed yet." in text(off_html)


def test_merge_shows_merging_then_merged_or_the_refusal():
    running = agent(merge={"state": "running", "merged": None, "tests_passed": None, "reason": None, "commit": None, "at": "x"})
    t = text(run(answer(agents=[running]))["screen"])
    assert "Merging…" in t and 'data-ag="merge"' not in run(answer(agents=[running]))["screen"]
    done = agent(merge={"state": "done", "merged": True, "tests_passed": True, "reason": None, "commit": "abc", "at": "x"})
    assert "Merged" in text(run(answer(agents=[done]))["screen"])
    refused = agent(merge={"state": "done", "merged": False, "tests_passed": False, "reason": "The tests failed.", "commit": None, "at": "x"})
    assert "The tests failed." in text(run(answer(agents=[refused]))["screen"])


def test_pressing_merge_posts_and_shows_merging_and_a_refusal_shows_its_reason():
    a = agent(can_merge=True, merge_why_not=None)
    out = run(answer(agents=[a]), steps=[act("merge", key="run-1/1")],
              extra={"/api/agents/run-1/1/merge": {"$status": 202, "$body": {"ok": True, "merging": True}}})
    assert [p["path"] for p in out["posted"]] == ["/api/agents/run-1/1/merge"]
    assert "Merging…" in text(out["screen"])
    out = run(answer(agents=[a]), steps=[act("merge", key="run-1/1")],
              extra={"/api/agents/run-1/1/merge": {"$status": 409, "$body": {"ok": False, "reason": "The branch moved."}}})
    assert "The branch moved." in text(out["screen"]) and "Merging…" not in text(out["screen"])


def test_review_changes_goes_to_the_review_route():
    html = run(answer(agents=[agent()]))["screen"]
    assert 'data-go="#/agents/run-1/1"' in html and "Review changes" in html


# ---- start ----

def test_a_start_click_posts_the_part_and_the_program_and_the_agent_appears():
    new = agent(1)
    out = run(steps=[act("start", part="p-cal", program="codex")],
              extra={"/api/agents/start": {"ok": True, "started": True, "agent": new}})
    assert posts(out, "/api/agents/start") == [{"part": "p-cal", "program": "codex"}]
    assert "No agents yet" not in text(out["screen"]) and "Claude Code" in text(out["screen"]) and "Reading the calendar code" in text(out["screen"])
    out = run(steps=[act("start", part="p-drag", program="claude")], extra={"/api/agents/start": {"ok": True, "started": True, "agent": new}})
    assert posts(out, "/api/agents/start") == [{"part": "p-drag", "program": "claude"}]


def test_a_start_that_needs_settings_opens_the_panel_with_that_part_picked_and_a_start_button():
    out = run(steps=[act("start", part="p-drag", program="claude")],
              extra={"/api/agents/start": {"ok": True, "started": False, "needs_settings": True,
                                           "reason": "No run is going: give the stop time and the cap first."}})
    html = out["screen"]
    assert 'class="ag-panel"' in html
    assert re.search(r'ag-check on" role="checkbox" aria-checked="true" data-ag="pick" data-part="p-drag"', html)
    assert re.search(r'aria-checked="false" data-ag="pick" data-part="p-cal"', html)
    assert button(html, "Start") and not button(html, "Pull an all-nighter")
    assert 'class="btn pri off">Start' in html   # still no stop time or cap


def test_a_start_that_needs_settings_opens_a_codex_only_panel_from_start_codex_and_posts_program_codex():
    needs = {"ok": True, "started": False, "needs_settings": True, "reason": "No run is going: give the stop time and the cap first."}
    out = run(answer(token=True), steps=[act("start", part="p-drag", program="codex")] + [type_into("until", "07:00"), type_into("cap", "6"), act("go")],
              extra={"/api/agents/start": needs, "/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert posts(out, "/api/agents/overnight") == [{"parts": ["p-drag"], "until": "07:00", "cap": "6", "test": None,
                                                    "codex": True, "helpers": 2, "program": "codex"}]
    out = run(answer(token=True), steps=[act("start", part="p-drag", program="codex")], extra={"/api/agents/start": needs})
    t = text(out["screen"])
    assert "Codex only" in t and "Also start Codex helpers" not in t
    assert "Claude subscription" not in t and "Helper-hours" not in t and "helper-hours, all helpers together" in t
    out = run(answer(token=True), steps=[act("start", part="p-drag", program="claude")] + [type_into("until", "07:00"), type_into("cap", "6"), act("go")],
              extra={"/api/agents/start": needs, "/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert "program" not in posts(out, "/api/agents/overnight")[0]
    assert "Codex only" not in text(run(answer(token=True), steps=[act("start", part="p-drag", program="claude")],
                                        extra={"/api/agents/start": needs})["screen"])
    # the top bar button after a Codex start is the ordinary panel again
    out = run(steps=[act("start", part="p-drag", program="codex"), act("close-panel"), OPEN], extra={"/api/agents/start": needs})
    assert "Codex only" not in text(out["screen"]) and "Also start Codex helpers" in text(out["screen"])


def test_a_picked_part_whose_needed_part_is_not_picked_gets_a_quiet_hint():
    plan = copy.deepcopy(PLAN)
    plan["parts"][1]["needs"] = [{"id": "p-cal", "title": "Calendar view"}]
    hint = "Drag to swap needs Calendar view, which is not picked: it is skipped tonight."
    assert hint in text(panel_run([pick("p-drag")], answer(plan=plan))["screen"])
    assert hint not in text(panel_run([pick("p-drag"), pick("p-cal")], answer(plan=plan))["screen"])
    assert hint not in text(panel_run([pick("p-cal")], answer(plan=plan))["screen"])


def test_a_refused_start_that_answers_200_started_false_shows_its_reason_under_the_part():
    out = run(steps=[act("start", part="p-cal", program="claude")],
              extra={"/api/agents/start": {"ok": True, "started": False, "reason": "Nothing could start."}})
    assert "Nothing could start." in text(out["screen"]) and 'class="ag-panel"' not in out["screen"]


def test_any_other_refusal_shows_its_reason_under_the_part_and_opens_no_panel():
    out = run(steps=[act("start", part="p-cal", program="claude")],
              extra={"/api/agents/start": {"$status": 409, "$body": {"ok": False, "reason": "Another agent is on that part."}}})
    assert "Another agent is on that part." in text(out["screen"]) and 'class="ag-panel"' not in out["screen"]
    assert 'class="ag-err"' in out["screen"]


# ---- the run settings panel ----

OPEN = act("open-panel")


def panel_run(steps, ans=None, extra=None):
    return run(ans, steps=[OPEN] + list(steps), extra=extra)


def test_the_top_bar_button_opens_the_panel_with_nothing_filled_in():
    html = panel_run([])["screen"]
    assert 'class="ag-panel"' in html
    assert 'class="btn pri off">Pull an all-nighter' in html
    assert 'data-part="p-auth"' not in html.split('class="ag-panel"')[1]   # only parts that can start
    assert 'value=""' in html and 'aria-checked="true"' not in html
    assert "helper-hours, all helpers together" in text(html)
    assert NO_TEST in text(html)
    assert re.search(r'class="chip on" data-ag="helpers" data-value="2"', html)


NO_TEST = "No test command, so nothing merges tonight: each branch waits for you by name in the morning."


def test_the_button_stays_off_until_parts_stop_time_and_cap_are_given():
    steps = [pick("p-cal"), type_into("until", "07:00")]
    assert "off" in button(panel_run(steps)["screen"], "Pull an all-nighter").group(0)
    out = panel_run(steps + [type_into("cap", "6")])
    assert "off" not in button(out["screen"], "Pull an all-nighter").group(0) and 'data-ag="go"' in out["screen"]
    assert "off" in button(panel_run([type_into("until", "07:00"), type_into("cap", "6")])["screen"], "Pull an all-nighter").group(0)
    assert "off" in button(panel_run([pick("p-cal"), type_into("cap", "6")])["screen"], "Pull an all-nighter").group(0)


def test_the_percent_choice_shows_only_with_a_stored_token():
    assert "Claude subscription" not in text(panel_run([], answer(token=False))["screen"])
    t = text(panel_run([], answer(token=True))["screen"])
    assert "% of the Claude subscription’s week" in t and "Helper-hours" in t


def test_no_percent_choice_and_one_line_when_claude_gave_no_weekly_reading():
    t = text(panel_run([], answer(token=True, week=False))["screen"])
    assert "% of the Claude subscription’s week" not in t and "Helper-hours" not in t
    assert "Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours" in t
    out = panel_run(fill(act("cap-kind", value="percent"), act("go")), answer(token=True, week=False),
                    extra={"/api/agents/overnight": {"ok": True, "run": "r", "lines": []}})
    assert posts(out, "/api/agents/overnight")[0]["cap"] == "6"   # no percent sign is sent


def weekly_posts(out):
    return [p for p in out["posted"] if p["path"] == "/api/agents/weekly"]


def test_the_weekly_reading_is_asked_once_when_the_form_opens_and_never_before():
    out = run(answer(token=True), steps=[{"fire": 2000}, {"fire": 2000}])
    assert weekly_posts(out) == []
    out = panel_run([act("close-panel"), OPEN, act("close-panel")], answer(token=True))
    assert len(weekly_posts(out)) == 2   # the answer lives as long as the form: a new form asks again
    out = panel_run([act("pick", part="p-cal"), act("pick", part="p-cal"), {"fire": 2000}], answer(token=True))
    assert len(weekly_posts(out)) == 1   # not again while the form stays open
    assert weekly_posts(panel_run([], answer(token=False))) == []
    assert weekly_posts(panel_run([], answer(token=True), )) != [] and weekly_posts(run(answer(token=True))) == []


def test_a_reading_that_is_still_being_made_is_asked_for_again_until_it_is_done_and_the_form_says_so_meanwhile():
    extra = {"/api/agents/weekly": {"$status": 202, "$body": {"ok": True, "id": "week-1", "status": "reading"}},
             "/api/agents/weekly/week-1": {"ok": True, "id": "week-1", "status": "done", "weekly_reading": True}}
    waiting = panel_run([], answer(token=True), extra=extra)
    t = text(waiting["screen"])
    assert "Asking Claude for its weekly reading." in t and "Helper-hours" not in t   # never neither a chip nor a line
    done = panel_run([{"fire": 700}], answer(token=True), extra=extra)
    t = text(done["screen"])
    assert "% of the Claude subscription’s week" in t and "Asking Claude" not in t and len(weekly_posts(done)) == 1


def test_escape_clears_the_cached_answer_like_the_close_button_and_a_percent_typed_goes_with_it():
    key = {"keydown": {"key": "Escape"}}
    for close in (act("close-panel"), key):
        out = run(answer(token=True), steps=[OPEN, act("cap-kind", value="percent"), type_into("cap", "80"), close, OPEN])
        assert len(weekly_posts(out)) == 2
        assert 'value="80"' not in out["screen"]


def test_a_reopened_form_with_no_reading_does_not_turn_a_typed_80_into_80_helper_hours():
    out = run(answer(token=True), steps=[OPEN, act("cap-kind", value="percent"), type_into("cap", "80"), act("close-panel"), OPEN],
              extra={"/api/agents/weekly": {"$status": 202, "$body": {"ok": True, "id": "week-1", "status": "done", "weekly_reading": False}}})
    assert 'value="80"' not in out["screen"]


def test_the_codex_checkbox_shows_only_when_codex_is_offered():
    assert "Also start Codex helpers" in text(panel_run([])["screen"])
    assert "Also start Codex helpers" not in text(panel_run([], answer(codex=False))["screen"])


def test_the_no_test_line_goes_away_once_a_test_command_is_typed():
    out = panel_run([type_into("test", "pytest -q")])
    assert NO_TEST not in text(out["screen"])


def fill(*extra):
    return [pick("p-cal"), pick("p-drag"), type_into("until", "07:00"), type_into("cap", "6")] + list(extra)


def test_the_right_body_is_posted_and_the_returned_lines_are_shown():
    lines = ["On battery the Mac may sleep.", "Keep the lid open.", "No test command was given."]
    out = panel_run(fill(act("go")), extra={"/api/agents/overnight": {"ok": True, "run": "run-9", "lines": lines}})
    assert posts(out, "/api/agents/overnight") == [{"parts": ["p-cal", "p-drag"], "until": "07:00", "cap": "6", "test": None,
                                                    "codex": False, "helpers": 2}]
    t = text(out["screen"])
    assert all(l in t for l in lines) and "The all-nighter has started" in t
    assert 'data-ag="done"' in out["screen"]
    closed = run(steps=[OPEN] + fill(act("go"), act("done")), extra={"/api/agents/overnight": {"ok": True, "run": "r", "lines": lines}})
    assert 'class="ag-panel"' not in closed["screen"]


def test_start_codex_drops_a_cap_typed_earlier_as_a_percent():
    needs = {"ok": True, "started": False, "needs_settings": True, "reason": "No run is going: give the stop time and the cap first."}
    out = run(answer(token=True), steps=[OPEN, act("cap-kind", value="percent"), type_into("cap", "80"), act("close-panel"),
                                         act("start", part="p-drag", program="codex")],
              extra={"/api/agents/start": needs})
    assert 'data-f="cap" value=""' in out["screen"] and "helper-hours, all helpers together" in text(out["screen"])
    out = run(answer(token=True), steps=[OPEN, act("cap-kind", value="percent"), type_into("cap", "80"), act("close-panel"),
                                         act("start", part="p-drag", program="codex"), type_into("until", "07:00"),
                                         type_into("cap", "6"), act("go")],
              extra={"/api/agents/start": needs, "/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert posts(out, "/api/agents/overnight")[0]["cap"] == "6"


def test_the_percent_cap_codex_test_command_and_helper_count_are_posted():
    out = panel_run(fill(act("cap-kind", value="percent"), act("codex"), act("helpers", value="4"), type_into("test", "pytest -q"), act("go")),
                    answer(token=True), extra={"/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert posts(out, "/api/agents/overnight") == [{"parts": ["p-cal", "p-drag"], "until": "07:00", "cap": "6%", "test": "pytest -q",
                                                    "codex": True, "helpers": 4}]


def test_a_refusal_shows_its_reason_and_the_panel_stays_open():
    out = panel_run(fill(act("cap-kind", value="percent"), act("go")), answer(token=True),
                    extra={"/api/agents/overnight": {"$status": 400, "$body": {"ok": False, "reason": "A percent cap must be 75 or more."}}})
    assert "A percent cap must be 75 or more." in text(out["screen"]) and 'class="ag-panel"' in out["screen"]
    assert "all-nighter has started" not in text(out["screen"])


def test_the_screen_never_fills_in_a_stop_time_or_cap():
    out = panel_run([])
    assert 'data-f="until" value=""' in out["screen"] and 'data-f="cap" value=""' in out["screen"]


# ---- the review ----

DIFF = {"ok": True, "key": "run-1/1", "branch": "agent/run-1-1", "against": "allnighter/run-1",
        "part": {"id": "p-cal", "title": "Calendar view", "note": "Shows every shift on a week grid.",
                 "done_when": ["Shifts show on the grid", "A week can be changed"]},
        "files": [{"path": "src/cal.py", "added": 12, "removed": 3}, {"path": EVIL + ".py", "added": 1, "removed": 0}],
        "diff": "diff --git a/src/cal.py b/src/cal.py\n@@ -1,2 +1,3 @@\n context\n-old line\n+new line\n+" + EVIL, "cut": False}


def review(diff=None, agents=None, steps=()):
    return run(answer(agents=[agent(waiting=[{"id": "q", "question": "Which login?", "why_person": "A product choice.", "source": "s", "call": "c"}],
                                    can_merge=True, merge_why_not=None)] if agents is None else agents),
               hash_="#/agents/run-1/1", steps=steps,
               extra={"/api/agents/run-1/1/diff": DIFF if diff is None else diff})


def test_the_review_fetches_the_diff_and_shows_the_plan_part_beside_the_files_and_lines():
    out = review()
    assert "/api/agents/run-1/1/diff" in out["fetched"]
    html = out["screen"]
    assert html.index("ag-rev-l") < html.index("Shows every shift on a week grid.") < html.index("ag-rev-r") < html.index("src/cal.py")
    t = text(html)
    assert "Calendar view" in t and "Shifts show on the grid" in t and "A week can be changed" in t
    assert "Waiting for you" in t and "Which login?" in t and "On the current plan" in t
    assert "src/cal.py" in t and "+12" in t and "−3" in t
    assert re.search(r'<div class="ag-dl ag-dp">\+new line</div>', html) and re.search(r'<div class="ag-dl ag-dn">-old line</div>', html)
    assert 'data-go="#/agents"' in html and "Back to Agents" in t
    assert 'data-ag="merge" data-key="run-1/1"' in html
    assert text(out["tb"]) == "Agents › Calendar view Pull an all-nighter"


def test_the_review_shows_the_plans_done_when_list_whatever_the_diff_carries():
    drafted = copy.deepcopy(PLAN)
    drafted["parts"][0]["done_when"] = {"items": ["A helper drafted this"], "status": "draft"}
    settings = dict(DIFF, part=dict(DIFF["part"], done_when=["Only the run's settings list"]))
    ans = answer(agents=[agent()], plan=drafted)
    t = text(run(ans, hash_="#/agents/run-1/1", extra={"/api/agents/run-1/1/diff": settings})["screen"])
    assert "Done when (not accepted yet)" in t and "A helper drafted this" in t and "Only the run's settings list" not in t
    late = copy.deepcopy(PLAN)   # a list accepted after the run started: the diff has none, the plan has it
    late["parts"][0]["done_when"] = {"items": ["Accepted later"], "status": "accepted"}
    t = text(run(answer(agents=[agent()], plan=late), hash_="#/agents/run-1/1",
                 extra={"/api/agents/run-1/1/diff": dict(DIFF, part=dict(DIFF["part"], done_when=[]))})["screen"])
    assert "Accepted later" in t and "not accepted yet" not in t


def test_the_review_of_a_running_agent_with_no_files_says_the_changes_come_when_it_ends():
    empty = dict(DIFF, files=[], diff="")
    line = "Its changes show here once it ends: the run commits its work when the agent stops."
    assert line in text(review(diff=empty)["screen"]) and "No file has changed yet" not in text(review(diff=empty)["screen"])
    done = review(diff=empty, agents=[agent(state="done")])
    assert line not in text(done["screen"]) and "No file has changed yet." in text(done["screen"])
    assert line not in text(review()["screen"])


def test_the_review_shows_untrusted_diff_text_as_text_and_says_when_the_diff_is_cut():
    html = review()["screen"]
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "The diff is cut here" not in html
    assert "The diff is cut here" in text(review(diff=dict(DIFF, cut=True))["screen"])


def test_the_review_asks_for_the_diff_again_when_the_agents_state_changes():
    out = run_app(spec(answer(agents=[agent()]), hash_="#/agents/run-1/1", steps=[{"fire": 2000}],
                       extra={"/api/agents/run-1/1/diff": DIFF}), SCREEN)
    assert out["fetched"].count("/api/agents/run-1/1/diff") == 1
    both = [answer(agents=[agent()]), answer(agents=[agent(state="done")])]
    out = run_app(spec(both, hash_="#/agents/run-1/1", steps=[{"fire": 2000}, {"fire": 2000}],
                       extra={"/api/agents/run-1/1/diff": DIFF}), SCREEN)
    assert out["fetched"].count("/api/agents/run-1/1/diff") == 2


def test_entering_the_review_from_the_list_fetches_the_diff_and_the_back_link_returns():
    out = run(answer(agents=[agent()]), steps=[{"click": {"attrs": {"data-go": "#/agents/run-1/1"}}}],
              extra={"/api/agents/run-1/1/diff": DIFF})
    assert out["hash"] == "#/agents/run-1/1" and "/api/agents/run-1/1/diff" in out["fetched"]
    back = run(answer(agents=[agent()]), steps=[{"click": {"attrs": {"data-go": "#/agents/run-1/1"}}}, {"click": {"attrs": {"data-go": "#/agents"}}}],
               extra={"/api/agents/run-1/1/diff": DIFF})
    assert back["hash"] == "#/agents" and "Start Claude Code" in text(back["screen"])


# ---- two agents on one part ----

def two_on(part_index=0, names=("emma-claude", "matthew-codex-1")):
    plan = copy.deepcopy(PLAN)
    plan["parts"][part_index]["working"] = [{"name": n, "program": "claude-code", "laptop": "emma"} for n in names]
    return plan


def test_a_part_with_two_agents_shows_the_line_and_the_group_head_mark():
    out = run(answer(agents=[agent(1), agent(2)], plan=two_on()))
    html = out["screen"]
    line = "2 agents on this part: emma-claude, matthew-codex-1"
    assert re.findall(r'<div class="ag-pnote ag-on t3"[^>]*>' + re.escape(line) + "</div>", html)
    head = re.search(r'<div class="hd ag-gh">(.*?)</div>', html).group(1)
    assert "2 agents on this part" in text(head) and "Calendar view" in text(head)
    t = text(html)
    for word in ("duplicate", "conflict", "clash", "warning"):
        assert word not in t.lower()
    assert 'title="emma-claude: Claude Code, on emma; matthew-codex-1: Claude Code, on emma"' in html


def test_one_agent_or_none_on_a_part_shows_no_mark():
    for plan in (two_on(names=("emma-claude",)), two_on(names=()), copy.deepcopy(PLAN)):
        t = text(run(answer(agents=[agent(1)], plan=plan))["screen"])
        assert "on this part" not in t


def test_the_names_of_agents_on_a_part_go_through_esc():
    html = run(answer(agents=[agent(1)], plan=two_on(names=(EVIL, "matthew-codex-1"))))["screen"]
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html


# ---- "take the plan's next parts itself" (the switch runner_next, sent by the agents answer as takes_next) ----

TAKES = "Take the plan’s next parts itself"


def test_the_take_next_choice_shows_only_when_the_switch_is_on():
    assert TAKES in text(panel_run([], answer(takes_next=True))["screen"])
    assert TAKES not in text(panel_run([], answer(takes_next=False))["screen"])
    assert TAKES not in text(panel_run([])["screen"])   # an answer that says nothing: the switch is off


def test_choosing_it_posts_an_empty_parts_list_and_needs_no_ticked_part():
    out = panel_run([act("next"), type_into("until", "07:00"), type_into("cap", "6"), act("go")], answer(takes_next=True),
                    extra={"/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert posts(out, "/api/agents/overnight") == [{"parts": [], "until": "07:00", "cap": "6", "test": None,
                                                    "codex": False, "helpers": 2}]
    chosen = panel_run([act("next")], answer(takes_next=True))["screen"]
    assert 'data-part="p-cal"' not in chosen.split('class="ag-panel"')[1]   # the part ticks are not shown
    unchosen = panel_run([act("next"), act("next")], answer(takes_next=True))["screen"]
    assert 'data-part="p-cal"' in unchosen.split('class="ag-panel"')[1]


def test_without_the_choice_a_run_still_needs_a_ticked_part():
    out = panel_run([type_into("until", "07:00"), type_into("cap", "6"), act("go")], answer(takes_next=True),
                    extra={"/api/agents/overnight": {"ok": True, "run": "r", "lines": ["ok"]}})
    assert posts(out, "/api/agents/overnight") == []


NEEDS = {"ok": True, "started": False, "needs_settings": True, "reason": "No run is going: give the stop time and the cap first."}
RAN = {"ok": True, "run": "r", "lines": ["ok"]}


def test_a_ticked_choice_does_not_follow_the_person_into_a_parts_own_start():
    steps = [OPEN, act("next"), act("close-panel"), act("start", part="p-drag", program="claude"),
             type_into("until", "07:00"), type_into("cap", "6"), act("go")]
    out = run(answer(takes_next=True), steps=steps, extra={"/api/agents/start": NEEDS, "/api/agents/overnight": RAN})
    assert posts(out, "/api/agents/overnight") == [{"parts": ["p-drag"], "until": "07:00", "cap": "6", "test": None,
                                                    "codex": False, "helpers": 2}]
    shown = run(answer(takes_next=True), steps=steps[:4], extra={"/api/agents/start": NEEDS})["screen"]
    assert TAKES not in text(shown)


def test_the_choice_counts_for_nothing_once_the_switch_turns_off_while_it_was_ticked():
    steps = [OPEN, act("next"), type_into("until", "07:00"), type_into("cap", "6"), {"fire": 2000}, act("go")]
    out = run(steps=steps, ans=None, extra={"/api/agents": [answer(takes_next=True), answer(takes_next=False)],
                                            "/api/agents/overnight": RAN})
    assert TAKES not in text(out["screen"])
    assert posts(out, "/api/agents/overnight") == []
    assert 'class="btn pri off">Pull an all-nighter' in out["screen"]


def test_choosing_and_unchoosing_the_choice_keeps_a_part_tick():
    out = panel_run([pick("p-cal"), act("next"), act("next")], answer(takes_next=True))["screen"]
    assert re.search(r'ag-check on" role="checkbox" aria-checked="true" data-ag="pick" data-part="p-cal"', out)


# ---- with the switch orchestrator_decides on: no Agents screen, only the review, reached from AI helpers ----

def decided_run(hash_, files=(SCREEN,), ans=None, steps=()):
    s = spec(ans if ans is not None else answer(agents=[agent()]), steps, hash_=hash_)
    s["answers"]["/api/switches"] = {"overnight": True, "orchestrator_decides": True}
    s["answers"]["/api/agents/run-1/1/diff"] = {"ok": True, "key": "run-1/1", "branch": "agent/run-1-1", "against": "allnighter/run-1",
                                                "part": {"id": "p-cal", "title": "Calendar view", "note": "n", "done_when": None},
                                                "files": [], "diff": "", "cut": False}
    return run_app(s, *files)


def test_with_the_switch_on_the_side_bar_has_no_agents_row_and_the_agents_address_opens_ai_helpers():
    out = decided_run("#/agents", files=("screen-helpers.js", SCREEN))
    assert 'data-go="#/agents"' not in out["sb"] and "Agents" not in text(out["sb"])
    assert 'class="ni act" data-go="#/helpers"' in out["sb"]
    assert "ag-wrap" not in out["screen"] and "Pull an all-nighter" not in out["tb"] + out["screen"]
    assert text(out["tb"]).startswith("AI helpers")


def test_with_the_switch_on_an_agents_address_with_only_a_run_opens_ai_helpers_too():
    out = decided_run("#/agents/run-1", files=("screen-helpers.js", SCREEN))
    assert 'class="ni act" data-go="#/helpers"' in out["sb"] and text(out["tb"]).startswith("AI helpers")
    assert "ag-wrap" not in out["screen"] and out["screen"].strip() != ""


def test_with_the_switch_on_the_review_goes_back_to_ai_helpers_and_draws_no_settings_or_start():
    out = decided_run("#/agents/run-1/1")
    t = text(out["screen"])
    assert "Back to AI helpers" in t and "Back to Agents" not in t
    assert 'class="lk ag-back" data-go="#/helpers"' in out["screen"]
    assert text(out["tb"]).startswith("AI helpers › Calendar view") and "Pull an all-nighter" not in out["tb"]
    assert 'class="ni act" data-go="#/helpers"' in out["sb"] and 'data-go="#/agents"' not in out["sb"]
    assert 'data-ag="start"' not in out["screen"] and "ag-panel" not in out["screen"] and "Done when" in t


def test_with_the_switch_off_the_review_still_goes_back_to_agents():
    out = run(answer(agents=[agent()]), hash_="#/agents/run-1/1")
    assert "Back to Agents" in text(out["screen"]) and 'data-go="#/agents"' in out["sb"]
    assert "Pull an all-nighter" in text(out["tb"])
