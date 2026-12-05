"""Git worktrees and branches for the run: the integration branch and one per helper."""
from __future__ import annotations

from pathlib import Path

from .layout import Kit, RunPaths


def make_integration(kit: Kit, run: RunPaths, run_id: str) -> dict:
    """Makes the run's own branch `overnight/<run id>` and its worktree under the run folder's
    `worktrees/`. Returns {"branch", "worktree", "base_branch", "base_commit"}. Never touches the
    person's working folder or main."""
    raise NotImplementedError("filled in by the workspace piece")


def make_helper_worktree(kit: Kit, run: RunPaths, run_id: str, integration_branch: str, n: int, part: dict) -> dict:
    """Makes branch `overnight/<run id>/<part>` from the integration branch and its worktree.
    Returns {"branch", "worktree"}."""
    raise NotImplementedError("filled in by the workspace piece")


def ensure_hooks(kit: Kit, worktree: Path, program: str) -> tuple[bool, str]:
    """Checks that the hooks cover the worktree for `program` ("claude" or "codex"), as `start`
    installs them. Returns (ok, one plain line)."""
    raise NotImplementedError("filled in by the workspace piece")


def remove_worktree(kit: Kit, worktree: Path) -> tuple[bool, str]:
    """Removes a worktree (never with --force; the branch stays). Returns (removed, one plain line)."""
    raise NotImplementedError("filled in by the workspace piece")
