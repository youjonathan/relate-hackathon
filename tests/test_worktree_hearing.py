"""A working folder made AFTER a shared install hears a signed change (docs/hooks.md, "The shared install").

`claude --worktree NAME` puts the new folder at `<repo>/.claude/worktrees/NAME` on branch `worktree-NAME`; the Codex app
makes folders with a detached head; OpenCode's plugin finds the kit file in the git common folder from wherever it
runs. Each hook is the exact committed command run through `sh -c` (or, for OpenCode, the `hooks run --program opencode`
command built in Python, with the kit read from that folder by `hooks.read_kit`), against a real running `up`. The real
OpenCode plugin is run in a worktree by the Modal case `tools/opencode-check/` `worktree`. A folder made from a commit
before the shared files has no hooks and says nothing."""

import json
import subprocess
import sys

from gatekeeper import hooks
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first
from test_hooks import ENV, SESSION, agent_id, cli, git, heard_versions, rows, sign, start, world  # noqa: F401
from test_codex_hooks import CS, agent as codex_agent
from test_opencode_hooks import OS, agent as opencode_agent
from test_shared_hooks import (CLAUDE_CMD, CODEX_CMD, claude_start, codex_start, commands, commit_all, install,
                               repo_with_commit, run_command)

PLUGIN = ".opencode/plugins/relate.ts"


def shared_repo(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "tell", "--shared", "--codex", "--opencode")
    assert done.returncode == 0, done.stderr
    return repo, done


def test_the_install_tells_the_person_to_push_the_files_too(world, ups):
    repo, done = shared_repo(world, ups)
    lines = done.stdout.splitlines()
    i = [n for n, l in enumerate(lines) if l.startswith("commit these 5 files")][0]
    assert lines[i + 1] == ("then get them onto the remote's default branch (for example main): a working folder Claude Code makes "
                            "with --worktree starts from the remote's default branch, so until the files are there it has no hooks")


def test_a_claude_code_worktree_nested_in_the_repo_hears_version_1(world, ups):
    repo, _ = shared_repo(world, ups)
    commit_all(repo)
    nested = repo / ".claude" / "worktrees" / "helper"
    git("worktree", "add", "-q", "-b", "worktree-helper", str(nested), cwd=repo)
    assert (nested / ".relate-hook").is_file() and (nested / PLUGIN).is_file()
    command = commands(nested, ".claude/settings.json")["SessionStart"]
    assert command == CLAUDE_CMD
    ran = run_command(command, nested, claude_start(SESSION, nested))
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    assert heard_versions(world) == ["version-laptop-v1"]
    assert "version-laptop-v1" in json.loads(ran.stdout)["hookSpecificOutput"]["additionalContext"]
    assert (nested / ".claude" / "relate-hooks").is_dir()
    assert git("status", "--porcelain", cwd=nested).strip() == ""  # the state folder is not listed in the new folder
    main_status = git("status", "--porcelain", "--untracked-files=all", cwd=repo)
    assert "relate-hooks" not in main_status and ".relate-hook" not in main_status, main_status  # nor in the main folder's


def test_a_detached_head_worktree_hears_through_the_committed_codex_command(world, ups):
    repo, _ = shared_repo(world, ups)
    commit_all(repo)
    detached = world.tmp / "codex-app"
    git("worktree", "add", "-q", "--detach", str(detached), cwd=repo)
    assert git("branch", "--show-current", cwd=detached).strip() == ""
    command = commands(detached, ".codex/hooks.json")["SessionStart"]
    assert command == CODEX_CMD
    ran = run_command(command, detached, codex_start(CS, detached), claude=False)
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    assert rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS v",
                a=codex_agent()) == [{"v": "version-laptop-v1"}]
    assert "version-laptop-v1" in json.loads(ran.stdout)["hookSpecificOutput"]["additionalContext"]
    assert git("status", "--porcelain", cwd=detached).strip() == ""


def test_the_opencode_plugin_in_a_later_worktree_finds_the_kit_and_hears(world, ups):
    repo, _ = shared_repo(world, ups)
    commit_all(repo)
    later = world.tmp / "oc-later"
    git("worktree", "add", "-q", "-b", "oc-later", str(later), cwd=repo)
    assert (later / PLUGIN).read_bytes() == (repo / PLUGIN).read_bytes()
    kit = hooks.read_kit(later)  # what the plugin reads: the kit file in the git common folder, found from this folder
    assert kit and kit["RELATE_COPY"] == str(world.laptop.resolve()) and kit["RELATE_PERSON"] == JONATHAN
    kit_file = hooks.common_dir(later) / hooks.KIT_NAME
    assert kit_file.is_file() and kit_file.parent == (repo / ".git").resolve()
    argv = [sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", kit["RELATE_COPY"], "--mode", kit["RELATE_MODE"],
            "--person", kit["RELATE_PERSON"], "--program", "opencode"]
    data = {"hook_event_name": "SessionStart", "session_id": OS, "cwd": str(later), "source": "startup"}
    done = subprocess.run(argv, input=json.dumps(data), capture_output=True, text=True, cwd=later,
                          env={**ENV, hooks.KIT_ENV: str(kit_file)}, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "version-laptop-v1" in json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(v:Version) RETURN v.id AS v",
                a=opencode_agent()) == [{"v": "version-laptop-v1"}]
    assert git("status", "--porcelain", cwd=later).strip() == ""


def test_a_worktree_made_from_a_commit_before_the_shared_files_has_no_hooks_and_is_named_not_covered(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    old_commit = git("rev-parse", "HEAD", cwd=repo).strip()
    done = install(repo, world, "tell", "--shared", "--codex", "--opencode")
    assert done.returncode == 0, done.stderr
    commit_all(repo)
    old = world.tmp / "from-before"
    git("worktree", "add", "-q", "--detach", str(old), old_commit, cwd=repo)
    for rel in (".relate-hook", ".claude/settings.json", ".codex/hooks.json", PLUGIN):
        assert not (old / rel).exists(), rel  # nothing there for a program to run
    assert git("status", "--porcelain", "--untracked-files=all", cwd=old).strip() == ""
    assert rows(world, "MATCH (a:Agent) RETURN a.id AS id") == []  # nothing ran, nothing was heard
    out = cli("status", str(repo), cwd=repo).stdout
    assert f"{old.resolve()}: not covered" in out
