"""The run itself: the commands, and the loop that starts helpers and stops at the stop time, the cap or the end."""
from __future__ import annotations

from pathlib import Path

from .layout import Kit, RunPaths


def cmd_parts(args) -> int:
    """`all-nighter parts [--idea ID] [--project DIR] [--home DIR] [--json]`: lists the parts a run could
    pick. Returns the exit code."""
    raise NotImplementedError("filled in by the runner piece")


def cmd_start(args) -> int:
    """`all-nighter start ...`: checks the settings, makes the run folder and detaches the runner (or
    runs it here with --foreground). Returns the exit code."""
    raise NotImplementedError("filled in by the runner piece")


def cmd_status(args) -> int:
    """`all-nighter status [RUN] [--home DIR] [--project DIR] [--json]`: prints how a run stands."""
    raise NotImplementedError("filled in by the runner piece")


def cmd_stop(args) -> int:
    """`all-nighter stop [RUN] [--home DIR] [--project DIR]`: stops a run, or writes stop-request.json
    when its process is not answering."""
    raise NotImplementedError("filled in by the runner piece")


def run_loop(run_root: Path) -> int:
    """The detached runner's entry: works the run folder at `run_root` until it stops. Returns the exit code."""
    raise NotImplementedError("filled in by the runner piece")


def start_one(kit: Kit, run: RunPaths, part_id: str, program: str) -> dict:
    """One helper on one part (for the app's Agents screen). Returns the helper's record."""
    raise NotImplementedError("filled in by the runner piece")
