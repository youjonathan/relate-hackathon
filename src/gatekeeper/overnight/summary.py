"""The morning summary: built from the run folder alone, so a run that died with the laptop still gets one."""
from __future__ import annotations

from .layout import Kit, RunPaths


def build(run: RunPaths) -> dict:
    """The summary as data: cards first, then each helper (part, branch, how it ended, where it
    stopped), merges with their undo lines, sleep and restart gaps, the usage reading, the demo
    steps whose state changed, and the person's morning list."""
    raise NotImplementedError("filled in by the summary piece")


def as_text(summary: dict) -> str:
    """The summary as the plain text a person reads."""
    raise NotImplementedError("filled in by the summary piece")


def write(run: RunPaths) -> dict:
    """Builds the summary and writes summary.txt and summary.json in the run folder. Returns it."""
    raise NotImplementedError("filled in by the summary piece")


def demo_snapshot(kit: Kit, idea: str | None) -> dict:
    """The demo check, read-only: the steps and their state. Never runs a demo step."""
    raise NotImplementedError("filled in by the summary piece")


def cmd_summary(args) -> int:
    """`all-nighter summary [RUN] [--home DIR] [--project DIR] [--json]`: rebuilds and prints the
    summary. Returns the exit code."""
    raise NotImplementedError("filled in by the summary piece")
