"""Committing a helper's work and merging it into the integration branch when the tests pass."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from . import layout, safety

NO_TEST = "no test command was given, so nothing merges"
FALLBACK_IDENTITY = ("-c", f"user.name={layout.DISPLAY}", "-c", "user.email=all-nighter@localhost")


def _git(folder: Path, *args: str, identity: bool = False) -> subprocess.CompletedProcess:
    pre = ()
    if identity:
        have = all(subprocess.run(["git", "-C", str(folder), "config", key], capture_output=True, text=True)
                   .stdout.strip() for key in ("user.name", "user.email"))
        pre = () if have else FALLBACK_IDENTITY
    return subprocess.run(["git", *pre, "-C", str(folder), *args], capture_output=True, text=True)


def _head(folder: Path) -> str | None:
    done = _git(folder, "rev-parse", "HEAD")
    return done.stdout.strip() if done.returncode == 0 else None


def commit_wip(worktree: Path, message: str, secret_files: list | None = None) -> str | None:
    """Commits everything in the worktree (`git add -A` follows `.gitignore` and `.git/info/exclude`, where
    the hooks' state folders are), except any file holding the stored Claude token: those are unstaged
    (`git reset -q -- <file>`), left in the folder uncommitted, and their names are appended to
    `secret_files` (the out-parameter the runner reads to make a card). With no stored token the check is
    skipped. Uses the project's name and email, else All-Nighter's for that one commit. Returns the commit
    id, None when there was nothing to commit."""
    worktree = Path(worktree)
    _git(worktree, "add", "-A")
    token = safety.stored_token()
    if token:
        held = safety.files_holding(worktree, token)
        for name in held:
            _git(worktree, "reset", "-q", "--", name)
        if held and secret_files is not None:
            secret_files.extend(held)
    if _git(worktree, "diff", "--cached", "--quiet").returncode == 0:
        return None
    done = _git(worktree, "-c", "commit.gpgsign=false", "commit", "--no-verify", "-q", "-m", message, identity=True)
    if done.returncode != 0:
        return None
    return _head(worktree)


def branch_state(worktree: Path) -> dict:
    """Returns {"last_commit","last_commit_at" (UTC ISO),"uncommitted": int} for the worktree: the number
    of changed or untracked files."""
    worktree = Path(worktree)
    at = None
    stamp = _git(worktree, "log", "-1", "--format=%cI").stdout.strip()
    if stamp:
        at = datetime.fromisoformat(stamp).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    status = _git(worktree, "status", "--porcelain=v1", "-uall").stdout
    return {"last_commit": _head(worktree), "last_commit_at": at,
            "uncommitted": len([line for line in status.splitlines() if line.strip()])}


def _abort(folder: Path) -> None:
    if _git(folder, "merge", "--abort").returncode != 0:
        _git(folder, "reset", "--hard", "HEAD")  # the run's own worktree: nothing of anyone's is in it


def _clean(folder: Path) -> None:
    """After a failed or timed-out run: what the tests changed or made in the integration worktree goes
    (it is the run's own, so nothing of anyone's is in it)."""
    _git(folder, "reset", "--hard", "HEAD")
    _git(folder, "clean", "-fdq")


def _stop_group(pgid: int, proc: subprocess.Popen) -> None:
    """Stops a process group by the id noted at its start: a polite stop, then a hard one."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            continue
        time.sleep(0.2)  # the rest of the group follows its leader
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return


def _run_tests(test_cmd: str, cwd: Path, timeout_min, log_path: Path) -> bool | None:
    """True passed, False failed, None ran past the limit. Its own process group; the output goes to the log."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        log.write(f"$ {test_cmd}\n".encode())
        log.flush()
        # the helpers' code runs here: with no git or GitHub login, as for the helpers themselves
        env = {**safety.scrub_logins(os.environ), "DO_NOT_TRACK": "1"}
        proc = subprocess.Popen(test_cmd, shell=True, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True, env=env)
        pgid = proc.pid
        try:
            code = proc.wait(timeout=float(timeout_min) * 60)
        except subprocess.TimeoutExpired:
            _stop_group(pgid, proc)
            log.write(f"\n[stopped: ran past {timeout_min} minutes]\n".encode())
            return None
        _stop_group(pgid, proc)  # anything the tests left running in the group
        return code == 0


def try_merge(integration_worktree: Path, branch: str, test_cmd: str | None, timeout_min: int, log_path: Path) -> dict:
    """Merges `branch` with --no-ff --no-commit, runs `test_cmd` (through the shell, in its own process
    group, with the time limit; output to `log_path`), commits only if it passes, else aborts. With no
    test command nothing merges. The integration branch is as it was whenever nothing merges.
    Returns {"merged","commit","tests_passed","reason"}."""
    tree = Path(integration_worktree)
    if not test_cmd or not str(test_cmd).strip():
        return {"merged": False, "commit": None, "tests_passed": None, "reason": NO_TEST}
    done = _git(tree, "merge", "--no-ff", "--no-commit", branch)
    if done.returncode != 0:
        text = done.stdout + done.stderr
        _abort(tree)
        if "CONFLICT" in text or "conflict" in text:
            reason = "it conflicts with work merged earlier tonight"
        else:
            lines = text.strip().splitlines()
            reason = "git could not merge it: " + (lines[-1] if lines else "no reason given")
        return {"merged": False, "commit": None, "tests_passed": None, "reason": reason}
    if _git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode != 0:
        return {"merged": False, "commit": None, "tests_passed": None, "reason": "it has nothing new to merge"}
    result = _run_tests(test_cmd, tree, timeout_min, log_path)
    if result is None:
        _abort(tree)
        _clean(tree)
        return {"merged": False, "commit": None, "tests_passed": None,
                "reason": f"the tests ran past {timeout_min} minutes"}
    if not result:
        _abort(tree)
        _clean(tree)
        return {"merged": False, "commit": None, "tests_passed": False, "reason": "the tests failed"}
    made = _git(tree, "-c", "commit.gpgsign=false", "commit", "--no-verify", "-q", "-m",
                f"{layout.DISPLAY}: merge {branch} (tests passed)", identity=True)
    if made.returncode != 0:
        _abort(tree)
        lines = (made.stderr or made.stdout).strip().splitlines()
        return {"merged": False, "commit": None, "tests_passed": True,
                "reason": "the tests passed but the merge could not be saved: " + (lines[-1] if lines else "git failed")}
    commit = _head(tree)
    _git(tree, "reset", "-q", "--hard", "HEAD")  # drop anything the tests changed in tracked files
    return {"merged": True, "commit": commit, "tests_passed": True, "reason": "the tests passed"}


def undo_line(integration_branch: str, merge_commit: str) -> str:
    """The one line that undoes the part: `git revert -m 1 <merge commit>` on the integration branch."""
    return f"undo this part: git revert -m 1 {merge_commit} on {integration_branch}"
