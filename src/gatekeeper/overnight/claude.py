"""Claude Code helpers: `claude -p` under the stored token, in a worktree."""
from __future__ import annotations

from .layout import HelperContext


def preflight(claude_cmd: str, environ: dict) -> tuple[bool, str]:
    """Checks `claude auth status` says a stored token on the first-party service. Returns
    (ok, one plain line)."""
    raise NotImplementedError("filled in by the claude piece")


def helper_env(environ: dict, claude_cmd: str) -> dict:
    """The scrubbed environment for a Claude helper, with the stored token. Returns a new dict."""
    raise NotImplementedError("filled in by the claude piece")


def claim(ctx: HelperContext, session: str) -> tuple[bool, str]:
    """Runs `hooks claim` for the session in the helper's worktree. Returns (ok, one plain line)."""
    raise NotImplementedError("filled in by the claude piece")


def build_argv(claude_cmd: str, prompt: str, session: str, model: str) -> list[str]:
    """The helper's command line (stream-json output, hook events, the session id, the model, the
    deny-list). Holds no token."""
    raise NotImplementedError("filled in by the claude piece")


def start(ctx: HelperContext) -> dict:
    """Claims the part, starts the helper under the stamping wrapper and returns its record (the
    `record.json` shape in layout), also written to record.json."""
    raise NotImplementedError("filled in by the claude piece")
