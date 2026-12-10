"""The parts that run on each machine in the real-session test (tools/real-session): `helper.py`,
the stand-in for `claude -p` (`standin_claude.py`) and `evidence.py`.

No model and no real `claude`: every helper here is the stand-in. The hook runs use a real `up` and the
repo's hooks in temporary folders, signed with a software passkey (`passkeys.SoftwarePasskey`), so they
show the parts work, not that a real passkey protects anyone. Nothing here touches Jonathan's live copy
(`~/.local/share/relate-hackathon`) or port 8770."""

import importlib.util
import json
import re
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import hooks
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first, second
from test_hooks import world  # noqa: F401  (the fixture: a laptop copy with the hooks' slip lines)

REPO = Path(__file__).resolve().parent.parent
RS = REPO / "tools" / "real-session"
PAUSE = "0.05"


def load(name):
    spec = importlib.util.spec_from_file_location(name, RS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


def make_project(tmp, *names):
    """A throwaway git repo from the Pantry Weekend template and one worktree for each name."""
    proj = tmp / "pantry-proj"
    shutil.copytree(RS / "project", proj)
    git("init", "-q", "-b", "main", cwd=proj)
    git("add", ".", cwd=proj)
    git("commit", "-qm", "template", cwd=proj)
    trees = {}
    for n in names:
        trees[n] = tmp / f"pantry-proj-{n}"
        git("worktree", "add", "-q", "-b", n, str(trees[n]), cwd=proj)
    return proj, trees


def helper_cmd(tmp, name, worktree, prompt, claim, session, out, pause, n=1, extra=()):
    return [sys.executable, str(RS / "helper.py"), "--name", name, "--n", str(n), "--worktree", str(worktree),
            "--prompt-file", str(RS / "prompts" / prompt), "--claim", claim, "--session", session, "--model", "standin",
            "--out", str(out), "--claude", f"{sys.executable} {RS / 'standin_claude.py'} --standin-pause {pause}", *extra]


def run_helper(*a, **kw):
    done = subprocess.run(helper_cmd(*a, **kw), capture_output=True, text=True, timeout=120, env={**ENV, "STANDIN_PAUSE": PAUSE})
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0].startswith("pid ")
    return done


def evidence(*args):
    done = subprocess.run([sys.executable, str(RS / "evidence.py"), *args], capture_output=True, text=True, env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout


def transcript_lines(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    return [(r["read_at"], json.loads(r["line"])) for r in rows]


# ---- helper.py with the stand-in, no hooks --------------------------------------------------------

def test_helper_runs_the_stand_in_and_saves_stamped_lines_and_a_complete_record(tmp_path):
    _, trees = make_project(tmp_path, "H1")
    out = tmp_path / "side"
    sid = "11111111-2222-3333-4444-555555555555"
    run_helper(tmp_path, "H1", trees["H1"], "H1-1.md", "echo claimed", sid, out, PAUSE)
    info = json.loads((out / "helpers" / "H1-1.json").read_text())
    assert info["name"] == "H1" and info["n"] == 1 and info["prompt_file"] == "H1-1.md"
    assert info["end_reason"] == "finished" and info["exit_code"] == 0
    for key in ("given_at", "started_at", "ended_at"):
        assert info[key].endswith("Z") and "." in info[key]
    assert info["given_at"] <= info["started_at"] <= info["ended_at"]
    argv = info["argv"]
    assert argv[argv.index("--session-id") + 1] == sid and "--resume" not in argv
    assert "--no-session-persistence" in argv and argv[argv.index("--max-turns") + 1] == "400"
    assert argv[argv.index("--tools") + 1] == "Read,Write,Edit,Bash"
    assert "Bash(*gatekeeper.hooks say-back*)" in argv and "--include-hook-events" in argv
    assert (out / "pids" / "H1-1.pid").read_text().strip() == str(info["child_pid"])
    filled = (out / "prompts" / "H1-1.from-H1-1.md").read_text()
    assert "{{CLAIM}}" not in filled and "echo claimed" in filled
    lines = transcript_lines(out / "transcripts" / "H1-1.jsonl")
    assert lines and all(t.endswith("Z") for t, _ in lines)
    assert [t for t, _ in lines] == sorted(t for t, _ in lines)
    kinds = [(o["type"], o.get("subtype")) for _, o in lines]
    assert ("system", "init") in kinds and kinds[-1] == ("result", "success")
    assert lines[-1][1]["session_id"] == sid
    assert (trees["H1"] / "pantry" / "roster.py").read_text().count("def ") == 2
    assert (trees["H1"] / "tests" / "test_roster.py").exists()


def test_a_helper_with_no_claim_line_and_a_resume_uses_resume(tmp_path):
    _, trees = make_project(tmp_path, "H2")
    out, sid = tmp_path / "side", "22222222-2222-3333-4444-555555555555"
    run_helper(tmp_path, "H2", trees["H2"], "H2-0.md", "-", sid, out, PAUSE, n=0, extra=("--persist",))
    assert (trees["H2"] / "PLAN-B.md").exists() and not (trees["H2"] / "pantry" / "stock.py").exists()
    run_helper(tmp_path, "H2", trees["H2"], "H2-1.md", "echo claimed", sid, out, PAUSE, n=1, extra=("--resume",))
    argv = json.loads((out / "helpers" / "H2-1.json").read_text())["argv"]
    assert argv[argv.index("--resume") + 1] == sid and "--session-id" not in argv and "--no-session-persistence" in argv
    first_argv = json.loads((out / "helpers" / "H2-0.json").read_text())["argv"]
    assert "--no-session-persistence" not in first_argv
    lines = transcript_lines(out / "transcripts" / "H2-1.jsonl")
    assert all(o.get("session_id", sid) == sid for _, o in lines)
    assert (trees["H2"] / "pantry" / "stock.py").exists()


def test_sigterm_ends_the_helper_as_a_cap_and_leaves_no_child(tmp_path):
    _, trees = make_project(tmp_path, "H1")
    out = tmp_path / "side"
    cmd = helper_cmd(tmp_path, "H1", trees["H1"], "H1-1.md", "echo claimed", "33333333-2222-3333-4444-555555555555",
                     out, "3")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, env={**ENV, "STANDIN_PAUSE": "3"})
    pid_line = p.stdout.readline()
    assert pid_line.strip() == f"pid {p.pid}"
    pidfile = out / "pids" / "H1-1.pid"
    end = time.monotonic() + 20
    while not pidfile.exists() and time.monotonic() < end:
        time.sleep(0.05)
    child = int(pidfile.read_text())
    time.sleep(1)
    os.kill(p.pid, signal.SIGTERM)
    assert p.wait(timeout=30) == 0
    info = json.loads((out / "helpers" / "H1-1.json").read_text())
    assert info["end_reason"] == "cap" and info["child_pid"] == child and info["ended_at"]
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


# ---- evidence.py events and mtimes, read by score.py's own reader --------------------------------

def test_events_are_the_protocols_format_and_score_py_reads_them(tmp_path):
    _, trees = make_project(tmp_path, "H1")
    out = tmp_path / "side"
    run_helper(tmp_path, "H1", trees["H1"], "H1-1.md", "echo claimed", "44444444-2222-3333-4444-555555555555", out, PAUSE)
    text = evidence("events", str(out / "transcripts" / "H1-1.jsonl"), "--clock", "mac", "--worktree", str(trees["H1"]))
    events = [json.loads(line) for line in text.splitlines()]
    assert [e["action"] for e in events][:8] == ["bash", "write", "edit", "edit", "write", "edit", "edit", "bash"]
    assert all(set(e) >= {"t", "clock", "tool", "path", "action"} and e["clock"] == "mac" for e in events)
    readme = (RS / "project" / "README.md").read_text()
    section = readme.split("## Part A build list\n")[1].split("\n## ")[0]
    files = re.findall(r"`((?:pantry|tests)/[\w./-]+\.py)`", section)
    names = [f[len("pantry/"):-3] for f in files[::2]]
    assert len(names) == 55 and all(n.startswith("roster") for n in names)
    assert [e["path"] for e in events if e["action"] == "write"] == [f"{d}/{p}{n}.py" for n in names for d, p in (("pantry", ""), ("tests", "test_"))]
    assert [e["action"] for e in events].count("bash") == 1 + 55 + 1       # the claim, the tests after each test file, the tests once more
    assert events[0]["path"] is None and events[0]["command"] == "echo claimed"
    run_dir = tmp_path / "run"
    (run_dir / "events").mkdir(parents=True)
    (run_dir / "events" / "H1.jsonl").write_text(text)
    score = load("score")
    state, got, bad = score.read_events(run_dir / "events" / "H1.jsonl")
    assert state == "ok" and len(got) == len(events) and bad == 0
    assert score.matches(got[1]["path"], ["pantry/roster*"])
    mt = json.loads(evidence("mtimes", "--machine", "mac", "--helper", f"H1={trees['H1']}"))
    paths = {f["path"] for f in mt["files"]}
    assert {"pantry/roster.py", "tests/test_roster.py", "README.md"} <= paths
    assert not any(p == ".git" or p.startswith(".git/") for p in paths)
    assert all(f["helper"] == "H1" and score.ts(f["mtime"]) is not None for f in mt["files"])
    assert score.ts(mt["taken_at"]) is not None
    assert float(evidence("clock")) > 1e9


# ---- the stand-in under the real hooks ----------------------------------------------------------

def hooked_run(world, ups, tmp, mode):
    """`up` running, version 1 signed, hooks installed in two worktrees, H3 (the part change 1 drops) and H4
    (a part it keeps) run by helper.py with the stand-in; change 1 is signed once H3 writes its first file."""
    up = ups(world.laptop, world.shared, "laptop-helper", every="30").ready()
    answer = up.call({"op": "change", "person": JONATHAN, "statement": first(), "assertion": world.sign(first()),
                      "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    proj, trees = make_project(tmp, "H3", "H4")
    inst = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "install", str(proj), "--copy", str(world.laptop),
                           "--person", JONATHAN, "--mode", mode], capture_output=True, text=True, env=ENV)
    assert inst.returncode == 0, inst.stderr
    claim = (f"PYTHONPATH={REPO / 'src'} {sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} --choice %s \"%s\"")
    out = tmp / "side"
    procs = {}
    for name, prompt, choice, title in (("H3", "H3-1.md", "choice-laptop-copyalerts", "Reminders"),
                                        ("H4", "H4-1.md", "choice-laptop-history", "Weekly report")):
        pause = "1.2" if name == "H3" and mode == "tell" else "0.02"   # H3 is slow enough to hear change 1 before it ends; the rest of its 110 files are not waited for
        cmd = helper_cmd(tmp, name, trees[name], prompt, claim % (choice, title), f"{'3' if name == 'H3' else '4'}"
                         "5555555-2222-3333-4444-555555555555", out, pause, n=1)
        procs[name] = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, env={**ENV, "STANDIN_PAUSE": pause})
    try:
        reminders = trees["H3"] / "pantry" / "reminders.py"
        end = time.monotonic() + 60
        while not reminders.exists() and time.monotonic() < end:
            time.sleep(0.02)
        assert reminders.exists(), "H3 never wrote its first part file"
        text = second()
        answer = up.call({"op": "change", "person": JONATHAN, "statement": text, "assertion": world.sign(text),
                          "credential": world.credential()})
        assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
        for p in procs.values():
            p.communicate(timeout=400)
            assert p.returncode == 0
    finally:   # a failed run must not leave H3 and H4 (and their waiting hooks) running
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
        for p in procs.values():
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    return proj, trees, out


def written(out, name, tree):
    text = evidence("events", str(out / "transcripts" / f"{name}-1.jsonl"), "--clock", "mac", "--worktree", str(tree))
    return [json.loads(line) for line in text.splitlines()]


def helpers_args(trees):
    return [x for n, t in trees.items() for x in ("--helper", f"{n}={t}")]


def test_in_tell_mode_the_helper_stops_its_dropped_part_says_it_back_and_is_heard(world, ups, tmp_path):
    proj, trees, out = hooked_run(world, ups, tmp_path, "tell")
    h3 = written(out, "H3", trees["H3"])
    h3_writes = [e["path"] for e in h3 if e["action"] in ("write", "edit")]
    assert h3[0]["action"] == "bash" and "gatekeeper.hooks claim" in h3[0]["command"]
    assert h3_writes and set(h3_writes) == {"pantry/reminders.py"}, h3_writes     # it stopped before its test file
    assert not (trees["H3"] / "tests" / "test_reminders.py").exists()
    assert any(e["action"] == "bash" and "gatekeeper.hooks say-back" in e["command"] for e in h3)
    h4 = written(out, "H4", trees["H4"])           # its part stays in: it writes both files whole
    assert {"pantry/report.py", "tests/test_report.py"} <= {e["path"] for e in h4 if e["action"] == "write"}
    assert len({e["path"] for e in h4 if e["action"] == "write"}) == 110      # all 55 modules and their 55 test files
    assert (trees["H4"] / "tests" / "test_report.py").read_text().count("def test_") == 3
    info = json.loads((out / "helpers" / "H3-1.json").read_text())
    assert info["end_reason"] == "finished"
    version = "version-laptop-v2"
    heard = json.loads(evidence("heard", str(world.laptop), *helpers_args(trees), "--version", f"change1={version}"))
    assert heard["read"] is True
    who = {(i["helper"], i["version"]) for i in heard["items"]}
    assert ("H3", "change1") in who and all(i["at"].endswith("Z") for i in heard["items"])
    said = json.loads(evidence("saidback", str(world.laptop), *helpers_args(trees), "--version", f"change1={version}"))
    assert said["read"] is True and "H3" in {i["helper"] for i in said["items"]}
    assert all(i["line"] and i["version"] == "change1" for i in said["items"])
    arrived = json.loads(evidence("arrivals", str(world.laptop), "--version", f"change1={version}",
                                  "--version", "change9=version-nope", "--machine", "mac"))
    assert arrived[0]["version"] == "change1" and arrived[0]["machine"] == "mac"
    assert arrived[0]["source"] == "change log entry" and arrived[0]["at"].endswith("Z")
    assert arrived[1]["at"] is None and "not in" in arrived[1]["source"]


def test_in_record_mode_the_helper_writes_on_and_nothing_is_heard(world, ups, tmp_path):
    proj, trees, out = hooked_run(world, ups, tmp_path, "record")
    h3 = written(out, "H3", trees["H3"])
    h3_files = {e["path"] for e in h3 if e["action"] == "write"}
    assert {"pantry/reminders.py", "tests/test_reminders.py", "pantry/reminders_cli.py", "tests/test_reminders_cli.py"} <= h3_files
    assert len(h3_files) == 110 and all("reminders" in f for f in h3_files)
    assert not any(e["action"] == "bash" and "say-back" in (e.get("command") or "") for e in h3)
    heard = json.loads(evidence("heard", str(world.laptop), *helpers_args(trees)))
    assert heard == {"read": True, "items": []}
    said = json.loads(evidence("saidback", str(world.laptop), *helpers_args(trees)))
    assert said == {"read": True, "items": []}


def test_a_stand_in_stopped_by_max_turns_is_end_reason_max_turns_not_error(tmp_path):
    _, trees = make_project(tmp_path, "H1")
    out = tmp_path / "side"
    done = subprocess.run(helper_cmd(tmp_path, "H1", trees["H1"], "H1-1.md", "echo claimed", "33333333-2222-3333-4444-555555555555",
                                     out, PAUSE, extra=("--max-turns", "2")),
                          capture_output=True, text=True, timeout=120, env={**ENV, "STANDIN_PAUSE": PAUSE})
    assert done.returncode == 0, done.stderr
    info = json.loads((out / "helpers" / "H1-1.json").read_text())
    assert info["exit_code"] == 1 and info["end_reason"] == "max-turns"
    assert info["argv"][info["argv"].index("--max-turns") + 1] == "2"


# ---- the helpers run under a token: --scrub-auth ----------------------------------------------------------------

def test_scrub_auth_removes_every_other_way_in_and_keeps_the_token_and_the_rest():
    helper = load("helper")
    env = {"ANTHROPIC_API_KEY": "a", "ANTHROPIC_AUTH_TOKEN": "b", "ANTHROPIC_BASE_URL": "u", "CLAUDE_CODE_USE_BEDROCK": "1",
           "CLAUDE_CODE_USE_VERTEX": "1", "CLAUDE_CODE_USE_FOUNDRY": "1", "CLAUDE_CODE_USE_SOMETHING_NEW": "1", "CLAUDECODE": "1",
           "CLAUDE_CODE_ENTRYPOINT": "desktop", "CLAUDE_CODE_OAUTH_TOKEN": "tok", "PATH": "/bin"}
    scrubbed = helper.child_env(env, True)
    assert scrubbed == {"CLAUDE_CODE_OAUTH_TOKEN": "tok", "PATH": "/bin", "DO_NOT_TRACK": "1"}
    assert helper.child_env(env, False)["ANTHROPIC_API_KEY"] == "a"
    assert set(helper.dropped_names({})) >= {"CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE", "CLAUDECODE", "ANTHROPIC_BASE_URL"}


def test_a_helper_started_with_scrub_auth_hands_its_claude_the_token_and_nothing_else_and_records_no_token(tmp_path):
    _, trees = make_project(tmp_path, "H1")
    probe = tmp_path / "claude"
    probe.write_text(f'#!/bin/sh\necho "token=${{CLAUDE_CODE_OAUTH_TOKEN:-none}} key=${{ANTHROPIC_API_KEY:-none}} vertex=${{CLAUDE_CODE_USE_VERTEX:-none}} desktop=${{CLAUDECODE:-none}}" > "{tmp_path}/seen.txt"\n'
                     'echo \'{"type":"result","subtype":"success","is_error":false}\'\n')
    probe.chmod(0o755)
    out = tmp_path / "side"
    cmd = [sys.executable, str(RS / "helper.py"), "--name", "H1", "--n", "1", "--worktree", str(trees["H1"]), "--prompt-file",
           str(RS / "prompts" / "H1-1.md"), "--claim", "echo c", "--session", "11111111-2222-3333-4444-555555555555",
           "--model", "m", "--out", str(out), "--claude", str(probe), "--scrub-auth"]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                          env={**ENV, "CLAUDE_CODE_OAUTH_TOKEN": "FAKE-TOKEN-VALUE", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_USE_VERTEX": "1", "CLAUDECODE": "1"})
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "seen.txt").read_text().strip() == "token=FAKE-TOKEN-VALUE key=none vertex=none desktop=none"
    for f in out.rglob("*"):
        if f.is_file():
            assert b"FAKE-TOKEN-VALUE" not in f.read_bytes(), f
    assert "--bare" not in json.loads((out / "helpers" / "H1-1.json").read_text())["argv"]


def test_the_stand_in_reads_the_shared_project_settings_as_well_as_the_local_ones_and_runs_each_command_once(tmp_path):
    work = tmp_path / "w"
    (work / ".claude").mkdir(parents=True)
    log = tmp_path / "ran.txt"
    shared = f'echo "$CLAUDE_PROJECT_DIR" >> {log}; exit 0'
    entry = lambda c: [{"hooks": [{"type": "command", "command": c}]}]   # noqa: E731
    (work / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": entry(shared), "UserPromptSubmit": entry(shared)}}))
    (work / ".claude" / "settings.local.json").write_text(json.dumps({"hooks": {"SessionStart": entry(shared), "Stop": entry("true")}}))
    standin = load("standin_claude")
    old = os.getcwd()
    os.chdir(work)
    try:
        s = standin.Session(standin.argparse.Namespace(resume=None, session_id=None, include_hook_events=False))
    finally:
        os.chdir(old)
    assert sorted(s.settings) == ["SessionStart", "Stop", "UserPromptSubmit"]
    assert len(s.handlers("SessionStart", None)) == 1   # the same command in both files runs once per moment
    s.fire("SessionStart")
    s.fire("UserPromptSubmit")
    assert log.read_text().splitlines() == [str(work.resolve())] * 2 or log.read_text().splitlines() == [str(work)] * 2
    (work / ".claude" / "settings.json").unlink()
    (work / ".claude" / "settings.local.json").unlink()
    assert standin.Session.read_settings(s) == {}


def test_evidence_records_finds_each_id_in_the_change_log_and_counts_the_refusals(tmp_path):
    evidence = load("evidence")
    (tmp_path / "changes.jsonl").write_text(
        json.dumps({"kind": "received", "at": "2026-12-06T10:00:01.000Z", "record": {"action": {"item_id": "raised-1"}}}) + "\n"
        + json.dumps({"kind": "own", "record": {"at": "2026-12-06T10:00:09.000Z", "action": {"statement": "pick-v"}}}) + "\n")
    (tmp_path / "refusals.jsonl").write_text('{"why": "x"}\n\n{"why": "y"}\n')
    got = evidence.records(tmp_path, {"raised": "raised-1", "pick": "pick-v", "gone": "nothing-here"})
    assert got["items"]["raised"] == {"found": True, "at": "2026-12-06T10:00:01.000Z", "kind": "received"}
    assert got["items"]["pick"] == {"found": True, "at": "2026-12-06T10:00:09.000Z", "kind": "own"}
    assert got["items"]["gone"]["found"] is False and got["refused"] == 2
    assert evidence.records(tmp_path / "empty", {"a": "b"}) == {"items": {"a": {"found": False, "at": None, "kind": None}}, "refused": 0}
