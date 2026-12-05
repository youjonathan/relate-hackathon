"""Codex helpers: `codex exec` in a worktree, in Codex's workspace-write sandbox with no network."""
from __future__ import annotations

from pathlib import Path

from .layout import HelperContext, Kit


def verify_hooks(kit: Kit, worktree: Path) -> tuple[bool, str]:
    """True only when the worktree's `.codex/hooks.json` holds exactly the kit's entries and
    `.relate-hook` exactly the launcher's text. Returns (ok, one plain line)."""
    raise NotImplementedError("filled in by the codex piece")


def helper_env(environ: dict) -> dict:
    """The environment for a Codex helper. Returns a new dict."""
    raise NotImplementedError("filled in by the codex piece")


def build_argv(codex_cmd: str, prompt: str, worktree: Path, model: str | None) -> list[str]:
    """The helper's command line (exec, JSON output, the worktree, the sandbox, the hook trust)."""
    raise NotImplementedError("filled in by the codex piece")


def start(ctx: HelperContext) -> dict:
    """Starts the helper under the stamping wrapper and returns its record (the `record.json` shape
    in layout), also written to record.json."""
    raise NotImplementedError("filled in by the codex piece")


def claim_seen(ctx: HelperContext, record: dict) -> tuple[bool | None, str]:
    """Whether a Work for the helper's thread serves the part: (True, line), (False, line), or
    (None, line) while it is not yet known."""
    raise NotImplementedError("filled in by the codex piece")
