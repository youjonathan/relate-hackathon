"""Is Claude Code on this laptop, and is it signed in? (docs/app-setup.md, "The Claude Code check")

`python -m gatekeeper.claudecheck` prints one JSON line `{installed, path, signed_in, step, line}`; the app's first
screen reads it every few seconds. Where Claude Code is comes from `claudecode.command()` (the tests' stand-in, the
PATH, then every install place); whether it is signed in is asked of Claude Code itself by `claude auth status`, which
asks no model (`claudecode.auth_signed_in`, the same check Talk uses, so a signed-in person is never told to sign in).
It never runs a model, never reads a credential, and prints no output of Claude Code's own.
"""

import json
import os
import shutil
import sys
from pathlib import Path

from . import claudecode

STATUS_LIMIT = 10   # seconds `claude auth status` may take here (the app asks again every few seconds)
INSTALL_LINE = "curl -fsSL https://claude.ai/install.sh | bash"

# stand-in words (picks page)
WORDS = {
    "install": "Claude Code isn't installed. Open Terminal and paste this line",
    "signin": "Claude Code is installed but not signed in. Open Terminal, type `claude` and sign in once",
    "ready": "Claude Code is installed and signed in.",
}


def _found(cmd: list[str]) -> str | None:
    """The program's path when it is there: a file, or a name the PATH knows."""
    first = cmd[0]
    if os.path.sep in first or (os.path.altsep and os.path.altsep in first):
        return first if Path(first).expanduser().is_file() else None
    return shutil.which(first)


def check() -> dict:
    cmd = claudecode.command()
    path = _found(cmd) if cmd else None
    if path is None:
        return {"installed": False, "path": None, "signed_in": False, "step": "install", "line": WORDS["install"]}
    signed = claudecode.auth_signed_in(cmd, STATUS_LIMIT)
    step = "ready" if signed else "signin"
    return {"installed": True, "path": path, "signed_in": signed, "step": step, "line": WORDS[step]}


def main() -> int:
    print(json.dumps(check()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
