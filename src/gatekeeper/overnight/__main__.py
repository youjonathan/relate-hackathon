"""`python -m gatekeeper.overnight`: the argument parser, and the call of each subcommand."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .. import oscompat
from .layout import DEFAULT_TEST_TIMEOUT_MIN, DISPLAY, MAX_HELPERS, OvernightError

# Every helper's test command runs inside the Mac's `sandbox-exec`, which the runner's safety rests on; Windows has
# no such guard tonight, so the runner does not run there rather than run helpers unsandboxed.
WINDOWS_REFUSAL = "The overnight runner runs on the Mac laptops for now; on Windows, All-Nighter works by day and in Talk."  # stand-in words (picks page)


class Parser(argparse.ArgumentParser):
    """The parser's own errors (an unknown option, a missing value, a bad choice, no command) are one
    `error: ...` line and exit 1, as every other error of the command is, not the usage text and exit 2."""

    def error(self, message: str):
        # the inner command is not one to choose: out of the list of choices, quoted (`'a', '_run'`) or not (`a, _run`)
        text = re.sub(r", '?_run'?(?=[,)]|$)", "", " ".join(str(message).split()))
        print(f"error: {text}; see --help", file=sys.stderr)
        self.exit(1)


def add_where(sub) -> None:
    sub.add_argument("--project", metavar="DIR", help="the project's folder (default: the current folder)")
    sub.add_argument("--home", metavar="DIR", help="the kit home (default: the one the project's kit file names)")


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="all-nighter",
        description=f"{DISPLAY}: AI coding helpers work through the parts of your team's plan while you sleep, "
                    "each in its own git worktree, and write a morning summary.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    parts = commands.add_parser("parts", help="list the parts a run could pick")
    parts.add_argument("--idea", metavar="ID", help="the idea to read, when the project has more than one (default: the only one)")
    add_where(parts)
    parts.add_argument("--json", action="store_true", help="print the parts as JSON for a program to read, not as words")

    start = commands.add_parser(
        "start", help="start a run",
        usage="%(prog)s [--parts P [P ...]] --until TIME --cap CAP [--test CMD] [--test-timeout MIN] [--codex] [--codex-only] "
              "[--helpers N] [--model M] [--idea ID] [--project DIR] [--home DIR] [--claude CMD] [--codex-cmd CMD] "
              "[--modal] [--foreground] [-h]")
    # the three settings have no defaults and are required, but `cmd_start` checks them, so a missing one
    # is one `error:` line (exit 1) that says what it is, not argparse's usage text
    # stand-in words (picks page)
    start.add_argument("--parts", nargs="+", metavar="P", help="the parts to work, by id or exact title; required unless the switch "
                       "runner_next is on, when the run without it takes the plan's next ready parts itself")
    start.add_argument("--until", metavar="TIME", help="required unless the switch orchestrator_decides is on and neither --until nor --cap is given, when All-Nighter chooses: the stop time, in your local time: a time of day such as 08:00 "
                       "(the next time it comes, which can be tomorrow), or a full date and time such as 2026-12-06T08:00; at most 24 hours away")
    start.add_argument("--cap", metavar="CAP", help="required unless the switch orchestrator_decides is on and neither --until nor --cap is given: the usage cap in helper-hours, such as 6 (all helpers together); a percent cap is possible "
                       "only when Claude reports its week under this sign-in")
    start.add_argument("--test", metavar="CMD", help="the test command a branch must pass to be merged")
    start.add_argument("--test-timeout", type=int, default=DEFAULT_TEST_TIMEOUT_MIN, metavar="MIN", help="minutes the test command may take (default 20)")
    start.add_argument("--codex", action="store_true", help="also start Codex helpers")
    start.add_argument("--codex-only", action="store_true", help="only Codex helpers tonight (implies --codex; no Claude is needed)")
    start.add_argument("--helpers", type=int, default=None, choices=range(1, MAX_HELPERS + 1), metavar="N",
                       help="helpers at once, 1 to 4 (default 2; with the switch laptop_slots on, this laptop's own number, "  # stand-in words (picks page)
                            "which is also the most a run may have)")
    start.add_argument("--model", default="claude-sonnet-5-5", metavar="M", help="the Claude model (default claude-sonnet-5-5)")
    start.add_argument("--idea", metavar="ID", help="the idea to read, when the project has more than one (default: the only one)")
    add_where(start)
    start.add_argument("--claude", default="claude", metavar="CMD", help="the Claude Code command (default claude)")
    start.add_argument("--codex-cmd", default="codex", metavar="CMD", help="the Codex command (default codex)")
    start.add_argument("--modal", action="store_true", help="not built yet: refused")
    start.add_argument("--foreground", action="store_true", help="run in this terminal instead of detaching")

    status = commands.add_parser("status", help="show how a run stands")
    status.add_argument("run", nargs="?", metavar="RUN", help="a run id or folder (default: the latest)")
    add_where(status)
    status.add_argument("--json", action="store_true", help="print the run's state as JSON for a program to read, not as words")

    stop = commands.add_parser("stop", help="stop a run")
    stop.add_argument("run", nargs="?", metavar="RUN", help="a run id or folder (default: the latest)")
    add_where(stop)

    summary = commands.add_parser("summary", help="print a run's morning summary")
    summary.add_argument("run", nargs="?", metavar="RUN", help="a run id or folder (default: the latest)")
    add_where(summary)
    summary.add_argument("--json", action="store_true", help="print the summary as JSON for a program to read, not as words")

    done = commands.add_parser("done-when", help="the 'done when' list of a part: what must be true before it counts as finished")
    done.add_argument("part", metavar="PART", help="the part, by id or exact title")
    done.add_argument("--add", nargs="+", metavar="ITEM", help="write the list (accepted at once; it replaces an earlier one)")
    done.add_argument("--accept", action="store_true", help="accept the list a helper drafted")
    done.add_argument("--show", action="store_true", help="print the list and its status (the default)")
    done.add_argument("--idea", metavar="ID", help="the idea to read, when the project has more than one (default: the only one)")
    add_where(done)

    # stand-in words (picks page)
    laptop = commands.add_parser("laptop", help="show or set what helpers may use of this laptop (switch laptop_slots)")
    laptop.add_argument("--helpers", type=int, metavar="N", help="helpers at once, 1 to 4 (default 2)")  # stand-in words (picks page)
    laptop.add_argument("--browsers", type=int, metavar="N",  # stand-in words (picks page)
                        help="helpers that may run a test browser or a server at once, 1 to 8 (default 2)")
    laptop.add_argument("--test-runs", type=int, metavar="N", help="full test runs at once, 1 to 4 (default 1)")  # stand-in words (picks page)
    laptop.add_argument("--load-line", type=float, metavar="X",  # stand-in words (picks page)
                        help="the load line: the one-minute load average per core over which this laptop takes nothing new "
                             "(default 1.5)")
    add_where(laptop)

    # stand-in words (picks page)
    slot = commands.add_parser("slot", help="run one step in a slot of this laptop: a test browser or server, or a full test run")
    slot.add_argument("kind", choices=("browser", "test"), help="browser (a test browser or a server) or test (a full test run)")  # stand-in words (picks page)
    slot.add_argument("--home", required=True, metavar="DIR", help="the kit home whose slots to use")  # stand-in words (picks page)
    slot.add_argument("step", nargs="*", metavar="COMMAND", help="the command to run in the slot")  # stand-in words (picks page)

    inner = commands.add_parser("_run", help=argparse.SUPPRESS)
    inner.add_argument("run_dir", metavar="RUN_DIR")
    # a suppressed help still lists the name in some Python versions; drop its help line
    commands._choices_actions[:] = [a for a in commands._choices_actions if a.dest != "_run"]
    return parser


SWITCH = "overnight"
SWITCHED_OFF = f"{DISPLAY} is switched off here (the switch {SWITCH} in src/gatekeeper/app/switches.json)"
LAPTOP_SWITCH = "laptop_slots"
LAPTOP_OFF = f"this laptop's limits are switched off here (the switch {LAPTOP_SWITCH} in src/gatekeeper/app/switches.json)"  # stand-in words (picks page)
NEEDS_SWITCH = ("start", "parts", "done-when", "laptop")   # status, stop and summary keep working so a run that was started can be watched


def refuse_when_off(args) -> None:
    """With the switch off, the commands that start or plan anything refuse before they do anything. The switch is read
    through `switches.is_on` with the copy folder the command's kit names (a copy whose `up` was given the name counts)."""
    from .. import switches
    from .layout import find_kit
    try:
        copy = find_kit(Path(args.project) if getattr(args, "project", None) else None,
                        Path(args.home) if getattr(args, "home", None) else None).copy
    except (OvernightError, OSError):
        copy = None
    if not switches.is_on(SWITCH, copy):
        raise OvernightError(SWITCHED_OFF)
    if args.command == "laptop" and not switches.is_on(LAPTOP_SWITCH, copy):
        raise OvernightError(LAPTOP_OFF)


def main(argv: list[str] | None = None) -> int:
    if oscompat.IS_WINDOWS:
        print(f"error: {WINDOWS_REFUSAL}", file=sys.stderr)
        return 1
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        from . import donewhen, runner, slots, summary
        if args.command == "slot":
            if not slots.is_on():
                raise OvernightError(LAPTOP_OFF)
            step = list(args.step)
            try:
                return slots.run_in_slot(Path(args.home), args.kind, step)
            except slots.SlotError as error:
                raise OvernightError(str(error)) from None
        if args.command in NEEDS_SWITCH:
            refuse_when_off(args)
        if args.command == "laptop":
            return runner.cmd_laptop(args)
        if args.command == "parts":
            return runner.cmd_parts(args)
        if args.command == "start":
            return runner.cmd_start(args)
        if args.command == "status":
            return runner.cmd_status(args)
        if args.command == "stop":
            return runner.cmd_stop(args)
        if args.command == "summary":
            return summary.cmd_summary(args)
        if args.command == "done-when":
            return donewhen.cmd_done_when(args)
        return runner.run_loop(Path(args.run_dir))
    except OvernightError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
