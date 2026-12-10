"""Git worktrees and branches for the run: the integration branch and one per helper.

Branch names: the integration branch is `overnight/<run id>/merged`; a helper's is
`overnight/<run id>/<nn>-<slug of the part title>`. Git cannot hold a branch `overnight/<run id>` beside
these, so there is none."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from gatekeeper import hooks
from gatekeeper.launcher import LAUNCHER, LAUNCHER_PATH

from . import layout, merge, safety
from .layout import Kit, OvernightError, RunPaths

SLUG_MAX = 40

# One working folder's per-folder install: `hooks install` writes into every working folder of the repo,
# the person's included, so the install functions are called for this one folder only.
INSTALL_ONE = (
    "import sys\n"
    "from pathlib import Path\n"
    "from gatekeeper import hooks\n"
    "folder, copy = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()\n"
    "print(hooks.install_one(folder, copy, sys.argv[3], sys.argv[4]))\n"
    "if sys.argv[5] == '1':\n"
    "    for line in hooks.install_codex_one(folder, copy, sys.argv[3], sys.argv[4]):\n"
    "        print(line)\n"
)


def git(folder: Path, *args: str) -> str:
    """The output of a git command in `folder`; an OvernightError with git's own first line when it fails.
    No hook runs (`core.hooksPath=/dev/null`: a helper can write its own) and no login is in the environment."""
    done = subprocess.run(safety.git_args("-C", str(folder), *args), capture_output=True, text=True,
                          env=safety.git_env())
    if done.returncode != 0:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise OvernightError("git " + args[0] + " failed: " + (lines[0] if lines else f"exit {done.returncode}"))
    return done.stdout.strip()


def slug_of(title: str) -> str:
    """Lower case letters, digits and hyphens, at most 40 characters."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:SLUG_MAX].strip("-")
    return slug or "part"


def helper_name(n: int, part: dict) -> str:
    return f"{int(n):02d}-{slug_of(part.get('title', ''))}"


def make_integration(kit: Kit, run: RunPaths, run_id: str) -> dict:
    """Makes the run's own branch `overnight/<run id>/merged` and its worktree `merged` under the run
    folder's `worktrees/`, from the project's current branch and head. Returns {"branch", "worktree",
    "base_branch", "base_commit"}. Never touches the person's working folder or main: what is
    uncommitted there stays there and is not in the run (only commits are)."""
    done = subprocess.run(safety.git_args("-C", str(kit.project), "symbolic-ref", "--short", "-q", "HEAD"),
                          capture_output=True, text=True, env=safety.git_env())
    base_branch = done.stdout.strip()
    if done.returncode != 0 or not base_branch:
        raise OvernightError("the project is on no branch (a detached head); switch to a branch first")
    base_commit = git(kit.project, "rev-parse", "HEAD")
    safety.save_shallow_file(kit.project, run.shallow_at_start)  # before any helper can change `.git/shallow`
    branch = f"overnight/{run_id}/merged"
    worktree = run.worktrees / "merged"
    git(kit.project, "worktree", "add", "-b", branch, str(worktree), base_commit)
    return {"branch": branch, "worktree": worktree, "base_branch": base_branch, "base_commit": base_commit}


def recorded_commit(run: RunPaths) -> str | None:
    """Where the run's merged branch must be: `merged-at.json` in the run folder (the run's last merge commit),
    else the run's `base_commit`; None when the run folder says neither."""
    saved = layout.read_json(run.root / merge.MERGED_AT)
    commit = saved.get("commit") if isinstance(saved, dict) else None
    if not commit:
        data = layout.read_json(run.run_json)
        commit = data.get("base_commit") if isinstance(data, dict) else None
    return commit if isinstance(commit, str) and commit else None


def make_helper_worktree(kit: Kit, run: RunPaths, run_id: str, integration_branch: str, n: int, part: dict,
                         from_commit: str | None = None) -> dict:
    """Makes branch `overnight/<run id>/<nn>-<slug>` from the commit the run recorded for its integration branch
    (`recorded_commit`: its last merge commit, before any merge its first commit), never from where the branch
    points now, since something else may have moved it, and its worktree `<nn>-<slug>` under the run folder's
    `worktrees/`. With nothing recorded (no run folder yet) the branch's head is used. Returns {"branch",
    "worktree", "start_commit"}: `start_commit` is the commit the branch is made from, read before the helper
    exists; the runner saves it in the helper's record, which a helper cannot write, as where the branch started.

    `from_commit` (the work list, a part carried on: the tip of the branch it was given back on) is where the new
    branch's files start, so the giving-back helper's state note is a file in the new helper's folder. It changes
    nothing of `start_commit`: that stays the run's own commit, so every commit that came in through `from_commit`
    is still read by the safety checks, which look at everything after `start_commit`."""
    name = helper_name(n, part)
    branch = f"overnight/{run_id}/{name}"
    worktree = run.worktrees / name
    recorded = recorded_commit(run)
    start_commit = git(kit.project, "rev-parse", f"{recorded or integration_branch}^{{commit}}")
    git(kit.project, "worktree", "add", "-b", branch, str(worktree), from_commit or start_commit)
    return {"branch": branch, "worktree": worktree, "start_commit": start_commit}


def add_integration_worktree(kit: Kit, run: RunPaths, branch: str) -> Path:
    """A temporary worktree of the run's existing branch, named `merged` under the run folder's `worktrees/`
    (the run's own is removed when it ends). The caller removes it with `remove_worktree`."""
    worktree = run.worktrees / "merged"
    git(kit.project, "worktree", "add", str(worktree), branch)
    return worktree


def launcher_is_ours(worktree: Path) -> bool:
    """Whether `.relate-hook` in the worktree is byte for byte the launcher's own text. The launcher runs
    outside the helper's sandbox, so an edited one is never run."""
    try:
        return (Path(worktree) / LAUNCHER_PATH).read_bytes() == LAUNCHER.encode("utf-8")
    except OSError:
        return False


def covered(worktree: Path, program: str) -> bool:
    """Whether the kit's hooks run in this worktree for `program`: per-folder entries, or the committed
    shared files, the launcher (byte for byte the launcher's own text) and this clone's kit file."""
    worktree = Path(worktree)
    local = hooks.status_of(worktree)
    shared_ready = launcher_is_ours(worktree) and bool(hooks.read_kit(worktree))
    claude = local["installed"] or (shared_ready and hooks.shared_present(worktree, hooks.SHARED_SETTINGS))
    if program != "codex":
        return bool(claude)
    codex = local["codex"]["installed"] or (shared_ready and hooks.shared_present(worktree, hooks.CODEX_SETTINGS))
    return bool(claude and codex)


def ensure_hooks(kit: Kit, worktree: Path, program: str) -> tuple[bool, str]:
    """Checks that the hooks cover the worktree for `program` ("claude" or "codex"), as `start`
    installs them. A covered worktree is left alone; else the per-folder install runs for this folder
    (with the kit's own python and `src`) and the check is made again. Returns (ok, one plain line).

    A Claude helper needs none: the run gives Claude Code the hooks in its `--settings` and loads no
    settings file from the worktree (`claude.start`), so "claude" returns at once."""
    worktree = Path(worktree)
    if program == "claude":
        return True, "a Claude helper gets its hooks from the run, not from a file in the working folder"
    if (worktree / LAUNCHER_PATH).exists() and not launcher_is_ours(worktree):
        return False, ".relate-hook in this working folder is not the launcher's own text, so no helper starts here"
    if covered(worktree, program):
        return True, "the hooks already cover this working folder"
    codex = program == "codex"
    env = {**safety.scrub_logins(os.environ), "PYTHONPATH": kit.src, "PYTHONSAFEPATH": "1",
           "DO_NOT_TRACK": "1"}
    try:
        done = subprocess.run([kit.python, "-P", "-c", INSTALL_ONE, str(worktree), str(kit.copy), kit.person, kit.mode,
                               "1" if codex else "0"], capture_output=True, text=True, env=env, cwd=worktree,
                              timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"the hooks could not be installed in this working folder: {e}"
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        return False, "the hooks could not be installed in this working folder: " + (lines[-1] if lines else f"exit {done.returncode}")
    if covered(worktree, program):
        return True, "the hooks were installed in this working folder"
    return False, "the hooks were installed but do not cover this working folder"


def remove_worktree(kit: Kit, worktree: Path) -> tuple[bool, str]:
    """Removes a worktree (never with --force; the branch stays). A worktree with changes is left and
    named. No `git worktree prune` follows: it would drop the records of the person's own worktrees whose
    folders are missing (an unplugged drive). Returns (removed, one plain line)."""
    worktree = Path(worktree)
    done = subprocess.run(safety.git_args("-C", str(kit.project), "worktree", "remove", str(worktree)),
                          capture_output=True, text=True, env=safety.git_env())
    if done.returncode == 0:
        return True, f"removed the working folder {worktree.name}; its branch is kept"
    text = (done.stderr or done.stdout).strip()
    if "modified or untracked" in text or "use --force" in text:
        return False, f"{worktree.name} has changes that are not saved, so it stays at {worktree}"
    lines = text.splitlines()
    return False, f"{worktree.name} stays: " + (lines[0] if lines else "git would not remove it")
