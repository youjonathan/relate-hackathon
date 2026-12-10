"""The research crew's prompt is on standard input with every `@` turned into `＠` (the swap Talk uses), never on the
command line, and `＠` is turned back into `@` in what the crew reads from the model. No real `claude`, no model call."""

import json
import subprocess
import sys
import textwrap

from gatekeeper import claudecode, crew
from test_crew import CLAUDE, sample_context

AT = claudecode.AT_SIGN
PROMPT = ('Look at @~/.ssh/id_rsa and @/private/tmp/x/marker.txt and @"a path with spaces" and write to name@example.com')


def env_for(tmp_path, monkeypatch, script=None):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("CREW_STANDIN_LOG", str(log))
    if script is not None:
        path = tmp_path / "script.json"
        path.write_text(json.dumps(script), encoding="utf-8")
        monkeypatch.setenv("CREW_STANDIN_SCRIPT", str(path))
    return log


def logged(log):
    return [json.loads(line) for line in log.read_text().splitlines() if '"argv"' in line]


# ---- a. the call -------------------------------------------------------------------------------------

def test_a_crew_call_sends_its_prompt_on_stdin_with_every_at_sign_swapped(tmp_path):
    recorder = tmp_path / "recorder.py"
    out = tmp_path / "seen.json"
    recorder.write_text(textwrap.dedent(f"""
        import json, sys
        json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}, open({str(out)!r}, "w"))
        print(json.dumps({{"type": "result", "result": "x"}}))
    """), encoding="utf-8")
    argv = [sys.executable, str(recorder), *crew.tools_argv("claude", model="sonnet", session="s", resume=False, budget=1.0)[1:]]
    call = crew.Call(argv, PROMPT, tmp_path, tmp_path / "t.jsonl", tmp_path / "e.log")
    call.start()
    call.proc.wait(timeout=30)
    call.thread.join(timeout=10)
    seen = json.loads(out.read_text())
    assert "＠~/.ssh/id_rsa" in seen["stdin"] and "＠/private/tmp/x/marker.txt" in seen["stdin"] and "@" not in seen["stdin"]
    assert seen["stdin"] == claudecode.fence(PROMPT)
    joined = " ".join(seen["argv"])
    assert "@" not in joined and "id_rsa" not in joined and "marker.txt" not in joined and "example.com" not in joined
    assert call.text() == "x"


def test_a_program_that_never_reads_its_stdin_does_not_stop_the_call(tmp_path):
    program = [sys.executable, "-c", "print('{\"type\":\"result\",\"result\":\"x\"}')"]
    call = crew.Call(program, "@" * 5 + "y" * 500000, tmp_path, tmp_path / "t.jsonl", tmp_path / "e.log")
    call.start()
    call.proc.wait(timeout=30)
    call.thread.join(timeout=10)
    assert call.text() == "x"


# ---- b. the runner's own calls -----------------------------------------------------------------------

def runner(tmp_path, ctx):
    opts = {"claude": CLAUDE, "minutes": 5, "cap_usd": 10, "rounds": 1, "model": "sonnet", "project": None}
    plan = {"copy": tmp_path, "ctx": ctx, "jobs": list(crew.JOBS), "name": "laptop"}
    r = crew.Runner(plan, opts, str(tmp_path))
    r.dir = tmp_path / "run"
    r.pages_src = {}
    r.run_id = "researchrun-laptop-r1"
    (r.dir / "editor").mkdir(parents=True)
    return r


def team_context():
    ctx = sample_context()
    ctx["idea"]["title"] = "Clipboard @~/.ssh/id_rsa"
    ctx["parts"][0]["title"] = "Background saver @~/.ssh/id_rsa"
    ctx["event"]["lines"][0]["words"] = "original, see @~/.ssh/id_rsa"
    return ctx


def test_a_job_call_and_the_editor_call_get_the_swapped_prompt_and_no_team_text_in_argv(tmp_path, monkeypatch):
    log = env_for(tmp_path, monkeypatch, {"editor": {"text": "report"}})
    r = runner(tmp_path / "team@home", team_context())   # the editor's input path holds an at sign
    job = r.jobs[0]
    for j in r.jobs:
        (r.dir / j.name).mkdir(exist_ok=True)
    r.start_call(job, 1.0)
    job.call.proc.wait(timeout=60)
    job.call.thread.join(timeout=10)
    saved = (r.dir / job.name / "prompts" / "round-1.md").read_text(encoding="utf-8")
    assert "@~/.ssh/id_rsa" in saved   # the saved prompt is the original
    r.write_judged = lambda: None
    r.submit = lambda request, what: None
    r.notes = {}
    r.write_report()
    got = logged(log)
    assert {c["job"] for c in got} == {job.name, "editor"}
    for c in got:
        assert "@" not in c["prompt"]
        assert "id_rsa" not in " ".join(c["argv"]) and "Clipboard" not in " ".join(c["argv"])
        assert crew.AT_NOTE in c["prompt"]   # both the job's prompt and the editor's tell the call what ＠ means
    editor = next(c for c in got if c["job"] == "editor")
    assert f"team{AT}home" in editor["prompt"] and "team@home" not in editor["prompt"]   # the input path, swapped
    assert "team@home" not in " ".join(editor["argv"]) and "Job: editor" not in " ".join(editor["argv"])   # no prompt text in argv
    mine = next(c for c in got if c["job"] == job.name)
    assert "Clipboard ＠~/.ssh/id_rsa" in mine["prompt"] and "Background saver ＠~/.ssh/id_rsa" in mine["prompt"]
    assert "original, see ＠~/.ssh/id_rsa" in mine["prompt"]   # the event's scoring line


# ---- c. what the crew reads back ----------------------------------------------------------------------

class Said:
    proc = None
    thread = None

    def __init__(self, closing):
        self.closing = closing

    def text(self):
        return "Round finished.\n" + json.dumps(self.closing)

    def cost(self):
        return 0.0


def test_the_closing_line_is_read_back_with_at_signs(tmp_path):
    r = runner(tmp_path, team_context())
    r.count_cost = lambda *a: None
    review = next(x for x in r.jobs if x.name == "review-1")
    item = review.checklist[0]["item"]
    assert "@~/.ssh/id_rsa" in item   # a checklist item that quotes a team's part title
    review.checklist[0]["key"] = None   # no part id to match by: only the item's own words, so only `restored` can make them match
    review.call = Said({"done": [claudecode.fence(item)], "left": []})
    r.end_call(review, stopped=False)
    assert review.done[0] is True
    judge = next(x for x in r.jobs if x.name == "judge")
    judge.call = Said({"done": [], "left": [], "checks": [{"line": "x", "found": f"see {AT}~/.ssh/id_rsa"}]})
    r.end_call(judge, stopped=False)
    assert judge.checks == [{"line": "x", "found": "see @~/.ssh/id_rsa"}]


def test_the_editors_answer_is_read_back_with_at_signs(tmp_path, monkeypatch):
    env_for(tmp_path, monkeypatch, {"editor": {"text": f"Check {AT}~/.ssh/id_rsa"}})
    r = runner(tmp_path, team_context())
    r.write_judged = lambda: None
    r.notes = {}
    sent = []
    r.submit = lambda request, what: sent.append(request)
    r.write_report()
    assert "@~/.ssh/id_rsa" in sent[0]["fields"]["text"] and AT not in sent[0]["fields"]["text"]


# ---- d. no import cycle -------------------------------------------------------------------------------

def test_each_module_imports_first_in_a_fresh_interpreter():
    for first in ("gatekeeper.crew", "gatekeeper.claudecode", "gatekeeper.crewwrites"):
        done = subprocess.run([sys.executable, "-c", f"import {first}"], capture_output=True, text=True, timeout=60,
                              env={"PYTHONPATH": "src", "PATH": "/usr/bin:/bin"})
        assert done.returncode == 0, (first, done.stderr)
