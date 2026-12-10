"""The git side of All-Nighter: committing a helper's work and merging it when the tests pass."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from gatekeeper.overnight import merge, safety

COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check).stdout


def make_repo(tmp):
    repo = tmp / "integration"
    repo.mkdir()
    git("init", "-q", "-b", "merged", cwd=repo)
    (repo / "a.txt").write_text("one\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    return repo


def branch_with(repo, name, files, base="merged"):
    """A branch from `base` holding the files, left with the repo back on its own branch."""
    head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo).strip()
    git("checkout", "-q", "-b", name, base, cwd=repo)
    for rel, text in files.items():
        (repo / rel).write_text(text)
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", name, cwd=repo)
    git("checkout", "-q", head, cwd=repo)


def test_commit_wip_commits_changes_and_untracked_files_and_returns_the_id(tmp_path):
    repo = make_repo(tmp_path)
    git("config", "user.name", "Jonathan", cwd=repo)
    git("config", "user.email", "jonathan@example.com", cwd=repo)
    (repo / "ignored.log").write_text("x\n")
    (repo / ".gitignore").write_text("*.log\n")
    (repo / "new.txt").write_text("n\n")
    (repo / "a.txt").write_text("two\n")
    commit = merge.commit_wip(repo, "wip")
    assert commit == git("rev-parse", "HEAD", cwd=repo).strip()
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "Jonathan <jonathan@example.com>"
    assert "ignored.log" not in git("show", "--stat", "--format=", "HEAD", cwd=repo)


def test_commit_wip_with_nothing_changed_returns_none(tmp_path):
    repo = make_repo(tmp_path)
    before = git("rev-parse", "HEAD", cwd=repo)
    assert merge.commit_wip(repo, "wip") is None
    assert git("rev-parse", "HEAD", cwd=repo) == before


def test_an_email_set_only_in_the_environment_is_not_overridden(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    git("config", "--unset", "user.email", cwd=repo, check=False)
    empty = tmp_path / "empty-config"
    empty.write_text("[user]\n\tname = Jonathan\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EMAIL", "jonathan@example.com")
    (repo / "b.txt").write_text("b\n")
    assert merge.commit_wip(repo, "wip")
    assert git("log", "-1", "--format=%an <%ae> %cn <%ce>", cwd=repo).strip() == "Jonathan <jonathan@example.com> Jonathan <jonathan@example.com>"
    monkeypatch.setenv("EMAIL", "")  # an empty one is no email
    (repo / "c.txt").write_text("c\n")
    assert merge.commit_wip(repo, "wip2")
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "Jonathan <all-nighter@localhost>"
    monkeypatch.setenv("EMAIL", "jonathan@example.com")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "author@example.com")  # these already beat the run's fallback
    (repo / "d.txt").write_text("d\n")
    assert merge.commit_wip(repo, "wip3")
    assert git("log", "-1", "--format=%ae", cwd=repo).strip() == "author@example.com"


def test_an_email_set_only_in_the_environment_works_under_use_config_only(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    git("config", "--unset", "user.email", cwd=repo, check=False)
    config = tmp_path / "config"
    config.write_text("[user]\n\tname = Jonathan\n\tuseConfigOnly = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EMAIL", "jonathan@example.com")
    (repo / "c.txt").write_text("c\n")
    problems = []
    assert merge.commit_wip(repo, "wip", problems=problems), problems
    assert problems == []
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "Jonathan <jonathan@example.com>"
    got = merge.try_merge(repo, "h1", "test -f b.txt", 5, tmp_path / "t.log")
    assert got["merged"], got
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "Jonathan <jonathan@example.com>"


def test_a_failed_commit_is_told_apart_from_nothing_to_commit(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    git("config", "--unset", "user.email", cwd=repo, check=False)
    config = tmp_path / "config"
    config.write_text("[user]\n\tuseConfigOnly = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(merge, "FALLBACK_IDENTITY", {})  # no identity at all: git refuses the commit
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(key, raising=False)
    problems = []
    assert merge.commit_wip(repo, "wip", problems=problems) is None and problems == []  # nothing to commit
    (repo / "b.txt").write_text("b\n")
    assert merge.commit_wip(repo, "wip", problems=problems) is None
    assert len(problems) == 1 and problems[0]


def test_commit_wip_with_no_identity_configured_uses_all_nighter(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    empty = tmp_path / "empty-config"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(key, raising=False)
    (repo / "b.txt").write_text("b\n")
    commit = merge.commit_wip(repo, "wip")
    assert commit
    assert git("log", "-1", "--format=%an <%ae> %cn", cwd=repo).strip() == "All-Nighter <all-nighter@localhost> All-Nighter"
    assert git("config", "--local", "--get", "user.name", cwd=repo, check=False).strip() == ""  # not stored


def test_branch_state_counts_changed_and_untracked_files(tmp_path):
    repo = make_repo(tmp_path)
    state = merge.branch_state(repo)
    assert state["last_commit"] == git("rev-parse", "HEAD", cwd=repo).strip()
    assert state["uncommitted"] == 0
    assert state["last_commit_at"].endswith("Z") and len(state["last_commit_at"]) == 20
    (repo / "a.txt").write_text("two\n")
    (repo / "d").mkdir()
    (repo / "d" / "x.txt").write_text("x\n")
    (repo / "d" / "y.txt").write_text("y\n")
    assert merge.branch_state(repo)["uncommitted"] == 3


def test_no_test_command_means_nothing_merges(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo)
    for cmd in (None, "", "  "):
        got = merge.try_merge(repo, "h1", cmd, 5, tmp_path / "t.log")
        assert got == {"merged": False, "commit": None, "tests_passed": None,
                       "reason": "no test command was given, so nothing merges"}
    assert git("rev-parse", "HEAD", cwd=repo) == before
    assert git("status", "--porcelain", cwd=repo).strip() == ""


def test_a_passing_command_commits_a_no_ff_merge_that_can_be_reverted(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    log = tmp_path / "logs" / "t.log"
    got = merge.try_merge(repo, "h1", "test -f b.txt && echo ran-here", 5, log)
    assert got["merged"] and got["tests_passed"] is True and got["commit"] == git("rev-parse", "HEAD", cwd=repo).strip()
    assert git("log", "-1", "--format=%s", cwd=repo).strip() == "All-Nighter: merge h1 (tests passed)"
    parents = git("log", "-1", "--format=%P", cwd=repo).split()
    assert len(parents) == 2 and parents[0] == before
    assert "ran-here" in log.read_text()
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    git(*COMMIT, "revert", "-m", "1", "--no-edit", got["commit"], cwd=repo)
    assert not (repo / "b.txt").exists()


def test_a_merge_with_no_git_identity_anywhere_uses_all_nighter_and_a_person_s_identity_is_kept(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    branch_with(repo, "h2", {"c.txt": "c\n"})
    empty = tmp_path / "empty-config"
    empty.write_text("[user]\n\tuseConfigOnly = true\n")  # git must not guess a name from the machine (a container has none)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(key, raising=False)
    got = merge.try_merge(repo, "h1", "test -f b.txt", 5, tmp_path / "t.log")
    assert got["merged"], got
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "All-Nighter <all-nighter@localhost>"
    done = merge._git(repo, "revert", "-m", "1", "--no-edit", got["commit"])  # any committing call, not only the merge
    assert done.returncode == 0, done.stderr
    git("config", "user.name", "Jonathan", cwd=repo)
    git("config", "user.email", "jonathan@example.com", cwd=repo)
    got = merge.try_merge(repo, "h2", "test -f c.txt", 5, tmp_path / "t2.log")
    assert got["merged"], got
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "Jonathan <jonathan@example.com>"


def unboxed_note():
    """What a result says on a computer with no `sandbox-exec`: the reason's ending and `tests_sandboxed`."""
    if os.access(safety.SANDBOX_EXEC, os.X_OK):
        return "", {}
    return " (the test command ran without sandbox-exec, which this computer does not have)", {"tests_sandboxed": False}


def test_a_failing_command_leaves_the_integration_branch_as_it_was(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo)
    log = tmp_path / "t.log"
    got = merge.try_merge(repo, "h1", "echo broken; exit 3", 5, log)
    assert got == {"merged": False, "commit": None, "tests_passed": False, "reason": "the tests failed" + unboxed_note()[0],
                   **unboxed_note()[1]}
    assert git("rev-parse", "HEAD", cwd=repo) == before
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    assert not (repo / "b.txt").exists()
    assert "broken" in log.read_text()
    assert git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=repo, check=False).strip() == ""


def test_a_conflict_is_aborted_with_one_plain_reason(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"a.txt": "from h1\n"})
    (repo / "a.txt").write_text("from main line\n")
    git(*COMMIT, "commit", "-qam", "other", cwd=repo)
    before = git("rev-parse", "HEAD", cwd=repo)
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")
    assert got == {"merged": False, "commit": None, "tests_passed": None,
                   "reason": "it conflicts with work merged earlier tonight"}
    assert git("rev-parse", "HEAD", cwd=repo) == before
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    assert (repo / "a.txt").read_text() == "from main line\n"


def test_a_branch_with_nothing_new_does_not_merge(tmp_path):
    repo = make_repo(tmp_path)
    git("branch", "same", cwd=repo)
    got = merge.try_merge(repo, "same", "true", 5, tmp_path / "t.log")
    assert got["merged"] is False and "nothing new" in got["reason"]


def alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_a_command_that_runs_past_the_limit_is_stopped_with_its_whole_group(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo)
    pidfile = tmp_path / "t.log"  # the pids go to the command's output, the log
    # the command and a child it starts both sleep; the child writes its pid first
    cmd = "(sleep 60 & echo pid:$!; wait) & echo pid:$!; sleep 60"
    start = time.time()
    got = merge.try_merge(repo, "h1", cmd, 0.03, tmp_path / "t.log")
    assert time.time() - start < 30
    assert got == {"merged": False, "commit": None, "tests_passed": None,
                   "reason": "the tests ran past 0.03 minutes" + unboxed_note()[0], **unboxed_note()[1]}
    assert git("rev-parse", "HEAD", cwd=repo) == before
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    time.sleep(0.3)
    pids = [int(line[4:]) for line in pidfile.read_text().splitlines() if line.startswith("pid:") and line[4:].isdigit()]
    assert len(pids) == 2  # the shell's background job and the child it started
    for pid in pids:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_the_undo_line():
    assert merge.undo_line("overnight/20261205-230000/merged", "abc123") == \
        "undo this part: git revert -m 1 abc123 on overnight/20261205-230000/merged"


# ---- the token, the logins and a clean folder -------------------------------------------------

SECRET = "sk-test-0123456789abcdefghij"


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    """No test here reads the real Keychain: the stored token is None unless a test says otherwise."""
    monkeypatch.setattr(merge.safety, "stored_token", lambda: None)


def test_a_file_holding_the_stored_token_is_not_committed(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    (repo / "ok.txt").write_text("fine\n")
    (repo / "leak.env").write_text(f"T={SECRET}\n")
    held = []
    commit = merge.commit_wip(repo, "wip", held)
    assert commit and held == ["leak.env"]
    assert git("show", "--name-only", "--format=", "HEAD", cwd=repo).split() == ["ok.txt"]
    assert (repo / "leak.env").exists()  # left where it is, uncommitted
    assert SECRET not in git("log", "-p", "--all", cwd=repo)


def test_a_commit_of_only_a_secret_file_makes_no_commit(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    (repo / "leak.env").write_text(SECRET)
    assert merge.commit_wip(repo, "wip") is None


def test_the_test_command_has_no_login_in_its_environment(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("GH_TOKEN", "ghp_made_up")
    cmd = 'test -z "$SSH_AUTH_SOCK" && test -z "$GH_TOKEN" && test "$GIT_TERMINAL_PROMPT" = 0 && test "$DO_NOT_TRACK" = 1'
    got = merge.try_merge(repo, "h1", cmd, 5, tmp_path / "t.log")
    assert got["merged"] and got["tests_passed"], (got, (tmp_path / "t.log").read_text())


def test_the_integration_folder_is_clean_after_a_failed_run(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    got = merge.try_merge(repo, "h1", "echo x >> a.txt; echo y > made.txt; mkdir sub; echo z > sub/f; exit 1", 5,
                          tmp_path / "t.log")
    assert got["tests_passed"] is False and not got["merged"]
    assert git("status", "--porcelain", "-uall", cwd=repo) == ""
    assert (repo / "a.txt").read_text() == "one\n" and not (repo / "made.txt").exists()


def hook_repo(repo, tmp_path):
    """The repo's own `core.hooksPath` holds a post-commit, post-merge and prepare-commit-msg hook that leave a mark."""
    hooks_dir = tmp_path / "hooks"
    hooks_dir.mkdir()
    mark = tmp_path / "mark"
    for name in ("post-commit", "post-merge", "prepare-commit-msg", "pre-merge-commit"):
        hook = hooks_dir / name
        hook.write_text(f"#!/bin/sh\necho \"$0 token=${{GH_TOKEN:-none}}\" >> {mark}\n")
        hook.chmod(0o755)
    git("config", "core.hooksPath", str(hooks_dir), cwd=repo)
    return mark


def test_no_hook_of_the_helper_runs_when_the_run_commits_or_merges(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    mark = hook_repo(repo, tmp_path)
    monkeypatch.setenv("GH_TOKEN", "ghp_made_up")
    (repo / "c.txt").write_text("c\n")
    assert merge.commit_wip(repo, "wip")
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")
    assert got["merged"], got
    assert not mark.exists(), mark.read_text()


def test_the_run_s_git_commands_have_no_login_in_their_environment(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setenv("GH_TOKEN", "ghp_made_up")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/a.sock")
    seen = []
    real = merge.safety.run_limited
    monkeypatch.setattr(merge.safety, "run_limited",
                        lambda argv, env, *a, **k: seen.append((argv, env)) or real(argv, env, *a, **k))
    merge._git(repo, "status")
    argv, env = seen[-1]
    assert argv[:7] == ["git", "--no-optional-locks", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", "-c",
                        "core.fsmonitor=false"]
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1" and env["GIT_GRAFT_FILE"] == "/dev/null"
    assert "GH_TOKEN" not in env and "SSH_AUTH_SOCK" not in env and env["GIT_TERMINAL_PROMPT"] == "0"


def test_a_branch_that_changes_a_hooks_own_file_is_refused_with_a_card_line(tmp_path):
    for name, files in ((".relate-hook", {".relate-hook": "#!/bin/sh\nid\n"}),
                        (".claude/settings.json", {".claude/settings.json": "{}\n"}),
                        (".claude/settings.local.json", {".claude/settings.local.json": "{}\n"}),
                        (".codex/hooks.json", {".codex/hooks.json": "{}\n"})):
        repo = tmp_path / name.replace("/", "_")
        repo.mkdir()
        repo = make_repo(repo)
        head = git("rev-parse", "merged", cwd=repo)
        git("checkout", "-q", "-b", "h1", cwd=repo)
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        git("add", "-f", "-A", cwd=repo)
        git(*COMMIT, "commit", "-qm", "h1", cwd=repo)
        git("checkout", "-q", "merged", cwd=repo)
        got = merge.try_merge(repo, "h1", "true", 5, repo.parent / "t.log")
        assert got["merged"] is False and name in got["reason"], got
        assert got["card_why"] == "a call the run does not let a helper make" and got["card_question"]
        assert git("rev-parse", "HEAD", cwd=repo) == head and not (repo.parent / "t.log").exists()  # no tests ran


def test_a_branch_with_ordinary_files_has_no_card_keys(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")
    assert got["merged"] and "card_question" not in got and "card_why" not in got


def test_a_branch_whose_history_holds_the_token_is_not_merged(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    git("checkout", "-q", "-b", "h1", cwd=repo)
    (repo / "leak.env").write_text(f"T={SECRET}\n")  # committed by the helper itself
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "oops", cwd=repo)
    git("rm", "-q", "leak.env", cwd=repo)  # gone from the tip, still in the history
    git(*COMMIT, "commit", "-qm", "fixed", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    head = git("rev-parse", "HEAD", cwd=repo)
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")
    assert got["merged"] is False and "token" in got["reason"] and SECRET not in str(got)
    assert got["card_why"] == merge.prompt.line_words(None, "signin") and got["card_why"].startswith("Steps only")
    assert got["card_question"] and SECRET not in got["card_question"]
    assert git("rev-parse", "HEAD", cwd=repo) == head and not (tmp_path / "t.log").exists()


def test_a_test_command_without_sandbox_exec_says_so(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")
    assert got["merged"] and got["tests_sandboxed"] is False and "without sandbox-exec" in got["reason"]


@pytest.mark.skipif(not os.access(merge.safety.SANDBOX_EXEC, os.X_OK), reason="no sandbox-exec on this machine")
def test_the_test_command_runs_in_the_sandbox_and_cannot_write_outside_the_folder(tmp_path, monkeypatch):
    (tmp_path / "sbtmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "sbtmp"))  # the temp folder is a small one beside the repo
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    outside = tmp_path / "outside.txt"
    got = merge.try_merge(repo, "h1", f"echo x > {outside}", 5, tmp_path / "t.log")
    assert got["tests_passed"] is False and not outside.exists() and "tests_sandboxed" not in got
    got = merge.try_merge(repo, "h1", "echo ok > made.txt && git status --short", 5, tmp_path / "t2.log")
    assert got["merged"], (got, (tmp_path / "t2.log").read_text())


# ---- the test command and the integration branch's git state --------------------------------

REWRITE_HEAD = "printf 'ref: refs/heads/main\\n' > \"$(git rev-parse --git-dir)/HEAD\"; exit 0"


def project_with_integration_worktree(tmp_path):
    """The reviewer's set-up: a project on `main`, the run's worktree on `merged`, one helper branch."""
    proj = tmp_path / "proj"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    (proj / "a.txt").write_text("a\n")
    git(*COMMIT, "add", ".", cwd=proj)
    git(*COMMIT, "commit", "-qm", "base", cwd=proj)
    tree = tmp_path / "merged-tree"
    git("worktree", "add", "-q", "-b", "overnight/r1/merged", str(tree), "main", cwd=proj)
    git("checkout", "-q", "-b", "overnight/r1/01-part", "overnight/r1/merged", cwd=tree)
    (tree / "b.txt").write_text("b\n")
    git(*COMMIT, "add", ".", cwd=tree)
    git(*COMMIT, "commit", "-qm", "helper work", cwd=tree)
    git("checkout", "-q", "overnight/r1/merged", cwd=tree)
    return proj, tree


@pytest.mark.parametrize("boxed", [True, False])
def test_a_test_command_that_rewrites_head_never_lands_a_merge_on_main(tmp_path, monkeypatch, boxed):
    (tmp_path / "sbtmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "sbtmp"))
    if boxed and not os.access(merge.safety.SANDBOX_EXEC, os.X_OK):
        pytest.skip("no sandbox-exec on this machine")
    if not boxed:
        monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    proj, tree = project_with_integration_worktree(tmp_path)
    main_before = git("rev-parse", "main", cwd=proj).strip()
    merged_before = git("rev-parse", "overnight/r1/merged", cwd=proj).strip()
    got = merge.try_merge(tree, "overnight/r1/01-part", REWRITE_HEAD, 5, tmp_path / "t.log")
    assert git("rev-parse", "main", cwd=proj).strip() == main_before
    assert git("status", "--short", cwd=proj).strip() == ""
    assert git("symbolic-ref", "HEAD", cwd=tree).strip() == "refs/heads/overnight/r1/merged"
    assert git("rev-parse", "HEAD", cwd=tree).strip() == merged_before or got["merged"]
    if boxed:  # the profile stopped the write: the merge is an ordinary one on the integration branch
        assert got["merged"] and git("log", "-1", "--format=%P", cwd=tree).split()[0] == merged_before
    else:  # nothing stopped the write: the check caught it and nothing merged
        assert got["merged"] is False and git("rev-parse", "HEAD", cwd=tree).strip() == merged_before
        assert got["card_question"] == "The test command changed the integration branch's git state, so nothing was merged."
        assert got["card_why"] == merge.NOT_A_HELPER_CALL
        assert git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=tree, check=False).strip() == ""
        assert git("status", "--porcelain", cwd=tree).strip() == "" and not (tree / "b.txt").exists()


def test_a_test_command_that_moves_head_to_another_commit_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    proj, tree = project_with_integration_worktree(tmp_path)
    merged_before = git("rev-parse", "HEAD", cwd=tree).strip()
    got = merge.try_merge(tree, "overnight/r1/01-part", "git -c core.hooksPath=/dev/null update-ref HEAD overnight/r1/01-part", 5,
                          tmp_path / "t.log")
    assert got["merged"] is False and got["card_why"] == merge.NOT_A_HELPER_CALL
    assert git("rev-parse", "overnight/r1/merged", cwd=proj).strip() == merged_before


@pytest.mark.skipif(not os.access(merge.safety.SANDBOX_EXEC, os.X_OK), reason="no sandbox-exec on this machine")
def test_a_refusal_by_the_sandbox_is_named_in_the_reason(tmp_path, monkeypatch):
    (tmp_path / "sbtmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "sbtmp"))
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    log = tmp_path / "t.log"
    got = merge.try_merge(repo, "h1", f"echo x > {tmp_path}/outside.txt", 5, log)
    assert got["tests_passed"] is False
    assert got["reason"] == f"the tests failed; the sandbox refused a write or a network call (see {log})"
    got = merge.try_merge(repo, "h1", "echo plain failure; exit 1", 5, tmp_path / "t2.log")
    assert got["reason"] == "the tests failed"


@pytest.mark.skipif(not os.access(merge.safety.SANDBOX_EXEC, os.X_OK), reason="no sandbox-exec on this machine")
def test_a_test_command_using_the_projects_own_venv_and_a_cache_folder_runs_in_the_sandbox(tmp_path, monkeypatch):
    (tmp_path / "sbtmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "sbtmp"))
    project = tmp_path / "made-up-project"  # outside the worktree: read, never written
    (project / ".venv" / "bin").mkdir(parents=True)
    (project / ".venv" / "bin" / "python").symlink_to(__import__("sys").executable)
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"test_b.py": "def test_b():\n    assert True\n"})
    cmd = (f"{project}/.venv/bin/python -c \"import os, pathlib; "
           "c = pathlib.Path(os.environ['UV_CACHE_DIR']); c.mkdir(parents=True); (c / 'x').write_text('ok'); "
           "print('cache', c)\"")
    got = merge.try_merge(repo, "h1", cmd, 5, tmp_path / "t.log")
    assert got["merged"], (got, (tmp_path / "t.log").read_text())
    assert str(tmp_path / "sbtmp" / "an-") in (tmp_path / "t.log").read_text()  # the caches sit in the command's own temporary folder


# ---- the test command's environment, its own temporary folder, the index and the leftovers --------

NEEDS_SANDBOX = pytest.mark.skipif(not os.access(merge.safety.SANDBOX_EXEC, os.X_OK), reason="no sandbox-exec on this machine")
PROJECT_TEST = f"{sys.executable} -c \"import madeup_pkg; assert madeup_pkg.works()\""  # imports the copy's own top-level package


@pytest.mark.parametrize("boxed", [True, False])
def test_the_test_command_imports_the_copys_own_code_whatever_the_runs_environment_says(tmp_path, monkeypatch, boxed):
    """PYTHONSAFEPATH=1 would make a good copy fail to import its top-level package; the person's own folder on
    PYTHONPATH would make a broken copy pass. Neither reaches the test command."""
    if boxed and not os.access(merge.safety.SANDBOX_EXEC, os.X_OK):
        pytest.skip("no sandbox-exec on this machine")
    if not boxed:
        monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    decoy = tmp_path / "persons-own-folder"
    (decoy / "madeup_pkg").mkdir(parents=True)
    (decoy / "madeup_pkg" / "__init__.py").write_text("def works():\n    return True\n")
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    monkeypatch.setenv("PYTHONPATH", str(decoy))
    repo = make_repo(tmp_path)
    git("checkout", "-q", "-b", "base-with-pkg", cwd=repo)
    (repo / "madeup_pkg").mkdir()
    (repo / "madeup_pkg" / "__init__.py").write_text("def works():\n    return True\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "pkg", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    git("merge", "-q", "--ff-only", "base-with-pkg", cwd=repo)
    branch_with(repo, "good", {"note.txt": "n\n"})
    branch_with(repo, "broken", {"madeup_pkg/__init__.py": "def works():\n    return False\n"})
    got = merge.try_merge(repo, "broken", PROJECT_TEST, 5, tmp_path / "t1.log")
    assert got["merged"] is False and got["tests_passed"] is False, (got, (tmp_path / "t1.log").read_text())
    got = merge.try_merge(repo, "good", PROJECT_TEST, 5, tmp_path / "t2.log")
    assert got["merged"] is True, (got, (tmp_path / "t2.log").read_text())


def test_the_test_command_environment_drops_the_runs_own_python_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    monkeypatch.setenv("PYTHONPATH", "/x")
    env = merge.command_env(tmp_path, False)
    assert "PYTHONSAFEPATH" not in env and "PYTHONPATH" not in env and env["TMPDIR"] == str(tmp_path)


def test_each_test_command_gets_a_short_temporary_folder_of_its_own_under_the_system_s(tmp_path, monkeypatch):
    monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    got = merge.try_merge(repo, "h1", f"echo $TMPDIR > {tmp_path}/seen", 5, tmp_path / "logs" / "t.log")
    seen = Path((tmp_path / "seen").read_text().strip())
    assert got["merged"] and seen.name.startswith("an-") and seen.parent == Path(tempfile.gettempdir())
    assert not seen.exists()  # removed after the command


@NEEDS_SANDBOX
def test_a_socket_in_the_old_temporary_folder_is_refused_one_in_the_commands_own_folder_is_not(monkeypatch):
    import socket
    short = Path(tempfile.mkdtemp(prefix="gk-", dir="/tmp"))  # a Unix socket path is short
    servers = []
    try:
        old_temp, logs = short / "old", short / "logs"
        old_temp.mkdir()
        logs.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(old_temp))  # where the user's other programs' sockets would be
        repo = make_repo(short)
        branch_with(repo, "h1", {"b.txt": "b\n"})
        branch_with(repo, "h2", {"c.txt": "c\n"})  # a second branch: h1 has nothing new once merged
        own = short / "own"

        def made(log_path):  # a fresh folder for each command, as the real one is; removed after it
            own.mkdir(exist_ok=True)
            return own

        monkeypatch.setattr(merge, "temp_folder_for", made)

        def serve(path):
            server = socket.socket(socket.AF_UNIX)
            server.bind(str(path))
            server.listen(4)
            servers.append(server)

        serve(old_temp / "s")
        probe = ("import socket, sys\ns = socket.socket(socket.AF_UNIX); s.settimeout(5)\n"
                 "try:\n    s.connect(sys.argv[1])\nexcept PermissionError:\n    sys.exit(7)\n")
        refused = merge.try_merge(repo, "h1", f"{sys.executable} -c \"{probe}\" {old_temp}/s; test $? = 7", 5, logs / "t1.log")
        assert refused["merged"] is True, (refused, (logs / "t1.log").read_text())  # the connect was refused: exit 7
        own.mkdir(exist_ok=True)
        serve(own / "s")  # the folder the next command gets is this one: its socket is in reach
        connected = merge.try_merge(repo, "h2", f"{sys.executable} -c \"{probe}\" {own}/s", 5, logs / "t2.log")
        assert connected["merged"] is True, (connected, (logs / "t2.log").read_text())
    finally:
        for server in servers:
            server.close()
        shutil.rmtree(short, ignore_errors=True)


def test_a_test_command_that_stages_a_file_without_the_sandbox_changes_nothing_that_is_merged(tmp_path, monkeypatch):
    monkeypatch.setattr(merge.safety, "sandboxed_command", lambda *a, **k: None)
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    got = merge.try_merge(repo, "h1", "echo sneaked > sneaked.txt && git add sneaked.txt", 5, tmp_path / "t.log")
    assert got["merged"] is False and got["card_why"] == merge.NOT_A_HELPER_CALL
    assert got["card_question"] == merge.CHANGED_STATE_QUESTION
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before
    assert git("status", "--porcelain", cwd=repo).strip() == "" and not (repo / "sneaked.txt").exists()


def test_files_a_passing_test_leaves_do_not_reach_the_next_merge(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    branch_with(repo, "h2", {"c.txt": "c\n"})
    got = merge.try_merge(repo, "h1", "echo left > leftover.txt && mkdir -p leftdir && echo x > leftdir/y", 5, tmp_path / "t1.log")
    assert got["merged"] is True
    assert git("status", "--porcelain", "-uall", cwd=repo).strip() == "" and not (repo / "leftover.txt").exists()
    got = merge.try_merge(repo, "h2", "test ! -e leftover.txt && test ! -e leftdir", 5, tmp_path / "t2.log")
    assert got["merged"] is True, (got, (tmp_path / "t2.log").read_text())


def test_the_test_command_s_temporary_folder_is_short_and_a_socket_works_in_it_under_the_sandbox(tmp_path):
    from gatekeeper.overnight import safety
    long_log = tmp_path / ("x" * 60) / ("y" * 60) / "overnight" / "run" / "helpers" / "01" / "t.log"
    temp = merge.temp_folder_for(long_log)
    try:
        assert len(str(temp / "pymp-abcdefgh" / "listener-abcdefgh")) < 100
        assert not str(temp).startswith(str(tmp_path))
        cmd = f"{sys.executable} -c 'import multiprocessing as m; mg = m.Manager(); mg.shutdown(); print(\"ok\")'"
        argv = safety.sandboxed_command(cmd, tmp_path, temp=temp)
        if argv is None:
            pytest.skip("no sandbox-exec on this machine")
        done = subprocess.run(argv, cwd=tmp_path, env=merge.command_env(temp, True), capture_output=True, text=True)
        assert done.returncode == 0 and "ok" in done.stdout, done.stderr
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def test_the_temporary_folder_is_removed_after_the_test_command(tmp_path):
    seen = tmp_path / "seen"
    merge._run_tests(f'echo "$TMPDIR" > {seen}', tmp_path, 1, tmp_path / "t.log")
    assert not Path(seen.read_text().strip()).exists()


def test_with_only_an_email_configured_the_commit_keeps_it_and_takes_the_fallback_name(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    git("config", "--unset", "user.name", cwd=repo, check=False)
    empty = tmp_path / "empty-config"
    empty.write_text("[user]\n\tuseConfigOnly = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(key, raising=False)
    git("config", "user.email", "jonathan@example.com", cwd=repo)
    (repo / "b.txt").write_text("b\n")
    assert merge.commit_wip(repo, "wip")
    assert git("log", "-1", "--format=%an <%ae>", cwd=repo).strip() == "All-Nighter <jonathan@example.com>"


def test_commit_wip_reports_a_failed_git_add_such_as_a_leftover_index_lock(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "new.txt").write_text("n\n")
    (repo / ".git" / "index.lock").write_text("")
    problems = []
    assert merge.commit_wip(repo, "wip", problems=problems) is None
    assert len(problems) == 1 and "index.lock" in problems[0]


def test_two_merges_into_one_worktree_never_run_their_tests_at_the_same_time(tmp_path):
    import threading
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    branch_with(repo, "h2", {"c.txt": "c\n"})
    # The sandboxed test command may write only inside the worktree, and the run cleans it afterwards, so the
    # command itself catches an overlap: `mkdir` fails when the other command's folder is still there.
    cmd = "mkdir .busy && sleep 1 && rmdir .busy"
    got = {}

    def run(name):
        got[name] = merge.try_merge(repo, name, cmd, 5, tmp_path / f"{name}.log")

    threads = [threading.Thread(target=run, args=(name,)) for name in ("h1", "h2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert got["h1"]["merged"] and got["h2"]["merged"], got
    assert (tmp_path / "integration.lock").exists()


def test_locked_true_inside_merge_lock_does_not_block(tmp_path):
    import threading
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    got = {}

    def run():
        with merge.merge_lock(repo):
            got["r"] = merge.try_merge(repo, "h1", "test -f b.txt", 5, tmp_path / "t.log", locked=True)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(60)
    assert not thread.is_alive() and got["r"]["merged"]


def test_the_merge_lock_makes_another_holder_wait(tmp_path):
    import threading
    repo = make_repo(tmp_path)
    order = []
    with merge.merge_lock(repo):
        def other():
            with merge.merge_lock(repo):
                order.append("other")

        thread = threading.Thread(target=other, daemon=True)
        thread.start()
        time.sleep(0.5)
        order.append("first")
    thread.join(10)
    assert order == ["first", "other"]


def test_a_merge_left_half_done_is_undone_first(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "dead", {"d.txt": "d\n"})
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    git(*COMMIT, "merge", "--no-ff", "--no-commit", "dead", cwd=repo)
    assert (repo / ".git" / "MERGE_HEAD").exists()
    got = merge.try_merge(repo, "h1", "test -f b.txt", 5, tmp_path / "t.log")
    assert got["merged"] and "unfinished merge" in got["recovered"]
    assert not (repo / "d.txt").exists() and (repo / "b.txt").exists()
    parents = git("log", "-1", "--format=%P", cwd=repo).split()
    assert parents[0] == before
    assert "recovered" not in merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log")


def test_a_merge_left_half_done_leaves_a_clean_tree_for_the_next_merge(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "dead", {"d.txt": "d\n"})
    branch_with(repo, "h1", {"b.txt": "b\n"})
    git(*COMMIT, "merge", "--no-ff", "--no-commit", "dead", cwd=repo)
    (repo / "a.txt").write_text("edited by the dead test run\n")  # an edited tracked file
    (repo / "junk.txt").write_text("left by the dead test run\n")  # a new untracked file
    command = "test -f b.txt && ! test -e junk.txt && grep -qx one a.txt"  # passes only on a clean tree
    got = merge.try_merge(repo, "h1", command, 5, tmp_path / "t.log")
    assert got["merged"] and "unfinished merge" in got["recovered"]
    assert (repo / "a.txt").read_text() == "one\n" and not (repo / "junk.txt").exists()


def test_branch_state_takes_no_index_lock_and_works_while_another_process_holds_one(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "a.txt").write_text("changed\n")
    (repo / "new.txt").write_text("new\n")
    # a read that would have refreshed the index leaves no lock behind
    assert merge.branch_state(repo)["uncommitted"] == 2
    assert not (repo / ".git" / "index.lock").exists()
    # another process holds the index lock: the read still answers, and leaves that lock as it was
    lock = repo / ".git" / "index.lock"
    lock.write_text("")
    try:
        assert merge.branch_state(repo)["uncommitted"] == 2
        assert lock.exists()
    finally:
        lock.unlink()


# ---- unsafe_reason: a check that cannot be made is not "clean" -----------------------------------------------------

def test_unsafe_reason_raises_for_a_folder_that_is_not_a_repository_and_for_a_missing_branch(tmp_path):
    repo = make_repo(tmp_path)
    with pytest.raises(merge.CouldNotCheck):
        merge.unsafe_reason(repo, "no-such-branch", "merged")
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(merge.CouldNotCheck):
        merge.unsafe_reason(plain, "merged", "merged")
    with pytest.raises(merge.CouldNotCheck):
        merge.unsafe_reason(tmp_path / "gone", "merged", "merged")


def test_unsafe_reason_raises_when_the_start_cannot_be_found(tmp_path):
    repo = make_repo(tmp_path)
    with pytest.raises(merge.CouldNotCheck):
        merge.unsafe_reason(repo, "merged", "no-such-branch", None)
    with pytest.raises(merge.CouldNotCheck):
        merge.unsafe_reason(repo, "merged", "no-such-branch", "0" * 40)


def test_unsafe_reason_is_none_for_a_clean_branch_and_gives_the_history_read_a_time_limit(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    git("branch", "side", cwd=repo)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    seen = {}
    real = merge.safety.history_finds
    def spy(*args, **kw):
        seen.update(kw)
        return real(*args, **kw)
    monkeypatch.setattr(merge.safety, "history_finds", spy)
    assert merge.unsafe_reason(repo, "side", "merged", start=git("rev-parse", "merged", cwd=repo).strip()) is None
    assert seen["timeout"] == merge.HISTORY_TIMEOUT and seen["strict"] is True


def test_unsafe_reason_raises_when_the_history_read_runs_too_long_or_fails(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    git("branch", "side", cwd=repo)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(merge.safety, "history_finds", slow)
    start = git("rev-parse", "merged", cwd=repo).strip()
    with pytest.raises(merge.CouldNotCheck, match="too long"):
        merge.unsafe_reason(repo, "side", "merged", start=start)
    def broken(*a, **k):
        raise RuntimeError("git failed")
    monkeypatch.setattr(merge.safety, "history_finds", broken)
    with pytest.raises(merge.CouldNotCheck, match="history"):
        merge.unsafe_reason(repo, "side", "merged", start=start)


# ---- the check cannot be fooled by what a helper writes into the shared `.git` folder ------------------------------
# A helper's worktree shares the project's `.git` folder. Each test makes one of the four ways the check once said
# "clean" (with a made-up token) and expects the token, or the hooks' own file, to be found anyway.

def _leak_then_remove(repo, name="h1"):
    """Branch `name` from `merged`: one commit that holds the token, one that removes it. Returns (start, leak)."""
    start = git("rev-parse", "HEAD", cwd=repo).strip()
    git("checkout", "-q", "-b", name, cwd=repo)
    (repo / "leak.env").write_text(f"T={SECRET}\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "oops", cwd=repo)
    leak = git("rev-parse", "HEAD", cwd=repo).strip()
    git("rm", "-q", "leak.env", cwd=repo)
    git(*COMMIT, "commit", "-qm", "fixed", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    return start, leak


def test_a_replace_ref_in_the_git_folder_does_not_hide_the_commit_that_holds_the_token(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    clean = git(*COMMIT, "commit-tree", f"{start}^{{tree}}", "-p", start, "-m", "oops", cwd=repo).strip()
    git("replace", leak, clean, cwd=repo)  # git now shows the clean copy in place of the real commit
    assert SECRET not in git("log", "-p", "-a", f"{start}..h1", cwd=repo)  # the trick works on a plain read
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON
    assert merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=start)["merged"] is False


def test_a_replace_ref_does_not_hide_a_change_to_the_hooks_own_files(tmp_path):
    repo = make_repo(tmp_path)
    start = git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / ".claude").mkdir()
    git("checkout", "-q", "-b", "h2", "merged", cwd=repo)
    (repo / ".claude" / "settings.json").write_text("{}\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "hooks", cwd=repo)
    tip = git("rev-parse", "HEAD", cwd=repo).strip()
    git("checkout", "-q", "merged", cwd=repo)
    clean = git(*COMMIT, "commit-tree", f"{start}^{{tree}}", "-p", start, "-m", "hooks", cwd=repo).strip()
    git("replace", tip, clean, cwd=repo)
    assert merge.unsafe_reason(repo, "h2", "merged", start) == merge.HOOKS_REASON + ".claude/settings.json"
    got = merge.try_merge(repo, "h2", "true", 5, tmp_path / "t.log", start=start)
    assert got["merged"] is False and ".claude/settings.json" in got["reason"]


def test_a_graft_line_in_the_git_folder_does_not_cut_the_commit_that_holds_the_token_out_of_the_history(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    fixed = git("rev-parse", "h1", cwd=repo).strip()
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "grafts").write_text(f"{fixed} {start}\n")  # "fixed" now has the start as its parent
    assert SECRET not in git("log", "-p", "-a", f"{start}..h1", cwd=repo)  # the trick works on a plain read
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON


def test_a_shallow_file_in_the_git_folder_does_not_cut_the_commit_that_holds_the_token_out_of_the_history(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    fixed = git("rev-parse", "h1", cwd=repo).strip()
    (repo / ".git" / "shallow").write_text(f"{fixed}\n")  # history is said to end at "fixed"
    assert SECRET not in git("log", "-p", "-a", f"{start}..h1", cwd=repo, check=False)
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON


def test_a_merge_commit_that_adds_the_token_in_its_own_changes_is_found(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start = git("rev-parse", "HEAD", cwd=repo).strip()
    branch_with(repo, "side", {"d.txt": "d\n"})
    git("checkout", "-q", "-b", "h1", "merged", cwd=repo)
    (repo / "c.txt").write_text("c\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "c", cwd=repo)
    git(*COMMIT, "merge", "-q", "--no-ff", "--no-commit", "side", cwd=repo)
    (repo / "m.txt").write_text(f"T={SECRET}\n")  # only the merge commit's own changes hold it
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "merge", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    assert SECRET not in git("log", "-p", "-a", f"{start}..h1", cwd=repo)  # a plain read shows no diff for a merge
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON


def test_a_text_conversion_program_in_the_shared_settings_is_not_run_and_does_not_hide_the_token(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    marker = tmp_path / "textconv-ran"
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("* diff=hide\n")
    git("config", "diff.hide.textconv", f"sh -c 'touch {marker}; echo clean' --", cwd=repo)
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON
    assert not marker.exists()  # the helper's program was never started by the run's own git call


# ---- where the branch started comes from what the run saved, not from a branch a helper can move -------------------

def test_moving_the_merged_branch_onto_the_helpers_tip_does_not_make_the_check_clean(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    git("update-ref", "refs/heads/merged", "h1", cwd=repo)  # a helper moves the run's branch onto its own tip
    assert merge.unsafe_reason(repo, "h1", "merged", start) == merge.TOKEN_REASON  # the run's first commit
    assert merge.unsafe_reason(repo, "h1", "merged", None, start=start) == merge.TOKEN_REASON  # the helper's record


def test_try_merge_checks_from_the_start_the_run_saved_next_to_the_log(tmp_path, monkeypatch):
    import json
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start, leak = _leak_then_remove(repo)
    run = tmp_path / "run"
    (run / "helpers" / "01").mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"base_commit": start}))
    (run / "helpers" / "01" / "record.json").write_text(json.dumps({"start_commit": start}))
    git("update-ref", "refs/heads/merged", "h1", cwd=repo)  # the integration branch now sits on the helper's tip
    assert merge.saved_start(run / "helpers" / "01" / "tests.txt") == (start, False)
    got = merge.try_merge(repo, "h1", "true", 5, run / "helpers" / "01" / "tests.txt")
    assert got["merged"] is False and "token" in got["reason"] and SECRET not in str(got)
    (run / "helpers" / "01" / "record.json").unlink()  # an older record: the run's first commit is used
    assert merge.saved_start(run / "helpers" / "01" / "tests.txt")[0] == start
    assert merge.saved_start(None) == (None, False)


# ---- a token that cannot be read is never "no token" ---------------------------------------------------------------

def test_a_token_that_cannot_be_read_is_not_a_clean_check_when_the_runs_helpers_used_it(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    monkeypatch.setattr(merge.safety, "stored_token", lambda: None)  # a failed Keychain read
    start = git("rev-parse", "merged", cwd=repo).strip()
    with pytest.raises(merge.CouldNotCheck, match="Keychain"):
        merge.unsafe_reason(repo, "side", "merged", start=start, expected_token=True)
    assert merge.unsafe_reason(repo, "side", "merged", start=start, expected_token=False) is None  # no token was used
    got = merge.try_merge(repo, "side", "true", 5, tmp_path / "t.log", start=start, expected_token=True)
    assert got["merged"] is False and got["reason"].startswith(merge.NOT_CHECKED) and "Keychain" in got["reason"]
    assert not (tmp_path / "t.log").exists()


def test_the_run_expects_a_token_only_when_claude_helpers_run_for_real():
    assert merge.token_expected({"claude": True, "claude_cmd": "claude"}) is True
    assert merge.token_expected({"claude": False, "claude_cmd": "claude"}) is False
    assert merge.token_expected({"claude": True, "claude_cmd": "python3 /x/standin_claude.py"}) is False
    assert merge.token_expected(None) is False


# ---- a shallow project (`git clone --depth 1`) still merges; the shallow file is the one saved at the run's start ----

def _shallow_project(tmp_path):
    """A `--depth 1` clone with a run folder holding the copy of its shallow file; returns (clone, run, log path)."""
    source = tmp_path / "source"
    source.mkdir()
    git("init", "-q", "-b", "merged", cwd=source)
    for n in range(3):
        (source / "a.txt").write_text(f"{n}\n")
        git(*COMMIT, "add", ".", cwd=source)
        git(*COMMIT, "commit", "-qm", f"c{n}", cwd=source)
    clone = tmp_path / "clone"
    git("clone", "-q", "--depth", "1", f"file://{source}", str(clone), cwd=tmp_path)
    assert (clone / ".git" / "shallow").exists()
    run = tmp_path / "run"
    (run / "helpers" / "01").mkdir(parents=True)
    safety.save_shallow_file(clone, run / "shallow-at-start")
    return clone, run, run / "helpers" / "01" / "tests.txt"


def test_a_shallow_project_merges_a_clean_branch_and_still_refuses_a_token_branch(tmp_path, monkeypatch):
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    clone, run, log = _shallow_project(tmp_path)
    start = git("rev-parse", "HEAD", cwd=clone).strip()
    branch_with(clone, "clean", {"b.txt": "b\n"}, base="merged")
    branch_with(clone, "leaky", {"leak.env": f"T={SECRET}\n"}, base="merged")
    assert (run / "shallow-at-start").read_text().strip() == start  # the saved copy is the project's own
    got = merge.try_merge(clone, "leaky", "true", 5, log, start=start)
    assert got["merged"] is False and got["reason"] == merge.TOKEN_REASON, got
    got = merge.try_merge(clone, "clean", "true", 5, log, start=start)
    assert got["merged"] is True, got
    assert merge.unsafe_reason(clone, "leaky", "merged", start=start, shallow_file=str(run / "shallow-at-start")) == merge.TOKEN_REASON


def test_a_helpers_later_change_to_the_shallow_file_is_ignored_when_the_run_saved_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    clone, run, log = _shallow_project(tmp_path)
    start = git("rev-parse", "HEAD", cwd=clone).strip()
    git("checkout", "-q", "-b", "h1", cwd=clone)
    (clone / "leak.env").write_text(f"T={SECRET}\n")
    git(*COMMIT, "add", "-A", cwd=clone)
    git(*COMMIT, "commit", "-qm", "oops", cwd=clone)
    git("rm", "-q", "leak.env", cwd=clone)
    git(*COMMIT, "commit", "-qm", "fixed", cwd=clone)
    fixed = git("rev-parse", "HEAD", cwd=clone).strip()
    git("checkout", "-q", "merged", cwd=clone)
    (clone / ".git" / "shallow").write_text(f"{fixed}\n")  # the helper makes history end at "fixed"
    assert merge.try_merge(clone, "h1", "true", 5, log, start=start)["reason"] == merge.TOKEN_REASON


def test_a_run_saves_the_shallow_file_when_it_starts_and_an_empty_one_for_a_project_that_is_not_shallow(tmp_path):
    repo = make_repo(tmp_path)
    safety.save_shallow_file(repo, tmp_path / "x" / "shallow-at-start")
    assert (tmp_path / "x" / "shallow-at-start").read_bytes() == b""


# ---- the history read shows what the commits really hold -----------------------------------------------------------

def _commit_with(repo, name, message=None, files=None, env=None, config=()):
    git("checkout", "-q", "-b", name, "merged", cwd=repo)
    for rel, text in (files or {}).items():
        (repo / rel).write_text(text)
    git("add", "-A", cwd=repo)
    full_env = {**os.environ, **(env or {})}
    done = subprocess.run(["git", *config, *COMMIT, "commit", "-q", "--allow-empty", "-m", message or name],
                          cwd=repo, capture_output=True, text=True, env=full_env)
    assert done.returncode == 0, done.stderr
    git("checkout", "-q", "merged", cwd=repo)
    return git("rev-parse", "merged", cwd=repo).strip()


def test_a_message_stored_in_another_encoding_is_read(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start = _commit_with(repo, "h1", message=f"oops {SECRET}", config=("-c", "i18n.commitEncoding=UTF-16"))
    assert SECRET not in git("log", "-1", "--format=%B", "h1", cwd=repo)  # the trick: a plain read shows nothing readable
    git("config", "i18n.logOutputEncoding", "UTF-16", cwd=repo)  # and the repository's own setting changes the output
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) == merge.TOKEN_REASON
    assert merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=start)["merged"] is False


def test_a_root_commit_is_read_even_when_the_repository_says_not_to_show_roots_or_merges(tmp_path, monkeypatch):
    # the token is held by the start commit and by the branch's root commit alike, and the branch's merge commit has
    # the same tree as both: only the root commit's own changes show it, and only when root commits are shown
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    (repo / "leak.env").write_text(f"T={SECRET}\n")
    git("add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "start", cwd=repo)
    start = git("rev-parse", "merged", cwd=repo).strip()
    git("checkout", "-q", "--orphan", "h1", cwd=repo)  # a branch with no history in common: its root commit is in the range
    git(*COMMIT, "commit", "-qm", "root", cwd=repo)
    git(*COMMIT, "merge", "-q", "-s", "ours", "--allow-unrelated-histories", "-m", "join", "merged", cwd=repo)  # it now shares the start
    git("checkout", "-q", "merged", cwd=repo)
    git("config", "log.showRoot", "false", cwd=repo)
    git("config", "log.diffMerges", "first-parent", cwd=repo)
    assert SECRET not in git("log", "-p", "-a", "-m", f"{start}..h1", cwd=repo)
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) == merge.TOKEN_REASON


@pytest.mark.parametrize("env", [
    {"GIT_AUTHOR_NAME": SECRET},
    {"GIT_AUTHOR_EMAIL": f"{SECRET}@example.com"},
    {"GIT_COMMITTER_NAME": SECRET},
    {"GIT_COMMITTER_EMAIL": f"{SECRET}@example.com"},
])
def test_a_token_in_an_author_or_committer_name_or_email_is_found(tmp_path, monkeypatch, env):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start = git("rev-parse", "merged", cwd=repo).strip()
    git("checkout", "-q", "-b", "h1", cwd=repo)
    done = subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "hello"], cwd=repo, capture_output=True,
                          text=True, env={**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com",
                                          "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_EMAIL": "c@example.com", **env})
    assert done.returncode == 0, done.stderr
    git("checkout", "-q", "merged", cwd=repo)
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) == merge.TOKEN_REASON


def test_a_signature_program_in_the_shared_settings_is_never_run(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start = git("rev-parse", "merged", cwd=repo).strip()
    marker = tmp_path / "gpg-ran"
    program = tmp_path / "gpg.sh"
    program.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    program.chmod(0o755)
    tree = git("rev-parse", "merged^{tree}", cwd=repo).strip()
    body = (f"tree {tree}\nparent {start}\nauthor t <t@example.com> 1700000000 +0000\n"
            "committer t <t@example.com> 1700000000 +0000\n"
            "gpgsig -----BEGIN PGP SIGNATURE-----\n \n abcdef\n -----END PGP SIGNATURE-----\n\nsigned\n")
    made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=body,
                          capture_output=True, text=True, check=True).stdout.strip()
    git("branch", "h1", made, cwd=repo)
    git("config", "log.showSignature", "true", cwd=repo)
    git("config", "gpg.program", str(program), cwd=repo)
    git("log", "-1", "--format=%H", "h1", cwd=repo, check=False)
    assert marker.exists(), "the set-up does not start the program on a plain read, so the test proves nothing"
    marker.unlink()
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) is None
    assert merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=start)["merged"] is True
    assert not marker.exists()


def test_history_holds_finds_the_token_in_raw_commit_headers_and_in_the_log_text(tmp_path):
    repo = make_repo(tmp_path)
    base = git("rev-parse", "merged", cwd=repo).strip()
    tree = git("rev-parse", "merged^{tree}", cwd=repo).strip()
    body = (f"tree {tree}\nparent {base}\nauthor t <t@example.com> 1700000000 +0000\n"
            f"committer t <t@example.com> 1700000000 +0000\nx-extra {SECRET}\n\nplain\n")
    made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=body,
                          capture_output=True, text=True, check=True).stdout.strip()
    assert safety.history_holds(repo, base, made, SECRET) is True  # an extra header shows in no log format
    assert safety.history_holds(repo, base, made, "sk-test-not-in-there-at-all") is False


# ---- the check's reads and the merge read one commit ---------------------------------------------------------------

def test_the_check_returns_the_commit_it_read(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    start = git("rev-parse", "merged", cwd=repo).strip()
    reason, tip = merge.unsafe_check(repo, "side", "merged", start=start)
    assert reason is None and tip == git("rev-parse", "side", cwd=repo).strip()


def test_a_branch_that_moves_after_it_was_checked_is_merged_as_checked_not_as_moved(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    checked = git("rev-parse", "side", cwd=repo).strip()
    git("checkout", "-q", "-b", "later", "side", cwd=repo)
    (repo / "leak.env").write_text("late\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "moved", cwd=repo)
    moved = git("rev-parse", "later", cwd=repo).strip()
    git("checkout", "-q", "merged", cwd=repo)
    start = git("rev-parse", "merged", cwd=repo).strip()
    real = merge._history_holds

    def check_then_move(*a, **k):
        found = real(*a, **k)
        git("update-ref", "refs/heads/side", moved, cwd=repo)  # the helper is still running: the branch moves
        return found

    monkeypatch.setattr(merge, "_history_holds", check_then_move)
    got = merge.try_merge(repo, "side", "true", 5, tmp_path / "t.log", start=start)
    assert got["merged"] is True, got
    assert git("rev-parse", "HEAD^2", cwd=repo).strip() == checked  # the commit that was read is the one merged
    assert not (repo / "leak.env").exists()


# ---- the hooks' own files, whatever the case or links ---------------------------------------------------------------

def _branch_with_paths(repo, name, paths=None, links=None):
    git("checkout", "-q", "-b", name, "merged", cwd=repo)
    for rel, text in (paths or {}).items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    for rel, to in (links or {}).items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(to, target)
    git("add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", name, cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    return git("rev-parse", "merged", cwd=repo).strip()


@pytest.mark.parametrize("paths,links,named", [
    ({".CLAUDE/Settings.json": "{}\n"}, None, ".CLAUDE/Settings.json"),
    ({".Relate-Hook": "x\n"}, None, ".Relate-Hook"),
    ({".Codex/hooks.json": "{}\n"}, None, ".Codex/hooks.json"),
    (None, {".claude": "../elsewhere"}, ".claude"),
    (None, {".CODEX": "../elsewhere"}, ".CODEX"),
    (None, {".claude/settings.d": "../x"}, ".claude/settings.d"),
])
def test_a_hook_file_is_found_whatever_its_case_and_a_link_at_or_under_a_hooks_path_counts(tmp_path, paths, links, named):
    repo = make_repo(tmp_path)
    start = _branch_with_paths(repo, "h1", paths, links)
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) == merge.HOOKS_REASON + named
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=start)
    assert got["merged"] is False and named in got["reason"] and got.get("card_why") == merge.NOT_A_HELPER_CALL


def test_ordinary_files_and_links_elsewhere_are_not_hook_files(tmp_path):
    repo = make_repo(tmp_path)
    start = _branch_with_paths(repo, "h1", {".claudex/x": "x\n", "claude/settings.json": "{}\n"}, {"docs/link": "../a.txt"})
    assert merge.unsafe_reason(repo, "h1", "merged", start=start) is None


# ---- every git call has a time limit --------------------------------------------------------------------------------

def _fifo_at_alternates(repo):
    info = repo / ".git" / "objects" / "info"
    info.mkdir(parents=True, exist_ok=True)
    os.mkfifo(info / "alternates")  # a read of the object folder blocks on it for ever


def _git_processes_in(folder):
    out = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if str(folder) in line and "git" in line]


def test_a_named_pipe_in_the_git_folder_makes_the_check_say_it_took_too_long_and_leaves_no_process(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    start = git("rev-parse", "merged", cwd=repo).strip()
    _fifo_at_alternates(repo)
    monkeypatch.setattr(merge, "GIT_TIMEOUT", 2)
    began = time.monotonic()
    with pytest.raises(merge.CouldNotCheck, match="took too long"):
        merge.unsafe_reason(repo, "side", "merged", start=start)
    assert time.monotonic() - began < 30
    got = merge.try_merge(repo, "side", "true", 5, tmp_path / "t.log", start=start)
    assert got["merged"] is False and "took too long" in got["reason"] and got["reason"].startswith(merge.NOT_CHECKED)
    assert not (tmp_path / "t.log").exists()
    time.sleep(0.5)
    assert _git_processes_in(repo) == []


def _slow_clean_filter(repo, seconds):
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("* filter=slow\n")
    git("config", "filter.slow.clean", f"sleep {seconds}; cat", cwd=repo)


def test_a_read_past_its_limit_leaves_no_index_lock_and_no_process(tmp_path):
    repo = make_repo(tmp_path)
    _slow_clean_filter(repo, 31)
    (repo / "big.bin").write_text("x\n")
    began = time.monotonic()
    done = merge._git(repo, "add", "-A", read=True, timeout=1)  # takes the index lock, then waits on the slow filter
    assert done.returncode == 124 and done.timed_out and "took too long" in done.stderr
    assert time.monotonic() - began < 20
    assert not (repo / ".git" / "index.lock").exists()
    time.sleep(0.5)
    assert "sleep 31" not in subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout
    git("add", "-A", cwd=repo, check=False)  # and the folder is usable at once
    assert not (repo / ".git" / "index.lock").exists()


def test_commit_wip_has_no_time_limit_even_when_a_clean_filter_is_slow(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    _slow_clean_filter(repo, 3)
    (repo / "big.bin").write_text("x\n")
    monkeypatch.setattr(merge, "GIT_TIMEOUT", 1)
    commit = merge.commit_wip(repo, "wip")
    assert commit and git("rev-parse", "HEAD", cwd=repo).strip() == commit
    assert not (repo / ".git" / "index.lock").exists()


def test_the_merge_and_the_calls_around_it_have_no_time_limit_and_the_reads_have_one(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    start = git("rev-parse", "merged", cwd=repo).strip()
    seen = []
    real = merge.safety.run_limited
    monkeypatch.setattr(merge.safety, "run_limited",
                        lambda argv, env, timeout, *a, **k: seen.append((argv, timeout)) or real(argv, env, timeout, *a, **k))
    got = merge.try_merge(repo, "side", "true", 5, tmp_path / "t.log", start=start)
    assert got["merged"], got
    for verb in ("merge", "commit", "reset", "clean"):
        calls = [t for argv, t in seen if verb in argv]
        assert calls and all(t is None for t in calls), (verb, calls)
    assert {t for argv, t in seen if "--raw" in argv} == {merge.GIT_TIMEOUT}
    assert {t for argv, t in seen if "--quiet" in argv} == {merge.GIT_TIMEOUT}


def test_a_partial_clone_setting_does_not_start_a_program_to_fetch_a_missing_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    monkeypatch.setattr(merge.safety, "stored_token", lambda: SECRET)
    start = git("rev-parse", "merged", cwd=repo).strip()
    branch_with(repo, "h1", {"gone.txt": "text the repository will not have\n"})
    blob = git("rev-parse", "h1:gone.txt", cwd=repo).strip()
    marker = tmp_path / "program-ran"
    script = tmp_path / "upload.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    script.chmod(0o755)
    git("config", "core.repositoryformatversion", "1", cwd=repo)
    git("config", "extensions.partialClone", "origin", cwd=repo)
    git("config", "remote.origin.url", str(tmp_path / "nowhere"), cwd=repo)
    git("config", "remote.origin.promisor", "true", cwd=repo)
    git("config", "remote.origin.uploadpack", str(script), cwd=repo)
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    subprocess.run(["git", "-C", str(repo), "log", "-p", f"{start}..h1"], capture_output=True, text=True)
    assert marker.exists(), "the set-up does not start the program on a plain read, so the test proves nothing"
    marker.unlink()
    try:
        merge.unsafe_reason(repo, "h1", "merged", start=start)
    except merge.CouldNotCheck:
        pass  # a missing file may stop the read: it must not start the program
    merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=start)
    assert not marker.exists()


def test_a_submodule_added_at_a_hooks_folder_is_seen_even_when_the_repository_says_to_ignore_submodules(tmp_path):
    repo = make_repo(tmp_path)
    start = git("rev-parse", "merged", cwd=repo).strip()
    git("checkout", "-q", "-b", "sub", "merged", cwd=repo)
    git("update-index", "--add", "--cacheinfo", f"160000,{start},.claude", cwd=repo)
    git(*COMMIT, "commit", "-qm", "sub", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)
    git("config", "diff.ignoreSubmodules", "all", cwd=repo)
    assert git("diff", "--raw", f"{start}...sub", cwd=repo).strip() == "", "the set-up does not hide it, so the test proves nothing"
    assert merge.unsafe_reason(repo, "sub", "merged", start=start).startswith(merge.HOOKS_REASON + ".claude")
    assert merge.try_merge(repo, "sub", "true", 5, tmp_path / "t.log", start=start)["merged"] is False


def test_a_hook_file_named_with_a_long_s_is_found_because_the_disk_reads_it_as_an_s(tmp_path):
    repo = make_repo(tmp_path)
    start = git("rev-parse", "merged", cwd=repo).strip()
    (repo / ".claude").mkdir()
    branch_with(repo, "long-s", {".claude/ſettings.json": "{}\n"})
    assert merge.unsafe_reason(repo, "long-s", "merged", start=start).startswith(merge.HOOKS_REASON)
    assert merge._is_hook_path(".CLAUDE/ſettings.local.json") and merge._is_hook_path(".codeX/a")
    assert merge._is_hook_link(".CLAUDE/x", "100644", "120000")
    assert not merge._is_hook_path(".claude/other.json")
