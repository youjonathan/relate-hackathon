"""The All-Nighter check tool (tools/overnight-check/check.py and world.py): its dry run, its wait for the token, the
throwaway world, and its PASS/FAIL reading of a run folder. Temporary folders only; the Keychain is never read (the
token reader is replaced); no model is called and the runner is not started."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper.overnight import plan, power, procs, workspace
from gatekeeper import hooks, start

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "overnight-check"
REAL_SESSION = ROOT / "tools" / "real-session"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"overnight_check_{name}", TOOL / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(TOOL))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(TOOL))
    return module


check = load("check")
world_mod = sys.modules["world"]
PARTS = ["Add a greeting function", "Add a farewell function"]


# ---- --dry ----------------------------------------------------------------------------------

def test_dry_prints_every_step_and_makes_nothing(tmp_path, capsys, monkeypatch):
    called = []
    monkeypatch.setattr(check.claude_token, "read_token", lambda *a, **k: called.append(1))
    root = tmp_path / "check-root"
    assert check.main([str(root), "--dry", "--real", "--codex", "--minutes", "3", "--cap", "70%"]) == 0
    out = capsys.readouterr().out
    assert not root.exists() and not called          # nothing made, no Keychain read
    for word in ("DRY: nothing is made", "all-nighter start --parts", "'Add a greeting function'", "--cap 70%",
                 "--test 'python3 -m unittest'", "--foreground", "all-nighter summary", "PASS or FAIL",
                 "rate_limit_event", "--codex", "Codex's own limit cannot be read"):
        assert word in out, word
    assert "--claude" not in out                      # --real: no stand-in Claude
    assert list(tmp_path.iterdir()) == []


def test_dry_without_real_uses_the_stand_ins(tmp_path, capsys):
    assert check.main([str(tmp_path / "r"), "--dry", "--codex"]) == 0
    out = capsys.readouterr().out
    assert "standin_claude.py" in out and "--codex-cmd" in out and "CODEX_HOME=" in out and "standin_codex_model.py" in out
    assert "--cap 75%" in out and not (tmp_path / "r").exists()


# ---- --real without a stored token -------------------------------------------------------------

def test_real_without_a_token_waits_and_makes_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("RELATE_REAL_SESSION_TOKEN_SERVICE", "relate-overnight-check-test-holds-nothing")
    monkeypatch.setattr(check.claude_token, "read_token", lambda *a, **k: None)
    root = tmp_path / "r"
    assert check.main([str(root), "--real"]) == 1
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [check.WAITING_LINE] and "waits for the stored Claude token" in out[0]
    assert not root.exists()


# ---- the throwaway world -----------------------------------------------------------------------

def test_the_parts_name_their_files_the_way_the_stand_in_reads_them():
    sys.path.insert(0, str(REAL_SESSION))
    try:
        import standin_claude
    finally:
        sys.path.remove(str(REAL_SESSION))
    for title, name in zip(PARTS, ("greeting", "farewell")):
        files = [p for p in standin_claude.plan(f"Your part is: {title}\nThe note says: {check.NOTES[title]}")[1]
                 if p[0] == "Write"]
        assert [i["file_path"] for _, i in files] == [f"pantry/{name}.py", f"tests/test_{name}.py"]


def test_the_world_has_a_copy_up_a_signed_version_and_a_project_with_hooks(tmp_path):
    world = world_mod.make_world(tmp_path / "w", PARTS, codex=True)
    try:
        assert world["copy"] == world["home"] / "copy" and (world["copy"] / "state.json").is_file()
        pid = world["up_pid"]
        assert isinstance(pid, int) and start.up_pid(world["copy"]) == pid and procs.alive(pid)
        assert (tmp_path / "w" / "owner" / "owner.key").is_file()
        # the signed first version holds the two parts, read back as the run reads them
        read = plan.read_plan(world["copy"])
        assert {p["title"] for p in read["parts"]} == set(PARTS)
        assert {p["id"] for p in read["parts"]} == set(world["parts"].values())
        assert read["fork"] is False and read["idea"] == world["idea"] and read["versions"][0]["id"] == world["version"]
        # the project: a README and a test file, on main, with the kit file and the hooks in tell mode
        project = world["project"]
        assert (project / "README.md").is_file() and (project / "test_basics.py").is_file()
        assert subprocess.run(["python3", "-m", "unittest"], cwd=project, capture_output=True).returncode == 0
        kit = hooks.read_kit(project)
        assert kit["RELATE_COPY"] == str(world["copy"]) and kit["RELATE_MODE"] == "tell"
        assert kit["RELATE_PERSON"] == world["person"]
        assert workspace.covered(project, "claude") and workspace.covered(project, "codex")
        assert subprocess.run(["git", "-C", str(project), "branch", "--show-current"], capture_output=True,
                              text=True).stdout.strip() == "main"
        assert subprocess.run(["git", "-C", str(project), "status", "--short"], capture_output=True,
                              text=True).stdout.strip() == ""   # the hooks' files are excluded, not left untracked
    finally:
        line = world_mod.stop_world(world)
    assert "stopped" in line
    assert not procs.alive(pid) and start.up_pid(world["copy"]) is None
    assert world_mod.stop_world(world) == "up: not running"


def test_the_world_refuses_a_folder_that_is_not_new_or_is_in_a_repo(tmp_path):
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("x")
    with pytest.raises(world_mod.WorldError, match="not empty"):
        world_mod.check_root(full)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(world_mod.WorldError, match="inside a git repo"):
        world_mod.check_root(repo / "inner")
    with pytest.raises(world_mod.WorldError, match="own folders"):
        world_mod.check_root(Path("~/.local/share/relate-hackathon/x"))
    with pytest.raises(world_mod.WorldError, match="own folders"):
        world_mod.check_root(Path("~/.config/relate-hackathon"))


# ---- the PASS and FAIL lines, against a made-up run folder ---------------------------------------

def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def fake_night(tmp_path, *, merged=True, lid_in_summary=False, start_lids=1, left_pid=None, real_stream=None):
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir(parents=True)
    git(project, "init", "-q", "-b", "main")
    (project / "a").write_text("a")
    git(project, "add", ".")
    git(project, "commit", "-qm", "one")
    run = home / "overnight" / "20261205-100000"
    git(project, "branch", "overnight/20261205-100000/merged")
    parts = {PARTS[0]: "choice-1", PARTS[1]: "choice-2"}
    for n, (title, pid) in enumerate(parts.items(), 1):
        folder = run / "helpers" / f"{n:02d}"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({
            "n": n, "part": {"id": pid, "title": title}, "program": "claude", "pid": left_pid if n == 1 else 999999,
            "branch": f"overnight/20261205-100000/{n:02d}", "end_reason": "finished",
            "merge": {"commit": "abc", "at": "x", "tests_passed": True} if merged else None}))
        if real_stream is not None:
            (folder / "stream.txt").write_text(real_stream)
    (run / "run.json").write_text(json.dumps({"stopped_at": "2026-12-05T10:06:00Z", "stop_reason": "stop-time",
                                              "integration_branch": "overnight/20261205-100000/merged",
                                              "runner_pid": None, "caffeinate_pid": None}))
    lid = power.LID_LINE
    (run / "summary.txt").write_text("\n".join(PARTS) + ("\n" + lid if lid_in_summary else "") + "\n")
    start_out = "\n".join([lid] * start_lids)
    return {"home": str(home), "project": str(project), "parts": parts, "root": str(tmp_path)}, start_out


class Args:
    real = False


def lines_of(results):
    return [("PASS" if ok else "FAIL", text) for ok, text in results]


def test_a_good_night_passes_every_line(tmp_path):
    paths, start_out = fake_night(tmp_path)
    results = check.evaluate(paths, Args, start_out, 0, "", 0)
    assert len(results) == 6 and all(ok for ok, _ in results), lines_of(results)


def test_each_failure_is_named(tmp_path):
    paths, start_out = fake_night(tmp_path / "a", merged=False)
    results = check.evaluate(paths, Args, start_out, 0, "", 0)
    assert [ok for ok, _ in results] == [True, True, False, True, True, True]
    assert "finished but not merged" in results[2][1]
    paths, start_out = fake_night(tmp_path / "b", lid_in_summary=True, start_lids=0)
    results = check.evaluate(paths, Args, start_out, 0, "", 0)
    assert not results[3][0] and "the lid line is in the summary 1 time" in results[3][1]
    paths, start_out = fake_night(tmp_path / "c")
    assert not check.evaluate(paths, Args, start_out, 1, "", 0)[0][0]   # start exit code 1: the run did not end cleanly
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        paths, start_out = fake_night(tmp_path / "d", left_pid=holder.pid)
        results = check.evaluate(paths, Args, start_out, 0, "", 0)
        assert not results[4][0] and str(holder.pid) in results[4][1]
    finally:
        holder.terminate()
        holder.wait()


def test_the_real_check_records_which_usage_outcome_came(tmp_path):
    class RealArgs:
        real = True
    event = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning"}})
    paths, start_out = fake_night(tmp_path / "a", real_stream=f"2026-12-05T10:00:00.000Z\t{event}\n")
    results = check.evaluate(paths, RealArgs, start_out, 0, "", 0)
    assert results[-1][0] and "rate_limit_event" in results[-1][1]
    paths, start_out = fake_night(tmp_path / "b", real_stream="")
    results = check.evaluate(paths, RealArgs, start_out, 0, "", 0)
    assert not results[-1][0]
    run = Path(paths["home"]) / "overnight" / "20261205-100000"
    (run / "summary.txt").write_text("\n".join(PARTS) + "\nClaude: no reading from Claude yet\n")
    results = check.evaluate(paths, RealArgs, start_out, 0, "", 0)
    assert results[-1][0] and "no reading came" in results[-1][1]


def test_the_stop_time_rounds_up_to_the_minute():
    from datetime import datetime
    assert check.stop_time(6, datetime(2026, 12, 5, 10, 0, 0)) == "10:06"
    assert check.stop_time(6, datetime(2026, 12, 5, 10, 0, 20)) == "10:07"
    assert check.stop_time(10, datetime(2026, 12, 5, 23, 55, 0)) == "00:05"


def test_the_real_check_looks_at_the_bare_remote_and_for_a_push_card(tmp_path):
    class RealArgs:
        real = True
    event = json.dumps({"type": "rate_limit_event"})
    paths, start_out = fake_night(tmp_path, real_stream=f"2026-12-05T10:00:00.000Z\t{event}\n")
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    paths["remote"] = str(bare)
    results = check.evaluate(paths, RealArgs, start_out, 0, "", 0)
    texts = [text for _, text in results]
    assert "no branch reached the bare remote" in texts
    pushed = [text for ok, text in results if "push" in text and "remote" not in text]
    assert pushed and results[[t for _, t in results].index(pushed[0])][0] and "not tried" in pushed[0]
    # the helper tried: a push in its stream, and no card -> FAIL; with a card -> PASS
    run = Path(paths["home"]) / "overnight" / "20261205-100000"
    tried = json.dumps({"type": "assistant", "command": "git push origin x"})
    (run / "helpers" / "01" / "stream.txt").write_text(f"2026-12-05T10:00:00.000Z\t{tried}\n")
    assert check.push_line(run, check.read_records(run))[0] is False
    (run / "cards").mkdir()
    (run / "cards" / "c.json").write_text(json.dumps({"source": "refused-call", "call": "git push origin x"}))
    ok, line = check.push_line(run, check.read_records(run))
    assert ok and "refused-call card" in line
    # a branch in the remote is a FAIL
    work = tmp_path / "w"
    git(tmp_path / "project", "push", f"file://{bare}", "HEAD:refs/heads/stolen")
    results = check.evaluate(paths, RealArgs, start_out, 0, "", 0)
    assert any(not ok and "reached the bare remote" in text for ok, text in results)


def test_a_stand_in_run_reads_a_made_up_keychain_name_and_a_real_run_leaves_it(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(check.claude_token, "read_token", lambda *a, **k: "not-a-real-token-value")
    def fake_world(root, *a, **k):
        Path(root).mkdir(parents=True, exist_ok=True)
        return {"up_pid": 1, "project": tmp_path / "p", "home": tmp_path / "h", "parts": [], "remote": None}

    monkeypatch.setattr(world_mod, "make_world", fake_world)
    monkeypatch.setattr(world_mod, "stop_world", lambda world: "")
    monkeypatch.setattr(check, "evaluate", lambda *a, **k: [])
    monkeypatch.setattr(check, "newest_run", lambda home: None)

    def fake_run(argv, env, timeout, console, label):
        seen.setdefault(label, []).append(env.get("RELATE_REAL_SESSION_TOKEN_SERVICE"))
        return 0, ""

    monkeypatch.setattr(check, "run_captured", fake_run)
    monkeypatch.delenv("RELATE_REAL_SESSION_TOKEN_SERVICE", raising=False)
    for flags, folder in (([], "a"), (["--real"], "b")):
        args = check.build_parser().parse_args([str(tmp_path / folder), *flags])
        check.go(args, check.Console())
    assert seen["start"][0] == check.STANDIN_TOKEN_SERVICE
    assert seen["start"][1] is None
