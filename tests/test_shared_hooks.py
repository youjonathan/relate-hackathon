"""The shared hook files (`install --shared`, docs/hooks.md): the launcher `.relate-hook`, the settings
files the person commits, and this clone's kit file inside the git common folder.

A working folder made after the install, from a commit that has the files, is covered with nothing else
done. Every hook here is the exact command string from the committed settings file, run through `sh -c`
as Claude Code and Codex run it, against a real running `up`. The environment has no PYTHONPATH or
DO_NOT_TRACK, so what starts the hook is the kit file and the launcher alone."""

import json
import os
import subprocess
import sys
from pathlib import Path

from gatekeeper import hooks
from gatekeeper.launcher import KIT_NAME, LAUNCHER
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first
from test_hooks import ENV, SESSION, agent_id, cli, git, heard_versions, rows, sign, start, world  # noqa: F401
from test_codex_hooks import CS, agent as codex_agent

BARE_ENV = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "DO_NOT_TRACK", "CLAUDE_PROJECT_DIR")}
COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")
CLAUDE_CMD = '"$CLAUDE_PROJECT_DIR"/.relate-hook claude-code'
CLAUDE_PRE = CLAUDE_CMD + " pre-tool"
CODEX_CMD = '"$(git rev-parse --show-toplevel)/.relate-hook" codex'


def repo_with_commit(tmp, name="repo"):
    repo = tmp / name
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    (repo / "a.txt").write_text("x\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    return repo


def wake_on(monkeypatch):
    """The `wake` switch on where the install runs: the Stop, SessionEnd and waiting entries are installed only then."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")


def install(repo, world, mode="tell", *more, person=JONATHAN):
    return cli("install", str(repo), "--copy", str(world.laptop), "--person", person, "--mode", mode, *more, cwd=repo)


def commit_all(repo, message="hooks"):
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", message, cwd=repo)


def commands(folder, rel):
    data = json.loads((folder / rel).read_text())
    return {event: g["hooks"][0]["command"] for event, groups in data["hooks"].items() for g in groups}


def run_command(command, folder, data, claude=True, env=None):
    """The command string through `sh -c`, the hook's JSON on stdin, in the folder."""
    e = {**BARE_ENV, **(env or {})}
    if claude:
        e["CLAUDE_PROJECT_DIR"] = str(folder)
    done = subprocess.run(command, shell=True, input=json.dumps(data), capture_output=True, text=True,
                          cwd=folder, env=e, timeout=120)
    return done


def claude_start(session, folder, event="SessionStart"):
    return {"session_id": session, "cwd": str(folder), "hook_event_name": event, "source": "startup"}


def codex_start(session, folder, event="SessionStart"):
    return {"session_id": session, "transcript_path": "/x/rollout.jsonl", "cwd": str(folder),
            "hook_event_name": event, "model": "gpt-5.5", "permission_mode": "bypassPermissions"}


def agents(world, agent):
    return rows(world, "MATCH (a:Agent {id: $a}) RETURN a.name AS name, a.tool AS tool", a=agent)


def test_a_working_folder_made_after_the_install_runs_both_programs_hooks(world, ups, monkeypatch):
    wake_on(monkeypatch)
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "tell", "--shared", "--codex")
    assert done.returncode == 0, done.stderr
    # the three files, the same on every laptop: the launcher's own text, one command per entry
    assert (repo / ".relate-hook").read_text() == LAUNCHER
    assert os.access(repo / ".relate-hook", os.X_OK)
    claude = commands(repo, ".claude/settings.json")
    codex = commands(repo, ".codex/hooks.json")
    assert set(claude) == set(hooks.EVENTS) and set(claude.values()) == {CLAUDE_CMD, CLAUDE_PRE} and claude["PreToolUse"] == CLAUDE_PRE
    assert set(codex) == set(hooks.CODEX_EVENTS) and set(codex.values()) == {CODEX_CMD}
    for rel in (".relate-hook", ".claude/settings.json", ".codex/hooks.json"):
        text = (repo / rel).read_text()
        for private in (str(world.laptop), sys.executable, str(repo), str(hooks.Path(hooks.__file__).parent), JONATHAN, "tell") + (() if rel == ".relate-hook" else ("--mode",)):
            assert private not in text, (rel, private)
    # the kit file is in the git common folder and is not in git's list of changes
    kit = repo / ".git" / KIT_NAME
    assert kit.is_file() and f"RELATE_MODE='tell'" in kit.read_text() and f"RELATE_PERSON='{JONATHAN}'" in kit.read_text()
    status = git("status", "--porcelain", "--untracked-files=all", cwd=repo)
    assert sorted(line[3:] for line in status.splitlines()) == [".claude/settings.json", ".codex/hooks.json", ".gitattributes", ".relate-hook"]
    assert "commit these 4 files" in done.stdout and "older commit" in done.stdout and "no new approval" in done.stdout
    commit_all(repo)
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    # THEN a working folder is made, as `git worktree add` does
    later = world.tmp / "later"
    git("worktree", "add", "-q", "-b", "later", str(later), cwd=repo)
    assert os.access(later / ".relate-hook", os.X_OK) and not (later / ".claude" / "relate-hooks").exists()
    # Claude Code: the exact string from the new folder's settings file, run as sh -c
    ran = run_command(commands(later, ".claude/settings.json")["SessionStart"], later, claude_start(SESSION, later))
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    assert agents(world, agent_id(world)) == [{"name": f"later {SESSION[:8]}", "tool": "claude-code"}]
    assert heard_versions(world) == ["version-laptop-v1"]
    assert "version-laptop-v1" in json.loads(ran.stdout)["hookSpecificOutput"]["additionalContext"]
    # Codex: the exact string from the new folder's hooks file, run in the session's folder
    ran = run_command(commands(later, ".codex/hooks.json")["SessionStart"], later, codex_start(CS, later), claude=False)
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    assert agents(world, codex_agent()) == [{"name": f"later {CS[-8:]}", "tool": "codex"}]
    assert rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS v", a=codex_agent()) == [{"v": "version-laptop-v1"}]
    assert "version-laptop-v1" in json.loads(ran.stdout)["hookSpecificOutput"]["additionalContext"]
    assert (later / ".codex" / "relate-hooks").is_dir()
    assert git("status", "--porcelain", cwd=later).strip() == ""  # the state folders are not listed
    # a second moment and a prompt from a subfolder of the new folder work the same
    sub = later / "sub"
    sub.mkdir()
    ran = run_command(commands(later, ".codex/hooks.json")["UserPromptSubmit"], sub, codex_start(CS, sub, "UserPromptSubmit"), claude=False)
    assert ran.returncode == 0 and ran.stderr == ""


def test_a_clone_with_no_kit_file_does_nothing_and_says_nothing(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    commit_all(repo)
    other = world.tmp / "other-laptop"
    git("clone", "-q", str(repo), str(other), cwd=world.tmp)  # another laptop's clone: no kit file in its .git
    assert (other / ".relate-hook").is_file() and not (other / ".git" / KIT_NAME).exists()
    for command, claude, data, prog in ((CLAUDE_CMD, True, claude_start("22222222-aaaa-bbbb-cccc-333333333333", other), "claude"),
                                         (CODEX_CMD, False, codex_start("cdx00009-aaaa-bbbb-cccc-333333333333", other), "codex")):
        ran = run_command(command, other, data, claude=claude)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", ""), (prog, ran)
    assert rows(world, "MATCH (a:Agent) RETURN count(a) AS n") == [{"n": 0}]
    assert not (other / ".claude" / "relate-hooks").exists() and not (other / ".codex" / "relate-hooks").exists()
    # a folder that is no git repo at all is not affected either
    bare = world.tmp / "bare"
    bare.mkdir()
    (bare / ".relate-hook").write_text(LAUNCHER)
    (bare / ".relate-hook").chmod(0o755)
    ran = run_command(CLAUDE_CMD, bare, claude_start(SESSION, bare))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


def test_a_kit_whose_python_is_missing_adds_one_line_on_stderr_and_never_fails_the_work(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared").returncode == 0
    kit = repo / ".git" / KIT_NAME
    good = kit.read_text()
    kit.write_text(good.replace(f"RELATE_PY='{sys.executable}'", "RELATE_PY='/no/such/python'"))
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo))
    assert ran.returncode == 0 and ran.stdout == "" and len(ran.stderr.strip().splitlines()) == 1 and "missing" in ran.stderr
    assert rows(world, "MATCH (a:Agent) RETURN count(a) AS n") == [{"n": 0}]
    # a kit file with anything but comments and NAME='value' lines is not run
    pwned = world.tmp / "pwned"
    kit.write_text(good + f"touch {pwned}\n")
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo))
    assert ran.returncode == 0 and ran.stdout == "" and "not in the form" in ran.stderr and not pwned.exists()
    kit.write_text(good + f"RELATE_MODE='tell'; touch {pwned}\n")
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo))
    assert ran.returncode == 0 and not pwned.exists()


def test_quotes_spaces_and_dollars_in_the_person_and_the_paths_reach_the_hook_whole(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp, "my repo")
    person = "O'Neil $HOME `x` y"
    done = install(repo, world, "record", "--shared", person=person)
    assert done.returncode == 0, done.stderr
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo))
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    state = next((repo / ".claude" / "relate-hooks").glob("*.json"))
    assert json.loads(state.read_text())["person"] == person
    assert json.loads(state.read_text())["copy"] == str(world.laptop.resolve())
    assert agents(world, agent_id(world)) == [{"name": f"my repo {SESSION[:8]}", "tool": "claude-code"}]


def test_reinstalling_with_another_mode_changes_only_the_kit_file(world):
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    commit_all(repo)
    files = [repo / ".relate-hook", repo / ".claude" / "settings.json", repo / ".codex" / "hooks.json"]
    before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]
    kit = repo / ".git" / KIT_NAME
    kit_before = kit.read_text()
    done = install(repo, world, "stop", "--shared", "--codex")
    assert done.returncode == 0, done.stderr
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before  # not even rewritten
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    after = kit.read_text()
    assert after != kit_before and "RELATE_MODE='stop'" in after and "RELATE_MODE='tell'" not in after
    assert after.replace("'stop'", "'tell'") == kit_before
    assert "wrote this clone's kit file" in done.stdout and "merged" not in done.stdout


def test_install_keeps_others_entries_and_indentation_and_uninstall_leaves_the_file_as_it_was(world, monkeypatch):
    wake_on(monkeypatch)
    repo = repo_with_commit(world.tmp)
    existing = {"permissions": {"allow": ["Bash(ls)"]},
                "hooks": {"PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "echo mine"}]}],
                          "Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}}
    text = json.dumps(existing, indent=4) + "\n"
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text(text)
    (repo / ".codex").mkdir()
    (repo / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo cx"}]}]}}, indent=2) + "\n")
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    merged = json.loads((repo / ".claude" / "settings.json").read_text())
    assert merged["permissions"] == existing["permissions"] and merged["hooks"]["Stop"][0] == existing["hooks"]["Stop"][0]
    assert merged["hooks"]["PostToolUse"][0] == existing["hooks"]["PostToolUse"][0]
    assert (repo / ".claude" / "settings.json").read_text().startswith('{\n    "permissions"')  # its own indentation
    assert len(merged["hooks"]["PostToolUse"]) == 2 and len(merged["hooks"]["Stop"]) == 2
    assert json.loads((repo / ".codex" / "hooks.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"] == "echo cx"
    assert len(json.loads((repo / ".codex" / "hooks.json").read_text())["hooks"]["Stop"]) == 2
    assert install(repo, world, "stop", "--shared", "--codex").returncode == 0  # no doubling
    assert json.loads((repo / ".claude" / "settings.json").read_text()) == merged
    commit_all(repo)
    gone = cli("uninstall", str(repo), cwd=repo)
    assert gone.returncode == 0, gone.stderr
    assert (repo / ".claude" / "settings.json").read_text() == text
    assert json.loads((repo / ".codex" / "hooks.json").read_text()) == {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo cx"}]}]}}
    assert not (repo / ".relate-hook").exists() and not (repo / ".git" / KIT_NAME).exists()
    assert "commit the removal" in gone.stdout and "deleted .relate-hook" in gone.stdout


def test_uninstall_deletes_a_file_with_nothing_left_keeps_a_launcher_that_is_not_ours_and_says_so(world):
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    (repo / ".relate-hook").write_text(LAUNCHER + "# my own line\n")
    gone = cli("uninstall", str(repo), cwd=repo)
    assert gone.returncode == 0, gone.stderr
    assert not (repo / ".claude" / "settings.json").exists() and not (repo / ".codex" / "hooks.json").exists()
    assert (repo / ".relate-hook").read_text().endswith("# my own line\n")
    assert "left .relate-hook" in gone.stdout and not (repo / ".git" / KIT_NAME).exists()
    again = cli("uninstall", str(repo), cwd=repo)  # nothing more to do, and no error
    assert again.returncode == 0


def test_a_settings_file_that_is_not_an_object_stops_everything_before_any_write(world):
    repo = repo_with_commit(world.tmp)
    (repo / ".codex").mkdir()
    (repo / ".codex" / "hooks.json").write_text("[]")
    done = install(repo, world, "tell", "--shared", "--codex")
    assert done.returncode == 1 and "not a JSON object" in done.stderr and "nothing was changed" in done.stderr
    assert not (repo / ".relate-hook").exists() and not (repo / ".claude").exists() and not (repo / ".git" / KIT_NAME).exists()
    assert (repo / ".codex" / "hooks.json").read_text() == "[]"
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text('"x"')
    (repo / ".codex" / "hooks.json").write_text("{}")
    done = install(repo, world, "tell", "--shared", "--codex")
    assert done.returncode == 1 and not (repo / ".relate-hook").exists() and (repo / ".codex" / "hooks.json").read_text() == "{}"


def test_an_earlier_local_install_is_migrated_and_no_moment_runs_twice(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    second = world.tmp / "repo-second"
    git("worktree", "add", "-q", "-b", "other", str(second), cwd=repo)
    (repo / ".codex").mkdir()
    (repo / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo cx"}]}]}}, indent=2) + "\n")
    assert install(repo, world, "tell", "--codex").returncode == 0  # the old way: local entries in each folder
    exclude = repo / ".git" / "info" / "exclude"
    assert "/.codex/hooks.json" in exclude.read_text()
    assert (second / ".codex" / "hooks.json").exists() and hooks.status_of(second)["installed"]
    done = install(repo, world, "tell", "--shared", "--codex")
    assert done.returncode == 0, done.stderr
    # our local entries are gone from every working folder; the file our install made is deleted, theirs kept
    for f in (repo, second):
        assert not hooks.status_of(f)["codex"]["installed"]
    assert not hooks.status_of(repo)["installed"] and json.loads((repo / ".claude" / "settings.local.json").read_text()) == {}
    assert hooks.status_of(second)["installed"]  # on an older commit, with no shared files: its local entries stay
    assert not (second / ".codex" / "hooks.json").exists()
    shared = json.loads((repo / ".codex" / "hooks.json").read_text())
    assert [g["hooks"][0]["command"] for g in shared["hooks"]["Stop"]] == ["echo cx", CODEX_CMD]
    assert "-m gatekeeper.hooks" not in (repo / ".codex" / "hooks.json").read_text()
    assert "/.codex/hooks.json" not in exclude.read_text().splitlines()
    assert "/.codex/relate-hooks/" in exclude.read_text().splitlines()
    commit_all(repo)
    # a later checkout of the committed hooks file in the folder that had the local one is not blocked
    git("merge", "-q", "main", cwd=second)
    assert (second / ".codex" / "hooks.json").is_file() and git("status", "--porcelain", cwd=second).strip() == ""
    # the folder now has the shared files; install again and its local entries go too
    assert hooks.status_of(second)["installed"]
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    assert not hooks.status_of(second)["installed"]
    # one moment, one run: shared only
    ran = run_command(CLAUDE_CMD, second, claude_start(SESSION, second))
    assert ran.returncode == 0 and agents(world, agent_id(world)) == [{"name": f"repo-second {SESSION[:8]}", "tool": "claude-code"}]
    assert ran.stdout.count("additionalContext") == 1


def test_where_local_entries_still_stand_the_launcher_steps_aside_so_exactly_one_runs(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    commit_all(repo)
    later = world.tmp / "later"
    git("worktree", "add", "-q", "-b", "later", str(later), cwd=repo)
    # a person installs locally again (the old way), in the main folder: the local entries are in `later` too
    assert install(repo, world, "tell", "--codex").returncode == 0
    local_claude = json.loads((later / ".claude" / "settings.local.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    local_codex = [g for g in json.loads((later / ".codex" / "hooks.json").read_text())["hooks"]["SessionStart"]
                   if hooks.is_ours(g["hooks"][0])][0]["hooks"][0]["command"]
    assert "-m gatekeeper.hooks run" in local_claude and "-m gatekeeper.hooks run" in local_codex
    shared_codex = json.loads((later / ".codex" / "hooks.json").read_text())["hooks"]["SessionStart"]
    assert [g["hooks"][0]["command"] for g in shared_codex if hooks.is_shared_ours(g["hooks"][0])] == [CODEX_CMD]
    # the shared command alone: it steps aside, so nothing is recorded and nothing is said
    ran = run_command(CLAUDE_CMD, later, claude_start(SESSION, later))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    assert agents(world, agent_id(world)) == []
    ran = run_command(CODEX_CMD, later, codex_start(CS, later), claude=False)
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "") and agents(world, codex_agent()) == []
    # the local command alone records and tells, once
    ran = run_command(local_claude, later, claude_start(SESSION, later))
    assert ran.returncode == 0 and ran.stdout.count("version-laptop-v1") >= 1
    assert agents(world, agent_id(world)) == [{"name": f"later {SESSION[:8]}", "tool": "claude-code"}]
    ran = run_command(local_codex, later, codex_start(CS, later), claude=False)
    assert ran.returncode == 0 and agents(world, codex_agent()) == [{"name": f"later {CS[-8:]}", "tool": "codex"}]
    # run in the order Claude Code would (both commands of the moment): the second says nothing new
    fresh = "33333333-aaaa-bbbb-cccc-444444444444"
    both = [run_command(c, later, claude_start(fresh, later)) for c in (CLAUDE_CMD, local_claude)]
    assert both[0].stdout == "" and "version-laptop-v1" in both[1].stdout
    assert heard_versions(world, fresh) == ["version-laptop-v1"]
    # the local entries gone again: the launcher runs
    assert cli("uninstall", str(repo), cwd=repo).returncode == 0
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    ran = run_command(CLAUDE_CMD, later, claude_start("44444444-aaaa-bbbb-cccc-555555555555", later))
    assert "version-laptop-v1" in ran.stdout


def test_status_says_per_folder_whether_local_entries_the_shared_files_or_nothing_cover_it(world):
    repo = repo_with_commit(world.tmp)
    second = world.tmp / "repo-second"
    git("worktree", "add", "-q", "-b", "other", str(second), cwd=repo)
    plain = cli("status", str(repo), cwd=repo).stdout
    assert "covered by" not in plain and "kit file" not in plain  # as before, when nothing is shared
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    out = cli("status", str(repo), cwd=repo).stdout
    assert f"{repo.resolve()}: covered by Claude Code: the shared files with this clone's kit file; Codex: the shared files with this clone's kit file" in out
    assert f"{second.resolve()}: not covered" in out  # no commit yet: this folder has no shared files
    assert "this clone's kit file: yes (tell mode" in out
    commit_all(repo)
    git("merge", "-q", "main", cwd=second)
    assert "repo-second: covered by Claude Code: the shared files" in cli("status", str(repo), cwd=repo).stdout
    (repo / ".git" / KIT_NAME).unlink()
    out = cli("status", str(repo), cwd=repo).stdout
    assert "no kit file, so they do nothing" in out and "this clone's kit file: none" in out
    assert install(repo, world, "tell", "--shared").returncode == 0


def test_the_local_install_without_shared_is_as_it_was(world, monkeypatch):
    wake_on(monkeypatch)
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "stop", "--codex")
    assert done.returncode == 0, done.stderr
    assert "installed in 1 of 1 working folders" in done.stdout and "kit file" not in done.stdout
    assert not (repo / ".relate-hook").exists() and not (repo / ".claude" / "settings.json").exists()
    assert not (repo / ".git" / KIT_NAME).exists()
    assert "-m gatekeeper.hooks run" in (repo / ".claude" / "settings.local.json").read_text()
    assert set(json.loads((repo / ".codex" / "hooks.json").read_text())["hooks"]) == set(hooks.CODEX_EVENTS)
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    marker = json.loads((repo / ".codex" / "relate-hooks" / "install.json").read_text())
    assert marker == {"had_hooks_entry": False}
    gone = cli("uninstall", str(repo), cwd=repo)
    assert gone.returncode == 0 and "commit" not in gone.stdout and "kit file" not in gone.stdout
    assert json.loads((repo / ".codex" / "hooks.json").read_text()) == {}  # never deleted by a plain uninstall


def test_shared_install_needs_the_top_of_a_working_folder_in_a_git_repo(world):
    repo = repo_with_commit(world.tmp)
    sub = repo / "sub"
    sub.mkdir()
    done = install(sub, world, "tell", "--shared")
    assert done.returncode == 1 and "not the top of a working folder" in done.stderr and not (sub / ".relate-hook").exists()
    plain = world.tmp / "plain"
    plain.mkdir()
    done = install(plain, world, "tell", "--shared")
    assert done.returncode == 1 and "not in a git repo" in done.stderr and not (plain / ".relate-hook").exists()


def stub_python(tmp):
    """A python that does nothing but leave a mark: it shows whether the launcher started one."""
    mark = tmp / "python-started"
    stub = tmp / "stub-python"
    stub.write_text(f"#!/bin/sh\ntouch '{mark}'\n")
    stub.chmod(0o755)
    return stub, mark


def test_claude_codes_before_a_tool_call_starts_no_python_for_other_tools_unless_the_mode_is_stop(world):
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    assert commands(repo, ".claude/settings.json")["PreToolUse"] == CLAUDE_PRE
    stub, mark = stub_python(world.tmp)
    kit = repo / ".git" / KIT_NAME
    kit.write_text(kit.read_text().replace(f"RELATE_PY='{sys.executable}'", f"RELATE_PY='{stub}'"))
    pre = {"session_id": SESSION, "cwd": str(repo), "hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {}}
    for mode in ("record", "tell"):
        kit.write_text(kit.read_text().replace("RELATE_MODE='record'", f"RELATE_MODE='{mode}'").replace("RELATE_MODE='tell'", f"RELATE_MODE='{mode}'"))
        ran = run_command(CLAUDE_PRE, repo, pre)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "") and not mark.exists(), mode
    for tool in ("Bash", "mcp__slack__send_message"):  # the action classes look at these in every mode
        for mode in ("record", "tell"):
            kit.write_text(kit.read_text().replace("RELATE_MODE='record'", f"RELATE_MODE='{mode}'").replace("RELATE_MODE='tell'", f"RELATE_MODE='{mode}'"))
            ran = run_command(CLAUDE_PRE, repo, {**pre, "tool_name": tool, "tool_input": {"command": "ls"}})
            assert ran.returncode == 0 and mark.exists(), (tool, mode)
            mark.unlink()
    kit.write_text(kit.read_text().replace("RELATE_MODE='record'", "RELATE_MODE='tell'"))
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo, "PostToolUse"))  # any other moment starts it
    assert ran.returncode == 0 and mark.exists()
    mark.unlink()
    ran = run_command(CODEX_CMD, repo, codex_start(CS, repo, "PreToolUse"), claude=False)  # Codex's always does
    assert ran.returncode == 0 and mark.exists()
    mark.unlink()
    kit.write_text(kit.read_text().replace("RELATE_MODE='tell'", "RELATE_MODE='stop'"))
    assert run_command(CLAUDE_PRE, repo, pre).returncode == 0 and mark.exists()  # stop mode: the hook runs


def test_a_broken_local_entry_does_not_silence_the_launcher(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared").returncode == 0
    commit_all(repo)
    later = world.tmp / "later"
    git("worktree", "add", "-q", "-b", "later", str(later), cwd=repo)
    assert install(repo, world, "tell").returncode == 0  # a local entry too, in every folder
    local = later / ".claude" / "settings.local.json"
    assert "-m gatekeeper.hooks run" in local.read_text()
    good = local.read_text()
    for broken in (good.replace(sys.executable, "/gone/python"), good.replace("PYTHONPATH=", "PYTHONPATH=/gone")):
        local.write_text(broken)
        ran = run_command(CLAUDE_CMD, later, claude_start(SESSION, later))
        assert ran.returncode == 0 and ran.stderr == "" and "additionalContext" in ran.stdout  # it ran: the first time it also heard v1
        assert agents(world, agent_id(world)) == [{"name": f"later {SESSION[:8]}", "tool": "claude-code"}]
    local.write_text(good)  # a working local entry: the launcher steps aside again
    ran = run_command(CLAUDE_CMD, later, claude_start("55555555-aaaa-bbbb-cccc-666666666666", later))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


def test_a_kit_whose_source_folder_is_missing_says_one_line_and_does_nothing(world):
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared").returncode == 0
    kit = repo / ".git" / KIT_NAME
    src = str(Path(hooks.__file__).resolve().parents[1])
    kit.write_text(kit.read_text().replace(f"RELATE_SRC='{src}'", "RELATE_SRC='/no/such/src'"))
    ran = run_command(CLAUDE_CMD, repo, claude_start(SESSION, repo))
    assert ran.returncode == 0 and ran.stdout == "" and len(ran.stderr.strip().splitlines()) == 1 and "source folder" in ran.stderr


def test_local_claude_entries_stay_in_a_folder_on_an_older_commit(world):
    repo = repo_with_commit(world.tmp)
    old = world.tmp / "old-checkout"
    git("worktree", "add", "-q", "-b", "old", str(old), cwd=repo)
    assert install(repo, world, "tell").returncode == 0
    done = install(repo, world, "tell", "--shared")
    assert done.returncode == 0, done.stderr
    assert hooks.status_of(old)["installed"] and not hooks.status_of(repo)["installed"]
    out = cli("status", str(repo), cwd=repo).stdout
    assert f"{old.resolve()}: covered by Claude Code: local entries" in out


def test_a_codex_file_left_empty_by_an_old_install_is_deleted_and_a_person_own_file_is_warned_about(world):
    repo = repo_with_commit(world.tmp)
    old = world.tmp / "wt-old"
    own = world.tmp / "wt-own"
    git("worktree", "add", "-q", "-b", "old", str(old), cwd=repo)
    git("worktree", "add", "-q", "-b", "own", str(own), cwd=repo)
    (own / ".codex").mkdir()
    (own / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo cx"}]}]}}))
    assert install(repo, world, "tell", "--codex").returncode == 0
    (old / ".codex" / "relate-hooks" / "install.json").write_text('{"had_hooks_entry": false}')  # an install from before
    done = install(repo, world, "tell", "--shared", "--codex")
    assert done.returncode == 0, done.stderr
    assert not (old / ".codex" / "hooks.json").exists()
    assert (own / ".codex" / "hooks.json").exists()
    warned = [line for line in done.stdout.splitlines() if line.startswith("warning:")]
    assert len(warned) == 1 and str(own.resolve()) in warned[0] and "merge" in warned[0] and str(old.resolve()) not in warned[0]
    commit_all(repo)
    git("merge", "-q", "main", cwd=old)  # not blocked
    assert (old / ".codex" / "hooks.json").is_file()
    refused = subprocess.run(["git", "merge", "-q", "main"], cwd=own, capture_output=True, text=True)
    assert refused.returncode != 0 and "untracked" in refused.stderr  # what the warning is about


def test_uninstall_from_a_subfolder_is_refused_and_changes_nothing(world):
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared", "--codex").returncode == 0
    commit_all(repo)
    sub = repo / "sub"
    sub.mkdir()
    done = cli("uninstall", str(sub), cwd=sub)
    assert done.returncode == 1 and "not the top of a working folder" in done.stderr
    assert (repo / ".git" / KIT_NAME).exists() and (repo / ".relate-hook").exists()
    assert hooks.shared_present(repo, hooks.SHARED_SETTINGS)
    assert cli("uninstall", str(repo), cwd=repo).returncode == 0
    assert not (repo / ".git" / KIT_NAME).exists()


def test_the_launcher_steps_aside_only_for_a_moment_the_local_file_covers(world, ups):
    """A local install made before the action classes has no before-a-tool-call entry in `record` or `tell`: the
    launcher then runs that moment itself (and steps aside for the moments the local file does cover)."""
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    assert install(repo, world, "tell", "--shared").returncode == 0
    commit_all(repo)
    later = world.tmp / "later"
    git("worktree", "add", "-q", "-b", "later", str(later), cwd=repo)
    assert install(repo, world, "tell").returncode == 0
    local = later / ".claude" / "settings.local.json"
    data = json.loads(local.read_text())
    assert "PreToolUse" in data["hooks"]
    pre = {"session_id": SESSION, "cwd": str(later), "hook_event_name": "PreToolUse", "tool_name": "Bash",
           "tool_input": {"command": "npm publish"}}
    ran = run_command(CLAUDE_PRE, later, pre)  # the local file has an entry for it: the launcher steps aside
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    del data["hooks"]["PreToolUse"]  # an install made before this change
    local.write_text(json.dumps(data))
    ran = run_command(CLAUDE_PRE, later, pre)
    assert ran.returncode == 0 and '"permissionDecision": "deny"' in ran.stdout and "publish something" in ran.stdout, ran.stdout
    ran = run_command(CLAUDE_CMD, later, claude_start("66666666-aaaa-bbbb-cccc-777777777777", later))  # session start: covered
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
