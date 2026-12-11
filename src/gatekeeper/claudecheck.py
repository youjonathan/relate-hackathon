"""Is Claude Code on this laptop, and is it signed in? (docs/app-setup.md, "The Claude Code check")

`python -m gatekeeper.claudecheck` prints one JSON line `{installed, path, signed_in, step, line}`; the app's first
screen reads it every few seconds. Where Claude Code is comes from `claudecode.command()` (the tests' stand-in, the
PATH, then every install place); whether it is signed in is asked of Claude Code itself by `claude auth status`, which
asks no model (`claudecode.auth_signed_in`, the same check Talk uses, so a signed-in person is never told to sign in).
It never runs a model, never reads a credential, and prints no output of Claude Code's own.
"""

import contextlib
import json
import os
import shutil
import sys
import time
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
# stand-in words (picks page): Talk's line when Claude Code is signed in on this laptop but the page is not using it
READY_NOT_USED = "Claude Code is signed in on this laptop, but this page is not using it yet. Close All-Nighter and open it again."
STEP_KEPT = 5   # seconds Talk keeps the answer of `check` (the page asks again at every poll)
_kept: tuple[float, tuple, dict] | None = None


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


def not_connected_words(signin_words: str) -> str:
    """Talk's "no Claude Code" line, from this check's answer: not installed -> the install step (with the line to paste);
    installed but not signed in -> `signin_words` (each Talk place keeps its own sign-in words); signed in -> never told
    to sign in. The one place the four Talk places (talk, talknext, talkchat, talkwrites) take their words from."""
    global _kept
    cmd = tuple(claudecode.command() or ())
    now = time.monotonic()
    with contextlib.suppress(OSError):   # the program's own change time too: a program put in its place is asked again
        cmd += (str(Path(cmd[0]).stat().st_mtime_ns),) if cmd else ()
    if _kept is not None and _kept[1] == cmd and now - _kept[0] < STEP_KEPT:
        answer = _kept[2]
    else:
        answer = check()
        _kept = (now, cmd, answer)
    if answer["step"] == "install":
        return f"{WORDS['install']}: {INSTALL_LINE}"
    return READY_NOT_USED if answer["step"] == "ready" else signin_words


def main() -> int:
    print(json.dumps(check()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
