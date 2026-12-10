"""The All-Nighter's Codex helper (`gatekeeper.overnight.codex`): the hook check, the command line, the
environment, the claim and the end, then one whole helper against a real running `up`.

The whole helper runs the real `codex exec` with a stand-in model server (`tools/overnight-check/
standin_codex_model.py`) in a scratch `CODEX_HOME`: no login, no model use. Every process (`up`, the
stand-in, Codex) is stopped by its process id or group id."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import hooks
from gatekeeper.launcher import LAUNCHER
from gatekeeper.overnight import codex, layout, procs, prompt
from gatekeeper.overnight.layout import HelperContext, HelperPaths, Kit, RunPaths
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_app_writes import free_port
from test_changes import JONATHAN, first
from test_hooks import CHOICE_MATCH, cli, git, sign, start, world  # noqa: F401
from test_shared_hooks import COMMIT, commit_all, install, repo_with_commit

ROOT = Path(__file__).resolve().parents[1]
STANDIN = ROOT / "tools" / "overnight-check" / "standin_codex_model.py"
PART = {"id": CHOICE_MATCH, "title": "History"}


def kit_of(repo: Path, home: Path) -> Kit:
    return layout.find_kit(repo, home)


def shared_repo(world, mode="tell"):
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, mode, "--shared", "--codex")
    assert done.returncode == 0, done.stderr
    commit_all(repo)
    return repo


def edit_hooks(repo: Path, change):
    path = repo / ".codex" / "hooks.json"
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data, indent=2) + "\n")


# ---- verify_hooks ----------------------------------------------------------------------------

def test_verify_hooks_passes_the_kits_own_shared_install(world):
    repo = shared_repo(world)
    ok, line = codex.verify_hooks(kit_of(repo, world.tmp / "home"), repo)
    assert ok, line
    assert "\n" not in line


def test_verify_hooks_holds_in_a_worktree_made_from_the_commit(world):
    repo = shared_repo(world)
    wt = world.tmp / "wt"
    git("worktree", "add", "-q", "-b", "overnight/x/part", str(wt), cwd=repo)
    ok, line = codex.verify_hooks(kit_of(repo, world.tmp / "home"), wt)
    assert ok, line


def test_verify_hooks_fails_on_an_extra_entry(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    mine = {"hooks": [{"type": "command", "command": "echo mine", "timeout": 5}]}
    edit_hooks(repo, lambda d: d["hooks"]["PreToolUse"].append(mine))
    ok, line = codex.verify_hooks(kit, repo)
    assert not ok and "\n" not in line
    # an event of the person's own is no better
    edit_hooks(repo, lambda d: d["hooks"]["PreToolUse"].pop())
    assert codex.verify_hooks(kit, repo)[0]
    edit_hooks(repo, lambda d: d["hooks"].update({"Notification": [mine]}))
    assert not codex.verify_hooks(kit, repo)[0]
    edit_hooks(repo, lambda d: (d["hooks"].pop("Notification"), d.update({"other": 1})))
    assert not codex.verify_hooks(kit, repo)[0]


def test_verify_hooks_fails_on_a_missing_entry_or_a_changed_command(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    edit_hooks(repo, lambda d: d["hooks"].pop("Stop"))
    assert not codex.verify_hooks(kit, repo)[0]
    repo2 = repo_with_commit(world.tmp, "second")
    assert install(repo2, world, "tell", "--shared", "--codex").returncode == 0
    kit2 = kit_of(repo2, world.tmp / "home")
    edit_hooks(repo2, lambda d: d["hooks"]["Stop"][0]["hooks"][0].update(command="echo hi"))
    assert not codex.verify_hooks(kit2, repo2)[0]


def test_verify_hooks_fails_on_a_changed_launcher(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    (repo / ".relate-hook").write_text(LAUNCHER + "echo extra\n")
    ok, line = codex.verify_hooks(kit, repo)
    assert not ok and ".relate-hook" in line
    (repo / ".relate-hook").unlink()
    assert not codex.verify_hooks(kit, repo)[0]


def test_verify_hooks_fails_with_no_file_and_with_no_kit_file_for_the_clone(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    kit_file = repo / ".git" / "relate-kit.env"
    kept = kit_file.read_text()
    kit_file.unlink()
    ok, line = codex.verify_hooks(kit, repo)
    assert not ok and "kit file" in line
    kit_file.write_text(kept)
    assert codex.verify_hooks(kit, repo)[0]
    (repo / ".codex" / "hooks.json").unlink()
    ok, line = codex.verify_hooks(kit, repo)
    assert not ok and "hooks.json" in line


def test_verify_hooks_fails_when_the_kit_names_another_copy(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    other = Kit(**{**kit.__dict__, "copy": world.tmp / "elsewhere"})
    ok, line = codex.verify_hooks(other, repo)
    assert not ok and "another copy" in line


def test_verify_hooks_fails_when_the_codex_config_mentions_hooks(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    (repo / ".codex" / "config.toml").write_text('[hooks]\nfoo = "bar"\n')
    assert not codex.verify_hooks(kit, repo)[0]


def test_verify_hooks_local_form(world):
    repo = repo_with_commit(world.tmp)
    done = cli("install", str(repo), "--copy", str(world.laptop), "--person", JONATHAN, "--mode", "tell", "--codex", cwd=repo)
    assert done.returncode == 0, done.stderr
    kit = Kit(project=repo, home=world.tmp / "home", copy=world.laptop.resolve(), mode="tell", person=JONATHAN,
              python=sys.executable, src=str(ROOT / "src"), relate=None)
    ok, line = codex.verify_hooks(kit, repo)
    assert ok, line
    # a different mode, copy or person is not this kit's
    for change in ({"mode": "stop"}, {"person": "someone"}, {"copy": world.tmp / "elsewhere"}):
        other = Kit(**{**kit.__dict__, **change})
        assert not codex.verify_hooks(other, repo)[0], change
    edit_hooks(repo, lambda d: d["hooks"]["SessionStart"][0]["hooks"][0].update(
        command=d["hooks"]["SessionStart"][0]["hooks"][0]["command"] + "; echo more"))
    assert not codex.verify_hooks(kit, repo)[0]


def test_verify_hooks_fails_with_any_codex_config(world):
    repo = shared_repo(world)
    kit = kit_of(repo, world.tmp / "home")
    (repo / ".codex" / "config.toml").write_text('model = "x"\n')
    ok, line = codex.verify_hooks(kit, repo)
    assert not ok
    assert line == "this project has its own .codex/config.toml, which the run does not trust overnight"


# ---- the command line and the environment ----------------------------------------------------

def test_build_argv_has_the_flags(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    here = str(wt.resolve())
    argv = codex.build_argv("codex", "THE PROMPT", wt, None)
    assert argv[:4] == ["codex", "exec", "--json", "-s"] and argv[4] == "workspace-write"
    assert argv[argv.index("-C") + 1] == here
    assert "--ignore-user-config" in argv and "--dangerously-bypass-hook-trust" in argv
    assert argv[argv.index("--disable") + 1] == "plugins"  # a plugin's hooks would be trusted by the bypass too
    assert "--ephemeral" not in argv and "-m" not in argv
    assert "check_for_update_on_startup=false" in argv
    assert argv[argv.index("sandbox_workspace_write.network_access=false") - 1] == "-c"
    assert 'projects={"%s"={trust_level="trusted"}}' % here in argv
    assert argv[-1] == "THE PROMPT"
    with_model = codex.build_argv("codex", "P", wt, "gpt-x", extra=["-c", "a=1"])
    assert with_model[with_model.index("-m") + 1] == "gpt-x"
    assert with_model[-3:] == ["-c", "a=1", "P"]


def test_helper_env_uses_the_login_not_a_key():
    before = {"PATH": "/bin", "CODEX_HOME": "/somewhere", "OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "u", "X": "1"}
    env = codex.helper_env(before)
    assert "OPENAI_API_KEY" not in env and "OPENAI_BASE_URL" not in env
    assert env["CODEX_HOME"] == "/somewhere" and env["PATH"] == "/bin" and env["X"] == "1"
    assert env["DO_NOT_TRACK"] == "1" and env["RELATE_NO_BROWSER"] == "1"
    assert "OPENAI_API_KEY" in before  # the argument is not changed


def test_helper_env_has_no_git_github_or_registry_login():
    before = {"PATH": "/bin", "SSH_AUTH_SOCK": "/a", "GH_TOKEN": "g", "NPM_TOKEN": "n", "TWINE_PASSWORD": "t"}
    env = codex.helper_env(before)
    for name in ("SSH_AUTH_SOCK", "GH_TOKEN", "NPM_TOKEN", "TWINE_PASSWORD"):
        assert name not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["NPM_CONFIG_USERCONFIG"] == "/dev/null"
    assert env["GIT_CONFIG_KEY_0"] == "credential.helper" and env["PATH"] == "/bin"


def test_claim_text_is_the_form_the_hook_performs(world):
    kit = Kit(project=world.tmp, home=world.tmp, copy=world.laptop, mode="tell", person=JONATHAN,
              python=sys.executable, src=str(ROOT / "src"), relate=None)
    text = codex.claim_text(kit, {"id": CHOICE_MATCH, "title": 'Shift "tables" $HOME `x` \\ end'})
    assert text is not None and hooks.helper_form(text) and "--session" not in text
    assert f"--choice {CHOICE_MATCH} " in text
    parsed = hooks.parse_helper_command(text)
    assert parsed is not None and parsed[1].choice == CHOICE_MATCH
    assert '"' not in parsed[1].title and "$" not in parsed[1].title and "`" not in parsed[1].title
    assert codex.claim_text(kit, {"id": "a; rm -rf x", "title": "t"}) is None or hooks.helper_form(
        codex.claim_text(kit, {"id": "a; rm -rf x", "title": "t"}))


# ---- start refuses, end_reason ---------------------------------------------------------------

def context(world, repo, wt, run_root, home, settings=None, environ=None, ctx_part=None) -> HelperContext:
    return HelperContext(kit=kit_of(repo, home), run=RunPaths(run_root), n=1, part=ctx_part or dict(PART),
                         version={"id": "version-laptop-v1", "sentence": "you paste earlier copies from the keyboard, not from an app", "signer": JONATHAN},
                         worktree=wt, branch="overnight/x/part",
                         settings={"codex_cmd": "codex", "test": None, **(settings or {})},
                         environ=environ if environ is not None else dict(os.environ))


def test_start_refuses_when_the_hooks_are_not_the_kits(world):
    repo = shared_repo(world)
    edit_hooks(repo, lambda d: d["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "echo x"}]}))
    ctx = context(world, repo, repo, world.tmp / "run", world.tmp / "home")
    record = codex.start(ctx)
    assert record["end_reason"] == "claim-missing" and record["pid"] is None and record["program"] == "codex"
    assert record["ended_at"] and record["session"] is None
    paths = ctx.run.helper(1)
    assert json.loads(paths.record.read_text()) == record
    assert not paths.stream.exists() and not paths.prompt.exists()
    assert "not started" in (ctx.run.log).read_text()
    assert record["claim_line"].startswith("did not start: ") and "hook" in record["claim_line"]


def test_start_refused_for_a_codex_config_carries_the_reason(world):
    repo = shared_repo(world)
    (repo / ".codex" / "config.toml").write_text("[sandbox_workspace_write]\nnetwork_access = true\n")
    ctx = context(world, repo, repo, world.tmp / "run", world.tmp / "home")
    record = codex.start(ctx)
    assert record["end_reason"] == "claim-missing" and record["pid"] is None
    assert record["claim_line"] == ("did not start: this project has its own .codex/config.toml, "
                                    "which the run does not trust overnight")


def write_stream(paths: HelperPaths, events, code=0):
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.stream.write_text("".join(f"2026-12-05T10:00:00.000Z\t{json.dumps(e)}\n" for e in events))
    if code is not None:
        paths.exit.write_text(json.dumps({"code": code, "at": "2026-12-05T10:00:01Z"}))


def message(text):
    return {"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": text}}


def test_end_reason_reads_the_stream_and_the_exit(tmp_path):
    paths = HelperPaths(tmp_path / "h")
    paths.root.mkdir()
    assert codex.end_reason(paths) is None  # nothing yet
    started = [{"type": "thread.started", "thread_id": "t1"}, {"type": "turn.started"}]
    done = {"type": "turn.completed", "usage": {}}
    write_stream(paths, started + [message("all done"), done], code=None)
    assert codex.end_reason(paths) is None  # running: no exit.json
    write_stream(paths, started + [message("all done"), done], code=0)
    assert codex.end_reason(paths) == "finished"
    write_stream(paths, started + [message("all done"), done], code=1)
    assert codex.end_reason(paths) == "error"
    write_stream(paths, started + [message("x"), {"type": "turn.failed", "error": {"message": "no"}}], code=0)
    assert codex.end_reason(paths) == "error"
    write_stream(paths, started, code=0)
    assert codex.end_reason(paths) == "error"  # no turn completed
    write_stream(paths, started + [message("did most\nNEEDS A PERSON: which name?"), done], code=0)
    assert codex.end_reason(paths) == "needs-person"
    write_stream(paths, started + [message("NEEDS A PERSON: which name?"), message("fixed it myself"), done], code=0)
    assert codex.end_reason(paths) == "finished"  # only the last message counts
    write_stream(paths, started + [message("NEEDS A PERSON: which name?"), done], code=2)
    assert codex.end_reason(paths) == "error"
    assert "stopped" not in {codex.end_reason(paths)}


def test_thread_id_and_claim_seen_wait_for_the_thread(world, tmp_path):
    repo = shared_repo(world)
    ctx = context(world, repo, repo, tmp_path / "run", world.tmp / "home")
    paths = ctx.run.helper(1)
    record = {"n": 1, "part": dict(PART), "program": "codex", "session": None}
    assert codex.claim_seen(ctx, record)[0] is None
    write_stream(paths, [{"type": "turn.started"}], code=None)
    assert codex.claim_seen(ctx, record)[0] is None and record["session"] is None


def command_done(command, status="completed"):
    return {"type": "item.completed", "item": {"id": "c", "type": "command_execution", "command": command,
                                               "aggregated_output": "", "exit_code": 0, "status": status}}


def test_claim_seen_is_false_once_work_finished_with_no_task(world, tmp_path, monkeypatch):
    monkeypatch.setattr(codex, "_agent_took", lambda copy, session, part_id: False)  # the graph read, stood in for
    repo = shared_repo(world)
    ctx = context(world, repo, repo, tmp_path / "run", world.tmp / "home")
    paths = ctx.run.helper(1)
    record = {"n": 1, "part": dict(PART), "program": "codex", "session": None}
    started = [{"type": "thread.started", "thread_id": "t9"}, {"type": "turn.started"}]
    write_stream(paths, started, code=None)
    assert codex.claim_seen(ctx, record)[0] is None  # nothing finished yet
    write_stream(paths, started + [{"type": "item.started", "item": {"type": "command_execution", "command": "ls"}}], code=None)
    assert codex.claim_seen(ctx, record)[0] is None  # started is not finished
    claim = codex.claim_text(ctx.kit, PART)
    write_stream(paths, started + [command_done(f"/bin/zsh -lc '{claim}'")], code=None)
    assert codex.claim_seen(ctx, record)[0] is None  # the claim command itself does not count
    write_stream(paths, started + [command_done("/bin/zsh -lc 'ls'")], code=None)
    assert codex.claim_seen(ctx, record)[0] is False  # still running, yet already working unclaimed
    write_stream(paths, started + [{"type": "item.completed", "item": {"id": "f", "type": "file_change", "changes": []}}], code=None)
    assert codex.claim_seen(ctx, record)[0] is False


# ---- a whole helper --------------------------------------------------------------------------

def _real_codex() -> str | None:
    """The `codex` on the PATH that is not conftest's stub (the stub is first on every test's PATH)."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        found = shutil.which("codex", path=folder) if folder else None
        if found and "stub codex" not in Path(found).read_text(errors="ignore")[:200]:
            return found
    return None


REAL_CODEX = _real_codex()
needs_codex = pytest.mark.skipif(REAL_CODEX is None, reason="codex is not on the PATH")


def wait_until(check, what, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


class Standin:
    """The stand-in model server, started in its own group and stopped by its process id."""

    def __init__(self, root: Path):
        self.port = free_port()
        self.out = root / "standin"
        self.proc = subprocess.Popen([sys.executable, str(STANDIN), str(self.port), str(self.out), "all done"],
                                     stdout=open(root / "standin.log", "w"), stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
        wait_until(lambda: "listening" in (root / "standin.log").read_text() or self.proc.poll() is not None,
                   "the stand-in model", 20)
        assert self.proc.poll() is None, (root / "standin.log").read_text()

    def flags(self):
        return ["-c", 'model_provider="standin"', "-c",
                'model_providers.standin={name="standin",base_url="http://127.0.0.1:%d/v1",wire_api="responses",'
                'env_key="OPENAI_API_KEY",requires_openai_auth=false}' % self.port]

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


@needs_codex
@pytest.mark.parametrize("mode", ["record", "tell"])
def test_a_whole_codex_helper_claims_its_part_and_finishes(world, ups, mode):
    up = start(world, ups)
    sign(world, up, first())
    repo = shared_repo(world, mode)
    wt = world.tmp / "wt"
    git("worktree", "add", "-q", "-b", "overnight/x/part", str(wt), cwd=repo)
    home = world.tmp / "home"
    codex_home = world.tmp / "codex-home"
    codex_home.mkdir()
    standin = Standin(world.tmp)
    ctx = context(world, repo, wt, world.tmp / "run", home, settings={"codex_cmd": REAL_CODEX},
                  environ={**os.environ, "CODEX_HOME": str(codex_home), "OPENAI_API_KEY": "dummy"})
    pid = None
    try:
        # the person's real keys never reach the helper: helper_env drops the key, the check puts the dummy back
        record = codex.start_with(ctx, model="gpt-5.5", extra=standin.flags(),
                                  env_extra={"OPENAI_API_KEY": "dummy", "CODEX_HOME": str(codex_home)})
        pid = record["pid"]
        assert record["end_reason"] is None and record["program"] == "codex" and isinstance(pid, int)
        assert "dummy" not in json.dumps(record)
        paths = ctx.run.helper(1)
        assert json.loads(paths.record.read_text())["pid"] == pid
        assert "claim" in paths.prompt.read_text() and "NEEDS A PERSON:" in paths.prompt.read_text()
        wait_until(paths.exit.is_file, "the helper to end")
        stream = procs.read_stamped(paths.stream)
        assert stream and all(when.endswith("Z") for when, _ in stream)
        events = [json.loads(line) for _, line in stream if line.startswith("{")]
        assert events[0]["type"] == "thread.started" and any(e["type"] == "turn.completed" for e in events)
        assert json.loads(paths.exit.read_text())["code"] == 0, paths.stderr.read_text() if paths.stderr.exists() else ""
        seen, line = codex.claim_seen(ctx, record)
        assert seen is True, line
        assert record["session"] == events[0]["thread_id"]
        assert json.loads(paths.record.read_text())["session"] == events[0]["thread_id"]
        assert codex.end_reason(paths) == "finished"
        # the Agent is a Codex Agent, and the claim was not made by anything but the hook
        agents = world_rows(world, "MATCH (a:Agent)-[:TOOK]->(:Work)-[:SERVES]->(:Choice {id: $c}) RETURN a.tool AS tool", c=CHOICE_MATCH)
        assert agents == [{"tool": "codex"}], agents
        # a part nobody took is not seen
        other_record = {**record, "part": {"id": "choice-laptop-signin", "title": "x"}}
        assert codex.claim_seen(ctx, other_record)[0] is False
    finally:
        standin.stop()
        if pid and procs.any_left(pid):
            try:
                os.killpg(pid, signal.SIGTERM)  # the group id noted at the start
            except ProcessLookupError:
                pass
    assert not procs.any_left(pid)  # (an ended wrapper not yet collected by pytest does not count)


def world_rows(world, statement, **params):
    from test_hooks import rows
    return rows(world, statement, **params)


def test_codex_helper_env_loads_no_module_from_the_worktree():
    env = codex.helper_env({"PATH": "/bin", "PYTHONSAFEPATH": "1", "PYTHONPATH": "/runs/src"})
    assert "PYTHONSAFEPATH" not in env and "PYTHONPATH" not in env  # its own tests import its own code
