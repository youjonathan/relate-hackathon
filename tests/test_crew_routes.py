"""The crew on the page (docs/page-data.md `crew` and `runs`, docs/app-writes.md `POST /api/research/crew` and
`/stop`), against a real running `up` and a real page server in temporary folders, with the crew's stand-in for
`claude -p` (`tests/crew_standin.py`): no model is used and `HOME` is a fresh temporary folder. Ports are from 8800 up.
Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import copy
import http.client
import json
import os
import signal
import socket
import shutil
import subprocess
import sys
import time

import pytest

from gatekeeper import crew, crewwrites
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_crew import CAL, CLAUDE, IDEA, V1, crew_cli, make_world, refused_by_crew  # noqa: F401
from test_crew_run import FULL, starts, stand_in_env
from test_event_statements import LN1
from test_hooks import rows
from test_pageserver import run_app
from test_screen_crew import run as crew_screen
from test_screen_crew import text as screen_text
from test_screen_event import SCREEN as EVENT_SCREEN
from test_research_command import ready

SMALL = {"minutes": 2, "cap_usd": 5, "rounds": 1}


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def free_port(start=8800) -> int:
    for port in range(start, start + 200):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise AssertionError("no free port from 8800 up")


class Page:
    """One page server subprocess on a world's copy, noted by its process id."""

    def __init__(self, world, script=None, person="jonathan", env=None, claude=CLAUDE, project=None):
        self.world, self.port = world, free_port()
        e = {**ENV, "HOME": str(world.tmp / "home"), "RELATE_NO_BROWSER": "1", "RELATE_CREW_CLAUDE": claude,
             **(stand_in_env(world, script) if script is not None else {}), **(env or {})}
        (world.tmp / "home").mkdir(exist_ok=True)
        argv = [sys.executable, "-u", "-m", "gatekeeper.pageserver", str(world.laptop), "--port", str(self.port)]
        if person:
            argv += ["--person", person]
        if project:
            argv += ["--project", str(project)]
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
        line = self.proc.stdout.readline()
        assert f"listening on http://localhost:{self.port}/" in line, line

    def call(self, method, path, body=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        raw = json.dumps(body).encode() if body is not None else b""
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        if origin:
            c.putheader("Origin", f"http://localhost:{self.port}")
        if body is not None:
            c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(raw)))
        c.endheaders(raw)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, json.loads(data)

    def research(self):
        status, body = self.call("GET", "/api/research")
        assert status == 200, body
        return body

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc.stdout.close()


@pytest.fixture
def page(world, ups):
    made = []

    def make(script=None, w=None, **kw):
        p = Page(w or world, script, **kw)
        made.append(p)
        return p
    yield make
    for p in made:
        p.stop()
    for state in (world.tmp / "crew").glob("researchrun-*/state.json"):  # a runner left behind is stopped by its process id
        pid = (json.loads(state.read_text()) or {}).get("pid")
        if crew.command_of(pid):
            os.kill(pid, signal.SIGTERM)


ABSENT = {"minutes", "cap_usd", "rounds", "saturation", "model"}


def slow(script, seconds=4, job="field"):
    s = copy.deepcopy(script)
    s["jobs"][job]["1"]["sleep"] = seconds
    return s


def run_folder(world):
    [d] = list((world.tmp / "crew").glob("researchrun-*"))
    return d


def a_report(p, wait=120):
    return wait_for(lambda: p.research()["runs"] and p.research()["runs"][0]["report"], "the run's report", wait)


def refusal_of(world, *args):
    """The one plain line `crew` itself refuses with for these arguments."""
    done = crew_cli(world, *args)
    assert done.returncode == 1, (done.stdout, done.stderr)
    return done.stderr.strip().removeprefix("error: ")


# ---- the crew block ----

def test_the_crew_block_has_the_contracts_shape_and_crews_own_defaults(orchestrator_decides_off, world, ups, page):
    ready(world, ups)
    r = page().research()
    assert r["crew"] == {"can_start": True, "why_not": None, "dropped": [], "last_error": None,
                         "defaults": {"minutes": crew.DEFAULT_MINUTES, "cap_usd": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
                                      "saturation": crew.SATURATION_ROUNDS, "model": crew.DEFAULT_MODEL},
                         "jobs": ["rules", "field", "problem", "review-1", "review-2", "judge"]}
    assert r["crew"]["defaults"] == {"minutes": 30, "cap_usd": 10, "rounds": 4, "saturation": 2, "model": "sonnet"}
    assert r["runs"] == [] and r["kinds"] is True


def test_with_no_event_the_rules_and_judge_jobs_drop_and_the_rest_can_start(world, ups, page):
    from test_hooks import started
    started(world, ups)   # a version, no event
    r = page().research()
    assert r["crew"]["can_start"] is True and r["crew"]["why_not"] is None
    assert r["crew"]["dropped"] == ["rules", "judge"] and r["crew"]["jobs"] == ["field", "problem", "review-1", "review-2"]


def test_each_refusal_is_the_plain_line_the_crew_command_gives(world, ups, page):
    up = ready(world, ups)
    p = page()
    assert p.research()["crew"]["can_start"] is True
    # a person who has signed nothing on this team
    ghost = page(person="ghost").research()["crew"]
    assert ghost["can_start"] is False and ghost["why_not"] == refusal_of(world, "--person", "ghost"), ghost
    # no `claude` that runs
    gone = page(claude="/nonexistent/claude").research()["crew"]
    assert gone["can_start"] is False and gone["why_not"] == refusal_of(world, "--claude", "/nonexistent/claude"), gone
    # a page server started without --person
    nobody = page(person=None).research()["crew"]
    assert nobody["can_start"] is False and "--person" in nobody["why_not"]
    # no up running for this copy
    up.proc.send_signal(signal.SIGTERM)
    up.proc.wait(timeout=30)
    why = p.research()["crew"]
    assert why["can_start"] is False and why["why_not"] == refusal_of(world), why
    assert "not running" in why["why_not"]


def test_a_helper_slip_without_the_crews_lines_is_refused_in_the_commands_words(world, tmp_path, ups, page):
    (tmp_path / "bare").mkdir()
    w = make_world(tmp_path / "bare", crew_lines=False)
    try:
        ready(w, ups)
        c = page(w=w).research()["crew"]
        assert c["can_start"] is False and c["why_not"] == refusal_of(w), c
        assert "slip lacks the crew's lines" in c["why_not"]
    finally:
        w.close_all()


def test_the_reasons_for_kinds_and_for_an_idea_that_cannot_be_researched(world, ups, monkeypatch):
    ready(world, ups)
    from gatekeeper import pagedata
    with pagedata.PageData(world.laptop) as data:
        from gatekeeper.demostate import Reader
        reader = Reader(data.conn)
        monkeypatch.setattr(crew, "kinds_allow_crew", lambda kinds: False)
        why, _ = crewwrites._reason(world.laptop, data.kinds, reader, "jonathan", False)
        assert why == "this copy's kinds have no research runs, so the crew cannot run; take the newer kinds file"
        monkeypatch.undo()
        for said, expect in (("this copy has no idea yet, so there is nothing for the crew to research", "no idea yet"),
                             ("the idea i1 has no current version (nobody has confirmed one), so there is nothing for the crew to research", "no current version"),
                             ("this copy has more than one idea (a, b): give idea=ID", "crew DIR --idea ID")):
            monkeypatch.setattr(crew, "read_context", lambda reader, idea=None, said=said: (_ for _ in ()).throw(crew.CrewError(said)))
            why, _ = crewwrites._reason(world.laptop, data.kinds, Reader(data.conn), "jonathan", False)
            assert expect in why, why
            monkeypatch.undo()
        why, _ = crewwrites._reason(world.laptop, data.kinds, Reader(data.conn), "jonathan", True)
        assert "already running" in why


# ---- the start route ----

def test_the_body_is_checked_before_anything_starts(world, ups, page):
    ready(world, ups)
    p = page(FULL)
    bad = [({"minutes": 0}, 422), ({"minutes": -1}, 422), ({"minutes": "10"}, 400), ({"minutes": True}, 400), ({"cap_usd": 0}, 422),
           ({"cap_usd": 100000}, 422), ({"rounds": 0}, 422), ({"rounds": 2.5}, 400), ({"rounds": 99}, 422), ({"model": "gpt-4"}, 422),
           ({"model": 7}, 400), ({"model": "sonnet; rm -rf"}, 422), ({"idea": "x"}, 400), ({"jobs": ["judge"]}, 400)]
    for body, code in bad:
        status, answer = p.call("POST", "/api/research/crew", body)
        assert status == code and answer["ok"] is False and answer["reason"], (body, status, answer)
    assert not (world.tmp / "crew").exists()
    assert rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id") == []


def test_a_start_the_runner_refuses_answers_202_at_once_and_writes_nothing_and_a_page_with_no_person_is_422(world, ups, page):
    ready(world, ups)
    p = page(FULL, claude="/nonexistent/claude")
    began = time.monotonic()
    status, answer = p.call("POST", "/api/research/crew", {})
    assert status == 202 and answer["run"] is None and isinstance(answer["pid"], int) and time.monotonic() - began < 3, answer
    # the refusal is the runner's own, in its log; the screen showed it beforehand as `crew.why_not`
    why = refusal_of(world, "--claude", "/nonexistent/claude")
    wait_for(lambda: not crew.command_of(answer["pid"]), "the runner to give up")
    assert why in next((world.tmp / "crew").glob("runner-*.log")).read_text()
    # the dead runner's refusal is the crew block's `last_error`; the screen shows it in place of "The crew has started."
    crew_block = p.research()["crew"]
    assert crew_block["last_error"] == why, crew_block
    shown = screen_text(crew_screen(p.research(), [])["screen"])
    assert why in shown and "The crew has started." not in shown
    nobody = page(person=None)
    status, answer = nobody.call("POST", "/api/research/crew", {})
    assert status == 422 and "--person" in answer["reason"]
    assert rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id") == []


def test_the_routes_need_the_pages_own_origin_and_json(world, ups, page):
    ready(world, ups)
    p = page(FULL)
    assert p.call("POST", "/api/research/crew", {}, origin=False)[0] == 403
    assert p.call("POST", "/api/research/crew/stop", {}, origin=False)[0] == 403
    assert not (world.tmp / "crew").exists()


# ---- a whole round trip ----

def test_a_run_through_the_routes_is_read_while_it_runs_and_then_as_a_report(world, ups, page):
    ready(world, ups)
    project = world.tmp / "project"
    project.mkdir()
    (project / "clipboard.py").write_text("print('hi')\n")
    p = page(slow(FULL, 8), project=project)
    if True:
        began = time.monotonic()
        status, answer = p.call("POST", "/api/research/crew", {**SMALL, "model": "opus"})
        assert status == 202 and set(answer) == {"run", "pid"} and answer["run"] is None and crew.command_of(answer["pid"]), answer
        assert time.monotonic() - began < 2  # the page server is never held while the run starts
        # the route started `crew DIR` for this copy, its person and its project, with only the overrides sent
        wait_for(lambda: list((world.tmp / "crew").glob("researchrun-*/state.json")), "the run's state file")
        state = json.loads((run_folder(world) / "state.json").read_text())
        run_id = state["run"]
        assert state["run"] == run_id and state["pid"] == answer["pid"] and state["person"] == "jonathan"
        assert state["rules"] == {"minutes": 2.0, "cap_usd": 5.0, "rounds": 1, "saturation_rounds": 2, "model": "opus"}
        wait_for(lambda: starts(world, "judge"), "the judge's call")
        assert str(project) in starts(world, "judge")[0]["argv"] and "opus" in starts(world, "judge")[0]["argv"]
        # while it runs
        live = wait_for(lambda: (lambda r: r if r["runs"] and r["runs"][0]["jobs"][0]["status"] == "done" else None)(p.research()), "a job done")
        [run] = live["runs"]
        assert run["id"] == run_id and run["running"] is True and run["here"] is True and run["report"] is None
        assert run["idea"] == IDEA and run["version"] == V1 and run["started_by"] == "jonathan" and run["at"].endswith("Z")
        assert run["rules"] == {"minutes": 2.0, "cap_usd": 5.0, "rounds": 1, "saturation": 2, "model": "opus"}
        assert run["round"] == 1 and isinstance(run["cost_usd"], float)
        by = {j["name"]: j for j in run["jobs"]}
        assert list(by) == list(crew.JOBS) and by["rules"]["status"] == "done" and by["field"]["status"] == "running"
        assert all(c["done"] for c in by["rules"]["checklist"]) and not any(c["done"] for c in by["field"]["checklist"])
        assert set(by["field"]["checklist"][0]) == {"item", "done"}
        assert live["crew"]["can_start"] is False and "already running" in live["crew"]["why_not"]
        assert live["crew"]["last_error"] is None   # this start made a run
        # a second start while it runs
        status, again = p.call("POST", "/api/research/crew", {})
        assert status == 409 and "already running" in again["reason"]
        # the screens read the real answers: while it runs (the crew panel) ...
        out = crew_screen(live, [], extra={"/api/research/crew/stop": {"$status": 200, "$body": {"stopped": True}}})
        t = screen_text(out["screen"])
        assert "The crew is researching" in t and "Rival entries" in t and "Round 1 of 1" in t and "Stop the run" in t
        assert "The event's pages read" in t or "the event's pages read" in t
        # ... and after it: the report
        a_report(p)
        done = p.research()
        [run] = done["runs"]
        assert run["running"] is False and run["here"] is True and run["notes"] == 8 and run["report"]["stopped_by"] == "checklists done"
        assert set(run["report"]) == {"id", "at", "stopped_by", "text", "suggestions", "marks"}
        assert done["crew"]["can_start"] is True
        notes = {n["id"]: n["title"] for n in done["notes"]}
        for sug in run["report"]["suggestions"]:
            assert set(sug) == {"sentence", "reason", "goes", "based_on"}
            assert all(set(g) == {"id", "title"} and g["title"] for g in sug["goes"])
            assert sug["based_on"] and all(n["title"] == notes[n["id"]] for n in sug["based_on"])
        [mark] = run["report"]["marks"]
        assert mark["thing"] == {"id": CAL, "kind": "Choice", "name": "Background saver"}
        assert mark["target"] == {"id": LN1, "kind": "ScoringLine", "name": "Creativity"} and mark["why"]
        out = crew_screen(done)
        t = screen_text(out["screen"])
        assert "The crew’s report" in t and "checklists done" in t and "Open in New change" in t and "Change 1: do the one thing well." in t
        # the Event screen shows the drafted marks from the same real answers
        event = p.call("GET", "/api/event")[1]
        out = run_app({"hash": "#/event", "person": "jonathan", "answers": {"/api/event": event, "/api/research": done, "/api/switches": {"research": True},
                                                                       "/api/assistant": {"source": "none", "model": "m", "relay_host": None}}, "steps": []}, EVENT_SCREEN)
        t = screen_text(out["screen"])
        assert "Marks drafted by the crew’s judge" in t and "Background saver" in t and "Creativity" in t and "the background saver is the idea" in t, t[-600:]
        assert "Confirm 1 mark" in t


def test_a_run_made_on_another_copy_shows_with_no_live_fields_and_a_dead_runner_is_not_running(world, ups, page):
    ready(world, ups)
    p = page(FULL)
    started_run = crew_cli(world, *["--rounds", "1"], env=stand_in_env(world, FULL))
    assert started_run.returncode == 0, started_run.stderr
    here = p.research()["runs"][0]
    assert here["here"] is True and here["cost_usd"] is not None and here["running"] is False
    # a state file that says running, whose process id is gone: ended without a report is not "running" -- and
    # a run whose report was never written shows no report
    folder = run_folder(world)
    state = json.loads((folder / "state.json").read_text())
    shutil.move(str(folder), str(world.tmp / "elsewhere"))
    gone = p.research()["runs"][0]
    assert gone["here"] is False and gone["running"] is False and gone["cost_usd"] is None and gone["round"] is None
    assert [j["status"] for j in gone["jobs"]] == [None] * 6 and gone["notes"] == 8 and gone["report"]["suggestions"]
    assert all(c["done"] is False for j in gone["jobs"] for c in j["checklist"]) and gone["jobs"][0]["checklist"]
    # the same folder back, with a state that claims to be running under a dead process id
    shutil.move(str(world.tmp / "elsewhere"), str(folder))
    state.update(running=True, pid=2 ** 22 + 1)
    (folder / "state.json").write_text(json.dumps(state))
    assert p.research()["runs"][0]["running"] is False


# ---- the stop route ----

def test_stop_ends_this_laptops_running_run_by_the_stop_rule_and_a_second_stop_does_nothing(world, ups, page):
    ready(world, ups)
    p = page(slow(FULL, 120, job="judge"))
    assert p.call("POST", "/api/research/crew/stop", {}) == (200, {"stopped": False})
    status, answer = p.call("POST", "/api/research/crew", {"minutes": 5})
    assert status == 202, answer
    wait_for(lambda: starts(world, "judge"), "the judge's call")
    assert p.call("POST", "/api/research/crew/stop", {}) == (200, {"stopped": True})
    report = a_report(p)
    assert report["stopped_by"] == "stopped by a person"
    wait_for(lambda: not crew.command_of(answer["pid"]), "the runner to exit")
    assert p.call("POST", "/api/research/crew/stop", {}) == (200, {"stopped": False})
    for c in starts(world):
        with pytest.raises(ProcessLookupError):
            os.kill(c["pid"], 0)


def test_stop_never_stops_a_process_that_is_not_this_copys_runner(world, ups, page, tmp_path):
    ready(world, ups)
    p = page(FULL)
    other = subprocess.Popen(["sleep", "60"])
    try:
        folder = world.tmp / "crew" / "researchrun-laptop-feedface"
        folder.mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps({"run": folder.name, "running": True, "pid": other.pid, "copy_dir": str(world.laptop.resolve()),
                                                         "copy_arg": str(world.laptop)}))
        assert p.call("POST", "/api/research/crew/stop", {}) == (200, {"stopped": False})
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


def test_last_error_is_null_while_the_runner_still_starts_and_for_a_start_that_made_a_run(world, tmp_path):
    runs = world.tmp / "crew"
    runs.mkdir(parents=True, exist_ok=True)
    copy = world.laptop
    older = runs / "runner-20260101-000001-1.log"
    older.write_text("error: the old refusal\n")
    assert crewwrites.last_error(copy) == "the old refusal"             # a start from the command line that died
    newer = runs / "runner-20260101-000002-1.log"
    newer.write_text("crew run researchrun-x: 6 jobs (rules); folder /x\n")
    os.utime(newer, (time.time() + 5, time.time() + 5))
    assert crewwrites.last_error(copy) is None                          # the newest start made a run
    third = runs / "runner-20260101-000003-1.log"
    third.write_text("")
    third.with_name(third.name + ".pid").write_text("999999")
    os.utime(third, (time.time() + 10, time.time() + 10))
    assert crewwrites.last_error(copy) == "The crew's runner stopped before it started a run."   # gone with nothing said
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "gatekeeper crew"])
    try:
        third.with_name(third.name + ".pid").write_text(str(sleeper.pid))
        assert crewwrites.last_error(copy) is None                      # still starting
    finally:
        sleeper.kill()
        sleeper.wait()


# ---- the orchestrator decides (switch `orchestrator_decides`) ----

ON = {"RELATE_SWITCHES_ON": "orchestrator_decides"}


def test_with_the_switch_on_the_crew_block_has_the_choice_and_its_line_and_off_it_has_none(orchestrator_decides_off, world, ups, page):
    from gatekeeper import crewchoice
    ready(world, ups)
    assert "choice" not in page().research()["crew"]
    crewchoice.set(world.laptop, "rounds", 2, "Jonathan", crewchoice._now(None))
    p = page(env=ON)
    c = p.research()["crew"]["choice"]
    assert set(c) == {"minutes", "dollars", "rounds", "model", "why", "line"}
    assert c["rounds"] == 2 and c["dollars"] == 10 and c["model"] == "sonnet" and c["why"]["rounds"] == "2 rounds, as Jonathan asked in Talk"
    assert "or 2 rounds (model: sonnet)." in c["line"] and "as Jonathan asked in Talk" in c["line"]
    shown = screen_text(crew_screen(p.research(), [], extra={"/api/switches": {"research": True, "orchestrator_decides": True}})["screen"])
    assert c["line"] in shown and "Usage cap" not in shown


def test_with_the_switch_on_an_empty_start_runs_with_the_choice_and_a_body_is_still_checked(world, ups, page):
    from gatekeeper import crewchoice
    ready(world, ups)
    for name, value in (("minutes", 2), ("dollars", 5), ("rounds", 1), ("model", "opus")):
        crewchoice.set(world.laptop, name, value, "Jonathan", crewchoice._now(None))
    p = page(slow(FULL, 8), env=ON)
    status, answer = p.call("POST", "/api/research/crew", {"minutes": 0})
    assert status == 422 and answer["ok"] is False
    status, answer = p.call("POST", "/api/research/crew", {})
    assert status == 202 and crew.command_of(answer["pid"]), answer
    wait_for(lambda: list((world.tmp / "crew").glob("researchrun-*/state.json")), "the run's state file")
    state = json.loads((run_folder(world) / "state.json").read_text())
    assert state["rules"] == {"minutes": 2.0, "cap_usd": 5.0, "rounds": 1, "saturation_rounds": 2, "model": "opus"}


def test_with_the_switch_off_an_empty_start_uses_the_crews_own_defaults(orchestrator_decides_off, world, ups, page):
    from gatekeeper import crewchoice
    ready(world, ups)
    crewchoice.set(world.laptop, "rounds", 1, "Jonathan", crewchoice._now(None))   # kept, but the switch is off
    p = page(slow(FULL, 8))
    status, answer = p.call("POST", "/api/research/crew", {})
    assert status == 202
    wait_for(lambda: list((world.tmp / "crew").glob("researchrun-*/state.json")), "the run's state file")
    assert json.loads((run_folder(world) / "state.json").read_text())["rules"]["rounds"] == crew.DEFAULT_ROUNDS
