"""Whole runs of the research crew (docs/crew.md) against a real running `up` in temporary folders, with the
stand-in for `claude -p` (`tests/crew_standin.py`): no model is used. Each run is a real `python -m gatekeeper crew`
process; the stand-in's behaviour for each job and round is a JSON script, and every call it receives is logged.
Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import os
import signal
import subprocess
import sys
import time

import pytest

from gatekeeper import crew, hooks
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_crew import CAL, CLAUDE, IDEA, V1, crew_cli, make_world, refused_by_crew
from test_event_statements import LN1, LN2, PAGE, SHA
from test_hooks import rows
from test_research_command import ready

SIGNIN = "choice-laptop-accountsignin"
CHOICE_DRAG = "choice-laptop-copyalerts"
PROJECT_FILE = "clipboard.py"


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def note(title, **links):
    return {"title": title, "summary": f"{title}: a finding", **links}


ALL_DONE = {"done": "all", "cost": 0.25}
FULL = {
    "jobs": {
        "rules": {"1": {**ALL_DONE, "notes": [note("A judge's talk", address="https://example.org/judge", concerns=[LN1])]}},
        "field": {"1": {**ALL_DONE, "notes": [note("A close rival", address="https://example.org/rival", contradicts=[CAL])]}},
        "problem": {"1": {**ALL_DONE, "notes": [note("A user says so", address="https://example.org/forum", supports=[IDEA, LN1])]}},
        "review-1": {"1": {**ALL_DONE, "notes": [note("The background saver will not scale", argument="The background saver needs one row per person.",
                                                      contradicts=[CAL])]}},
        "review-2": {"1": {**ALL_DONE, "notes": [note("Sign-in is a wall", argument="Nobody makes an account to paste a copy.", contradicts=[SIGNIN]),
                                                 note("Tables are fine", argument="The tables are small and clear.", supports=["choice-laptop-history"])]}},
        "judge": {"1": {**ALL_DONE, "notes": [note("Creativity", summary="20 of 25 - one clear idea", argument="Clear and new.", supports=[LN1]),
                                              note("Polish", summary="4 of 10 - rough edges", argument="Little polish yet.", contradicts=[LN2])],
                        "marks": [{"thing": CAL, "target": LN1, "why": "the background saver is the idea"},
                                  {"thing": "choice-laptop-nothing", "target": LN1, "why": "not a part"}]}}},
    "editor": {"text": "The notes mostly back the idea; the rival is close.", "valid": 4, "nested_part": 1, "bad_note": 1, "bad_part": 1,
               "bad_mark": 1}}


def stand_in_env(world, script):
    path = world.tmp / "script.json"
    path.write_text(json.dumps(script), encoding="utf-8")
    log = world.tmp / "calls.jsonl"
    return {"CREW_STANDIN_SCRIPT": str(path), "CREW_STANDIN_LOG": str(log), "HOME": str(world.tmp / "home")}


def calls(world):
    path = world.tmp / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def starts(world, job=None):
    return [c for c in calls(world) if "argv" in c and (job is None or c["job"] == job)]


def run_ok(world, script, *args, expect=0):
    done = crew_cli(world, *args, env=stand_in_env(world, script))
    assert done.returncode == expect, (done.stdout, done.stderr)
    return done


def runs(world):
    return rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id, r.at AS at, r.rules AS rules, r.jobs AS jobs ORDER BY id")


def reports(world):
    return rows(world, "MATCH (p:ResearchReport)-[:REPORTS_ON]->(r:ResearchRun) RETURN p.id AS id, p.at AS at, p.stopped_by AS stopped_by, "
                       "p.text AS text, p.suggestions AS suggestions, p.marks AS marks, r.id AS run ORDER BY id")


def run_folder(world):
    [d] = list((world.tmp / "crew").glob("researchrun-*"))
    return d


def state(world):
    return json.loads((run_folder(world) / "state.json").read_text())


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def one_report(world, stopped_by):
    [report] = reports(world)
    assert report["stopped_by"] == stopped_by, report["stopped_by"]
    assert report["run"] == runs(world)[0]["id"] and report["at"].endswith("Z")
    assert state(world)["stopped_by"] == stopped_by and state(world)["running"] is False
    assert state(world)["report"] == report["id"]
    for field in ("text", "suggestions", "marks"):
        assert len(report[field]) <= 2000
        if field != "text":
            json.loads(report[field])
    return report


def stopped(world):
    """Every job process the stand-in logged is gone."""
    for c in starts(world):
        assert not alive(c["pid"]), c


# ---- a whole run, with every job and every stance -------------------------------------------------------

def test_a_whole_run_records_notes_of_every_stance_under_each_jobs_own_agent_and_writes_a_checked_report(world, ups):
    ready(world, ups)
    (world.laptop / "sources").mkdir(exist_ok=True)
    (world.laptop / "sources" / f"{SHA}.txt").write_text(PAGE, encoding="utf-8")
    project = world.tmp / "project"
    project.mkdir()
    (project / PROJECT_FILE).write_text("print('hi')\n")
    out = run_ok(world, FULL, "--project", str(project), "--rounds", "3")
    assert "ended: checklists done" in out.stdout

    # the run, with its links and its two JSON texts
    [run] = runs(world)
    assert run["at"].endswith("Z") and json.loads(run["rules"])["rounds"] == 3 and json.loads(run["rules"])["cap_usd"] == 10
    assert [j["job"] for j in json.loads(run["jobs"])] == list(crew.JOBS)
    assert len(run["rules"]) <= 2000 and len(run["jobs"]) <= 2000
    links = rows(world, "MATCH (r:ResearchRun {id: $r})-[l:RUN_OF|STARTED_BY]->(t) RETURN type(l) AS link, t.id AS id, labels(t)[0] AS kind",
                 r=run["id"])
    assert {(r["link"], r["id"]) for r in links} == {("RUN_OF", IDEA), ("RUN_OF", V1), ("STARTED_BY", hooks.named_id(world.laptop, "Person", "jonathan"))}

    # every note: FOUND_IN the run, NOTED by its job's own Agent, which WORKS_FOR the person
    found = rows(world, "MATCH (n:ResearchNote)-[:FOUND_IN]->(:ResearchRun {id: $r}) MATCH (a:Agent)-[:NOTED]->(n) "
                        "MATCH (a)-[:WORKS_FOR]->(p:Person) RETURN n.title AS title, n.address AS address, n.sha256 AS sha, a.id AS agent, "
                        "p.name AS person", r=run["id"])
    assert len(found) == 8 and {f["person"] for f in found} == {"jonathan"}
    assert len({f["agent"] for f in found}) == 6
    # the runner made each job's Agent before the job started: tool `crew`, named for the job, so the hooks found it taken
    jobs_agents = {hooks.agent_item_id("laptop", j["session"], ""): name for name, j in state(world)["jobs"].items()}
    agents = [a for a in rows(world, "MATCH (a:Agent)-[:WORKS_FOR]->(:Person {name: 'jonathan'}) RETURN a.id AS id, a.name AS name, a.tool AS tool")
              if a["id"] in jobs_agents]
    assert len(agents) == 6 and {a["tool"] for a in agents} == {"crew"}, agents
    assert all(a["name"] == f"crew {jobs_agents[a['id']]}" for a in agents), agents
    st = state(world)
    for name, j in st["jobs"].items():
        assert hooks.agent_item_id("laptop", j["session"]) in {f["agent"] for f in found}, name
    stances = {r["stance"] for r in rows(world, "MATCH (:ResearchNote)-[l:SUPPORTS|CONTRADICTS|CONCERNS]->() RETURN type(l) AS stance")}
    assert stances == {"SUPPORTS", "CONTRADICTS", "CONCERNS"}
    by_title = {f["title"]: f for f in found}
    assert by_title["Sign-in is a wall"]["address"] == "crew:review-2" and len(by_title["Sign-in is a wall"]["sha"]) == 64
    assert (world.laptop / "sources" / f"{by_title['Sign-in is a wall']['sha']}.txt").read_text() == "Nobody makes an account to paste a copy."
    assert by_title["A close rival"]["sha"] == ""

    # the job folders: outside the copy and the project, hooks in record mode, the two wrappers
    folder = run_folder(world)
    assert folder == world.tmp / "crew" / run["id"] and world.laptop not in folder.parents and project not in folder.parents
    for job in crew.JOBS:
        mine = folder / job
        status = hooks.status_of(mine)
        assert status["installed"] and status["mode"] == "record" and status["copy"] == str(world.laptop.resolve())
        for wrapper in ("note", "note-link"):
            assert os.access(mine / wrapper, os.X_OK)
        assert (mine / "prompts" / "round-1.md").is_file() and (mine / "transcripts" / "round-1.jsonl").is_file()
    assert (folder / "rules" / "pages" / f"{SHA}.txt").read_text() == PAGE
    assert str(folder / "rules" / "pages" / f"{SHA}.txt") in (folder / "rules" / "prompts" / "round-1.md").read_text()

    # the calls: only the allowed tools, no bypass, the judge alone reads the project, reviewers run apart on one prompt
    got = starts(world)
    assert sorted(c["job"] for c in got) == sorted(crew.JOBS + ("editor",))
    for c in got:
        argv = c["argv"]
        assert "--dangerously-skip-permissions" not in argv and argv[argv.index("--permission-mode") + 1] == "dontAsk"
        assert "--restricted" in argv and "--max-budget-usd" in argv and c["env"] in ([], [crew.KEEP_ENV])  # file tools confined; a sign-in name never reaches a job
        if c["job"] != "editor":
            assert argv[argv.index("--settings") + 1] == str(folder / c["job"] / hooks.SETTINGS)
        assert ("--add-dir" in argv) == (c["job"] == "judge")
        if c["job"] == "judge":
            assert argv[argv.index("--add-dir") + 1] == str(project)
        if c["job"] != "editor":
            assert "Bash(./note *)" in argv and "Bash" not in argv[argv.index("--allowedTools") + 1:]
            assert c["cwd"] == str(folder / c["job"])
    p1, p2 = (next(c["prompt"] for c in got if c["job"] == j) for j in ("review-1", "review-2"))
    assert p1.split("\n", 1)[1] == p2.replace("/review-2/", "/review-1/").split("\n", 1)[1]  # apart: only their folders differ
    assert not any(r["is_error"] for c in calls(world) if "tool_results" in c for r in c["tool_results"])

    # nothing a job may read holds another job's session: the run's shared files are outside every job's folder
    sessions = {name: j["session"] for name, j in st["jobs"].items()}
    assert (folder / "state.json").is_file() and not any((folder / j) in (folder / "state.json").parents for j in crew.JOBS)
    for job in crew.JOBS:
        text = "".join(f.read_text(errors="replace") for f in (folder / job).rglob("*") if f.is_file())
        assert sessions[job] in text
        assert not [other for other, s in sessions.items() if other != job and s in text], job

    # the report: stopped by the checklists, invalid ids dropped and counted, at most 3 suggestions, the judge's marks checked
    report = one_report(world, "checklists done")
    assert report["text"].startswith("The notes mostly back the idea")
    assert report["text"].splitlines()[-1] == ("Checked by the runner: 3 suggestions and 1 mark kept; 6 dropped "
                                                "(an id not in this run, or not valid).")
    suggestions = json.loads(report["suggestions"])
    assert len(suggestions) == 3 and all(s["based_on"] and set(s["goes"]) <= {CAL, SIGNIN, "choice-laptop-history"} for s in suggestions)  # top-level parts only
    note_ids = {r["id"] for r in rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id")}
    assert all(set(s["based_on"]) <= note_ids for s in suggestions)
    assert json.loads(report["marks"]) == [{"thing": CAL, "target": LN1, "why": "the background saver is the idea"}]
    assert json.loads((folder / "report.json").read_text())["dropped"] == 6
    stopped(world)


# ---- the cap, the editor's time, the wrapper's fixed flags -----------------------------------------------------

def test_a_rounds_calls_are_given_in_total_no_more_than_the_cap_and_the_editor_gets_what_is_left(world, ups):
    ready(world, ups)
    run_ok(world, FULL, "--cap-usd", "0.5")
    one_report(world, "usage cap")
    budgets = [float(c["argv"][c["argv"].index("--max-budget-usd") + 1]) for c in starts(world) if c["job"] != "editor"]
    assert len(budgets) == 6 and sum(budgets) <= 0.4 and min(budgets) >= 0.01  # the jobs get the cap less the editor's tenth
    [editor] = starts(world, "editor")  # the calls reported more than their part, yet the reserve is still the editor's
    assert editor["argv"][editor["argv"].index("--max-budget-usd") + 1] == "0.10"


def test_no_round_starts_when_the_cap_cannot_give_every_job_a_cent(world, ups):
    ready(world, ups)
    run_ok(world, FULL, "--cap-usd", "0.05")
    one_report(world, "usage cap")
    assert [c["job"] for c in starts(world)] == ["editor"]


def test_an_editor_that_runs_past_its_time_limit_is_stopped_by_its_pid_and_the_report_still_comes(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [note("A voice", supports=[IDEA])]}}}, "editor": {"sleep": 60}}
    run_ok(world, script, "--jobs", "problem", "--editor-seconds", "1")
    report = one_report(world, "checklists done")
    assert report["text"].startswith("The crew stopped (checklists done). The editor gave no report")
    assert state(world)["editor_timed_out"] is True
    [editor] = starts(world, "editor")
    assert not alive(editor["pid"])


def test_a_job_cannot_override_the_wrappers_fixed_flags(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [
        note("A voice", supports=[IDEA], extra_args=["--session", "other-session", "--folder", "/tmp", "--copy", "/nowhere"])]}}}}
    run_ok(world, script, "--jobs", "problem")
    st = state(world)
    mine = hooks.agent_item_id("laptop", st["jobs"]["problem"]["session"], "")
    found = rows(world, "MATCH (a:Agent)-[:NOTED]->(n:ResearchNote)-[:FOUND_IN]->(:ResearchRun) RETURN a.id AS agent")
    assert [f["agent"] for f in found] == [mine]
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.id AS id", a=hooks.agent_item_id("laptop", "other-session", "")) == []
    assert not any(r["is_error"] for c in calls(world) if "tool_results" in c for r in c["tool_results"])


def test_a_job_started_from_a_terminal_with_an_api_key_does_not_get_it(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [note("A voice", supports=[IDEA])]}}}}
    env = {**stand_in_env(world, script), "ANTHROPIC_API_KEY": "not-a-key", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_OAUTH_TOKEN": "tok"}
    done = crew_cli(world, "--jobs", "problem", env=env)
    assert done.returncode == 0, done.stderr
    [c] = starts(world, "problem")
    assert c["env"] == ["CLAUDE_CODE_OAUTH_TOKEN"]


# ---- each stop rule ------------------------------------------------------------------------------------

def test_the_time_box_stops_a_job_that_is_still_working_by_its_pid(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [note("A voice", supports=[IDEA])]}},
                       "field": {"default": {"sleep": 60}}}}
    run_ok(world, script, "--jobs", "problem,field", "--minutes", "0.1")
    one_report(world, "time box")
    [slow] = starts(world, "field")
    assert not alive(slow["pid"]) and state(world)["jobs"]["field"]["status"] == "stopped" and state(world)["jobs"]["problem"]["status"] == "done"
    assert len(rows(world, "MATCH (n:ResearchNote)-[:FOUND_IN]->(:ResearchRun) RETURN n.id AS id")) == 1  # what it saved stays


def test_the_usage_cap_stops_the_run_and_the_jobs_still_working(world, ups):
    ready(world, ups)
    script = {"jobs": {"rules": {"default": {"done": "all", "cost": 3}}, "field": {"default": {"done": "all", "cost": 3}},
                       "problem": {"default": {"done": "all", "cost": 3}}, "judge": {"default": {"sleep": 60}}}}
    run_ok(world, script, "--jobs", "rules,field,problem,judge", "--cap-usd", "5")
    one_report(world, "usage cap")
    assert state(world)["cost_usd"] >= 5 and state(world)["jobs"]["judge"]["status"] == "stopped"
    stopped(world)


def test_jobs_stopped_by_the_time_box_count_their_whole_share_and_the_editor_keeps_its_reserve(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {"sleep": 60}}, "field": {"default": {"sleep": 60}}}}
    run_ok(world, script, "--jobs", "problem,field", "--minutes", "0.1", "--cap-usd", "2")
    one_report(world, "time box")
    st = state(world)
    # two stopped calls, each allowed 0.90 (the cap less the editor's reserve of 0.20, shared): that each, not a twentieth (0.10)
    assert st["jobs"]["problem"]["cost_usd"] == 0.9 and st["jobs"]["field"]["cost_usd"] == 0.9
    [editor] = starts(world, "editor")
    assert editor["argv"][editor["argv"].index("--max-budget-usd") + 1] == "0.20"
    [report] = reports(world)
    assert "No summary" not in report["text"]
    stopped(world)


def test_a_call_with_a_real_cost_counts_that_figure_and_a_stopped_one_its_share_then_the_editor_keeps_its_reserve(world, ups):
    ready(world, ups)
    # only rules and field finish, so the cap (4.50 for the jobs) is reached only once both are counted (3 + 3); problem and
    # judge never finish on their own, so which jobs are stopped does not depend on which process the system finishes first
    script = {"jobs": {"rules": {"default": {"done": "all", "cost": 3}}, "field": {"default": {"done": "all", "cost": 3}},
                       "problem": {"default": {"sleep": 60}}, "judge": {"default": {"sleep": 60}}}}
    run_ok(world, script, "--jobs", "rules,field,problem,judge", "--cap-usd", "5")
    one_report(world, "usage cap")
    st = state(world)
    assert st["jobs"]["rules"]["cost_usd"] == 3.0 and st["jobs"]["field"]["cost_usd"] == 3.0
    assert st["jobs"]["problem"]["cost_usd"] == 1.12 and st["jobs"]["judge"]["cost_usd"] == 1.12  # 4.50 (the cap less the editor's 0.50) over 4 jobs
    [editor] = starts(world, "editor")
    assert editor["argv"][editor["argv"].index("--max-budget-usd") + 1] == "0.50"
    [report] = reports(world)
    assert "No summary" not in report["text"]


def test_saturation_stops_after_two_rounds_in_a_row_with_no_new_link(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"1": {"notes": [note("The only note", supports=[IDEA])], "cost": 0.1}, "default": {"cost": 0.1}}}}
    run_ok(world, script, "--jobs", "problem", "--rounds", "6")
    one_report(world, "saturation")
    assert state(world)["round"] == 3 and len(starts(world, "problem")) == 3
    again = starts(world, "problem")[1]["argv"]
    assert "--resume" in again and "--session-id" not in again
    assert "  - The only note" in starts(world, "problem")[1]["prompt"]


def test_the_round_limit_stops_a_run_whose_notes_keep_gaining_links(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"1": {"notes": [note("First", supports=[IDEA])]}, "2": {"notes": [note("Second", contradicts=[CAL])]},
                       "3": {"notes": [note("Third", concerns=[LN1])]}}}}
    run_ok(world, script, "--jobs", "problem", "--rounds", "2")
    one_report(world, "round limit")
    assert state(world)["round"] == 2 and len(starts(world, "problem")) == 2


def test_a_job_that_says_it_is_done_sits_out_later_rounds(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [note("A voice", supports=[IDEA])]}},
                       "field": {"1": {"notes": [note("Rival", contradicts=[CAL])]}, "2": {"notes": [note("Rival 2", contradicts=[SIGNIN])], "done": "all"}}}}
    run_ok(world, script, "--jobs", "problem,field", "--rounds", "4")
    one_report(world, "checklists done")
    assert len(starts(world, "problem")) == 1 and len(starts(world, "field")) == 2


def test_a_job_that_keeps_failing_is_given_up_on_and_the_run_still_ends_with_a_report(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {"fail": True}}}}
    out = run_ok(world, script, "--jobs", "problem", "--rounds", "5")
    one_report(world, "no job left")
    assert state(world)["jobs"]["problem"]["status"] == "failed" and len(starts(world, "problem")) == 2 and "ended" in out.stdout


# ---- stopping a run by a person, status, and the background -----------------------------------------------

def wait_until(check, what, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def test_stop_ends_a_running_run_by_the_stop_rule_and_a_second_run_is_refused_meanwhile(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {"sleep": 120}}}}
    env = {**ENV, **stand_in_env(world, script)}
    runner = subprocess.Popen([sys.executable, "-m", "gatekeeper", "crew", str(world.laptop), "--claude", CLAUDE, "--jobs", "problem"],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wait_until(lambda: (world.tmp / "crew").exists() and list((world.tmp / "crew").glob("researchrun-*/state.json"))
                   and state(world)["jobs"]["problem"]["pid"], "the job to run")
        assert state(world)["pid"] == runner.pid and state(world)["running"] is True
        refused_by_crew(crew_cli(world, "--jobs", "problem", env=env), "already running", runner_id := run_folder(world).name)
        status = crew_cli(world, "--status")
        assert "running" in status.stdout and "problem: running (round 1)" in status.stdout and f"process id {state(world)['jobs']['problem']['pid']}" in status.stdout
        done = crew_cli(world, "--stop")
        assert done.returncode == 0 and f"process id {runner.pid}" in done.stdout and runner_id in done.stdout
        assert runner.wait(timeout=120) == 0
    finally:
        if runner.poll() is None:
            os.kill(runner.pid, signal.SIGKILL)
            runner.wait()
    one_report(world, "stopped by a person")
    assert state(world)["jobs"]["problem"]["status"] == "stopped"
    stopped(world)
    assert "ended, stopped by stopped by a person" in crew_cli(world, "--status").stdout


def test_detach_starts_the_runner_in_the_background_and_prints_its_pid(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "notes": [note("A voice", supports=[IDEA])]}}}}
    out = run_ok(world, script, "--jobs", "problem", "--detach")
    pid = int(out.stdout.split("process id ")[1].split(")")[0])
    try:
        wait_until(lambda: state(world)["running"] is False, "the background run to end")
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGTERM)
    one_report(world, "checklists done")
    assert state(world)["pid"] == pid
    status = crew_cli(world, "--status").stdout
    assert "ended, stopped by checklists done" in status and "Report: researchreport-" in status and "problem: done (round 1), checklist 2 of 2" in status


def test_the_editor_gets_only_what_is_left_of_the_cap(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "cost": 1.5, "notes": [note("A voice", supports=[IDEA])]}}},
              "editor": {"text": "All good.", "valid": 0}}
    run_ok(world, script, "--jobs", "problem", "--cap-usd", "2")
    [report] = reports(world)
    [editor] = starts(world, "editor")
    argv = editor["argv"]
    assert argv[argv.index("--max-budget-usd") + 1] == "0.50", argv
    assert "All good." in report["text"] and "No summary" not in report["text"]


def test_a_tenth_of_the_cap_is_kept_for_the_editor_and_never_handed_to_the_jobs(world, ups):
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "cost": 1.9, "notes": [note("A voice", supports=[IDEA])]}}},
              "editor": {"text": "All good.", "valid": 0}}
    run_ok(world, script, "--jobs", "problem", "--cap-usd", "2")
    [job] = starts(world, "problem")
    assert job["argv"][job["argv"].index("--max-budget-usd") + 1] == "1.80"  # the cap less the reserve of 0.20
    [editor] = starts(world, "editor")  # the job passed its share, yet the editor still has the reserve
    assert editor["argv"][editor["argv"].index("--max-budget-usd") + 1] == "0.20"
    assert "All good." in reports(world)[0]["text"] and "No summary" not in reports(world)[0]["text"]


def test_the_reserve_is_at_least_ten_cents_and_a_job_spending_its_whole_part_stops_the_run(world, ups):
    assert crew.editor_reserve(2) == 0.2 and crew.editor_reserve(0.5) == 0.1 and crew.editor_reserve(0.05) == 0.05
    assert crew.editor_reserve(10) == 1.0
    ready(world, ups)
    script = {"jobs": {"problem": {"default": {**ALL_DONE, "done": [], "cost": 0.4}}}, "editor": {"text": "Fine.", "valid": 0}}
    run_ok(world, script, "--jobs", "problem", "--cap-usd", "0.5")
    one_report(world, "usage cap")  # the job's part is 0.40: spent, so no second round
    assert len(starts(world, "problem")) == 1
    [editor] = starts(world, "editor")
    assert editor["argv"][editor["argv"].index("--max-budget-usd") + 1] == "0.10"
