"""The Agents screen's routes (`gatekeeper.agentroutes`): the stream turned into plain lines, the words and the
merge rule, and the routes through a real page server on port 0 over a world made as `test_overnight_run`'s
`kitchen` makes it (a copy with `up`, a git project with shared hooks, the stand-in `claude`). No model is
called, the Keychain is never read, and every process is stopped by the ids the run folders hold."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

import pytest

from gatekeeper import agentroutes, decided, handout, hooks, pageserver, session, sessions, trycmd
from gatekeeper.pagedata import PageData
from gatekeeper.overnight import layout, procs, safety
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_hooks import CHOICE_MATCH, world  # noqa: F401
from test_overnight_run import SIGNIN, kitchen, merges_of, never_the_real_keychain  # noqa: F401
from test_overnight_takes_next import leaves, next_on  # noqa: F401  (the switch `runner_next` on, the plan's leaf parts)


# ---- the stream as plain lines ---------------------------------------------------------------------------

def assistant(*blocks):
    return json.dumps({"type": "assistant", "message": {"content": list(blocks)}})


def stamped(*lines):
    return [(f"2026-12-05T10:00:{i:02d}.000Z", line) for i, line in enumerate(lines)]


def test_claude_stream_becomes_text_tool_error_and_result_lines():
    lines = stamped(
        json.dumps({"type": "system", "subtype": "init", "session_id": "s"}),
        assistant({"type": "text", "text": "I will start with   the\nsigned plan."}),
        assistant({"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest -q tests/"}}),
        assistant({"type": "tool_use", "id": "t2", "name": "Edit", "input": {"file_path": "src/a.py", "old_string": "x"}}),
        assistant({"type": "tool_use", "id": "t3", "name": "Grep", "input": {"pattern": "needle"}}),
        json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "fine", "is_error": False}]}}),
        json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "Permission denied: x\nmore"}],
             "is_error": True}]}}),
        json.dumps({"type": "result", "subtype": "success", "result": "All done."}),
        json.dumps({"type": "rate_limit_event", "rate_limit_info": {}}))
    out = agentroutes.stream_to_output("claude", lines)
    assert [(o["kind"], o["text"]) for o in out] == [
        ("text", "I will start with the signed plan."), ("tool", "Bash: pytest -q tests/"), ("tool", "Edit: src/a.py"),
        ("tool", "Grep: needle"), ("error", "Permission denied: x"), ("result", "All done.")]
    assert out[0]["at"] == "2026-12-05T10:00:01.000Z"


def test_codex_events_become_the_same_lines():
    lines = stamped(
        json.dumps({"type": "thread.started", "thread_id": "th"}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Looking at the part."}}),
        json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/zsh -lc 'ls -la'",
                                                       "status": "completed", "exit_code": 0, "aggregated_output": "x"}}),
        json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "false",
                                                       "status": "failed", "exit_code": 1,
                                                       "aggregated_output": "boom\nlater"}}),
        json.dumps({"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "a.py", "kind": "add"}]}}),
        json.dumps({"type": "turn.completed", "usage": {}}))
    out = agentroutes.stream_to_output("codex", lines)
    assert [(o["kind"], o["text"]) for o in out] == [
        ("text", "Looking at the part."), ("tool", "Bash: ls -la"), ("tool", "Bash: false"),
        ("error", "boom"), ("tool", "Edit: a.py")]


def test_untrusted_text_stays_text_is_cut_and_the_token_is_replaced():
    token = "sk-ant-oat01-ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    long = "x" * 500
    lines = stamped(
        assistant({"type": "text", "text": "<script>alert(1)</script> and " + token}),
        assistant({"type": "text", "text": long}),
        "plain words that are not JSON " + token,
        "{not json " + token)
    out = agentroutes.stream_to_output("claude", lines, [token])
    assert out[0]["text"] == "<script>alert(1)</script> and [token]"
    assert out[0]["kind"] == "text" and len(out[1]["text"]) == 300
    assert out[2]["text"] == "plain words that are not JSON [token]" and out[3]["text"] == "{not json [token]"
    assert token not in json.dumps(out)


def test_the_tail_reads_only_the_last_lines(tmp_path):
    path = tmp_path / "stream.txt"
    path.write_text("".join(f"2026-12-05T10:00:00.000Z\tline {i}\n" for i in range(100)))
    rows = agentroutes._tail_lines(path)
    assert len(rows) == 40 and rows[-1] == ("2026-12-05T10:00:00.000Z", "line 99")
    assert agentroutes._tail_lines(tmp_path / "none.txt") == []


# ---- the words and the merge rule ----------------------------------------------------------------------------------------------

def test_state_text_uses_the_summarys_words():
    assert agentroutes.state_text("running") == "Working"
    assert agentroutes.state_text("finished") == "Finished its part"
    assert agentroutes.state_text("needs-person") == "Stopped to ask you something"
    assert agentroutes.state_text("stop-time") == "Stopped at the stop time"
    assert agentroutes.state_text("checklist-failed").startswith("Finished, but not every")
    assert agentroutes.state_text("ended") == "Ended with no record of why"


def test_plan_line_says_whether_the_session_heard_every_current_version():
    plan = {"versions": [{"id": "v2", "sentence": "you paste earlier copies from the keyboard, not from an app"}],
            "not_live": [{"id": "gone", "title": "Gone"}]}
    assert agentroutes.plan_line({"not_heard": []}, "p", plan) == {"on_current": True, "line": "On the current plan"}
    assert agentroutes.plan_line({"not_heard": ["v2"]}, "p", plan) == {
        "on_current": False, "line": "Still on the old plan: it has not heard “you paste earlier copies from the keyboard, not from an app”"}
    assert agentroutes.plan_line({"not_heard": []}, "gone", plan) == {
        "on_current": False, "line": "Its part is no longer in the plan"}
    assert agentroutes.plan_line(None, "p", plan) == {"on_current": None, "line": "Not known yet"}


def test_can_merge_rules():
    ok = agentroutes.can_merge
    assert ok("finished", True, "b", False, False, "pytest") == (True, None)
    assert ok("needs-person", True, "b", False, False, "pytest") == (True, None)
    assert ok("running", False, "b", False, False, "pytest") == (False, "It is still working")
    assert ok("finished", True, "b", True, False, "pytest") == (False, "Merged")
    assert ok("finished", True, "b", False, True, "pytest") == (False, "Merging now")
    assert ok("finished", True, "b", False, False, None) == (False, "This run has no test command, so nothing merges")
    assert ok("finished", True, None, False, False, "pytest")[0] is False
    # the run's own runner is about to merge a finished helper itself
    assert ok("finished", True, "b", False, False, "pytest", True) == (False, "The run merges it itself when its tests pass")
    assert ok("finished", True, "b", True, False, "pytest", True) == (False, "Merged")
    assert ok("finished", True, "b", False, False, None, True)[1] == "This run has no test command, so nothing merges"


# ---- through a real page server --------------------------------------------------------------------------------------

class Page:
    def __init__(self, server):
        self.server = server
        self.port = server.server_address[1]
        self.thread = threading.Thread(target=server.serve_forever, daemon=True)
        self.thread.start()

    def call(self, method, path, body=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        headers = {}
        raw = None
        if origin:
            headers["Origin"] = f"http://localhost:{self.port}"
        if body is not None:
            raw = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=raw, headers=headers)
        r = c.getresponse()
        data = json.loads(r.read().decode() or "null")
        c.close()
        return r.status, data

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None, origin=True):
        return self.call("POST", path, {} if body is None else body, origin)

    def stop(self):
        if getattr(self, "stopped", False):
            return
        self.stopped = True
        self.server.shutdown()
        self.thread.join(timeout=20)
        self.server.server_close()
        self.server.data.close()


@pytest.fixture(autouse=True)
def _the_settings_form_as_it_was(orchestrator_decides_off):
    """The screen's settings form and `/api/agents/overnight` are the old behaviour, which these tests check; the file has the switch on,
    so each test starts with it off. The tests of the decided behaviour (below) turn it on by name (`decides_on`)."""


@pytest.fixture
def page(kitchen, monkeypatch):
    """A page server on port 0 over the kitchen's copy and project, with the stand-in Claude as the server's own
    Claude and no Codex. The runs go in the copy's parent folder (the kit's home)."""
    kitchen.home = kitchen.world.laptop.parent
    monkeypatch.setenv("RELATE_AGENTS_CLAUDE_CMD", kitchen.claude_cmd)
    monkeypatch.setenv("RELATE_AGENTS_CODEX_CMD", str(kitchen.world.tmp / "no-such-codex"))
    shown = Page(pageserver.make_server(kitchen.world.laptop, 0, None, str(kitchen.repo)))
    yield shown
    shown.stop()


def zombies():
    """Child processes of this process that ended and were not collected."""
    out = subprocess.run(["ps", "-ax", "-o", "pid=,ppid=,stat="], capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if len(line.split()) == 3 and line.split()[1] == str(os.getpid())
            and line.split()[2].startswith("Z")]


def test_every_route_says_409_without_a_project(kitchen):
    shown = Page(pageserver.make_server(kitchen.world.laptop, 0, None, None))
    try:
        for method, path in (("GET", "/api/agents"), ("POST", "/api/agents/weekly"), ("GET", "/api/agents/20261205-100000/1/diff"),
                             ("POST", "/api/agents/start"), ("POST", "/api/agents/overnight"),
                             ("POST", "/api/agents/20261205-100000/1/merge")):
            code, answer = shown.call(method, path, {} if method == "POST" else None)
            assert (code, answer) == (409, {"ok": False, "reason": agentroutes.NO_PROJECT}), (path, code, answer)
    finally:
        shown.stop()


def read_weekly(page, found, tries=200):
    for _ in range(tries):
        code, answer = page.get(f"/api/agents/weekly/{found}")
        if answer.get("status") != "reading":
            return code, answer
        time.sleep(0.05)
    raise AssertionError("the probe did not end")


def test_the_plain_agents_read_makes_no_claude_call_and_a_weekly_post_makes_exactly_one(page, monkeypatch):
    from gatekeeper.overnight import claude
    calls = []
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: calls.append(1) or 83.0)
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-MADEUPMADEUPMADEUP")
    for _ in range(3):
        code, answer = page.get("/api/agents")
        assert code == 200 and "weekly_reading" not in answer
    assert calls == []
    code, started = page.post("/api/agents/weekly", {})
    assert code == 202 and started["status"] in ("reading", "done")
    assert read_weekly(page, started["id"]) == (200, {"ok": True, "id": started["id"], "status": "done", "weekly_reading": True})
    assert calls == [1]


def test_the_weekly_route_says_false_with_no_reading_and_makes_no_call_with_no_token(page, monkeypatch):
    from gatekeeper.overnight import claude
    calls = []
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: calls.append(1))  # no reading
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-MADEUPMADEUPMADEUP")
    found = page.post("/api/agents/weekly", {})[1]["id"]
    assert read_weekly(page, found)[1]["weekly_reading"] is False and calls == [1]
    monkeypatch.setattr(safety, "stored_token", lambda: None)
    page.server.agents_state.cache.clear()   # the token is read once every 5 seconds
    code, answer = page.post("/api/agents/weekly", {})
    assert code == 202 and answer["status"] == "done" and answer["weekly_reading"] is False
    assert calls == [1]
    assert page.get("/api/agents/weekly/week-999")[0] == 404 and page.get("/api/agents/weekly/nope")[0] == 404


def test_another_route_answers_while_a_probe_is_running(page, monkeypatch):
    from gatekeeper.overnight import claude
    release, started = threading.Event(), threading.Event()
    calls = []

    def slow(*a, **k):
        calls.append(1)
        started.set()
        release.wait(30)
        return 90.0
    monkeypatch.setattr(claude, "weekly_reading", slow)
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-MADEUPMADEUPMADEUP")
    try:
        code, first = page.post("/api/agents/weekly", {})
        assert code == 202 and started.wait(10)
        assert page.get("/api/agents")[0] == 200            # the page server is not waiting on the probe
        assert page.get(f"/api/agents/weekly/{first['id']}")[1]["status"] == "reading"
        assert page.post("/api/agents/weekly", {})[1]["id"] == first["id"] and calls == [1]   # one call at a time
    finally:
        release.set()
    assert read_weekly(page, first["id"])[1]["weekly_reading"] is True


def test_a_weekly_post_needs_the_pages_own_origin_and_a_cross_site_one_starts_no_call(page, monkeypatch):
    from gatekeeper.overnight import claude
    calls = []
    monkeypatch.setattr(claude, "weekly_reading", lambda *a, **k: calls.append(1) or 90.0)
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-MADEUPMADEUPMADEUP")
    code, answer = page.post("/api/agents/weekly", {}, origin=False)
    assert code == 403 and answer["ok"] is False
    c = http.client.HTTPConnection("127.0.0.1", page.port, timeout=30)
    c.request("POST", "/api/agents/weekly", body="{}", headers={"Origin": "http://evil.example", "Content-Type": "application/json"})
    assert c.getresponse().status == 403
    c.close()
    time.sleep(0.3)
    assert calls == []
    assert page.post("/api/agents/weekly", {})[0] == 202   # the page's own Origin is let in


def test_a_write_needs_the_pages_origin_and_a_bad_body_is_a_400(page):
    code, answer = page.post("/api/agents/start", {"part": "x", "program": "claude"}, origin=False)
    assert code == 403 and answer["ok"] is False
    code, answer = page.post("/api/agents/overnight", {"parts": "x", "until": "08:00", "cap": "6"})
    assert code == 400 and "parts" in answer["reason"]
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "cap": "6"})
    assert code == 400 and "until" in answer["reason"]
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "bash"})
    assert code == 400
    assert page.get("/api/agents/nope/1/diff")[0] == 404
    assert page.get("/api/agents/20261205-100000/1/diff")[0] == 404
    assert page.post("/api/agents/20261205-100000/1/merge")[0] == 404
    assert page.get("/api/agents/other")[0] == 404


def test_reading_with_no_run_and_starting_with_no_run(page):
    code, answer = page.get("/api/agents")
    assert code == 200 and answer["ok"] is True
    assert answer["run"] is None and answer["agents"] == []
    assert answer["token_stored"] is False and answer["codex"] is False
    assert answer["project"].endswith("proj")
    plan = answer["plan"]
    assert plan["version"]["id"] and plan["version"]["sentence"] and plan["fork"] is False
    parts = {p["id"]: p for p in plan["parts"]}
    assert parts[CHOICE_MATCH]["title"] == "History" and parts[CHOICE_MATCH]["can_start"] is True
    assert parts[CHOICE_MATCH]["why_not"] is None and parts[CHOICE_MATCH]["done_when"] is None
    # a second read inside 5 seconds answers from what it kept, and fast
    again = time.monotonic()
    assert page.get("/api/agents")[0] == 200
    assert time.monotonic() - again < 1.0, time.monotonic() - again
    assert all(p["needs"] == [] for p in parts.values())
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert code == 200 and answer == {"ok": True, "started": False, "needs_settings": True,
                                      "reason": "No run is going: give the stop time and the cap first."}
    # a run needs the three settings: a refused one comes back as a plain line
    code, answer = page.post("/api/agents/overnight", {"parts": ["no-such-part"], "until": "08:00", "cap": "6"})
    assert code == 400 and "no-such-part" in answer["reason"]


def wait_ended(page, key=None, what="the helper to end"):
    def done():
        _, answer = page.get("/api/agents")
        agents = [a for a in answer["agents"] if key is None or a["key"] == key]
        return answer if agents and all(a["state"] != "running" for a in agents) and not answer["run"]["running"] else None
    return wait_for(done, what, timeout=120)


def test_a_run_from_the_screen_start_one_more_the_diff_and_a_merge_click(page, kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "4")  # the helper is still working when the next calls come
    until = (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until, "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200 and answer["ok"] is True, answer
    run_id = answer["run"]
    assert any("starts now" in line for line in answer["lines"]), answer["lines"]
    # a second run is refused while this one goes
    code, again = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until, "cap": "6"})
    assert code == 409 and again["ok"] is False

    key = f"{run_id}/1"
    answer = wait_for(lambda: next(iter([a for a in page.get("/api/agents")[1]["agents"] if a["key"] == key]), None),
                      "the first helper")
    assert answer["state"] == "running" and answer["state_text"] == "Working"
    assert answer["can_merge"] is False and answer["merge_why_not"] == "It is still working"
    assert answer["part"] == {"id": CHOICE_MATCH, "title": "History"} and answer["program"] == "claude"
    assert answer["program_name"] == "Claude Code" and answer["merge"] is None
    run = page.get("/api/agents")[1]["run"]
    assert run["id"] == run_id and run["running"] is True and run["cap_text"] == "6h" and run["helpers"] == 1
    assert run["test"] is None and run["ended_line"] is None and run["parts"][0]["id"] == CHOICE_MATCH

    # one more helper by a click, in the run that is going
    code, one = page.post("/api/agents/start", {"part": SIGNIN, "program": "claude"})
    assert code == 200 and one["ok"] is True and one["started"] is True, one
    assert one["agent"]["key"] == f"{run_id}/2" and one["agent"]["part"]["id"] == SIGNIN
    code, taken = page.post("/api/agents/start", {"part": SIGNIN, "program": "claude"})
    assert code == 409 and "running" in taken["reason"], taken
    code, refused = page.post("/api/agents/start", {"part": "no-such-part", "program": "claude"})
    assert code == 409 and "not in the current plan" in refused["reason"]
    code, refused = page.post("/api/agents/start", {"part": SIGNIN, "program": "codex"})
    assert code == 409 and "codex" in refused["reason"].lower()

    final = wait_ended(page, what="both helpers and the run to end")
    first = next(a for a in final["agents"] if a["key"] == key)
    assert first["state"] == "finished" and first["state_text"] == "Finished its part"
    assert first["ended_at"] and first["branch"].startswith(f"overnight/{run_id}/01-")
    assert [o["kind"] for o in first["output"]] and all(o["text"] and len(o["text"]) <= 300 for o in first["output"])
    assert {o["kind"] for o in first["output"]} <= {"text", "tool", "result", "error"}
    assert first["plan"]["line"] and first["can_merge"] is False
    assert first["merge_why_not"] == "This run has no test command, so nothing merges"
    assert final["run"]["running"] is False and final["run"]["ended_line"]
    assert [a["n"] for a in final["agents"]] == [2, 1]  # newest first

    # the change beside its part
    code, diff = page.get(f"/api/agents/{key}/diff")
    assert code == 200 and diff["key"] == key and diff["against"] == f"overnight/{run_id}/merged"
    assert diff["part"]["id"] == CHOICE_MATCH and diff["cut"] is False
    assert [f["path"] for f in diff["files"]] == ["history.txt"] and diff["files"][0]["added"] == 1
    assert "+work on History" in diff["diff"]

    # nothing merges with no test command; give the ended run one, as a person would have given it at the start
    run_json = layout.RunPaths(layout.run_root(kitchen.home, run_id)).run_json
    data = json.loads(run_json.read_text())
    data["settings"]["test"] = kitchen.test_cmd
    run_json.write_text(json.dumps(data))
    code, refused = page.post(f"/api/agents/{key}/merge")
    assert code == 202 and refused == {"ok": True, "merging": True}
    done = wait_for(lambda: next((a for a in page.get("/api/agents")[1]["agents"]
                                  if a["key"] == key and a["merge"] and a["merge"]["state"] == "done"), None),
                    "the merge result", timeout=120)
    assert done["merge"]["merged"] is True and done["merge"]["tests_passed"] is True and done["merge"]["commit"]
    assert done["can_merge"] is False and done["merge_why_not"] == "Merged"
    assert merges_of(kitchen.repo, f"overnight/{run_id}/merged")
    record = json.loads(layout.RunPaths(layout.run_root(kitchen.home, run_id)).helper(1).record.read_text())
    assert record["merge"]["commit"] == done["merge"]["commit"]
    code, again = page.post(f"/api/agents/{key}/merge")
    assert code == 409 and again["reason"] == "Merged"
    # the temporary working folder of the merge is gone again, and the worker process was collected
    assert not (layout.run_root(kitchen.home, run_id) / "worktrees" / "merged").exists()
    assert json.loads(layout.RunPaths(layout.run_root(kitchen.home, run_id)).helper(1).root.joinpath(
        "click-merge.json").read_text())["state"] == "done"
    # a merged branch's diff is what the merge brought in
    code, diff = page.get(f"/api/agents/{key}/diff")
    assert code == 200 and "+work on History" in diff["diff"]
    # nothing this server started stays a zombie
    wait_for(lambda: not zombies(), "no zombie child")


# ---- the merge rules, the worker, the diff, and the plan's shapes ----------------------------------------------------------

def slow(seconds):
    return f'{sys.executable} -c "import time; time.sleep({seconds})"'


def until_soon():
    return (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")


def agent_of(page, key):
    return next((a for a in page.get("/api/agents")[1]["agents"] if a["key"] == key), None)


def run_paths(kitchen, run_id):
    return layout.RunPaths(layout.run_root(kitchen.home, run_id))


def ended_run(page, kitchen, parts, test_cmd):
    """A run over `parts` with no test command, ended; then the test command a person would have given. Waits
    for the run to end and for its own working folder to go."""
    code, answer = page.post("/api/agents/overnight", {"parts": parts, "until": until_soon(), "cap": "6", "test": None,
                                                      "codex": False, "helpers": len(parts)})
    assert code == 200, answer
    run = run_paths(kitchen, answer["run"])
    wait_ended(page, None, "the helpers and the run to end")
    wait_for(lambda: not procs.alive(json.loads(run.run_json.read_text()).get("runner_pid")), "the runner to exit")
    wait_for(lambda: not (run.worktrees / "merged").exists(), "the runner to remove its working folder", timeout=60)
    data = json.loads(run.run_json.read_text())
    data["settings"]["test"] = test_cmd
    run.run_json.write_text(json.dumps(data))
    return run


def click_lines(run):
    """The merge lines the clicks wrote (the runner's own "no test command" lines of the ended run left out)."""
    return [m for m in layout.read_jsonl(run.merges) if m["reason"] != agentroutes.merge.NO_TEST]


def no_temporary_folder(kitchen, run):
    assert not (run.worktrees / "merged").exists()
    listed = subprocess.run(["git", "-C", str(kitchen.repo), "worktree", "list"], capture_output=True, text=True).stdout
    assert f"{run.root.name}/worktrees/merged" not in listed, listed


def test_a_click_cannot_race_the_runs_own_merge(page, kitchen):
    """While the runner runs its own merge's tests the screen offers no Merge; a click that did get in
    after the runner's merge is answered "already merged" and writes no line that says not merged."""
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": slow(6), "codex": False, "helpers": 1})
    assert code == 200, answer
    run_id = answer["run"]
    key = f"{run_id}/1"
    window = wait_for(lambda: next((a for a in [agent_of(page, key)]
                                    if a and a["ended_at"] and a["merge"] is None and a["state"] == "finished"), None),
                      "the helper to end while the runner's merge runs", timeout=120)
    assert window["can_merge"] is False and window["merge_why_not"] == "The run merges it itself when its tests pass"
    code, refused = page.post(f"/api/agents/{key}/merge")
    assert code == 409 and refused == {"ok": False, "reason": "The run merges it itself when its tests pass"}
    final = wait_ended(page, key, "the run to end")
    done = next(a for a in final["agents"] if a["key"] == key)
    run = run_paths(kitchen, run_id)
    assert done["merge"]["state"] == "done" and done["merge"]["merged"] is True and done["merge"]["commit"]
    assert [m["merged"] for m in layout.read_jsonl(run.merges)] == [True]
    assert not run.helper(1).root.joinpath("click-merge.json").exists()
    # a click that waited for the lock and found the branch inside the run's branch while the runner's own line
    # was not written yet: the line and the record's commit are taken away to play that moment
    wanted = json.loads(run.helper(1).record.read_text())
    saved = run.merges.read_text()
    run.merges.write_text("")
    record = dict(wanted, merge=None)
    run.helper(1).record.write_text(json.dumps(record))
    assert agentroutes.merge_worker(run.root, 1) == 0
    assert run.merges.read_text() == "", "a click that finds the branch merged writes no line"
    click = json.loads(run.helper(1).root.joinpath("click-merge.json").read_text())
    assert click["state"] == "done" and click["merged"] is True and click["reason"] == "It is already merged"
    shown = agent_of(page, key)
    assert shown["merge"]["merged"] is True and shown["can_merge"] is False and shown["merge_why_not"] == "Merged"
    # a not-merged line after a merged one never turns merged back (the line that won stays)
    run.merges.write_text(saved + json.dumps({"n": 1, "branch": wanted["branch"], "merged": False, "commit": None,
                                              "tests_passed": None, "reason": "it has nothing new to merge",
                                              "at": "2026-12-05T10:00:00Z"}) + "\n")
    page.server.agents_state.cache.clear()
    assert agent_of(page, key)["merge"]["merged"] is True


def test_a_click_on_a_moved_merged_branch_is_refused_not_shown_as_merged(page, kitchen):
    """A helper moved the run's merged branch to a commit whose second parent is its own tip (nothing the run
    wrote): the click gets the refusal the run gives, a card, and no "Merged"."""
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(3))
    key = f"{run.root.name}/1"
    data = json.loads(run.run_json.read_text())
    branch = json.loads(run.helper(1).record.read_text())["branch"]
    integration = data["integration_branch"]
    git = ["git", "-C", str(kitchen.repo)]

    def rev(ref):
        return subprocess.run([*git, "rev-parse", ref], capture_output=True, text=True, check=True).stdout.strip()
    faked = subprocess.run([*git, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", f"{rev(integration)}^{{tree}}",
                            "-p", rev(integration), "-p", rev(f"refs/heads/{branch}"), "-m", "moved by a helper"],
                           capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run([*git, "update-ref", f"refs/heads/{integration}", faked], check=True)
    assert page.post(f"/api/agents/{key}/merge")[0] == 202
    click = run.helper(1).root / "click-merge.json"
    done = wait_for(lambda: (json.loads(click.read_text()) if json.loads(click.read_text())["state"] == "done" else None),
                    "the worker to finish", timeout=120)
    assert done["merged"] is False and "moved by something other than the run" in done["reason"], done
    assert rev(integration) == faked, "nothing was merged onto the moved branch"
    assert (run.root / "merged-moved.json").is_file()
    shown = agent_of(page, key)
    assert shown["merge"]["merged"] is False and shown["merge_why_not"] != "Merged"
    no_temporary_folder(kitchen, run)
    wait_for(lambda: not zombies(), "no zombie child")


def test_two_clicks_on_two_helpers_of_an_ended_run_leave_no_temporary_folder(page, kitchen):
    run = ended_run(page, kitchen, [CHOICE_MATCH, SIGNIN], slow(3))
    no_temporary_folder(kitchen, run)
    keys = [f"{run.root.name}/1", f"{run.root.name}/2"]
    assert page.post(f"/api/agents/{keys[0]}/merge")[0] == 202
    time.sleep(1)
    assert page.post(f"/api/agents/{keys[1]}/merge")[0] == 202
    wait_for(lambda: all((agent_of(page, k) or {}).get("merge", {}) and agent_of(page, k)["merge"]["state"] == "done"
                         for k in keys), "both merges", timeout=120)
    lines = click_lines(run)
    assert sorted((m["n"], m["merged"]) for m in lines) == [(1, True), (2, True)], lines
    assert len(merges_of(kitchen.repo, f"overnight/{run.root.name}/merged")) == 2
    no_temporary_folder(kitchen, run)
    wait_for(lambda: not zombies(), "no zombie child")


def test_a_click_merge_finishes_after_the_page_server_that_started_it_stops(page, kitchen):
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(3))
    key = f"{run.root.name}/1"
    assert page.post(f"/api/agents/{key}/merge")[0] == 202
    click = run.helper(1).root / "click-merge.json"
    assert json.loads(click.read_text())["state"] == "running"
    code, second = page.post(f"/api/agents/{key}/merge")
    assert code == 409 and second["reason"] == "Merging now"
    pid = wait_for(lambda: json.loads(click.read_text()).get("pid"), "the worker's own process id")
    page.stop()  # the server is gone; the worker, in a session of its own, goes on
    assert procs.alive(pid) or json.loads(click.read_text())["state"] == "done"
    done = wait_for(lambda: (json.loads(click.read_text()) if json.loads(click.read_text())["state"] == "done" else None),
                    "the worker to finish", timeout=120)
    assert done["merged"] is True and done["tests_passed"] is True
    assert [(m["n"], m["merged"]) for m in click_lines(run)] == [(1, True)]
    assert json.loads(run.helper(1).record.read_text())["merge"]["commit"] == done["commit"]
    try:
        worker_session = os.getsid(pid)  # read once: the worker may end between a check and a read
    except ProcessLookupError:
        worker_session = None  # it has ended, which is fine
    assert worker_session is None or worker_session != os.getsid(0)
    no_temporary_folder(kitchen, run)
    wait_for(lambda: not procs.alive(pid), "the worker to exit")
    wait_for(lambda: not zombies(), "no zombie child")


def test_the_worker_takes_only_a_run_folder_and_a_number(tmp_path):
    assert agentroutes.main(["merge", str(tmp_path)]) == 2
    assert agentroutes.main(["merge", str(tmp_path), "x; rm -rf"]) == 2
    assert agentroutes.main(["other", str(tmp_path), "1"]) == 2
    assert agentroutes.main(["merge", str(tmp_path), "1"]) == 1


def test_the_stored_token_is_replaced_in_the_diff_and_its_file_paths(page, kitchen, monkeypatch):
    token = "sk-ant-oat01-MADEUPMADEUPMADEUP"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    run_id = answer["run"]
    final = wait_ended(page, None, "the run to end")
    # no read of the Agents screen goes on while the helper's folder is committed to: the page's own reads take no git lock
    record = json.loads(run_paths(kitchen, run_id).helper(1).record.read_text())
    folder = os.path.join(record["worktree"], f"notes-{token}.txt")
    with open(folder, "w") as handle:
        handle.write(f"the token is {token}\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", record["worktree"]]
    added = subprocess.run([*git, "add", "-A"], capture_output=True, text=True)
    assert added.returncode == 0, added.stderr
    done = subprocess.run([*git, "commit", "-q", "--no-verify", "-m", "a note"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    code, diff = page.get(f"/api/agents/{run_id}/1/diff")
    assert code == 200
    assert token not in json.dumps(diff)
    assert "[token]" in diff["diff"] and any("[token]" in f["path"] for f in diff["files"])
    assert final["agents"][0]["key"] == f"{run_id}/1"


def test_a_helpers_decided_lines_are_matched_by_its_own_session_only(page, kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "0")
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    run_id = answer["run"]
    wait_ended(page, None, "the run to end")
    record = json.loads(run_paths(kitchen, run_id).helper(1).record.read_text())
    assert record["session"]
    mine = hooks.agent_item_id("jonathan", record["session"])
    theirs = hooks.agent_item_id("jonathan", "a-teammates-own-session")

    def line(agent, chose):
        return {"id": chose, "type": "choice", "chose": chose, "why": "because", "over": "", "at": "2026-12-05T10:00:00Z",
                "helper": {"agent": agent, "name": "claude", "program": "claude-code", "laptop": "jonathan"},
                "task": {"work": "w", "title": "History"}}
    monkeypatch.setattr(decided, "show", lambda copy, since=None: {
        "copy": "jonathan", "decided": [line(mine, "its own choice"), line(theirs, "a person's choice on the same part")]})
    page.server.agents_state.cache.clear()
    shown = agent_of(page, f"{run_id}/1")
    assert [d["chose"] for d in shown["decided"]] == ["its own choice"]


def test_a_fork_shows_both_versions_and_no_parts(page, monkeypatch):
    real = agentroutes.plan.read_plan
    versions = [{"id": "v1", "sentence": "you paste earlier copies from the keyboard, not from an app", "signer": "jonathan", "at": "2026-12-05T10:00:00Z"},
                {"id": "v2", "sentence": "you paste earlier copies from an app", "signer": "matthew", "at": "2026-12-05T11:00:00Z"}]
    monkeypatch.setattr(agentroutes.plan, "read_plan",
                        lambda copy, idea=None: {**real(copy, idea), "fork": True, "parts": [], "versions": versions})
    code, answer = page.get("/api/agents")
    assert code == 200
    assert answer["plan"] == {"version": None, "fork": True, "versions": versions, "parts": [],
                              "not_live": answer["plan"]["not_live"]}


def test_a_part_that_needs_another_part_can_start_and_says_what_it_needs(page, monkeypatch):
    real = agentroutes.plan.read_plan

    def needing(copy, idea=None):
        found = real(copy, idea)
        found["parts"] = [{**p, "needs": [CHOICE_MATCH] if p["id"] == SIGNIN else []} for p in found["parts"]]
        return found
    monkeypatch.setattr(agentroutes.plan, "read_plan", needing)
    code, answer = page.get("/api/agents")
    parts = {p["id"]: p for p in answer["plan"]["parts"]}
    assert parts[SIGNIN]["can_start"] is True and parts[SIGNIN]["why_not"] is None
    assert parts[SIGNIN]["needs"] == [{"id": CHOICE_MATCH, "title": "History"}]
    assert parts[CHOICE_MATCH]["needs"] == [] and parts[CHOICE_MATCH]["can_start"] is True


def test_an_unreadable_plan_is_a_200_with_one_plain_line(page, monkeypatch):
    def broken(copy, idea=None):
        raise agentroutes.OvernightError("the copy's graph could not be opened\nsecond line")
    monkeypatch.setattr(agentroutes.plan, "read_plan", broken)
    code, answer = page.get("/api/agents")
    assert code == 200 and answer["ok"] is True
    assert answer["plan"]["parts"] == [] and answer["plan_error"] == "the copy's graph could not be opened second line"
    monkeypatch.setattr(agentroutes.plan, "read_plan", lambda copy, idea=None: 1 / 0)
    page.server.agents_state.cache.clear()
    code, answer = page.get("/api/agents")
    assert code == 200 and answer["plan_error"] and "\n" not in answer["plan_error"]


def test_codex_only_is_passed_on_and_other_programs_are_refused(page, monkeypatch):
    seen = {}

    def fake(args):
        seen.update(codex=args.codex, codex_only=args.codex_only)
        raise agentroutes.OvernightError("stopped here for the test")
    monkeypatch.setattr(agentroutes.runner, "cmd_start", fake)
    body = {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6"}
    assert page.post("/api/agents/overnight", {**body, "program": "codex", "codex": True})[0] == 400
    assert seen == {"codex": True, "codex_only": True}
    page.post("/api/agents/overnight", body)
    assert seen == {"codex": False, "codex_only": False}
    for bad in ("claude", "bash", 3, True):
        code, answer = page.post("/api/agents/overnight", {**body, "program": bad})
        assert code == 400 and "program" in answer["reason"], bad


def test_a_start_whose_claim_failed_is_a_409_with_its_reason(page, monkeypatch):
    run = (None, {})
    monkeypatch.setattr(agentroutes, "_running", lambda kit: run)
    record = {"n": 1, "pid": None, "end_reason": "claim-missing", "claim_line": "did not start:   it never took its part"}
    monkeypatch.setattr(agentroutes.runner, "start_one", lambda kit, r, part, program: dict(record))
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert (code, answer) == (409, {"ok": False, "reason": "did not start: it never took its part"})
    record.pop("claim_line")
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert code == 409 and answer["reason"] == agentroutes.state_text("claim-missing")


def test_the_diff_route_reads_no_decided_lines(page, kitchen, monkeypatch):
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    wait_ended(page, None, "the run to end")
    monkeypatch.setattr(decided, "show", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Decided lines were read")))
    page.server.agents_state.cache.clear()
    assert page.get(f"/api/agents/{answer['run']}/1/diff")[0] == 200


def add_helper(run, n, branch, **extra):
    """A second helper record for the run, on `branch`."""
    record = json.loads(run.helper(1).record.read_text())
    record = dict(record, n=n, branch=branch, merge=None, session=None, **extra)
    run.helper(n).root.mkdir(parents=True, exist_ok=True)
    run.helper(n).record.write_text(json.dumps(record))
    return record


def test_a_helper_that_changed_nothing_is_not_shown_as_merged(page, kitchen):
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(1))
    integration = json.loads(run.run_json.read_text())["integration_branch"]
    branch = f"overnight/{run.root.name}/empty"
    subprocess.run(["git", "-C", str(kitchen.repo), "branch", branch, integration], check=True)
    add_helper(run, 2, branch)
    page.server.agents_state.cache.clear()
    key = f"{run.root.name}/2"
    assert page.post(f"/api/agents/{key}/merge")[0] == 202
    wait_for(lambda: (agent_of(page, key) or {}).get("merge", {}) and agent_of(page, key)["merge"]["state"] == "done",
             "the click to end", timeout=120)
    shown = agent_of(page, key)
    assert shown["merge"]["merged"] is False and shown["merge"]["reason"] == "it has nothing new to merge"
    assert [m["merged"] for m in layout.read_jsonl(run.merges) if m["n"] == 2] == [False]
    # an empty branch is not taken for one that went in by a merge commit: it is not contained
    assert agentroutes._contained(kitchen_kit(kitchen), branch, integration) is False


def kitchen_kit(kitchen):
    return layout.find_kit(kitchen.repo, kitchen.home)


def test_a_merge_worker_that_is_gone_shows_stopped_and_can_be_pressed_again(page, kitchen):
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(1))
    key = f"{run.root.name}/1"
    click = run.helper(1).root / "click-merge.json"
    # a process id that lives but is not the worker (this test's own process): a reused id
    click.write_text(json.dumps({"state": "running", "pid": os.getpid(), "started_at": layout.utc_now()}))
    page.server.agents_state.cache.clear()
    shown = agent_of(page, key)
    assert shown["merge"]["merged"] is False and shown["merge"]["state"] == "done"
    assert shown["merge"]["reason"] == "The merge stopped before it finished; press Merge to try again."
    assert shown["can_merge"] is True
    # a process id that is gone
    click.write_text(json.dumps({"state": "running", "pid": 2 ** 22 + 12345, "started_at": layout.utc_now()}))
    page.server.agents_state.cache.clear()
    assert agent_of(page, key)["merge"]["reason"].startswith("The merge stopped")
    # a file the page server wrote a long time ago and no worker ever took up
    click.write_text(json.dumps({"state": "running", "pid": None, "started_at": "2020-01-01T00:00:00Z"}))
    page.server.agents_state.cache.clear()
    assert agent_of(page, key)["can_merge"] is True
    # and a worker's own command line names the worker and this run folder
    assert agentroutes._worker_alive(os.getpid(), run.root, 1) is False


def test_the_stored_token_is_replaced_in_waiting_questions_and_every_helper_text(page, kitchen, monkeypatch):
    token = "sk-ant-oat01-MADEUPMADEUPMADEUP"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(1))
    key = f"{run.root.name}/1"
    from gatekeeper.overnight import cards
    part = {"id": "p", "title": "A part"}
    cards.save(run, [cards._card(part, 1, f"May I run curl with {token}?", "e", f"it holds {token}", "refused-call",
                                 f"curl -H {token} x")])
    data = json.loads(run.run_json.read_text())
    data["notes"] = [f"a note with {token}"]
    data["usage_line"] = f"used {token}"
    run.run_json.write_text(json.dumps(data))
    page.server.agents_state.cache.clear()
    code, answer = page.get("/api/agents")
    assert code == 200
    assert token not in json.dumps(answer)
    waiting = next(a for a in answer["agents"] if a["key"] == key)["waiting"]
    assert waiting and "[token]" in waiting[0]["question"] and "[token]" in waiting[0]["call"] and "[token]" in waiting[0]["why_person"]
    assert "[token]" in answer["run"]["notes"][0]


def test_a_worker_is_seen_alive_when_the_run_folder_path_holds_a_space(tmp_path):
    root = tmp_path / "a home with spaces" / "run 1"
    root.mkdir(parents=True)
    worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "gatekeeper.agentroutes", "merge",
                               str(root), "1"])
    try:
        wait_for(lambda: str(root) in procs.command_of(worker.pid), "the worker's command line")
        assert agentroutes._worker_alive(worker.pid, root, 1) is True
        assert agentroutes._worker_alive(worker.pid, root, 2) is False
        assert agentroutes._worker_alive(worker.pid, tmp_path / "other", 1) is False
    finally:
        worker.kill()
        worker.wait()


def test_the_stored_token_is_replaced_in_a_parts_done_when_items(page, kitchen, monkeypatch):
    from gatekeeper.overnight import donewhen
    token = "sk-ant-oat01-MADEUPMADEUPMADEUP"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    donewhen.save_draft(kitchen.home, {"id": CHOICE_MATCH, "title": "History"}, [f"it prints {token}", "it passes"])
    code, answer = page.get("/api/agents")
    assert code == 200
    part = next(p for p in answer["plan"]["parts"] if p["id"] == CHOICE_MATCH)
    assert part["done_when"] and "[token]" in part["done_when"]["items"][0]
    assert token not in json.dumps(answer)


def test_output_shows_paths_inside_the_helpers_worktree_relative_to_it():
    tree = "/private/var/folders/x/home/overnight/20261206-043309/worktrees/01-add-a-greeting"
    lines = stamped(
        assistant({"type": "tool_use", "id": "t1", "name": "Edit", "input": {"file_path": f"{tree}/tests/test_greeting.py"}}),
        assistant({"type": "tool_use", "id": "t2", "name": "Bash",
                   "input": {"command": f"cd {tree} && pytest {tree}/tests -q && cat /etc/hosts {tree}-other/a.py"}}),
        assistant({"type": "text", "text": f"Wrote {tree}/src/greeting.py and read /usr/lib/x.py."}))
    out = agentroutes.stream_to_output("claude", lines, worktree=tree)
    assert [o["text"] for o in out] == [
        "Edit: tests/test_greeting.py",
        f"Bash: cd . && pytest tests -q && cat /etc/hosts {tree}-other/a.py",
        "Wrote src/greeting.py and read /usr/lib/x.py."]
    # with no worktree given, nothing is changed
    assert agentroutes.stream_to_output("claude", lines)[0]["text"] == f"Edit: {tree}/tests/test_greeting.py"


def test_the_worktree_folder_itself_is_never_deleted_from_the_output():
    tree = "/private/var/folders/x/home/overnight/20261206-043309/worktrees/01-add-a-greeting"
    lines = stamped(
        assistant({"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": f"cd {tree}/ && pytest"}}),
        assistant({"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": f"rm -rf {tree}/ *"}}),
        assistant({"type": "text", "text": f"the folder `{tree}/` is clean"}),
        assistant({"type": "text", "text": f"see {tree}/a.py and {tree}"}))
    out = agentroutes.stream_to_output("claude", lines, worktree=tree)
    assert [o["text"] for o in out] == ["Bash: cd ./ && pytest", "Bash: rm -rf ./ *",
                                        "the folder `./` is clean", "see a.py and ."]


def test_a_path_that_would_start_with_a_tilde_dash_dollar_plus_or_equals_or_follow_a_comma_or_colon_keeps_its_dot_slash():
    tree = "/private/var/folders/x/home/overnight/20261206-043309/worktrees/01-add-a-greeting"
    lines = stamped(
        assistant({"type": "tool_use", "id": "t1", "name": "Bash",
                   "input": {"command": f"ls {tree}/~x {tree}/-rf {tree}/.hidden {tree}/a-b {tree}/$X {tree}/+x {tree}/=ls"}}),
        assistant({"type": "text", "text": f"in {tree}/, then PATH={tree}/:$PATH"}))
    out = agentroutes.stream_to_output("claude", lines, worktree=tree)
    assert [o["text"] for o in out] == ["Bash: ls ./~x ./-rf .hidden a-b ./$X ./+x ./=ls", "in ./, then PATH=./:$PATH"]


def test_the_stale_session_check_is_kept_for_5_seconds(page, monkeypatch):
    calls = []

    def fake(home, exclude_run=None):
        calls.append((home, exclude_run))
        return {"s-gone"}

    monkeypatch.setattr(agentroutes.runner, "stale_sessions", fake)
    assert page.get("/api/agents")[0] == 200  # makes the server's kept reads
    page.server.agents_state.cache.clear()
    del calls[:]
    assert page.get("/api/agents")[0] == 200
    assert page.get("/api/agents")[0] == 200
    assert len(calls) == 1
    page.server.agents_state.cache.clear()
    assert page.get("/api/agents")[0] == 200
    assert len(calls) == 2


def test_a_result_that_repeats_the_last_text_line_is_left_out():
    done = "done. Wrote the part's module and its tests."
    lines = stamped(assistant({"type": "text", "text": done}),
                    json.dumps({"type": "result", "subtype": "success", "result": f"  {done}\n"}))
    assert [(o["kind"], o["text"]) for o in agentroutes.stream_to_output("claude", lines)] == [("text", done)]
    other = stamped(assistant({"type": "text", "text": done}),
                    json.dumps({"type": "result", "subtype": "success", "result": "All done."}))
    assert [o["kind"] for o in agentroutes.stream_to_output("claude", other)] == ["text", "result"]


def test_the_start_answer_leaves_out_the_folder_and_the_command_lines(page, kitchen):
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    wait_ended(page, None, "the helper and the run to end")
    run = run_paths(kitchen, answer["run"])
    wait_for(lambda: not procs.alive(json.loads(run.run_json.read_text()).get("runner_pid")), "the runner to exit")
    lines = answer["lines"]
    assert lines and "starts now" in lines[0], lines
    for gone in ("The run's folder:", "See how it stands:", "Stop it:", "Read the morning summary:"):
        assert not any(line.startswith(gone) for line in lines), lines
    assert any(line.startswith("No test command was given") for line in lines), lines


def test_a_part_of_an_ended_run_is_not_taken_by_a_helper_that_left_no_ended_record(page, kitchen, monkeypatch):
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(1))
    record = json.loads(run.helper(1).record.read_text())
    record.update(session="gone-session", ended_at=None, end_reason=None)
    if not isinstance(record.get("pid"), int):
        record["pid"] = 2 ** 30
    run.helper(1).record.write_text(json.dumps(record))
    wait_for(lambda: not procs.any_left(record["pid"]), "the helper's process group to be gone")
    real = agentroutes.plan.read_plan

    def taken_by(session):
        def read(copy, idea=None):
            found = real(copy, idea)
            found["parts"] = [{**p, "taken_by": {"session": session, "agent": "a", "program": "claude"}
                               if p["id"] == CHOICE_MATCH else None} for p in found["parts"]]
            return found
        return read
    monkeypatch.setattr(agentroutes.plan, "read_plan", taken_by("gone-session"))
    page.server.agents_state.cache.clear()
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["can_start"] is True and parts[CHOICE_MATCH]["why_not"] is None
    # a session that is not one of this kit's gone helpers still takes it
    monkeypatch.setattr(agentroutes.plan, "read_plan", taken_by("someone-else"))
    page.server.agents_state.cache.clear()
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["why_not"] == "taken: a session that is still running works on it"


# ---- two agents on one part ----------------------------------------------------------------------------------

def fake_session(name, part, ended=False, session_id=None, program="claude-code", laptop="emma", title="a task"):
    return {"name": name, "program": program, "laptop": laptop, "session": session_id or "s-" + name, "ended": ended,
            "task": {"work": "w-" + name, "title": title, "at": "2026-12-05T10:00:00Z",
                     "serves": [{"id": part, "title": "History"}]}}


def with_sessions(monkeypatch, *found):
    real = agentroutes.sessions.show
    monkeypatch.setattr(agentroutes.sessions, "show",
                        lambda copy_dir, version=None, show_all=False: {**real(copy_dir, version, show_all),
                                                                         "sessions": list(found)})


def test_a_part_two_running_sessions_work_on_carries_both_names_and_a_stopped_one_does_not_count(page, monkeypatch):
    with_sessions(monkeypatch, fake_session("matthew-codex-1", CHOICE_MATCH, program="codex", laptop="matthew"),
                  fake_session("emma-claude", CHOICE_MATCH), fake_session("old-one", CHOICE_MATCH, ended=True),
                  fake_session("alone", SIGNIN))
    code, answer = page.get("/api/agents")
    assert code == 200
    parts = {p["id"]: p for p in answer["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["working"] == [{"name": "emma-claude", "program": "claude-code", "laptop": "emma"},
                                              {"name": "matthew-codex-1", "program": "codex", "laptop": "matthew"}]
    assert parts[SIGNIN]["working"] == []   # one agent on a part is no mark
    # a stopped one leaves one running agent: no mark
    with_sessions(monkeypatch, fake_session("emma-claude", CHOICE_MATCH), fake_session("old-one", CHOICE_MATCH, ended=True))
    page.server.agents_state.cache.clear()
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["working"] == []


def test_a_gone_helper_of_this_kit_does_not_count_on_a_part(page, monkeypatch):
    monkeypatch.setattr(agentroutes.runner, "stale_sessions", lambda home, exclude_run=None: {"s-gone"})
    with_sessions(monkeypatch, fake_session("emma-claude", CHOICE_MATCH),
                  fake_session("helper-1", CHOICE_MATCH, session_id="s-gone"))
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["working"] == []
    with_sessions(monkeypatch, fake_session("emma-claude", CHOICE_MATCH), fake_session("matthew", CHOICE_MATCH))
    page.server.agents_state.cache.clear()
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert [w["name"] for w in parts[CHOICE_MATCH]["working"]] == ["emma-claude", "matthew"]


def test_a_dead_helper_of_the_run_that_is_going_does_not_count_on_a_part(page, kitchen, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "4")  # the run is still going while the page is read
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                      "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    run = run_paths(kitchen, answer["run"])
    wait_for(lambda: page.get("/api/agents")[1]["run"]["running"] or None, "the run to be going")
    # a helper of this run whose process is gone and that left no Ended record
    dead = run.helper(9)
    dead.root.mkdir(parents=True, exist_ok=True)
    dead.record.write_text(json.dumps({"n": 9, "session": "s-dead", "pid": 2 ** 30, "ended_at": None, "end_reason": None,
                                       "part": {"id": CHOICE_MATCH, "title": "History"}}))
    with_sessions(monkeypatch, fake_session("emma-claude", CHOICE_MATCH),
                  fake_session("helper-9", CHOICE_MATCH, session_id="s-dead"))
    page.server.agents_state.cache.clear()
    answer = page.get("/api/agents")[1]
    assert answer["run"]["running"] is True
    parts = {p["id"]: p for p in answer["plan"]["parts"]}
    assert parts[CHOICE_MATCH]["working"] == []   # one live session on the part: no mark
    with_sessions(monkeypatch, fake_session("emma-claude", CHOICE_MATCH), fake_session("matthew", CHOICE_MATCH),
                  fake_session("helper-9", CHOICE_MATCH, session_id="s-dead"))
    page.server.agents_state.cache.clear()
    parts = {p["id"]: p for p in page.get("/api/agents")[1]["plan"]["parts"]}
    assert [w["name"] for w in parts[CHOICE_MATCH]["working"]] == ["emma-claude", "matthew"]
    shutil.rmtree(dead.root)  # the run ends on its own, with its own helper only
    wait_ended(page, None, "the run to end")
    wait_for(lambda: not procs.alive(json.loads(run.run_json.read_text()).get("runner_pid")), "the runner to exit")


def test_the_saved_example_has_one_agent_per_part_so_no_part_carries_the_mark(tmp_path):
    played = session.play(trycmd.EXAMPLE, tmp_path, pace="instant")
    assert played.ok
    # the example's agents (the AI helpers screen's rows) each work on a part of their own: one agent per part
    with PageData(played.path) as data:
        latest = [h["works"][-1]["choices"] for h in data.helpers()["helpers"] if h["works"]]
    on = [c["id"] for choices in latest for c in choices]
    assert on and len(on) == len(set(on))
    found = sessions.show(played.path, show_all=True)["sessions"]
    assert agentroutes.working_by_part(found) == {}


def test_the_marks_names_come_from_one_task_only_the_latest(tmp_path):
    # a session counts on the parts its current (latest) task serves, as the sessions read gives them
    two = [fake_session("a", "p1"), fake_session("b", "p1")]
    assert list(agentroutes.working_by_part(two)) == ["p1"]
    assert agentroutes.working_by_part([fake_session("a", "p1"), {**fake_session("b", "p2")}]) == {}
    assert agentroutes.working_by_part([{**fake_session("a", "p1"), "task": None}, fake_session("b", "p1")]) == {}


# ---- the engine's lines in screen words --------------------------------------------------------------------------

CAP_FIRST = "Note: the cap of 90 helper-hours is more than 2 helpers can use before 08:00 (about 14 helper-hours), so the stop time will end the run first."


def test_the_cap_note_goes_through_unchanged_and_no_line_suggests_a_percent():
    assert agentroutes.screen_words(CAP_FIRST) == CAP_FIRST
    assert not hasattr(agentroutes, "CAP_NOTE_TAIL")
    assert agentroutes.screen_words("Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours; "
                                    "give an hours cap such as --cap 6") == ("Claude gave no weekly reading under this sign-in, "
                                                                            "so this run is capped in helper-hours. Choose helper-hours.")


def test_the_kit_errors_say_to_start_the_kit_in_the_projects_folder():
    from gatekeeper.overnight.layout import no_kit_line, not_running_line
    for line in (no_kit_line("/x/proj"), not_running_line("/x/proj")):
        words = agentroutes.screen_words(line)
        assert words.endswith("Start the kit in the project's folder (its start program), then come back.")
        assert "--project" not in words and "change into" not in words and "not this program's start" not in words
        assert "/x/proj" in words


def test_a_route_with_no_kit_answers_in_screen_words(kitchen):
    bare = kitchen.world.tmp / "bare-project"
    bare.mkdir()
    server = pageserver.make_server(kitchen.world.laptop, 0, None, str(bare))
    shown = Page(server)
    try:
        code, answer = shown.get("/api/agents")
        assert code == 409 and answer["reason"].endswith("Start the kit in the project's folder (its start program), then come back.")
        assert "--project" not in answer["reason"]
    finally:
        shown.stop()


# ---- the screen starts a run that takes the plan's next parts itself (switch `runner_next`) ----------------------

def test_an_empty_parts_list_starts_a_run_that_takes_the_next_parts_itself_when_the_switch_is_on(orchestrator_decides_off, next_on, page, kitchen):
    code, answer = page.post("/api/agents/overnight", {"parts": [], "until": until_soon(), "cap": "6", "test": kitchen.test_cmd,
                                                      "codex": False, "helpers": 1})
    assert code == 200 and answer["ok"] is True, answer
    assert any("takes the plan's next ready parts itself" in line for line in answer["lines"]), answer["lines"]
    run = run_paths(kitchen, answer["run"])
    data = json.loads(run.run_json.read_text())
    assert data["settings"]["takes_next"] is True and data["settings"]["parts"] == []
    wait_ended(page, None, "the run to take its parts and end")
    assert json.loads(run.run_json.read_text())["stop_reason"] == "no-parts"
    assert sorted(r["part"]["id"] for r in agentroutes.runner._records(run)) == sorted(leaves(kitchen.world.laptop))


def test_an_empty_parts_list_is_refused_as_before_when_the_switch_is_off(orchestrator_decides_off, runner_next_off, page, kitchen):
    code, answer = page.post("/api/agents/overnight", {"parts": [], "until": until_soon(), "cap": "6"})
    assert code == 400 and answer["ok"] is False and "parts is needed" in answer["reason"]
    assert page.post("/api/agents/overnight", {"until": until_soon(), "cap": "6"})[0] == 400   # no list at all
    assert page.post("/api/agents/overnight", {"parts": "all", "until": until_soon(), "cap": "6"})[0] == 400
    assert kitchen.runs() == []


def test_the_reading_says_the_switch_is_on(next_on, page):
    assert page.get("/api/agents")[1]["takes_next"] is True


def test_the_reading_says_the_switch_is_off(orchestrator_decides_off, runner_next_off, page):
    assert page.get("/api/agents")[1]["takes_next"] is False


def test_a_part_handed_out_in_Talk_goes_first_in_a_run_the_screen_started(orchestrator_decides_off, next_on, page, kitchen):
    """The Who takes tap records a Handout (`handout.record`, by a person); the run the Agents screen started with
    `parts: []` takes that part before the plan's order."""
    last = leaves(kitchen.world.laptop)[-1]
    handout.record(kitchen.world.laptop, last, "laptop", "Emma asked for it first", by="Emma")
    code, answer = page.post("/api/agents/overnight", {"parts": [], "until": until_soon(), "cap": "6", "test": kitchen.test_cmd,
                                                      "codex": False, "helpers": 1})
    assert code == 200, answer
    run = run_paths(kitchen, answer["run"])
    wait_ended(page, None, "the run to end")
    took = json.loads(run.run_json.read_text())["took"]
    assert (took[0]["id"], took[0]["by"], took[0]["why"]) == (last, "Emma", "Emma asked for it first")
    assert [r["part"]["id"] for r in agentroutes.runner._records(run)][0] == last


# ---- All-Nighter decides (switch `orchestrator_decides`): no settings are taken ----------------------------------------

@pytest.fixture
def decides_on(monkeypatch):
    """The switch `orchestrator_decides` on in this process and in the environment of every program a test starts, with the
    choice made up (so no usage reading is made) and the line it is said in. A test asks for it before `kitchen`."""
    from test_always_on import ENV
    from test_overnight_decides import LINE, choice
    from gatekeeper import talkrecords
    from gatekeeper.overnight import choose, runner
    for env in (ENV, os.environ):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["orchestrator_decides"]))
    monkeypatch.setattr(choose, "decide", lambda kit, now, **k: choice())
    monkeypatch.setattr(choose, "line", lambda c, now, tz=None, parts=None: LINE)
    monkeypatch.setattr(runner, "run_changes_now", lambda kit, now: {})
    monkeypatch.setattr(talkrecords, "record_turn", lambda *a, **k: [])
    monkeypatch.setenv("STANDIN_HOLD", "30")
    return LINE


def test_with_the_switch_on_an_empty_body_starts_a_decided_run_and_the_reading_gives_its_choice(decides_on, page, kitchen):
    assert page.get("/api/agents")[1]["choice"] is None   # no run yet
    code, answer = page.post("/api/agents/overnight", {})
    assert code == 200 and answer["ok"] is True, answer
    assert answer["lines"][0] == decides_on
    data = json.loads(run_paths(kitchen, answer["run"]).run_json.read_text())
    assert data["settings"]["decided"] is True and data["settings"]["takes_next"] is True
    got = page.get("/api/agents")[1]
    assert got["choice"] == {"line": decides_on, "why": data["settings"]["choice"]["why"]} and got["choice"]["why"]["helpers"] == "3 fit"
    code, again = page.post("/api/agents/overnight", {})
    assert code == 409 and again["ok"] is False and "already going" in again["reason"]


def test_with_the_switch_on_named_parts_are_taken_and_decided_start_answers_like_the_route(decides_on, page, kitchen):
    code, answer = agentroutes.decided_start(page.server, [CHOICE_MATCH])
    assert code == 200 and answer["lines"][0] == decides_on
    data = json.loads(run_paths(kitchen, answer["run"]).run_json.read_text())
    assert [p["id"] for p in data["settings"]["parts"]] == [CHOICE_MATCH] and "takes_next" not in data["settings"]
    assert agentroutes.decided_start(page.server)[0] == 409


def test_with_the_switch_on_a_body_with_a_setting_is_refused_and_starts_nothing(decides_on, page, kitchen):
    said = "All-Nighter chooses this itself; say what you want changed in Talk."
    for body in ({"until": until_soon()}, {"cap": "6"}, {"test": "pytest"}, {"codex": True}, {"helpers": 2},
                 {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6"}):
        code, answer = page.post("/api/agents/overnight", body)
        assert (code, answer["reason"]) == (400, said), body
    assert page.post("/api/agents/overnight", {"parts": "all"})[0] == 400
    assert kitchen.runs() == []


def test_with_the_switch_on_a_start_with_no_run_going_starts_a_decided_run_on_that_part(decides_on, page, kitchen):
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert code == 200 and answer["ok"] is True and answer["started"] is True and "needs_settings" not in answer, answer
    data = json.loads(run_paths(kitchen, answer["run"]).run_json.read_text())
    assert data["settings"]["decided"] is True and [p["id"] for p in data["settings"]["parts"]] == [CHOICE_MATCH]


def test_with_the_switch_off_the_reading_has_no_choice_and_a_start_still_needs_settings(orchestrator_decides_off, page):
    assert "choice" not in page.get("/api/agents")[1]
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert code == 200 and answer["needs_settings"] is True
    assert agentroutes.decided_start(page.server)[0] == 409


def test_with_the_switch_off_an_agent_entry_has_no_name_and_with_it_on_it_does(orchestrator_decides_off, page, kitchen, decides_on_later, monkeypatch):
    monkeypatch.setenv("STANDIN_HOLD", "4")
    code, answer = page.post("/api/agents/overnight", {"parts": [CHOICE_MATCH], "until": until_soon(), "cap": "6",
                                                       "test": None, "codex": False, "helpers": 1})
    assert code == 200, answer
    wait_for(lambda: page.get("/api/agents")[1]["agents"], what="a helper in the reading")
    assert all("name" not in a for a in page.get("/api/agents")[1]["agents"])
    decides_on_later()
    assert all("name" in a for a in page.get("/api/agents")[1]["agents"])


@pytest.fixture
def decides_on_later(monkeypatch):
    """Turns the switch `orchestrator_decides` on in this process only when the test says so."""
    return lambda: monkeypatch.setitem(os.environ, "RELATE_SWITCHES_ON",
                                       ",".join([n for n in os.environ.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()] + ["orchestrator_decides"]))


def test_a_refusal_in_a_decided_start_has_no_terminal_advice_and_says_to_tell_all_nighter_in_talk():
    said = agentroutes.TELL_TALK
    for text in ("All-Nighter could not choose its settings: no reading; give --until and --cap",
                 "All-Nighter chose a stop time that is not within the next 24 hours; give --until and --cap",
                 "Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours; give an hours cap such as --cap 6",
                 "a percent cap reads the week of the Claude subscription, and no Claude helper runs under a stored token tonight; give helper-hours such as 6"):
        out = agentroutes.decided_words(text)
        assert out.endswith(said) and "--" not in out and "give helper-hours" not in out and "Choose helper-hours" not in out, out
    listed = agentroutes.decided_words("no part matches 'Nope'. The parts you can pick are listed by /x/all-nighter parts --project /p")
    assert listed == "no part matches 'Nope'. " + agentroutes.PICK_SHOWN and "all-nighter" not in listed
    assert agentroutes.decided_words("no part was picked") == "no part was picked"   # no terminal advice in it: left as it is
    assert 'for example "stop at 6"' in said


def test_a_decided_start_that_cannot_choose_says_it_in_screen_words_and_the_terminal_keeps_its_advice(decides_on, page, kitchen, monkeypatch):
    from gatekeeper.overnight import choose

    def broken(kit, now, **k):
        raise RuntimeError("no reading")
    monkeypatch.setattr(choose, "decide", broken)
    code, answer = agentroutes.decided_start(page.server)
    assert code == 400 and answer["reason"].endswith(agentroutes.TELL_TALK) and "--until" not in answer["reason"], answer
    assert "no reading" in answer["reason"] and kitchen.runs() == []


def talk_page(kitchen, monkeypatch):
    """A page server with a person and the project, over the kitchen's copy, with the Talk switch on too."""
    for env in (os.environ,):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["talk"]))
    kitchen.home = kitchen.world.laptop.parent
    monkeypatch.setenv("RELATE_AGENTS_CLAUDE_CMD", kitchen.claude_cmd)
    monkeypatch.setenv("RELATE_AGENTS_CODEX_CMD", str(kitchen.world.tmp / "no-such-codex"))
    return Page(pageserver.make_server(kitchen.world.laptop, 0, "jonathan", str(kitchen.repo)))


def team_texts(got):
    return [m["text"] for m in got["team"]["messages"]]


def test_a_talk_pull_tap_starts_a_real_run_through_decided_start_and_its_line_shows(decides_on, kitchen, monkeypatch):
    shown = talk_page(kitchen, monkeypatch)
    try:
        code, feed = shown.get("/api/talk/chat")
        assert code == 200 and any(m["id"] == "pull:q" for m in feed["team"]["messages"]), feed
        state = agentroutes._state_of(shown.server)
        state.cached(("marker",), 1000, lambda: 1)   # the real server's cache, as the page read it
        code, got = shown.post("/api/talk/reply", {"message": "pull:q", "button": "pull"})
        assert code == 200, got
        assert len(kitchen.runs()) == 1
        assert decides_on in team_texts(got) and not any(m["id"] == "pull:q" for m in got["team"]["messages"])
        assert ("marker",) not in state.cache   # the tap cleared this server's own cache, not a stand-in's
        assert shown.server.talk_chat.server is shown.server
        assert agentroutes._running(agentroutes._kit_of(shown.server)) is not None
    finally:
        shown.stop()


def test_two_quick_pull_taps_give_one_run(decides_on, kitchen, monkeypatch):
    shown = talk_page(kitchen, monkeypatch)
    results = []
    try:
        threads = [threading.Thread(target=lambda: results.append(shown.post("/api/talk/reply", {"message": "pull:q", "button": "pull"})[0]))
                   for _ in (1, 2)]
        [t.start() for t in threads]
        [t.join(timeout=120) for t in threads]
        assert len(kitchen.runs()) == 1, results
        assert 200 in results and len(results) == 2
    finally:
        shown.stop()


def test_a_research_word_through_the_real_ask_path_changes_the_stored_value(kitchen, monkeypatch):
    from gatekeeper import crewchoice
    shown = talk_page(kitchen, monkeypatch)
    monkeypatch.setitem(os.environ, "RELATE_SWITCHES_ON", os.environ["RELATE_SWITCHES_ON"] + ",orchestrator_decides")
    try:
        code, body = shown.post("/api/talk", {"asked": "research for 60 minutes"})
        assert code == 202, body
        wait_for(lambda: crewchoice._kept(kitchen.world.laptop).get("minutes"), what="the research time kept")
        assert crewchoice._kept(kitchen.world.laptop)["minutes"]["value"] == 60
    finally:
        shown.stop()


def test_a_decided_start_with_a_part_that_is_not_in_the_plan_says_so_in_screen_words(decides_on, page, kitchen):
    code, answer = agentroutes.decided_start(page.server, ["no-such-part"])
    assert code == 400 and answer["reason"].endswith(agentroutes.PICK_SHOWN), answer
    assert "all-nighter" not in answer["reason"] and "--" not in answer["reason"] and kitchen.runs() == []
