"""The Agents screen's routes (`gatekeeper.agentroutes`): the stream turned into plain lines, the words and the
merge rule, and the routes through a real page server on port 0 over a world made as `test_overnight_run`'s
`kitchen` makes it (a copy with `up`, a git project with shared hooks, the stand-in `claude`). No model is
called, the Keychain is never read, and every process is stopped by the ids the run folders hold."""
import http.client
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

import pytest

from gatekeeper import agentroutes, pageserver
from gatekeeper.overnight import layout
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_hooks import CHOICE_MATCH, world  # noqa: F401
from test_overnight_run import SIGNIN, kitchen, merges_of, never_the_real_keychain  # noqa: F401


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
    plan = {"versions": [{"id": "v2", "sentence": "volunteers use an app"}],
            "not_live": [{"id": "gone", "title": "Gone"}]}
    assert agentroutes.plan_line({"not_heard": []}, "p", plan) == {"on_current": True, "line": "On the current plan"}
    assert agentroutes.plan_line({"not_heard": ["v2"]}, "p", plan) == {
        "on_current": False, "line": "Still on the old plan: it has not heard “volunteers use an app”"}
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
        self.server.shutdown()
        self.thread.join(timeout=20)
        self.server.server_close()
        self.server.data.close()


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
        for method, path in (("GET", "/api/agents"), ("GET", "/api/agents/20261205-100000/1/diff"),
                             ("POST", "/api/agents/start"), ("POST", "/api/agents/overnight"),
                             ("POST", "/api/agents/20261205-100000/1/merge")):
            code, answer = shown.call(method, path, {} if method == "POST" else None)
            assert (code, answer) == (409, {"ok": False, "reason": agentroutes.NO_PROJECT}), (path, code, answer)
    finally:
        shown.stop()


def test_a_write_needs_the_pages_origin_and_a_bad_body_is_a_400(page):
    code, answer = page.post("/api/agents/start", {"part": "x", "program": "claude"}, origin=False)
    assert code == 403 and answer["ok"] is False
    code, answer = page.post("/api/agents/overnight", {"parts": [], "until": "08:00", "cap": "6"})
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
    started = time.monotonic()
    code, answer = page.get("/api/agents")
    assert code == 200 and answer["ok"] is True
    assert answer["run"] is None and answer["agents"] == []
    assert answer["token_stored"] is False and answer["codex"] is False
    assert answer["project"].endswith("proj")
    plan = answer["plan"]
    assert plan["version"]["id"] and plan["version"]["sentence"] and plan["fork"] is False
    parts = {p["id"]: p for p in plan["parts"]}
    assert parts[CHOICE_MATCH]["title"] == "Shift tables" and parts[CHOICE_MATCH]["can_start"] is True
    assert parts[CHOICE_MATCH]["why_not"] is None and parts[CHOICE_MATCH]["done_when"] is None
    # a second read inside 5 seconds answers from what it kept, and fast
    again = time.monotonic()
    assert page.get("/api/agents")[0] == 200
    assert time.monotonic() - again < 1.0, time.monotonic() - again
    code, answer = page.post("/api/agents/start", {"part": CHOICE_MATCH, "program": "claude"})
    assert code == 409 and answer == {"ok": False, "needs_settings": True,
                                      "reason": "No run is going: give the stop time and the cap first."}
    # a run needs the three settings: a refused one comes back as a plain line
    code, answer = page.post("/api/agents/overnight", {"parts": ["no-such-part"], "until": "08:00", "cap": "6"})
    assert code == 400 and "no-such-part" in answer["reason"]
    assert started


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
    assert answer["part"] == {"id": CHOICE_MATCH, "title": "Shift tables"} and answer["program"] == "claude"
    assert answer["program_name"] == "Claude Code" and answer["merge"] is None
    run = page.get("/api/agents")[1]["run"]
    assert run["id"] == run_id and run["running"] is True and run["cap_text"] == "6h" and run["helpers"] == 1
    assert run["test"] is None and run["ended_line"] is None and run["parts"][0]["id"] == CHOICE_MATCH

    # one more helper by a click, in the run that is going
    code, one = page.post("/api/agents/start", {"part": SIGNIN, "program": "claude"})
    assert code == 200 and one["ok"] is True, one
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
    assert [f["path"] for f in diff["files"]] == ["shift-tables.txt"] and diff["files"][0]["added"] == 1
    assert "+work on Shift tables" in diff["diff"]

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
    # the temporary working folder of the merge is gone again
    assert not (layout.run_root(kitchen.home, run_id) / "worktrees" / "merged").exists()
    # a merged branch's diff is what the merge brought in
    code, diff = page.get(f"/api/agents/{key}/diff")
    assert code == 200 and "+work on Shift tables" in diff["diff"]
    # nothing this server started stays a zombie
    wait_for(lambda: not zombies(), "no zombie child")
