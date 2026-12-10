"""The All-Nighter seam: run folder layout, the stamping wrapper, process stopping, the helper prompt, the parser and the stubs."""
import importlib
import inspect
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gatekeeper import name, rights
from gatekeeper.launcher import KIT_NAME
from gatekeeper.overnight import layout, procs, prompt

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
# The programs a test runs turn the `overnight` switch on, as conftest does for the test process itself.
ENV["RELATE_SWITCHES_ON"] = ",".join(n for n in [ENV.get("RELATE_SWITCHES_ON", ""), "overnight"] if n)
COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def make_repo(tmp_path, kit=True):
    repo = tmp_path / "proj"
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    (repo / "a.txt").write_text("x\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    home = tmp_path / "home"
    if kit:
        text = "".join(f"{k}='{v}'\n" for k, v in {
            "RELATE_PY": sys.executable, "RELATE_SRC": str(ROOT / "src"), "RELATE_PROGRAM": "",
            "RELATE_COPY": str(home / "copy"), "RELATE_MODE": "tell", "RELATE_PERSON": "p1"}.items())
        (repo / ".git" / KIT_NAME).write_text(text)
    return repo, home


def test_display_name_and_product_name():
    assert name.DISPLAY_NAME == "All-Nighter" == layout.DISPLAY
    assert name.PRODUCT_NAME == "relate-hackathon"


def test_run_ids_and_times():
    when = datetime(2026, 12, 5, 18, 4, 9, tzinfo=timezone.utc)
    assert layout.new_run_id(when) == "20261205-180409"
    assert len(layout.new_run_id()) == 15
    assert layout.parse_utc("2026-12-05T18:04:09Z") == when
    assert layout.parse_utc("2026-12-05T18:04:09.250Z").tzinfo is not None
    assert layout.utc_now().endswith("Z") and layout.parse_utc(layout.utc_now()).tzinfo is not None


def test_paths(tmp_path):
    run = layout.RunPaths(layout.run_root(tmp_path, "20261205-180409"))
    assert run.root == tmp_path / "overnight" / "20261205-180409"
    assert run.run_json.name == "run.json" and run.heartbeat.name == "heartbeat.jsonl"
    assert run.cards.name == "cards" and run.helpers.name == "helpers" and run.worktrees.name == "worktrees"
    assert run.stop_request.name == "stop-request.json" and run.demo_end.name == "demo-end.json"
    helper = run.helper(3)
    assert helper.root == run.helpers / "03"
    assert [helper.record.name, helper.stream.name, helper.stderr.name, helper.exit.name, helper.prompt.name] == [
        "record.json", "stream.txt", "stderr.txt", "exit.json", "prompt.md"]


def test_runs_listed_and_opened(tmp_path):
    with pytest.raises(layout.OvernightError):
        layout.open_run(tmp_path, None)
    for rid in ("20261205-100000", "20261206-100000"):
        layout.write_json(layout.run_root(tmp_path, rid) / "run.json", {"id": rid})
    (tmp_path / "overnight" / "empty").mkdir()
    assert [p.name for p in layout.list_runs(tmp_path)] == ["20261205-100000", "20261206-100000"]
    assert layout.latest_run(tmp_path).name == "20261206-100000"
    assert layout.open_run(tmp_path, None).root.name == "20261206-100000"
    assert layout.open_run(tmp_path, "20261205-100000").root.name == "20261205-100000"
    assert layout.open_run(tmp_path, str(layout.run_root(tmp_path, "20261205-100000"))).root.name == "20261205-100000"
    with pytest.raises(layout.OvernightError):
        layout.open_run(tmp_path, "nope")


def test_json_helpers(tmp_path):
    path = tmp_path / "d" / "x.json"
    assert layout.read_json(path) is None
    layout.write_json(path, {"a": 1})
    assert layout.read_json(path) == {"a": 1}
    assert [p.name for p in path.parent.iterdir()] == ["x.json"]  # no temp file left
    lines = tmp_path / "l.jsonl"
    assert layout.read_jsonl(lines) == []
    layout.append_jsonl(lines, {"n": 1})
    layout.append_jsonl(lines, {"n": 2})
    with open(lines, "a") as handle:
        handle.write('{"n": 3, "torn')
    assert layout.read_jsonl(lines) == [{"n": 1}, {"n": 2}]
    run = layout.RunPaths(tmp_path / "run")
    layout.log(run, "hello")
    layout.log(run, "again")
    text = run.log.read_text().splitlines()
    assert len(text) == 2 and text[0].endswith("Z hello") and text[1].endswith(" again")


def test_find_kit(tmp_path):
    repo, home = make_repo(tmp_path)
    sub = repo / "deeper"
    sub.mkdir()
    kit = layout.find_kit(sub)
    assert kit.project == repo.resolve() and kit.copy == home / "copy" and kit.home == home
    assert (kit.mode, kit.person, kit.python, kit.relate) == ("tell", "p1", sys.executable, None)
    assert layout.find_kit(repo, home=tmp_path / "other").home == tmp_path / "other"
    assert not home.exists()  # nothing created


def test_find_kit_from_a_second_worktree(tmp_path):
    repo, home = make_repo(tmp_path)
    other = tmp_path / "wt"
    git("worktree", "add", "-q", "-b", "side", str(other), cwd=repo)
    assert layout.find_kit(other).project == repo.resolve()


def test_find_kit_without_a_kit(tmp_path):
    repo, _ = make_repo(tmp_path, kit=False)
    with pytest.raises(layout.OvernightError, match="no kit on the project in") as raised:
        layout.find_kit(repo)
    words = str(raised.value)
    assert f"run {layout.KIT_START}." in words and "--project DIR" in words and "The kit is the gatekeeper and its hooks" in words
    assert "run start first" not in words


CHILD = "import sys\nprint('one'); print('two'); sys.stderr.write('oops\\n'); print('three'); sys.exit(3)\n"


def wait_for(path, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


def test_stamped_child(tmp_path):
    paths = layout.HelperPaths(tmp_path / "h")
    pid = procs.spawn_stamped([sys.executable, "-c", CHILD], tmp_path, dict(os.environ), paths)
    assert wait_for(paths.exit)
    assert layout.read_json(paths.exit)["code"] == 3
    lines = procs.read_stamped(paths.stream)
    assert [text for _, text in lines] == ["one", "two", "three"]
    assert all(len(when) == 24 and when.endswith("Z") and "." in when for when, _ in lines)
    assert [t for _, t in procs.read_stamped(paths.stderr)] == ["oops"]
    assert procs.last_stamped(paths.stream)[1] == "three"
    assert procs.last_stamped(tmp_path / "none") is None
    deadline = time.monotonic() + 10
    while procs.alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not procs.alive(pid)


def test_stop_group_guard_and_stop(tmp_path):
    paths = layout.HelperPaths(tmp_path / "h")
    pid = procs.spawn_stamped([sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"],
                              tmp_path, dict(os.environ), paths)
    try:
        assert wait_for(paths.stream) and procs.alive(pid)
        assert "gatekeeper.overnight.stamp" in procs.command_of(pid)
        assert procs.stop_group(pid, "no-such-text-anywhere", grace=1) is False
        assert procs.alive(pid)
        assert procs.stop_group(pid, "gatekeeper.overnight.stamp", grace=10) is True
        assert not procs.alive(pid)
        assert wait_for(paths.exit)
    finally:
        if procs.alive(pid):
            os.killpg(pid, 9)
    assert procs.stop_group(pid, "gatekeeper.overnight.stamp") is False
    assert procs.command_of(pid) == ""


def test_stop_also_stops_a_grandchild(tmp_path):
    paths = layout.HelperPaths(tmp_path / "h")
    pidfile = tmp_path / "grandchild.pid"
    script = ("import subprocess, sys, time\n"
              "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
              f"open({str(pidfile)!r}, 'w').write(str(g.pid))\n"
              "time.sleep(60)\n")
    pid = procs.spawn_stamped([sys.executable, "-c", script], tmp_path, dict(os.environ), paths)
    try:
        assert wait_for(pidfile)
        time.sleep(0.2)
        grand = int(pidfile.read_text())
        assert procs.alive(grand)
        assert procs.stop_group(pid, "gatekeeper.overnight.stamp", grace=10)
        deadline = time.monotonic() + 10
        while procs.alive(grand) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not procs.alive(grand)
    finally:
        for p in (pid,):
            if procs.alive(p):
                os.killpg(p, 9)


def test_the_calls_for_a_person_come_from_the_record_and_needs_lines():
    assert [line for line in prompt.words_of(None, ("person",))] == [ln["words"] for ln in rights.starter()["lines"]]
    assert prompt.line_words(None, "signin").startswith("Steps only a person can do")
    text = "working\nNEEDS A PERSON: should the name be   changed?\nnot NEEDS A PERSON: x\nNEEDS A PERSON:\n" \
           "NEEDS A PERSON: " + "q" * 300 + "\n"
    found = prompt.needs_person_lines(text)
    assert found[0] == "should the name be changed?" and len(found) == 2 and len(found[1]) == 200
    assert prompt.needs_person_lines("") == []


PART = {"id": "p1", "title": "The title screen", "note": "keep it plain"}
VERSION = {"id": "v1", "sentence": "A game about rest.", "signer": "Jonathan"}


def test_helper_prompt_both_programs():
    claude = prompt.helper_prompt(PART, VERSION, "claude", None, "make test")
    codex = prompt.helper_prompt(PART, VERSION, "codex", "python -m gatekeeper.hooks claim --x", None)
    for text in (claude, codex):
        assert text.count(name.DISPLAY_NAME) == 1
        assert prompt.NEEDS_PREFIX in text and "The title screen" in text and "keep it plain" in text
        assert "A game about rest." in text and "Jonathan" in text and "--left-out" in text
        assert all(item in text for item in prompt.words_of(None, ("person",)))
    assert "make test" in claude and "make test" not in codex
    assert "hooks claim" in codex and "hooks claim" not in claude
    # no list: the helper may propose one
    assert "DONE-WHEN DRAFT: <item>" in claude and "DONE-WHEN <k>: PASS" not in claude


def test_helper_prompt_says_what_is_refused():
    text = prompt.helper_prompt(PART, VERSION, "claude", None, None)
    assert "commands you run cannot reach the network beyond the package registries" in text
    assert "you cannot write outside this folder" in text and "You may read web pages." in text
    assert "network beyond the package registries is refused" not in text
    assert "Pushing, deploying, sending anything, spending money and signing in are refused" in text
    assert "The git login is not available to you" in text
    assert "delete anything outside" not in text


def test_helper_prompt_with_a_done_when_list():
    items = ["the page loads", "its test passes"]
    for text in (prompt.helper_prompt(PART, VERSION, "claude", None, None, items),
                 prompt.helper_prompt({**PART, "done_when": items}, VERSION, "claude", None, None)):
        assert "1. the page loads" in text and "2. its test passes" in text
        assert "DONE-WHEN <k>: PASS - <proof>" in text and "DONE-WHEN <k>: FAIL - <what is missing>" in text
        assert "DONE-WHEN DRAFT" not in text
    assert "DONE-WHEN DRAFT" in prompt.helper_prompt({**PART, "done_when": []}, VERSION, "claude", None, None)


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "gatekeeper.overnight", *args], capture_output=True, text=True,
                          env=ENV, cwd=ROOT, timeout=60)


def test_parser():
    helped = run_cli("--help")
    assert helped.returncode == 0 and "All-Nighter" in helped.stdout and "_run" not in helped.stdout
    for sub in ("parts", "start", "status", "stop", "summary", "done-when"):
        assert sub in helped.stdout
    started = run_cli("start", "--help")
    assert started.returncode == 0 and "--cap" in started.stdout and "--foreground" in started.stdout
    assert "the usage cap in helper-hours, such as 6" in " ".join(started.stdout.split())
    missing = run_cli("start", "--parts", "a", "--until", "08:00")
    assert missing.returncode == 1 and missing.stdout == "" and missing.stderr.startswith("error: --cap is needed: ")
    assert len(missing.stderr.strip().splitlines()) == 1  # one line, not the usage text
    assert "--cap" in started.stdout and "--parts" in started.stdout and "--until" in started.stdout
    too_many = run_cli("start", "--parts", "a", "--until", "08:00", "--cap", "80%", "--helpers", "5")
    # the parser's own errors are one `error:` line and exit 1, not the usage text and exit 2
    assert too_many.returncode == 1 and too_many.stdout == "" and "usage:" not in too_many.stderr
    assert too_many.stderr.startswith("error: argument --helpers: invalid choice: '5'") and too_many.stderr.rstrip().endswith("see --help")
    assert len(too_many.stderr.strip().splitlines()) == 1
    for argv in (("start", "--parts"), ("done-when",), ()):
        bad = run_cli(*argv)
        assert bad.returncode == 1 and bad.stdout == "" and bad.stderr.startswith("error: ") and "usage:" not in bad.stderr, argv
        assert len(bad.stderr.strip().splitlines()) == 1 and bad.stderr.rstrip().endswith("see --help"), argv
    usage_line = " ".join(started.stdout.split("options:")[0].split())
    assert "[--parts P [P ...]] --until TIME --cap CAP [--test CMD]" in usage_line  # --until and --cap have no brackets; --parts is optional (switch runner_next)


def test_parser_dispatch(monkeypatch):
    from gatekeeper.overnight import __main__ as cli, donewhen, runner, summary
    seen = {}
    monkeypatch.setattr(runner, "cmd_start", lambda a: seen.setdefault("start", a) and 7)
    monkeypatch.setattr(runner, "run_loop", lambda p: seen.setdefault("loop", p) and 0)
    monkeypatch.setattr(summary, "cmd_summary", lambda a: 4)
    assert cli.main(["start", "--parts", "a", "b", "--until", "08:00", "--cap", "80%"]) == 7
    args = seen["start"]
    assert (args.parts, args.test_timeout, args.helpers, args.model, args.claude, args.codex_cmd) == (
        ["a", "b"], 20, None, "claude-sonnet-5-5", "claude", "codex")   # None: `start` gives 2, or the laptop's number
    assert cli.main(["summary", "--json"]) == 4
    monkeypatch.setattr(donewhen, "cmd_done_when", lambda a: seen.setdefault("done", a) and 5)
    assert cli.main(["done-when", "Shifts", "--add", "a", "b", "--idea", "i1"]) == 5
    assert (seen["done"].part, seen["done"].add, seen["done"].accept, seen["done"].idea) == ("Shifts", ["a", "b"], False, "i1")
    assert cli.main(["_run", "/some/dir"]) == 0 and str(seen["loop"]) == "/some/dir"
    monkeypatch.setattr(runner, "cmd_status", lambda a: (_ for _ in ()).throw(layout.OvernightError("bad")))
    assert cli.main(["status"]) == 1


STUBS = {
    "plan": {"read_plan": ["copy_dir", "idea"], "pick": ["plan", "wanted"], "next_parts": ["plan", "picked", "tonight"],
             "still_live": ["copy_dir", "part_id", "idea"]},
    "workspace": {"make_integration": ["kit", "run", "run_id"],
                  "make_helper_worktree": ["kit", "run", "run_id", "integration_branch", "n", "part"],
                  "ensure_hooks": ["kit", "worktree", "program"], "remove_worktree": ["kit", "worktree"]},
    "claude": {"preflight": ["claude_cmd", "environ"], "helper_env": ["environ", "claude_cmd"],
               "claim": ["ctx", "session"], "build_argv": ["claude_cmd", "prompt", "session", "model"], "start": ["ctx"]},
    "codex": {"verify_hooks": ["kit", "worktree"], "helper_env": ["environ"],
              "build_argv": ["codex_cmd", "prompt", "worktree", "model"], "start": ["ctx"],
              "claim_seen": ["ctx", "record"]},
    "power": {"on_battery": [], "start_caffeinate": ["pid"], "heartbeat": ["run"], "boot_time": [],
              "sleep_report": ["run", "now", "end"]},
    "merge": {"commit_wip": ["worktree", "message"], "branch_state": ["worktree"],
              "try_merge": ["integration_worktree", "branch", "test_cmd", "timeout_min", "log_path"],
              "undo_line": ["integration_branch", "merge_commit"],
              "unsafe_reason": ["folder", "branch", "integration"]},
    "usage": {"parse_cap": ["text"], "claude_readings": ["stream"], "codex_limit_hit": ["stream"],
              "helper_hours": ["records", "now"], "check": ["run", "settings", "records", "now"]},
    "cards": {"from_claude": ["stream", "part", "n"], "from_codex": ["stream", "part", "n"],
              "from_final_text": ["text", "part", "n"], "from_left_out": ["decided", "parts_by_work"],
              "save": ["run", "cards"], "load": ["run"]},
    "summary": {"build": ["run"], "as_text": ["summary"], "write": ["run"], "demo_snapshot": ["kit", "idea"],
                "cmd_summary": ["args"]},
    "runner": {"cmd_parts": ["args"], "cmd_start": ["args"], "cmd_status": ["args"], "cmd_stop": ["args"],
               "run_loop": ["run_root"], "start_one": ["kit", "run", "part_id", "program"]},
}


@pytest.mark.parametrize("module", sorted(STUBS))
def test_stub_signatures(module):
    mod = importlib.import_module(f"gatekeeper.overnight.{module}")
    for func, params in STUBS[module].items():
        assert list(inspect.signature(getattr(mod, func)).parameters)[:len(params)] == params, (module, func)  # the contract's names first; a builder may add optional ones after
        assert getattr(mod, func).__doc__, (module, func)


def test_real_constants():
    from gatekeeper.overnight import power, usage
    assert power.BATTERY_LINE == "plugged in is safer overnight"
    assert power.LID_LINE == "Closing the lid puts a Mac to sleep whatever caffeinate does."
    assert usage.MIN_REPORTED_PERCENT == 75


def test_root_script():
    script = ROOT / "all-nighter"
    assert os.access(script, os.X_OK)
    done = subprocess.run([str(script), "--help"], capture_output=True, text=True, timeout=60, env={**os.environ})
    assert done.returncode == 0 and "All-Nighter" in done.stdout


# ---- no module of a helper's folder is imported by what the run starts ---------------------

def planted_worktree(tmp_path):
    """A worktree where `json.py`, `gatekeeper/` and `stamp.py` would write a marker file if imported."""
    wt = tmp_path / "planted"
    (wt / "gatekeeper").mkdir(parents=True)
    marker = tmp_path / "marker"
    code = f"open({str(marker)!r}, 'a').write('imported')\n"
    (wt / "json.py").write_text(code)
    (wt / "gatekeeper" / "__init__.py").write_text(code)
    (wt / "gatekeeper" / "overnight").mkdir()
    (wt / "gatekeeper" / "overnight" / "__init__.py").write_text(code)
    return wt, marker


def test_the_stamp_wrapper_imports_nothing_from_the_helpers_folder(tmp_path):
    wt, marker = planted_worktree(tmp_path)
    paths = layout.HelperPaths(tmp_path / "h")
    procs.spawn_stamped([sys.executable, "-P", "-c", "import json; print('child ok')"], wt, dict(os.environ), paths)
    assert wait_for(paths.exit)
    assert [t for _, t in procs.read_stamped(paths.stream)] == ["child ok"]  # the wrapper ran and the child too
    assert not marker.exists()


def test_a_python_started_the_old_way_would_import_it(tmp_path):
    """The control: with no `-P` and no PYTHONSAFEPATH the planted file is imported, so the tests above can fail."""
    wt, marker = planted_worktree(tmp_path)
    subprocess.run([sys.executable, "-m", "json.tool", "--help"], cwd=wt, capture_output=True,
                   env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert marker.exists()


def test_a_claude_hook_command_imports_nothing_from_the_worktree(tmp_path):
    """The hook commands the run gives Claude Code carry `-P` themselves: the helper's environment has no PYTHONSAFEPATH."""
    from gatekeeper.overnight import claude
    wt, marker = planted_worktree(tmp_path)
    kit = layout.Kit(project=tmp_path, home=tmp_path, copy=tmp_path / "copy", mode="tell", person="p",
                     python=sys.executable, src=str(ROOT / "src"), relate=None)
    env = claude.helper_env({"PATH": os.environ["PATH"]}, "standin_claude.py")
    assert "PYTHONSAFEPATH" not in env
    command = claude.hook_entries(kit)["SessionStart"][0]["hooks"][0]["command"].split(" run ")[0] + " --help"
    done = subprocess.run(command, shell=True, cwd=wt, capture_output=True, text=True, env=env)
    assert done.returncode == 0, done
    assert not marker.exists()


def test_the_program_the_wrapper_starts_gets_the_environment_it_was_given(tmp_path):
    paths = layout.HelperPaths(tmp_path / "h")
    code = "import os; print(os.environ.get('PYTHONSAFEPATH'), os.environ.get('PYTHONPATH'), os.environ.get('KEEP'))"
    procs.spawn_stamped([sys.executable, "-P", "-c", code], tmp_path, {**os.environ, "KEEP": "k", "PYTHONSAFEPATH": "1",
                                                                       "PYTHONPATH": "/given"}, paths)
    assert wait_for(paths.exit)
    assert [t for _, t in procs.read_stamped(paths.stream)] == ["None /given k"]
    paths = layout.HelperPaths(tmp_path / "h2")
    procs.spawn_stamped([sys.executable, "-P", "-c", code], tmp_path,
                        {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {"KEEP": "k"}, paths)
    assert wait_for(paths.exit)
    assert [t for _, t in procs.read_stamped(paths.stream)] == ["None None k"]


def test_a_bad_command_error_does_not_list_the_inner_command(capsys):
    from gatekeeper.overnight.__main__ import main
    with pytest.raises(SystemExit) as stopped:
        main(["nosuchcommand"])
    assert stopped.value.code == 1
    err = capsys.readouterr().err
    # Python 3.12.8 and later quote each choice ('parts', ...); earlier versions do not
    assert "invalid choice: 'nosuchcommand'" in err
    choices = err.split("(choose from ", 1)[1].split(")", 1)[0].replace("'", "")
    assert choices == "parts, start, status, stop, summary, done-when, laptop, slot"
    assert "_run" not in err


@pytest.mark.parametrize("message", [
    "argument COMMAND: invalid choice: 'x' (choose from parts, start, done-when, _run)",
    "argument COMMAND: invalid choice: 'x' (choose from 'parts', 'start', 'done-when', '_run')",
])
def test_the_inner_command_is_left_out_of_the_choices_in_either_form_python_prints(message, capsys):
    from gatekeeper.overnight.__main__ import build_parser
    with pytest.raises(SystemExit) as stopped:
        build_parser().error(message)
    assert stopped.value.code == 1
    err = capsys.readouterr().err
    assert "_run" not in err and "done-when)" in err.replace("'", "") and err.rstrip().endswith("; see --help")
