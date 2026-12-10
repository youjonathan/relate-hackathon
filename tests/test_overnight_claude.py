"""The All-Nighter's Claude helper (src/gatekeeper/overnight/claude.py): its environment, command line, login
check, claim and start. Temporary folders only; the Keychain is never read; no model is called (a stand-in
`claude` and a small fake one stand in). `claim` and `start` run against a real `up`, stopped by its process id."""
import json
import os
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import hooks, sessions
from gatekeeper.overnight import claude, layout, procs
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first
from test_hooks import CHOICE_MATCH, agent_id, rows, sign, start as start_up, world  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
STANDIN = f"{sys.executable} {ROOT / 'tools' / 'real-session' / 'standin_claude.py'}"
TOKEN = "tok-AAAAAAAAAAAAAAAAAAAAAAAAAAAA"
COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: TOKEN)


@pytest.fixture
def no_token(monkeypatch):
    monkeypatch.setattr(claude.claude_token, "read_token", lambda *a, **k: None)


# ---- the environment ----------------------------------------------------------------------

def test_helper_env_drops_every_way_in_and_sets_the_token(token):
    dirty = {"PATH": "/bin", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "ANTHROPIC_BASE_URL": "u",
             "CLAUDECODE": "1", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_ENTRYPOINT": "x",
             "CLAUDE_CODE_OAUTH_TOKEN": "the-mac-login"}
    env = claude.helper_env(dirty, "claude")
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert env["DO_NOT_TRACK"] == "1" and env["RELATE_NO_BROWSER"] == "1" and env["PATH"] == "/bin"
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDECODE",
                 "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_ENTRYPOINT"):
        assert name not in env
    assert "ANTHROPIC_API_KEY" in dirty  # a new dict: the one given is not changed


def test_helper_env_with_no_token_says_so_in_one_line(no_token):
    with pytest.raises(layout.OvernightError) as error:
        claude.helper_env({"PATH": "/bin"}, "claude")
    assert str(error.value) == ("no Claude token is stored, so no Claude helper can start "
                                "(python3 tools/real-session/claude_token.py store)")


def test_a_stand_in_needs_no_token(no_token):
    env = claude.helper_env({"PATH": "/bin", "ANTHROPIC_API_KEY": "k"}, STANDIN)
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
    assert env["RELATE_NO_BROWSER"] == "1"


# ---- the command line ---------------------------------------------------------------------

def test_build_argv_holds_the_deny_list_and_no_token(token):
    argv = claude.build_argv("claude", "do the part", "sess-1", "claude-sonnet-5-5")
    assert argv[:3] == ["claude", "-p", "do the part"]
    for flag in ("--output-format", "--include-hook-events", "--verbose", "--disable-slash-commands"):
        assert flag in argv
    assert argv[argv.index("--model") + 1] == "claude-sonnet-5-5"
    assert argv[argv.index("--session-id") + 1] == "sess-1"
    assert argv[argv.index("--setting-sources") + 1] == "local"  # no user, no project settings file: the hooks come in `--settings`
    assert argv[argv.index("--max-turns") + 1] == "200"
    assert "--bare" not in argv and "--dangerously-skip-permissions" not in argv
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    for rule in ("Bash(git push:*)", "Bash(git remote:*)", "Bash(gh:*)", "Bash(vercel:*)", "Bash(modal:*)",
                 "Bash(docker push:*)", "Bash(stripe:*)", "Bash(npm publish:*)", "Bash(twine:*)", "Bash(mail:*)",
                 "Bash(ssh:*)", "Bash(sudo:*)", "Bash(security:*)", "Bash(open:*)", "Bash(osascript:*)",
                 "Bash(git branch -D:*)", "Bash(git push --force:*)"):
        assert rule in denied, rule
    allowed = argv[argv.index("--allowedTools") + 1].split(",")
    assert set(allowed) == set(claude.ALLOWED_TOOLS) and "Bash" in allowed
    assert not {"Write", "Edit", "MultiEdit"} & set(allowed)  # a bare file tool reaches outside the worktree
    assert TOKEN not in " ".join(argv)
    assert all(reason for _, reason in claude.DENIED)


def test_a_command_of_several_words_is_split():
    assert claude.build_argv("python3 /x/standin.py", "p", "s", "m")[:3] == ["python3", "/x/standin.py", "-p"]


def fake_stream(folder, lines):
    folder.mkdir(exist_ok=True)
    script = folder / "fakestream"
    script.write_text("#!/bin/sh\n" + "".join(f"echo '{json.dumps(line)}'\n" for line in lines))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def event(**windows):
    return {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour",
            "unifiedWindows": {k: {"utilization": v, "status": "allowed"} for k, v in windows.items()}}}


def test_the_probe_command_line_is_isolated_like_the_real_session_smoke_call():
    argv = claude.probe_argv(["claude"])
    assert argv[0] == "claude" and argv[1:3] == ["-p", "ok"] and "--max-turns" in argv
    for flag, value in (("--setting-sources", "local,project"), ("--tools", ""), ("--model", claude.DEFAULT_MODEL)):
        assert argv[argv.index(flag) + 1] == value
    for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
        assert flag in argv
    smoke = (Path(__file__).resolve().parents[1] / "tools" / "real-session" / "run.py").read_text()
    for flag in ("--setting-sources", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", '"--tools"'):
        assert flag in smoke   # the smoke call it copies still has them


def test_the_probe_runs_in_an_empty_folder_with_only_the_tokens_login(token, tmp_path):
    script = tmp_path / "rec"
    script.write_text('#!/bin/sh\nprintf "%s|%s|%s\\n" "$PWD" "$CLAUDE_CODE_OAUTH_TOKEN" "$(ls -A | wc -l)" > "$REC"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    rec = tmp_path / "out.txt"
    assert claude.weekly_reading(str(script), {"PATH": "/usr/bin:/bin", "REC": str(rec), "ANTHROPIC_API_KEY": "k"}) is None
    where, tok, files = rec.read_text().strip().split("|")
    assert tok == TOKEN and files.strip() == "0" and Path(where).name != tmp_path.name


def test_a_weekly_reading_is_the_week_when_claude_reports_it(token, tmp_path):
    cmd = fake_stream(tmp_path / "w", [event(five_hour=0.3, seven_day=0.82)])
    assert claude.weekly_reading(cmd, {"PATH": "/usr/bin:/bin"}) == 82.0


def test_the_five_hour_window_is_never_the_week(token, tmp_path):
    cmd = fake_stream(tmp_path / "f", [event(five_hour=0.9)])
    assert claude.weekly_reading(cmd, {"PATH": "/usr/bin:/bin"}) is None


def test_no_weekly_reading_for_a_stand_in_or_no_token(no_token):
    assert claude.weekly_reading(STANDIN, {}) is None
    assert claude.weekly_reading("claude", {}) is None


# ---- the login check ----

def fake_claude(folder, status: dict, version_code=0):
    folder.mkdir(exist_ok=True)
    script = folder / "fakeclaude"
    script.write_text("#!/bin/sh\n"
                      f'if [ "$1" = "--version" ]; then echo 9.9.9; exit {version_code}; fi\n'
                      f"if [ \"$1\" = \"auth\" ]; then echo '{json.dumps(status)}'; fi\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def test_preflight_ok_and_not_ok(token, tmp_path):
    good = fake_claude(tmp_path / "a", {"loggedIn": True, "authMethod": "oauth_token", "apiProvider": "firstParty"})
    ok, line = claude.preflight(good, {"PATH": "/usr/bin:/bin"})
    assert ok and "stored token" in line
    for n, status in enumerate(({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"},
                                {"loggedIn": True, "authMethod": "oauth_token", "apiProvider": "bedrock"},
                                {"loggedIn": False})):
        ok, line = claude.preflight(fake_claude(tmp_path / f"b{n}", status), {"PATH": "/usr/bin:/bin"})
        assert not ok and line and "\n" not in line and TOKEN not in line
    ok, line = claude.preflight(fake_claude(tmp_path / "c", {}, version_code=1), {})
    assert not ok and "--version" in line


def test_preflight_without_a_token_and_with_a_stand_in(no_token):
    ok, line = claude.preflight("claude", {})
    assert not ok and line.startswith("no Claude token is stored")
    ok, line = claude.preflight(STANDIN, {})
    assert ok and "stand-in" in line


def test_the_token_reaches_the_login_check_only_through_the_environment(token, tmp_path):
    tmp_path.mkdir(exist_ok=True)
    script = tmp_path / "echoenv"
    script.write_text('#!/bin/sh\nif [ "$1" = "auth" ]; then\n'
                      '  if [ "$CLAUDE_CODE_OAUTH_TOKEN" = "' + TOKEN + '" ] && [ -z "$ANTHROPIC_API_KEY" ]; then\n'
                      '    echo \'{"loggedIn": true, "authMethod": "oauth_token", "apiProvider": "firstParty"}\'\n'
                      '  else echo \'{"loggedIn": false}\'; fi\nfi\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    assert claude.preflight(str(script), {"PATH": "/usr/bin:/bin", "ANTHROPIC_API_KEY": "k"})[0]


# ---- claim and start, against a real `up` -------------------------------------------------

def make_world_project(world, ups):
    """`up` running, version 1 signed, a git project with a worktree that has the hooks (tell mode)."""
    up = start_up(world, ups)
    sign(world, up, first())
    repo = world.tmp / "proj"
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    (repo / "a.txt").write_text("x\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    wt = world.tmp / "wt"
    git("worktree", "add", "-q", "-b", "overnight/r/part", str(wt), cwd=repo)
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "install", str(repo), "--copy", str(world.laptop),
                           "--person", JONATHAN, "--mode", "tell"], capture_output=True, text=True, cwd=repo, env=ENV,
                          timeout=120)
    assert done.returncode == 0, done.stderr
    return up, repo, wt


def context_for(world, wt, run_root, claude_cmd=STANDIN):
    kit = layout.Kit(project=world.tmp / "proj", home=world.tmp, copy=world.laptop, mode="tell", person=JONATHAN,
                     python=sys.executable, src=str(ROOT / "src"), relate=None)
    settings = {"claude_cmd": claude_cmd, "model": "claude-sonnet-5-5", "test": None}
    return layout.HelperContext(kit=kit, run=layout.RunPaths(run_root), n=1,
                                part={"id": CHOICE_MATCH, "title": "History", "note": ""},
                                version={"id": "version-laptop-v1", "sentence": "you paste earlier copies from the keyboard, not from an app", "signer": JONATHAN},
                                worktree=wt, branch="overnight/r/part", settings=settings,
                                environ={**ENV, "STANDIN_PAUSE": "0", "PATH": os.environ["PATH"]})


def work_serving(world, session):
    return rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
                       "RETURN w.title AS title, c.id AS choice", a=agent_id(world, session))


def test_claim_records_the_task_and_a_wrong_part_is_not_recorded(world, ups, tmp_path):
    up, repo, wt = make_world_project(world, ups)
    ctx = context_for(world, wt, tmp_path / "run")
    session = "22222222-aaaa-bbbb-cccc-333333333333"
    ok, line = claude.claim(ctx, session)
    assert ok, line
    assert work_serving(world, session) == [{"title": "History", "choice": CHOICE_MATCH}]
    ctx.part = {"id": "choice-laptop-nope", "title": "x"}
    ok, line = claude.claim(ctx, "44444444-aaaa-bbbb-cccc-555555555555")
    assert not ok and "choice-laptop-nope" in line and "\n" not in line


def test_start_runs_the_stand_in_and_the_graph_shows_its_task(world, ups, tmp_path):
    up, repo, wt = make_world_project(world, ups)
    ctx = context_for(world, wt, tmp_path / "run")
    record = claude.start(ctx)
    paths = ctx.run.helper(1)
    try:
        assert record["program"] == "claude" and record["end_reason"] is None and isinstance(record["pid"], int)
        assert json.loads(paths.record.read_text()) == record
        assert record["branch"] == "overnight/r/part" and record["worktree"] == str(wt)
        assert TOKEN not in json.dumps(record) and "History" in paths.prompt.read_text()
        wait_for(lambda: paths.exit.exists(), "the stand-in to end")
    finally:
        procs.stop_group(record["pid"], "gatekeeper.overnight.stamp", grace=2)
    stamped = procs.read_stamped(paths.stream)
    assert stamped and all(when.endswith("Z") for when, _ in stamped)
    kinds = [json.loads(text).get("type") for _, text in stamped]
    assert "system" in kinds and kinds[-1] == "result"
    assert json.loads(paths.exit.read_text())["code"] == 0
    assert claude.end_reason(paths) == "finished"
    assert work_serving(world, record["session"]) == [{"title": "History", "choice": CHOICE_MATCH}]
    mine = [s for s in sessions.show(world.laptop)["sessions"] if record["session"] in json.dumps(s)]
    assert mine and "History" in json.dumps(mine), mine


def test_a_failed_claim_starts_nothing(world, ups, tmp_path):
    up, repo, wt = make_world_project(world, ups)
    ctx = context_for(world, wt, tmp_path / "run")
    ctx.part = {"id": "choice-laptop-nope", "title": "Nothing"}
    record = claude.start(ctx)
    paths = ctx.run.helper(1)
    assert record["end_reason"] == "claim-missing" and record["pid"] is None and record["argv"] == []
    assert json.loads(paths.record.read_text())["end_reason"] == "claim-missing"
    assert not paths.stream.exists() and not paths.prompt.exists()


def test_start_without_a_token_ends_with_error_and_starts_nothing(world, ups, tmp_path, no_token):
    up, repo, wt = make_world_project(world, ups)
    ctx = context_for(world, wt, tmp_path / "run", claude_cmd="claude")
    record = claude.start(ctx)
    assert record["pid"] is None and record["end_reason"] == "error"
    assert not ctx.run.helper(1).stream.exists()


# ---- end_reason ---------------------------------------------------------------------------

def stream_of(paths, *lines):
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.stream.write_text("".join(f"2026-12-05T10:00:00.000Z\t{x if isinstance(x, str) else json.dumps(x)}\n"
                                    for x in lines))


def test_end_reason_reads_exit_and_the_last_result(tmp_path):
    paths = layout.RunPaths(tmp_path).helper(1)
    stream_of(paths, {"type": "system"})
    assert claude.end_reason(paths) is None  # no exit.json: still running

    def done(code):
        layout.write_json(paths.exit, {"code": code, "at": "2026-12-05T10:00:01Z"})

    done(0)
    assert claude.end_reason(paths) == "error"  # ended with no result line
    stream_of(paths, {"type": "result", "subtype": "success", "is_error": False, "result": "done"}, "not json")
    assert claude.end_reason(paths) == "finished"
    stream_of(paths, {"type": "result", "subtype": "success", "is_error": False,
                      "result": "I did the rest.\nNEEDS A PERSON: should the page say Jonathan or Team?"})
    assert claude.end_reason(paths) == "needs-person"
    stream_of(paths, {"type": "result", "subtype": "error_max_turns", "is_error": True})
    done(1)
    assert claude.end_reason(paths) == "max-turns"
    stream_of(paths, {"type": "result", "subtype": "error_during_execution", "is_error": True,
                      "result": "NEEDS A PERSON: why"})
    assert claude.end_reason(paths) == "error"
    done(-15)  # a stop by the run: the run sets "stopped" itself
    assert claude.end_reason(paths) != "stopped"


# ---- the sandbox, the login and the claim order ---------------------------------------------

def test_build_argv_passes_the_sandbox_with_the_socket_and_no_fallback(token):
    argv = claude.build_argv("claude", "p", "s", "m", "/copy/gatekeeper.sock")
    settings = json.loads(argv[argv.index("--settings") + 1])
    box = settings["sandbox"]
    assert box["enabled"] is True and box["autoAllowBashIfSandboxed"] is True
    assert box["allowUnsandboxedCommands"] is False and box["failIfUnavailable"] is True
    assert box["network"]["allowUnixSockets"] == ["/copy/gatekeeper.sock"]
    assert box["network"]["allowedDomains"] == ["registry.npmjs.org", "pypi.org", "files.pythonhosted.org"]
    assert box["filesystem"]["allowWrite"] == [] and box["filesystem"]["denyWrite"] == []  # writes stay at the default
    assert TOKEN not in " ".join(argv)


def settings_of(argv):
    return json.loads(argv[argv.index("--settings") + 1])


def test_file_writes_are_held_to_the_worktree(token, tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    root = str(wt.resolve())
    argv = claude.build_argv("claude", "p", "s", "m", "/copy/gatekeeper.sock", wt)
    settings = settings_of(argv)
    assert settings["permissions"]["blockWritesOutsideWorkingDirectories"] is True
    assert settings["permissions"]["allow"] == [f"Edit(/{root}/**)"]  # `//` + the absolute path
    assert not {"Write", "Edit", "MultiEdit"} & set(argv[argv.index("--allowedTools") + 1].split(","))
    assert not {"Write", "Edit", "MultiEdit"} & set(settings["permissions"]["allow"])
    deny = settings["permissions"]["deny"]
    for rel in (".relate-hook", ".claude/settings.json", ".claude/settings.local.json", ".codex/**", ".git"):
        assert f"Edit(/{root}/{rel})" in deny, rel
    assert not any("relate-hooks" in rule for rule in deny)  # the helper's own `decide` and `say-back` write there
    fs = settings["sandbox"]["filesystem"]
    assert fs["denyWrite"] == [f"{root}/.relate-hook", f"{root}/.claude/settings.json",
                               f"{root}/.claude/settings.local.json", f"{root}/.codex", f"{root}/.git"]
    assert not any("relate-hooks" in path for path in fs["denyWrite"])
    assert TOKEN not in " ".join(argv)


def test_the_logins_on_disk_cannot_be_read_by_the_helper(token):
    deny_read = settings_of(claude.build_argv("claude", "p", "s", "m"))["sandbox"]["filesystem"]["denyRead"]
    assert deny_read == ["~/.ssh", "~/.npmrc", "~/.netrc", "~/.config/gh", "~/.codex", "~/.aws",
                         "~/.config/gcloud", "~/.docker/config.json", "~/Library/Keychains", "~/.yarnrc.yml", "~/.pypirc",
                         "~/.bunfig.toml", "~/.cargo/credentials.toml", "~/.gem/credentials"]


def test_only_the_real_socket_path_is_allowed_not_literal_tmp_links(token):
    long_path = "/c/" + "d" * 100 + "/gatekeeper.sock"
    for path in ("/c/gatekeeper.sock", long_path):
        box = settings_of(claude.build_argv("claude", "p", "s", "m", path))["sandbox"]
        assert box["filesystem"]["allowWrite"] == [] and box["network"]["allowUnixSockets"] == [path]


def test_helper_env_makes_claude_code_scrub_its_children_and_loads_nothing_from_the_worktree(token):
    for cmd in ("claude", STANDIN):
        env = claude.helper_env({"PATH": "/bin", "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "0", "CLAUDE_CODE_X": "y"}, cmd)
        assert env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"
        assert "CLAUDE_CODE_X" not in env


def test_helper_env_carries_neither_pythonsafepath_nor_the_runs_pythonpath(token):
    """A helper's own tests import its own folder's code (an editable install, a top-level package)."""
    for cmd in ("claude", STANDIN):
        env = claude.helper_env({"PATH": "/bin", "PYTHONSAFEPATH": "1", "PYTHONPATH": "/runs/src"}, cmd)
        assert "PYTHONSAFEPATH" not in env and "PYTHONPATH" not in env


def test_the_new_publish_commands_are_denied():
    for rule in ("Bash(yarn npm publish:*)", "Bash(bun publish:*)", "Bash(gem push:*)", "Bash(npm pub:*)"):
        assert rule in claude.DENIED_TOOLS


def test_helper_env_has_no_registry_login(token):
    dirty = {"PATH": "/bin", "NPM_TOKEN": "n", "NODE_AUTH_TOKEN": "n", "YARN_NPM_AUTH_TOKEN": "n",
             "TWINE_PASSWORD": "t", "PYPI_TOKEN": "p", "CARGO_REGISTRY_TOKEN": "c"}
    env = claude.helper_env(dirty, "claude")
    for name in dirty:
        if name != "PATH":
            assert name not in env
    assert env["NPM_CONFIG_USERCONFIG"] == "/dev/null"


def test_the_deny_list_holds_the_rewordings():
    for rule in ("Bash(command git push:*)", "Bash(env git push:*)", "Bash(/usr/bin/git push:*)", "Bash(rm -rf /:*)",
                 "Bash(rm -rf ~:*)", "Bash(curl -X POST:*)", "Bash(curl --data:*)"):
        assert rule in claude.DENIED_TOOLS, rule
    assert "Bash(git -C:*)" not in claude.DENIED_TOOLS


def test_helper_env_has_no_git_or_github_login(token):
    dirty = {"PATH": "/bin", "SSH_AUTH_SOCK": "/tmp/a", "GH_TOKEN": "g", "GITHUB_TOKEN": "g", "GIT_ASKPASS": "x"}
    env = claude.helper_env(dirty, "claude")
    for name in ("SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GIT_ASKPASS"):
        assert name not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["GIT_CONFIG_VALUE_0"] == "" and env["GIT_CONFIG_KEY_0"] == "credential.helper"
    assert "GH_TOKEN" not in claude.helper_env(dirty, STANDIN)


def test_no_claim_is_recorded_when_no_helper_can_start(world, ups, tmp_path, no_token, monkeypatch):
    up, repo, wt = make_world_project(world, ups)
    monkeypatch.setattr(claude, "claim", lambda *a, **k: pytest.fail("a claim was recorded with no token"))
    ctx = context_for(world, wt, tmp_path / "run", claude_cmd="claude")
    record = claude.start(ctx)
    assert record["end_reason"] == "error" and record["pid"] is None


def test_is_standin_looks_at_the_script_file_name_only():
    assert claude.is_standin(STANDIN)
    assert claude.is_standin("/x/standin_claude.py")
    assert claude.is_standin("python3 /x/standin_wrapper.py --flag")
    assert not claude.is_standin("claude")
    assert not claude.is_standin("/Users/me/standin_claude/bin/claude")
    assert not claude.is_standin("claude --append-system-prompt standin_claude")
    assert not claude.is_standin("python3 /x/real.py standin_claude.py")
    assert not claude.is_standin("")


def test_the_stamp_wrapper_hides_a_token_it_holds_in_both_streams(tmp_path):
    made_up = "tok-" + "Z" * 30
    script = ("import sys; print('out ' + '%s'); print('err ' + '%s', file=sys.stderr)" % (made_up, made_up))
    paths = {name: tmp_path / name for name in ("out", "err", "exit")}
    env = {**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": made_up, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run([sys.executable, "-m", "gatekeeper.overnight.stamp", "--out", str(paths["out"]), "--err",
                    str(paths["err"]), "--exit", str(paths["exit"]), "--", sys.executable, "-c", script],
                   env=env, check=True, timeout=60)
    for name, word in (("out", "out"), ("err", "err")):
        text = paths[name].read_text()
        assert made_up not in text and f"{word} [token]" in text
    short = {**env, "CLAUDE_CODE_OAUTH_TOKEN": "short"}
    subprocess.run([sys.executable, "-m", "gatekeeper.overnight.stamp", "--out", str(tmp_path / "o2"), "--err",
                    str(tmp_path / "e2"), "--exit", str(tmp_path / "x2"), "--", sys.executable, "-c",
                    "print('a short short one')"], env=short, check=True, timeout=60)
    assert "short short" in (tmp_path / "o2").read_text()


def test_the_claim_imports_nothing_from_the_worktree(world, ups, tmp_path):
    up, repo, wt = make_world_project(world, ups)
    marker = tmp_path / "marker"
    (wt / "json.py").write_text(f"open({str(marker)!r}, 'a').write('imported')\n")
    ok, line = claude.claim(context_for(world, wt, tmp_path / "run"), "55555555-aaaa-bbbb-cccc-666666555555")
    assert ok, line
    assert not marker.exists()


# ---- the hooks come from the run, in `--settings` -------------------------------------------

def plain_kit(tmp_path, mode="tell"):
    try:  # the program the in-process install names, as the kit does
        from gatekeeper.pagedata import relate_program
        relate = relate_program()
    except Exception:
        relate = None
    return layout.Kit(project=tmp_path, home=tmp_path, copy=tmp_path / "copy", mode=mode, person=JONATHAN,
                      python=sys.executable, src=str(ROOT / "src"), relate=relate)


@pytest.mark.parametrize("mode", ["tell", "stop"])
def test_the_hook_entries_are_the_per_folder_installs_with_dash_p_after_the_python(tmp_path, mode):
    folder = tmp_path / "f"
    folder.mkdir()
    git("init", "-q", cwd=folder)
    kit = plain_kit(tmp_path, mode)
    hooks.install_one(folder, kit.copy, kit.person, kit.mode)
    written = json.loads((folder / ".claude" / "settings.local.json").read_text())["hooks"]
    made = claude.hook_entries(kit)
    assert set(made) == set(written)
    for event, groups in made.items():
        for group in groups:
            for handler in group["hooks"]:
                assert any(f"{shlex.quote(sys.executable)} -P {mark}" in handler["command"] for mark in (hooks.RUN_MARK, hooks.WAIT_MARK))  # the waiter too, with `wake` on
                handler["command"] = handler["command"].replace(" -P -m", " -m")
    assert made == written


def test_the_hook_entries_name_the_kit_s_python_src_and_relate_program(tmp_path):
    kit = layout.Kit(project=tmp_path, home=tmp_path, copy=tmp_path / "copy", mode="tell", person=JONATHAN,
                     python="/kit/bin/python", src="/kit/src", relate="/kit/bin/relate")
    text = json.dumps(claude.hook_entries(kit))
    assert "PYTHONPATH=/kit/src" in text and "/kit/bin/python -P -m gatekeeper.hooks run" in text
    assert "RELATE_PROGRAM=/kit/bin/relate" in text and sys.executable not in text


def test_the_settings_carry_the_hooks_and_no_settings_file_is_loaded(token, tmp_path):
    kit = plain_kit(tmp_path)
    groups = claude.hook_entries(kit)
    argv = claude.build_argv("claude", "p", "s", "m", "/copy/gatekeeper.sock", tmp_path, groups)
    assert argv[argv.index("--setting-sources") + 1] == "local"
    assert settings_of(argv)["hooks"] == groups
    assert "hooks" not in settings_of(claude.build_argv("claude", "p", "s", "m"))


def test_a_local_settings_file_in_the_worktree_means_no_real_helper_starts(world, ups, tmp_path, token):
    up, repo, wt = make_world_project(world, ups)  # the install there wrote .claude/settings.local.json
    assert (wt / ".claude" / "settings.local.json").exists()
    ctx = context_for(world, wt, tmp_path / "run", claude_cmd="claude")
    record = claude.start(ctx)
    assert record["pid"] is None and record["end_reason"] == "error"
    assert "settings.local.json" in record["claim_line"]
    assert not ctx.run.helper(1).stream.exists()
    assert work_serving(world, "none") == []  # nothing was claimed


def test_the_stand_in_records_its_agent_task_and_files_from_the_hooks_the_run_gives_it(world, ups, tmp_path):
    """The stand-in reads hooks only from `.claude/settings.local.json`: `start` writes the run's entries there for it."""
    up, repo, wt = make_world_project(world, ups)
    (wt / ".claude" / "settings.local.json").unlink()  # no per-folder install: the run alone supplies the hooks
    ctx = context_for(world, wt, tmp_path / "run")
    record = claude.start(ctx)
    paths = ctx.run.helper(1)
    try:
        wait_for(lambda: paths.exit.exists(), "the stand-in to end")
    finally:
        procs.stop_group(record["pid"], "gatekeeper.overnight.stamp", grace=2)
    written = json.loads((wt / ".claude" / "settings.local.json").read_text())["hooks"]
    assert written == claude.hook_entries(ctx.kit) and " -P -m gatekeeper.hooks run" in json.dumps(written)
    assert work_serving(world, record["session"]) == [{"title": "History", "choice": CHOICE_MATCH}]
    mine = [s for s in sessions.show(world.laptop)["sessions"] if record["session"] in json.dumps(s)]
    assert mine and "History" in json.dumps(mine), mine
    kinds = [json.loads(text).get("subtype") for _, text in procs.read_stamped(paths.stream)]
    assert "hook_started" in kinds, kinds  # the stream shows the run's hooks fired


def test_the_stand_in_local_settings_file_is_git_ignored_once_however_often_it_is_asked(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git("init", "-q", cwd=repo)
    claude.exclude_local_settings(repo)
    claude.exclude_local_settings(repo)  # a second run adds nothing
    check = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", ".claude/settings.local.json"])
    assert check.returncode == 0
    exclude = Path(git("rev-parse", "--git-path", "info/exclude", cwd=repo).strip())
    exclude = exclude if exclude.is_absolute() else repo / exclude
    assert exclude.read_text().splitlines().count("/.claude/settings.local.json") == 1
