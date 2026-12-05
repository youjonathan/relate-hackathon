"""What keeps a helper from using the person's logins, and keeps the token out of files.

Three pieces: `scrub_logins` takes the ways of logging in to git and GitHub out of an environment,
`stored_token` reads the Claude token once (never printed), and `files_holding` finds files in a worktree
that hold a secret, so the run never commits it."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# `tools/real-session` is Monday's; it is imported, never changed (claude.py puts it on the path the same way)
_REAL_SESSION = str(Path(__file__).resolve().parents[3] / "tools" / "real-session")
if _REAL_SESSION not in sys.path:
    sys.path.insert(0, _REAL_SESSION)

import claude_token  # noqa: E402

LOGIN_NAMES = ("SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
               "GIT_ASKPASS", "SSH_ASKPASS")
# an ssh that can use no key and no agent, and never asks
NO_KEY_SSH = ("ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none "
              "-o IdentityFile=/dev/null")

_UNSET = object()
_token = _UNSET


def scrub_logins(env) -> dict:
    """A new environment with git's and GitHub's logins taken out: no agent, no token, no prompt, an ssh
    with no key, and every git credential helper cleared for the process (an empty `credential.helper`
    resets the list, so the osxkeychain helper in the system and global config is not asked). Any
    `GIT_CONFIG_*` already there is kept; the new entries follow it."""
    out = {k: v for k, v in dict(env).items() if k not in LOGIN_NAMES}
    out["GIT_TERMINAL_PROMPT"] = "0"
    out["GIT_SSH_COMMAND"] = NO_KEY_SSH
    try:
        count = int(out.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        count = 0
    count = max(count, 0)
    out[f"GIT_CONFIG_KEY_{count}"] = "credential.helper"
    out[f"GIT_CONFIG_VALUE_{count}"] = ""
    out["GIT_CONFIG_COUNT"] = str(count + 1)
    return out


def stored_token() -> str | None:
    """The stored Claude token, read from the Keychain once and kept in memory; None when there is none.
    Never printed or logged."""
    global _token
    if _token is _UNSET:
        _token = claude_token.read_token() or None
    return _token


def _lines(folder: Path, *args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    return [line for line in done.stdout.split("\0") if line]


def files_holding(worktree: Path, secret: str) -> list[str]:
    """The staged or untracked files (not ignored) in `worktree` whose content holds `secret`, as paths
    relative to it. With no secret, none."""
    if not secret or len(secret) < 8:
        return []
    worktree = Path(worktree)
    found = set()
    done = subprocess.run(["git", "-C", str(worktree), "grep", "--cached", "-l", "-z", "-F", "-e", secret],
                          capture_output=True, text=True)
    found.update(name for name in done.stdout.split("\0") if name)
    needle = secret.encode()
    for name in _lines(worktree, "ls-files", "-z", "--others", "--exclude-standard"):
        try:
            if needle in (worktree / name).read_bytes():
                found.add(name)
        except OSError:
            continue
    return sorted(found)
