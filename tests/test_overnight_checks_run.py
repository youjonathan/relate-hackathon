"""The run's own check of a part at the merge (`gatekeeper.overnight.checks`, the switch `done_checks`): whole nights
through the CLI with the stand-in `claude`, a stand-in that behaves differently when it is resumed, and a test command
that fails until the resumed helper has fixed something. No model is called."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import test_changes
from gatekeeper import agentroutes, demotests
from gatekeeper.overnight import cards, checks, claude, codex, layout, merge, procs, runner
from gatekeeper.overnight.__main__ import main as overnight_main
from test_hooks import CHOICE_MATCH, world  # noqa: F401  (world: a fixture)
from test_overnight_codex import Standin, needs_codex
from test_overnight_run import WRAPPER, add_list, foreground, kitchen, merges_of, one_part_night, say  # noqa: F401  (kitchen: a fixture)
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import World
from test_demo_tests_cli import CAL, S1, make_demo
from test_overnight_checks import COMMIT, branch_with, git, make_repo

ON = {"RELATE_SWITCHES_ON": "overnight,done_checks"}
PASS_LINES = "DONE-WHEN 1: PASS - ran curl, got 200\nDONE-WHEN 2: PASS - pytest, 3 passed"
# the stand-in that is resumed: with `--resume` in its arguments it writes the file named in STANDIN_RESUME_WRITE
# and ends with STANDIN_RESUME_EXTRA instead of STANDIN_RESULT_EXTRA
RESUME_WRAPPER = WRAPPER.replace(
    'extra = os.environ.get("STANDIN_RESULT_EXTRA")',
    'extra = os.environ.get("STANDIN_RESUME_EXTRA" if "--resume" in args else "STANDIN_RESULT_EXTRA")\n'
    'if "--resume" in args and os.environ.get("STANDIN_RESUME_WRITE"):\n'
    '    open(os.environ["STANDIN_RESUME_WRITE"], "w").write("fixed\\n")')
assert RESUME_WRAPPER != WRAPPER
FAILS_UNTIL_FIXED = ('import os, sys\n'
                     'if not os.path.exists("fixed.txt"):\n'
                     '    print("expected 3, got 2")\n'
                     '    sys.exit(1)\n')


def use_resume_wrapper(kitchen, test_script=FAILS_UNTIL_FIXED):
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    wrap.write_text(RESUME_WRAPPER)
    script = kitchen.world.tmp / "check_fixed.py"
    script.write_text(test_script)
    kitchen.test_cmd = f"{sys.executable} {script}"


def _night(kitchen, env, **more):
    until = (datetime.now() + timedelta(minutes=2)).isoformat(timespec="seconds")
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until, **more), env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def test_a_part_whose_items_pass_but_whose_test_fails_hears_the_line_and_merges_after_the_fix(kitchen, capsys):
    use_resume_wrapper(kitchen)
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES + "\nCHANGED: history.txt",
                     "STANDIN_RESUME_WRITE": "fixed.txt",
                     "STANDIN_RESUME_EXTRA": PASS_LINES + "\nCHANGED: fixed.txt"})
    (record,) = kitchen.records()
    run = kitchen.run()
    first, second = record["checks"]
    assert (first["round"], first["passed"], first["then"]) == (1, False, "sent-back")
    assert "expected 3, got 2" in first["failing"][0] and "expected 3, got 2" in first["results"][0]["line"]
    assert first["results"][0]["kind"] == "tests" and first["results"][0]["passed"] is False
    assert (second["round"], second["passed"], second["then"]) == (2, True, "merged")
    assert [r["kind"] for r in second["results"]] == ["tests", "files"]
    assert record["end_reason"] == "finished" and record["merge"] and record["resumed_at"]
    # the same session, resumed, with the failing line in what it was told
    argv = record["argv"]
    assert "--resume" in argv and "--session-id" not in argv and argv[argv.index("--resume") + 1] == record["session"]
    message = argv[argv.index("-p") + 1]
    assert "expected 3, got 2" in message and message == (run.helper(1).root / "prompt-2.md").read_text().rstrip("\n")
    assert message.startswith("The run checked your part before counting it done, and this did not pass:\n- ")
    assert (run.helper(1).root / "exit-1.json").is_file()
    assert len(merges_of(kitchen.repo, kitchen.data()["integration_branch"])) == 1
    text = run.log.read_text()
    assert "sent back once: " in text and "check failed: " in text and "checked: 2 tests passed" not in text
    assert "checked: 1 test passed" in text
    # the stream holds both of the helper's turns
    assert (run.helper(1).root / "stream.txt").read_text().count('"type": "result"') == 2


def test_a_test_that_keeps_failing_gives_the_part_back_and_it_is_not_started_again(kitchen, capsys):
    use_resume_wrapper(kitchen)
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES, "STANDIN_RESUME_EXTRA": PASS_LINES})
    (record,) = kitchen.records()  # one helper only: the part is not started again tonight
    first, second = record["checks"]
    assert (first["then"], second["then"]) == ("sent-back", "given-back")
    assert second["passed"] is False and "expected 3, got 2" in second["failing"][0]
    assert record["end_reason"] == "checks-failed" and record["merge"] is None
    assert merges_of(kitchen.repo, kitchen.data()["integration_branch"]) == []
    assert layout.read_jsonl(kitchen.run().merges)[-1]["merged"] is False
    assert "given back: " in kitchen.run().log.read_text()


def test_a_report_naming_a_file_its_branch_does_not_change_is_sent_back_with_one_line(kitchen, capsys):
    use_resume_wrapper(kitchen, test_script="")  # the test command always passes
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES + "\nCHANGED: src/not_there.py",
                     "STANDIN_RESUME_EXTRA": PASS_LINES + "\nCHANGED: history.txt"})
    (record,) = kitchen.records()
    first, second = record["checks"]
    assert first["then"] == "sent-back" and first["failing"] == [
        "your report names src/not_there.py, which your branch does not change"]
    assert [(r["kind"], r["passed"]) for r in first["results"]] == [("tests", True), ("files", False)]
    assert first["results"][1]["not_touched"] == ["src/not_there.py"]
    message = (kitchen.run().helper(1).root / "prompt-2.md").read_text()
    assert message.count("\n- ") == 1 and "- your report names src/not_there.py, which your branch does not change" in message
    assert second["passed"] is True and second["then"] == "merged"
    assert second["results"][-1]["kind"] == "files" and second["results"][-1]["passed"] is True
    assert record["merge"] and record["end_reason"] == "finished"


def test_all_passing_on_the_first_round_merges_with_one_round(kitchen, capsys):
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES + "\nCHANGED: history.txt"})
    (record,) = kitchen.records()
    (only,) = record["checks"]
    assert (only["round"], only["passed"], only["then"], only["failing"]) == (1, True, "merged", [])
    assert [(r["kind"], r["passed"]) for r in only["results"]] == [("tests", True), ("files", True)]
    assert record["merge"] and "resumed_at" not in record
    assert not (kitchen.run().helper(1).root / "prompt-2.md").exists()
    assert "checked: 1 test passed" in kitchen.run().log.read_text()


def test_a_report_naming_no_files_is_not_a_fail(kitchen, capsys):
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES})
    (record,) = kitchen.records()
    (only,) = record["checks"]
    assert only["passed"] is True and only["results"][1]["passed"] is None and record["merge"]


def test_with_the_switch_off_a_failing_test_gives_todays_result(done_checks_off, kitchen, capsys):
    use_resume_wrapper(kitchen)
    add_list(kitchen, capsys)
    one_part_night(kitchen, PASS_LINES)
    (record,) = kitchen.records()
    run = kitchen.run()
    assert "checks" not in record and "resumed_at" not in record and record["merge"] is None
    assert record["end_reason"] == "finished"
    assert "CHANGED" not in run.helper(1).prompt.read_text()
    assert not (run.helper(1).root / "prompt-2.md").exists()
    assert "--resume" not in record["argv"] and kitchen.data()["settings"]["checks"] is False
    assert layout.read_jsonl(run.merges)[-1]["merged"] is False
    assert "check failed" not in run.log.read_text()


def test_the_prompt_asks_for_the_changed_lines_only_with_the_switch_on(kitchen, capsys):
    add_list(kitchen, capsys)
    _night(kitchen, ON)
    on_prompt = kitchen.run().helper(1).prompt.read_text()
    assert "`CHANGED: <path>`" in on_prompt and "before it counts the part done." in on_prompt
    assert kitchen.data()["settings"]["checks"] is True


def test_send_back_is_refused_outside_the_runners_own_process_and_after_the_first_round(kitchen, tmp_path):
    class Fake:
        run = layout.RunPaths(tmp_path / "run")
        data = {"runner_pid": os.getpid() + 1}
        stop_reason = None
        environ = {}
        settings = {}

        def look_for_stop(self):
            pass

    record = {"n": 1, "part": {"id": "p", "title": "t"}, "program": "claude", "session": "s", "argv": ["x", "-p", "m"],
              "worktree": str(tmp_path)}
    assert checks.send_back(Fake(), record, {"round": 1, "failing": ["x"]}) is False  # not the runner's own process
    Fake.data = {"runner_pid": os.getpid()}
    assert checks.send_back(Fake(), record, {"round": 2, "failing": ["x"]}) is False  # only the first round
    Fake.stop_reason = "stopped"
    assert checks.send_back(Fake(), record, {"round": 1, "failing": ["x"]}) is False  # the run is stopping


class ResumeNight:
    """What `send_back` and `after_merge` read of the runner's `Night`, with a run folder on disk."""

    def __init__(self, tmp, programs=("claude",), stop=None, tampered=False):
        self.run = layout.RunPaths(tmp / "run")
        self.run.helper(1).root.mkdir(parents=True, exist_ok=True)
        self.data, self.stop_reason, self.environ, self.settings = {"runner_pid": os.getpid(), "integration_worktree": str(tmp / "integration")}, stop, {}, {}
        self.kit, self.said, self.tampered, self._programs = SimpleNamespace(copy=tmp, project=tmp), [], tampered, list(programs)
        self.claude_limit = self.codex_limit = self.no_codex = False
        self.skipped = set()

    def look_for_stop(self):
        pass

    def programs(self):
        return self._programs

    def hook_tampered(self, record):
        return self.tampered

    def say(self, line):
        self.said.append(line)


def a_resumable(tmp, program="claude"):
    (tmp / "wt").mkdir(exist_ok=True)
    return {"n": 1, "part": {"id": "p", "title": "t"}, "program": program, "session": "s",
            "argv": ["claude", "--session-id", "s", "-p", "m"], "worktree": str(tmp / "wt"), "branch": "b", "checks": []}


LIMIT = "the helper's program hit its usage limit"


@pytest.mark.parametrize("program, programs, flags, settings, reason", [
    ("claude", (), {"claude_limit": True}, {}, LIMIT),
    ("codex", ("claude",), {"codex_limit": True, "no_codex": True}, {"codex": True}, LIMIT),
    ("codex", ("claude",), {"no_codex": True}, {"codex": True}, "Codex helpers are off for the rest of the night"),
    ("codex", ("claude",), {}, {}, "the run's settings do not use Codex"),
    ("claude", (), {}, {"claude": False}, "the run's settings do not use Claude"),
])
def test_a_helper_whose_program_is_off_is_not_sent_back_and_the_reason_is_true(tmp_path, monkeypatch, program, programs,
                                                                           flags, settings, reason):
    started = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    night, rnd = ResumeNight(tmp_path, programs=programs), {"round": 1, "failing": ["x"]}
    night.settings.update(settings)
    for name, value in flags.items():
        setattr(night, name, value)
    assert checks.send_back(night, a_resumable(tmp_path, program), rnd) is False
    assert rnd["not_sent_back"] == reason and started == []


def test_a_codex_helper_whose_hooks_or_settings_changed_is_not_sent_back(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    record = a_resumable(tmp_path, "codex")
    rnd = {"round": 1, "failing": ["x"]}
    night = ResumeNight(tmp_path, programs=("codex",))
    assert checks.send_back(night, record, rnd) is False  # no hooks file in the folder
    assert rnd["not_sent_back"] == "the helper's hooks or Codex settings changed"
    monkeypatch.setattr(checks.codex, "verify_hooks", lambda kit, worktree: (True, "ok"))
    rnd2 = {"round": 1, "failing": ["x"]}
    assert checks.send_back(ResumeNight(tmp_path, programs=("codex",), tampered=True), record, rnd2) is False
    assert rnd2["not_sent_back"] == "the helper's hooks or Codex settings changed" and started == []
    shutil.rmtree(tmp_path / "wt")  # a Codex helper whose folder is gone is refused for that, not for its hooks
    monkeypatch.setattr(checks.codex, "verify_hooks", lambda kit, worktree: (False, "hooks differ"))  # would refuse, if asked first
    record["argv"] = ["codex", "exec", "--json", "-s", "workspace-write", "-C", str(tmp_path / "wt"), "(the prompt: prompt.md)"]
    rnd3 = {"round": 1, "failing": ["x"]}
    assert checks.send_back(ResumeNight(tmp_path, programs=("codex",)), record, rnd3) is False
    assert rnd3["not_sent_back"] == "its folder is gone" and started == []


def a_signin_night(tmp, programs, signin_tool, record):
    """A `ResumeNight` on a laptop whose signins file holds a `school` sign-in of `signin_tool`; `record` names it the
    way the start does (id and label)."""
    from gatekeeper import signins
    (tmp / "copy.toml").write_text('name = "laptop"\n', encoding="utf-8")
    home, folder = tmp / "home", tmp / "signin-folder"
    home.mkdir(exist_ok=True)
    folder.mkdir(exist_ok=True)
    signins.add(home, signin_tool, "school", str(folder))
    night = ResumeNight(tmp, programs=programs)
    night.kit.home = home
    night.environ = {"PATH": os.environ.get("PATH", ""), "CLAUDE_CONFIG_DIR": "/the/usual/folder",
                     "CODEX_HOME": "/the/usual/codex-folder"}
    record["signin"] = {"id": signins.signin_id("laptop", signin_tool, "school"), "label": "school"}
    return night, str(folder)


def test_a_claude_helper_sent_back_is_resumed_under_its_sign_in_with_no_stored_token(tmp_path, monkeypatch):
    from gatekeeper.overnight import safety
    monkeypatch.setattr(safety, "stored_token", lambda: "stored-token-value")
    seen = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda argv, cwd, env, paths: seen.append(env) or 77)
    record = a_resumable(tmp_path)
    night, folder = a_signin_night(tmp_path, ("claude",), "claude", record)
    layout.write_json(night.run.helper(1).record, {**record, "ended_at": "t", "end_reason": "finished", "checks": []})
    assert checks.send_back(night, record, {"round": 1, "failing": ["x"]}) is True
    (env,) = seen
    assert env["CLAUDE_CONFIG_DIR"] == folder and "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert "stored-token-value" not in json.dumps(env)


def test_a_codex_helper_sent_back_is_resumed_under_its_sign_in_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(checks.codex, "verify_hooks", lambda kit, worktree: (True, "ok"))
    seen = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda argv, cwd, env, paths: seen.append(env) or 77)
    record = a_resumable(tmp_path, "codex")
    record["argv"] = ["codex", "exec", "--json", "-s", "workspace-write", "-C", str(tmp_path / "wt"), "(the prompt: prompt.md)"]
    night, folder = a_signin_night(tmp_path, ("codex",), "codex", record)
    layout.write_json(night.run.helper(1).record, {**record, "ended_at": "t", "end_reason": "finished", "checks": []})
    assert checks.send_back(night, record, {"round": 1, "failing": ["x"]}) is True
    (env,) = seen
    assert env["CODEX_HOME"] == folder


@pytest.mark.parametrize("program", ["claude", "codex"])
def test_a_helper_whose_sign_in_is_gone_is_not_resumed_on_another_account(tmp_path, monkeypatch, program):
    from gatekeeper import signins
    monkeypatch.setattr(checks.codex, "verify_hooks", lambda kit, worktree: (True, "ok"))
    started = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    record = a_resumable(tmp_path, program)
    night, _folder = a_signin_night(tmp_path, (program,), program, record)
    assert signins.drop(night.kit.home, program, "school")
    rnd = {"round": 1, "failing": ["x"]}
    assert checks.send_back(night, record, rnd) is False
    assert rnd["not_sent_back"] == "the sign-in it started under cannot be found, so it is not resumed on another account"
    assert started == []


def test_a_branch_merged_on_disk_meanwhile_is_not_resumed_and_not_given_back(tmp_path, monkeypatch):
    started, gave = [], []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    monkeypatch.setattr(checks, "give_back", lambda *a: gave.append(a))
    monkeypatch.setattr(checks.claude, "helper_env", lambda environ, cmd, signin=None: {})  # no Keychain read here
    night = ResumeNight(tmp_path)
    record = a_resumable(tmp_path)
    layout.write_json(night.run.helper(1).record, {**record, "checks": [], "merge": {"commit": "abc", "at": "t"}})
    result = {"merged": False, "commit": None, "tests_passed": None, "reason": "r"}
    more = checks.More({"kind": "files", "passed": False, "line": "gone"}, checks.StepPlan(), 0)
    assert checks.after_merge(night, record, result, more) is False
    assert started == [] and gave == []
    saved = layout.read_json(night.run.helper(1).record)
    assert saved["merge"]["commit"] == "abc" and saved["checks"][0]["then"] == "merged"


def test_a_merge_click_that_finished_before_the_send_back_is_not_given_back_and_keeps_its_merge(tmp_path, monkeypatch):
    """The real click's order: `merge` written to the disk record and the helper's folder removed."""
    started = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    monkeypatch.setattr(checks.claude, "helper_env", lambda environ, cmd, signin=None: {})  # no Keychain read here
    night = ResumeNight(tmp_path)
    record = a_resumable(tmp_path)
    layout.write_json(night.run.helper(1).record, {**record, "checks": [], "merge": {"commit": "abc", "at": "t"}})
    shutil.rmtree(tmp_path / "wt")
    result = {"merged": False, "commit": None, "tests_passed": None, "reason": "r"}
    more = checks.More({"kind": "files", "passed": False, "line": "gone"}, checks.StepPlan(), 0)
    assert checks.after_merge(night, record, result, more) is False
    assert started == [] and cards.load(night.run) == []  # no note commit, no card
    assert not any("given back" in line or "Talk" in line for line in night.said), night.said
    saved = layout.read_json(night.run.helper(1).record)
    assert saved["merge"]["commit"] == "abc" and saved["checks"][0]["then"] == "merged"
    assert "given_back" not in saved and saved.get("end_reason") != "checks-failed" and night.skipped == set()
    assert not (night.run.helper(1).root / "prompt-2.md").exists()


def _click_data(tmp):
    return {"project": str(tmp), "home": str(tmp), "integration_branch": "main", "settings": {"test": "true"},
            "integration_worktree": str(tmp / "integration")}


def test_the_send_back_holds_the_merge_lock_while_it_starts_the_helper_and_a_click_then_refuses(tmp_path, monkeypatch):
    held = []
    lock_file = tmp_path / "integration.lock"

    def spawn(argv, cwd, env, paths):
        with open(lock_file, "a") as other:  # a second open file: blocked while the send-back holds the lock
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
                fcntl.flock(other, fcntl.LOCK_UN)
            except BlockingIOError:
                held.append(True)
        return 4242

    monkeypatch.setattr(checks.procs, "spawn_stamped", spawn)
    monkeypatch.setattr(checks.claude, "helper_env", lambda environ, cmd, signin=None: {})
    monkeypatch.setattr(agentroutes.layout, "find_kit", lambda project, home: SimpleNamespace(copy=tmp_path))
    night, record = ResumeNight(tmp_path), a_resumable(tmp_path)
    layout.write_json(night.run.helper(1).record, {**record, "ended_at": "t", "end_reason": "finished", "checks": []})
    rnd = {"round": 1, "failing": ["x"]}
    assert checks.send_back(night, record, rnd) is True
    assert held == [True]
    saved = layout.read_json(night.run.helper(1).record)
    assert saved["ended_at"] is None and saved["pid"] == 4242
    # the click that comes next sees the helper running again and merges nothing
    result = agentroutes._click_merge(night.run, _click_data(tmp_path), 1)
    assert result == {"merged": False, "commit": None, "tests_passed": None, "reason": "It is still working"}
    assert not night.run.merges.exists() and layout.read_json(night.run.helper(1).record) == saved
    assert (tmp_path / "wt").is_dir()


def test_a_click_that_holds_the_merge_lock_first_and_merges_stops_the_send_back_from_starting_the_helper(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    monkeypatch.setattr(checks.claude, "helper_env", lambda environ, cmd, signin=None: {})
    night, record = ResumeNight(tmp_path), a_resumable(tmp_path)
    paths = night.run.helper(1)
    layout.write_json(paths.record, {**record, "ended_at": "t", "end_reason": "finished", "checks": []})
    rnd, out = {"round": 1, "failing": ["x"]}, []
    thread = threading.Thread(target=lambda: out.append(checks.send_back(night, record, rnd)), daemon=True)  # a deadlock fails the test, never hangs pytest
    with merge.merge_lock(tmp_path / "integration"):
        thread.start()
        thread.join(1.0)
        assert thread.is_alive()  # the send-back waits for the click's lock
        layout.write_json(paths.record, {**layout.read_json(paths.record), "merge": {"commit": "abc", "at": "t"}})
        shutil.rmtree(tmp_path / "wt")
    thread.join(30)
    assert not thread.is_alive() and out == [False]
    assert started == [] and rnd["then"] == "merged" and record["merge"]["commit"] == "abc"
    assert layout.read_json(paths.record)["merge"]["commit"] == "abc"


def test_a_merge_that_appears_between_the_two_re_reads_in_the_send_back_stops_the_start(tmp_path, monkeypatch):
    """The second re-read is the one under the lock that also starts the helper: the Claude settings read (just
    before it) writes the `merge`, and the helper is not started, nothing is given back."""
    started, gave = [], []
    monkeypatch.setattr(checks.procs, "spawn_stamped", lambda *a, **k: started.append(a) or 1)
    monkeypatch.setattr(checks, "give_back", lambda *a: gave.append(a))
    night, record = ResumeNight(tmp_path), a_resumable(tmp_path)
    paths = night.run.helper(1)
    layout.write_json(paths.record, {**record, "ended_at": "t", "end_reason": "finished", "checks": []})

    def settings_read(environ, cmd, signin=None):  # a click merges after the first re-read and before the start
        layout.write_json(paths.record, {**layout.read_json(paths.record), "merge": {"commit": "abc", "at": "t"}})
        return {}

    monkeypatch.setattr(checks.claude, "helper_env", settings_read)
    result = {"merged": False, "commit": None, "tests_passed": None, "reason": "r"}
    more = checks.More({"kind": "files", "passed": False, "line": "gone"}, checks.StepPlan(), 0)
    assert checks.after_merge(night, record, result, more) is False
    assert started == [] and gave == [] and not (paths.root / "prompt-2.md").exists()
    saved = layout.read_json(paths.record)
    assert saved["merge"]["commit"] == "abc" and saved["checks"][0]["then"] == "merged" and saved["ended_at"] == "t"
    assert not any("given back" in line or "sent back" in line for line in night.said), night.said


def test_a_passing_round_keeps_a_merge_a_person_wrote_to_the_disk_record(tmp_path):
    night, record = ResumeNight(tmp_path), a_resumable(tmp_path)
    layout.write_json(night.run.helper(1).record, {**record, "merge": {"commit": "abc", "at": "t"}})
    result = {"merged": False, "commit": None, "tests_passed": True, "reason": "r"}
    more = checks.More(None, checks.StepPlan(), 0)
    more.results = [{"kind": "tests", "passed": True, "line": "ok"}]
    assert checks.after_merge(night, record, result, more) is False
    saved = layout.read_json(night.run.helper(1).record)
    assert saved["merge"]["commit"] == "abc" and saved["checks"][0]["passed"] is True


def test_the_runner_keeps_a_merge_a_person_wrote_to_the_disk_record_during_its_own_merge(kitchen, capsys, monkeypatch):
    real = runner.merge.try_merge

    def meanwhile(*args, **kw):  # the run's merge does not merge; a click's merge reaches the disk record meanwhile
        result = real(*args, **kw)
        path = kitchen.run().helper(1).record
        layout.write_json(path, {**layout.read_json(path), "merge": {"commit": "abc", "at": "t"}})
        return dict(result, merged=False, commit=None, reason="not merged for this test")

    monkeypatch.setattr(runner.merge, "try_merge", meanwhile)
    assert foreground(kitchen, parts=(CHOICE_MATCH,)) == 0, say(capsys)
    (record,) = kitchen.records()
    assert record["merge"]["commit"] == "abc"


LINE_1 = {"n": 1, "branch": "b", "merged": False, "at": "2026-12-10T10:00:00Z"}


def _guard(merges, **record):
    data = {"settings": {"test": "pytest"}}
    rec = {"n": 1, "branch": "b", "ended_at": "2026-12-10T10:30:00Z", "end_reason": "finished", "pid": None, **record}
    return agentroutes._merge_state(data, rec, merges, None, True)


def test_merge_stays_off_for_a_sent_back_helper_until_the_runs_second_merge_line_exists():
    resumed = {"resumed_at": "2026-12-10T10:20:00Z"}
    state, _info, ok, why = _guard([LINE_1], **resumed)  # round 1's line only: the run has not tried its second merge
    assert (state, ok, why) == ("finished", False, agentroutes.RUNNER_MERGES)
    second = {**LINE_1, "at": "2026-12-10T10:31:00Z"}
    assert _guard([LINE_1, second], **resumed)[2:] == (True, None)  # a line at or after resumed_at
    stale = {**LINE_1, "at": "2026-12-10T10:10:00Z"}
    assert _guard([LINE_1, stale], **resumed)[2] is False  # a second line from before the resume does not count
    assert _guard([LINE_1, {**LINE_1, "at": "garbage"}], **resumed)[2] is False  # a time that cannot be read does not count
    bad = {**LINE_1, "at": "garbage"}
    assert _guard([LINE_1, bad, second], **resumed)[2] is True  # one bad time does not hide a later good line
    assert _guard([LINE_1])[2] is True  # a helper never sent back: any line means the run has tried


def test_a_merge_refused_for_safety_is_not_sent_back(tmp_path, monkeypatch):
    sent, gave = [], []
    monkeypatch.setattr(checks, "send_back", lambda *a: sent.append(a) or True)
    monkeypatch.setattr(checks, "give_back", lambda night, record, rnd: gave.append(rnd))
    night, record = ResumeNight(tmp_path), a_resumable(tmp_path)
    result = {"merged": False, "commit": None, "tests_passed": None, "reason": "r", "card_question": "q?", "card_why": "w"}
    more = checks.More({"kind": "files", "passed": False, "line": "gone"}, checks.StepPlan(), 0)
    assert checks.after_merge(night, record, result, more) is False
    assert sent == [] and gave[0]["then"] == "given-back" and gave[0]["not_sent_back"] == "the merge was refused for safety"


def test_the_claude_resume_list_changes_only_the_prompt_and_the_session_flag():
    argv = claude.build_argv("claude", "the prompt", "sess-1", "m", "/sock", None, None, ())
    new = checks.claude_resume_argv(argv, "the message")
    assert new[new.index("-p") + 1] == "the message" and "--session-id" not in new
    assert new[new.index("--resume") + 1] == "sess-1"
    rest = [a for a in argv if a not in ("--session-id", "the prompt")]
    assert [a for a in new if a not in ("--resume", "the message")] == rest
    assert checks.claude_resume_argv(["claude", "--session-id", "s"], "m") is None  # no -p


def test_the_codex_resume_list_keeps_the_no_network_flags_and_gives_the_sandbox_back_as_config(tmp_path):
    argv = codex.build_argv("codex", "(the prompt: prompt.md)", tmp_path, "gpt-5.5", ["-c", "model_provider=\"standin\""])
    new = checks.codex_resume_argv(argv, "thread-1", "the message")
    at = new.index("exec")
    assert new[at:at + 3] == ["exec", "resume", "thread-1"] and new[-1] == "the message"
    assert "-s" not in new and "-C" not in new and "workspace-write" not in new  # `resume` takes neither
    assert "sandbox_workspace_write.network_access=false" in new
    assert new[new.index('sandbox_mode="workspace-write"') - 1] == "-c"
    assert "--dangerously-bypass-hook-trust" in new and "--json" in new and "gpt-5.5" in new
    assert "(the prompt: prompt.md)" not in new
    assert checks.codex_resume_argv(["codex"], "t", "m") is None


# ---- a Codex helper resumed through `codex exec resume` ---------------------------------------

@needs_codex
def test_a_codex_helper_is_resumed_in_the_same_thread_with_the_workspace_write_sandbox_and_no_network(
        world, ups, monkeypatch):
    import signal
    from test_overnight_codex import REAL_CODEX, context, git, shared_repo, wait_until
    from test_hooks import sign, start
    from test_changes import first
    up = start(world, ups)
    sign(world, up, first())
    repo = shared_repo(world)
    wt = world.tmp / "wt"
    git("worktree", "add", "-q", "-b", "overnight/x/part", str(wt), cwd=repo)
    codex_home = world.tmp / "codex-home"
    codex_home.mkdir()
    standin = Standin(world.tmp)
    extra_env = {"OPENAI_API_KEY": "dummy", "CODEX_HOME": str(codex_home)}
    ctx = context(world, repo, wt, world.tmp / "run", world.tmp / "home", settings={"codex_cmd": REAL_CODEX},
                  environ={**os.environ, **extra_env})
    paths = ctx.run.helper(1)
    real_env = codex.helper_env
    monkeypatch.setattr(codex, "helper_env", lambda environ: {**real_env(environ), **extra_env})  # the stand-in's dummy key

    class Night:  # what `send_back` reads of the runner's `Night`
        data = {"runner_pid": os.getpid()}
        stop_reason = None
        environ = {**os.environ, **extra_env}
        settings = {}
        run = ctx.run
        kit = ctx.kit

        def look_for_stop(self):
            pass

        def programs(self):
            return ["codex"]

        def hook_tampered(self, record):
            return False

        def say(self, line):
            self.said = line

    pids = []
    try:
        record = codex.start_with(ctx, model="gpt-5.5", extra=standin.flags(), env_extra=extra_env)
        pids.append(record["pid"])
        wait_until(paths.exit.is_file, "the first turn to end")
        assert codex.end_reason(paths) == "finished"
        record["session"] = codex.thread_id(paths)
        record["ended_at"], record["end_reason"] = layout.utc_now(), "finished"
        rnd = {"round": 1, "failing": ["the run's test command failed: expected 3, got 2"]}
        night = Night()
        assert checks.send_back(night, record, rnd) is True
        pids.append(record["pid"])
        assert night.said.endswith("sent back once: the run's test command failed: expected 3, got 2")
        wait_until(paths.exit.is_file, "the resumed turn to end")
        assert codex.end_reason(paths) == "finished", paths.stderr.read_text()
        # the same thread: its history was sent again with the new message on the end
        assert record["argv"][record["argv"].index("exec") + 1:record["argv"].index("exec") + 3] == ["resume", record["session"]]
        assert record["ended_at"] is None and record["pid"] == pids[1] and record["resumed_at"]
        assert (paths.root / "exit-1.json").is_file()
        stream = [json.loads(line) for _, line in procs.read_stamped(paths.stream) if line.startswith("{")]
        assert sum(e.get("type") == "turn.completed" for e in stream) == 2
        requests = sorted(standin.out.glob("request-*.json"))
        last = json.loads(requests[-1].read_text())
        text = json.dumps(last)
        assert "expected 3, got 2" in text
        # the resumed turn was told the sandbox as the first start had it
        assert "workspace-write" in text and "Network access is restricted" in text, text[:3000]
        # what Codex itself recorded for each turn (first start and resumed turn): the sandbox and the network
        policies = [json.loads(line)["payload"]["sandbox_policy"]
                    for rollout in sorted(codex_home.glob("sessions/**/rollout-*.jsonl"))
                    for line in rollout.read_text().splitlines() if '"turn_context"' in line[:80]]
        assert len(policies) == 2, policies
        assert all(p["type"] == "workspace-write" and p["network_access"] is False for p in policies), policies
        first_text = json.dumps(json.loads(requests[0].read_text()))
        assert "workspace-write" in first_text and "Network access is restricted" in first_text
    finally:
        standin.stop()
        for pid in pids:
            if pid and procs.any_left(pid):
                try:
                    os.killpg(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


# ---- a demo step's test, and the stop time on a resumed helper ------------------------------

@pytest.fixture
def demo_world(tmp_path_factory, monkeypatch):
    """A real world with a current demo whose first step shows the part `CAL`; the demo tests switch is on."""
    monkeypatch.setattr(test_changes, "HELPER_ALLOW", [*test_changes.HELPER_ALLOW, *demotests.SLIP_LINES])
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests,done_checks")
    monkeypatch.setattr(merge.safety, "stored_token", lambda: None)
    monkeypatch.setattr(merge.safety, "key_texts", lambda copy, config=None: [])
    w = World(tmp_path_factory.mktemp("demo"))
    make_demo(w)
    yield w
    w.close_all()


def a_merge_of_a_branch_with(tmp_path, demo_world, branch_files, tests_toml, monkeypatch):
    """A part `CAL` on a branch `h1` of a real repo whose own `demo-tests/tests.toml` is `tests_toml`; the round the
    run makes at the merge (`more_for`'s parts and `after_merge`), with `send_back` only recorded."""
    repo = make_repo(tmp_path)
    (repo / "demo-tests").mkdir()
    (repo / "demo-tests" / "tests.toml").write_text(tests_toml)
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "tests", cwd=repo)
    branch_with(repo, "h1", branch_files)
    night = ResumeNight(tmp_path)
    night.kit, night.settings = SimpleNamespace(copy=demo_world.laptop, project=repo), {"idea": None, "test": "true"}
    asked = []
    monkeypatch.setattr(checks, "send_back", lambda n, record, rnd: asked.append(rnd) or True)
    record = {"n": 1, "part": {"id": CAL, "title": "Calendar"}, "branch": "h1", "checks": []}
    plan = checks.step_plan(demo_world.laptop, repo, CAL, None, "true")
    more = checks.More({"kind": "files", "passed": True, "named": [], "not_touched": [], "line": "ok"}, plan, 0)
    result = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", more_checks=more)
    sent = checks.after_merge(night, record, result, more)
    return repo, record, result, sent, asked


def test_a_failing_demo_step_test_keeps_the_merge_out_and_asks_for_a_send_back_with_its_line(tmp_path, demo_world,
                                                                                         monkeypatch):
    toml = f'[steps."{S1}"]\nrun = "echo no-calendar; exit 1"\nlimit = 30\n'
    repo, record, result, sent, asked = a_merge_of_a_branch_with(tmp_path, demo_world, {"b.txt": "b\n"}, toml, monkeypatch)
    line = "the test of demo step 1 (\u201cOpen the background saver\u201d) failed: no-calendar"
    assert result["merged"] is False and result["reason"] == line
    (rnd,) = record["checks"]
    assert (rnd["round"], rnd["passed"], rnd["failing"], rnd["then"]) == (1, False, [line], "sent-back")
    assert [r["kind"] for r in rnd["results"]] == ["tests", "files", "step"] and rnd["results"][2]["step"] == S1
    assert sent is True and asked == [rnd]  # the helper is asked to resume with that line
    assert not (repo / "b.txt").exists() and git("status", "--porcelain", cwd=repo).strip() == ""


def test_a_branch_that_edits_the_demo_tests_file_does_not_change_its_own_check(tmp_path, demo_world, monkeypatch):
    toml = f'[steps."{S1}"]\nrun = "echo still-failing; exit 1"\nlimit = 30\n'
    edited = f'[steps."{S1}"]\nrun = "true"\nlimit = 30\n'
    repo, record, result, sent, asked = a_merge_of_a_branch_with(
        tmp_path, demo_world, {"b.txt": "b\n", "demo-tests/tests.toml": edited}, toml, monkeypatch)
    (rnd,) = record["checks"]
    assert result["merged"] is False and rnd["passed"] is False
    assert rnd["failing"] == ["the test of demo step 1 (\u201cOpen the background saver\u201d) failed: still-failing"]
    assert (repo / "demo-tests" / "tests.toml").read_text() == toml and asked == [rnd]


def test_a_resumed_helper_is_stopped_by_the_stop_time_and_nothing_more_is_resumed(kitchen, capsys):
    use_resume_wrapper(kitchen)
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    held = RESUME_WRAPPER.replace('time.sleep(float(os.environ.get("STANDIN_HOLD", "0")))',
                                  'time.sleep(float(os.environ.get("STANDIN_RESUME_HOLD", "0")) if "--resume" in args else 0)')
    assert held != RESUME_WRAPPER
    before = held
    held = held.replace('time.sleep(float(os.environ.get("STANDIN_RESUME_HOLD", "0")) if "--resume" in args else 0)',
                        'open("resumed-work.txt", "w").write("written by the resumed helper\\n") if "--resume" in args else None\n'
                        'time.sleep(float(os.environ.get("STANDIN_RESUME_HOLD", "0")) if "--resume" in args else 0)')
    assert held != before  # the resumed helper writes a file of its own before it holds
    wrap.write_text(held)
    add_list(kitchen, capsys)
    until = (datetime.now() + timedelta(seconds=75)).isoformat(timespec="seconds")  # round 1 and its merge need time on a slow machine
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), until=until),
                       env={**ON, "STANDIN_RESULT_EXTRA": PASS_LINES, "STANDIN_RESUME_EXTRA": PASS_LINES,
                            "STANDIN_RESUME_HOLD": "300"})
    assert done.returncode == 0, done.stdout + done.stderr
    (record,) = kitchen.records()  # one helper: the part is not started again
    assert kitchen.data()["stop_reason"] == "stop-time"
    assert record["resumed_at"] and record["end_reason"] == "stop-time" and record["wip_commit"]
    assert [r["then"] for r in record["checks"]] == ["sent-back"]  # no second round: nothing more was resumed
    # the stop-time end committed the resumed helper's own work: a second commit that round 1's commit cannot hold
    branch, last = record["branch"], git("rev-parse", record["branch"], cwd=kitchen.repo).strip()
    assert record["wip_commit"] == last
    assert git("show", f"{last}:resumed-work.txt", cwd=kitchen.repo) == "written by the resumed helper\n"
    first = git("rev-parse", f"{last}^", cwd=kitchen.repo).strip()
    assert first != last and subprocess.run(["git", "-C", str(kitchen.repo), "cat-file", "-e", f"{first}:resumed-work.txt"]).returncode != 0
    assert not procs.any_left(record["pid"]) and record["merge"] is None
    assert (kitchen.run().helper(1).root / "prompt-2.md").is_file() and not (kitchen.run().helper(1).root / "prompt-3.md").exists()
