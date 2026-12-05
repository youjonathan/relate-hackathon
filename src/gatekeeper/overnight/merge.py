"""Committing a helper's work and merging it into the integration branch when the tests pass."""
from __future__ import annotations

from pathlib import Path


def commit_wip(worktree: Path, message: str) -> str | None:
    """Commits everything in the worktree. Returns the commit id, None when there was nothing to commit."""
    raise NotImplementedError("filled in by the merge piece")


def branch_state(worktree: Path) -> dict:
    """Returns {"last_commit","last_commit_at","uncommitted": int} for the worktree."""
    raise NotImplementedError("filled in by the merge piece")


def try_merge(integration_worktree: Path, branch: str, test_cmd: str | None, timeout_min: int, log_path: Path) -> dict:
    """Merges `branch` with --no-ff --no-commit, runs `test_cmd` with the time limit (output to
    `log_path`), commits only if it passes, else aborts. With no test command nothing merges.
    Returns {"merged","commit","tests_passed","reason"}."""
    raise NotImplementedError("filled in by the merge piece")


def undo_line(integration_branch: str, merge_commit: str) -> str:
    """The one line that undoes the part: `git revert -m 1 <merge commit>` on the integration branch."""
    raise NotImplementedError("filled in by the merge piece")
