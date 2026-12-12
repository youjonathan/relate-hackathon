"""The run itself: the commands, and the loop that starts helpers and stops at the stop time, the cap or the end.

`run.json` is written by `start` before the runner exists and by the runner alone afterwards. Besides the
shape in `layout`, it holds `settings.claude` (whether Claude helpers may start: a stored token or a
stand-in), and the runner adds `usage_line` and `usage_at` (the newest cap reading, for `status`).
Which parts are running, finished, merged or skipped tonight is read from the helpers' records on disk each
tick, so a helper started by `start_one` is seen by the loop."""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gatekeeper import client, giveback, handout, hooks, oscompat, partreport, runchange, signins, switches, taking, talkrecords
from gatekeeper import start as gk_start
from gatekeeper.launcher import LAUNCHER, LAUNCHER_PATH

from . import (cards, checks, choose, claude, codex, donewhen, layout, merge, plan, power, procs, prompt, safety, slots, summary,
               takenext, usage, workspace)
from .layout import (DISPLAY, HelperContext, Kit, OvernightError, RunPaths, append_jsonl, find_kit, log,
                     new_run_id, open_run, parse_utc, read_json, run_root, utc_now, write_json)

STAMP = "gatekeeper.overnight.stamp"
SWITCH_NEXT = "runner_next"
SWITCH_WORK_LIST = "work_list"   # the shared work list: a part a helper could not finish goes back to open (docs/work-list.md)
MAX_GIVE_BACKS = 2       # a part given back this many times in one run is not carried on again that night: no third helper starts on it (a helper that dies at once must not be started on it for ever)
GIVE_BACK_REASONS = {"cap": "cap", "error": "ended", "near": "near"}   # a helper's end reason -> the give-back's reason (a stop by the person or at the stop time is not one)
GIVE_BACK_GRACE_MINUTES = 10   # a sign-in past its give-back line: its helpers have this long to finish their step before the run stops them (docs/work-list.md "Lines per sign-in")
SIGNIN_READ_EVERY = 60         # seconds between two readings of one sign-in's room
MAX_HOURS = 24
STOP_WAIT = 60          # seconds `stop` waits for the runner to finish
LIVE_EVERY = 60         # seconds between checks that a running helper's part is still in the plan
DEFAULT_TICK = 5.0
MAX_TEST_TIMEOUT_MIN = 60  # the longest a merge's test command may be given: it runs while no helper is added
HEARTBEAT_EVERY = 30.0
FORK_LINE = "the idea has two current versions: a person must pick a version first"
SCRIPT = layout.SCRIPT
GROUP_WAIT = 15.0       # seconds to wait for a stopped helper's group to be empty
TERM_WAIT = 10.0         # seconds a stopped helper's leftover processes get after SIGTERM before SIGKILL
KILL_WAIT = 5.0          # seconds they get after SIGKILL to be gone
GROUP_KILL_WAIT = 5      # seconds to wait for a killed process group to be empty
START_WAIT = 20.0       # seconds the detached start waits for the runner to say it is alive


# ---- small helpers -------------------------------------------------------------------------

def _where(args):
    project = Path(args.project) if getattr(args, "project", None) else None
    home = Path(args.home) if getattr(args, "home", None) else None
    return project, home


def _hm(text) -> str:
    """Local HH:MM of a UTC time text; '' when there is none."""
    if not text:
        return ""
    try:
        return parse_utc(text).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


def _span_text(seconds: float) -> str:
    """How long, in words: `23 hours 26 minutes`, `1 hour`, `45 minutes` (rounded down to the minute)."""
    minutes = max(0, int(seconds // 60))
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("" if hours == 1 else "s"))
    if minutes or not hours:
        parts.append(f"{minutes} minute" + ("" if minutes == 1 else "s"))
    return " ".join(parts)


def when_text(stamp, now: datetime | None = None) -> str:
    """When a UTC time text comes, in local words, for the stop time: `at 08:00` when it is today, and
    `tomorrow at 08:00, in 9 hours 12 minutes` (or the day and date, then the same) when it is not, so a
    stop time that slipped to the next day is seen at once. '' when there is none."""
    try:
        when = parse_utc(stamp).astimezone()
    except (ValueError, TypeError):
        return ""
    now = (now or datetime.now(timezone.utc)).astimezone()
    days = (when.date() - now.date()).days
    clock = when.strftime("%H:%M")
    if days == 0:
        return f"at {clock}"
    day = "tomorrow" if days == 1 else f"on {when.strftime('%A %d %B')}"
    return f"{day} at {clock}, in {_span_text((when - now).total_seconds())}"


def _names(titles: list[str]) -> str:
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]


def _room_text(room: float) -> str:
    """The helper-hours a run has room for, rounded down to one decimal place, in words."""
    low = math.floor(room * 10) / 10
    if low < 0.1:
        return "less than 0.1 helper-hours"
    return "about 1 helper-hour" if low == 1 else f"about {low:.1f} helper-hours"


def _cap_text(cap: dict) -> str:
    if cap.get("kind") == usage.ROOM:
        return f"keep {cap.get('keep', 10)}% free"
    value = cap.get("value", 0)
    shown = f"{value:g}"
    return f"{shown}%" if cap.get("kind") == "percent" else f"{shown}h"


def parse_until(text: str, now: datetime | None = None) -> datetime:
    """The stop time as an aware UTC time: HH:MM local time (the next time it comes) or an ISO time (a
    time with no zone is local). It must be in the future and at most 24 hours away."""
    now = now or datetime.now()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    raw = str(text or "").strip()
    found = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
    if found:
        hour, minute = int(found.group(1)), int(found.group(2))
        if hour > 23 or minute > 59:
            raise OvernightError(f"{raw} is not a time of day; give the stop time as 08:00")
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
        aware = when.astimezone()
    else:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            raise OvernightError(f"the stop time is a time of day such as 08:00, or a full date and time; "
                                 f"{raw!r} is neither") from None
        aware = parsed.astimezone() if parsed.tzinfo is None else parsed
    here = aware.astimezone(timezone.utc)
    start = now.astimezone().astimezone(timezone.utc)
    if here <= start:
        raise OvernightError(f"the stop time {raw!r} is already past; give a time that is still to come, such as 08:00")
    if here - start > timedelta(hours=MAX_HOURS):
        raise OvernightError(f"the stop time {raw!r} is more than {MAX_HOURS} hours away; give one within a day, such as 08:00")
    return here


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def up_running(kit: Kit) -> bool:
    try:
        return gk_start.up_pid(Path(kit.copy)) is not None
    except Exception:
        return False


def _command_ok(command: str) -> bool:
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if not argv:
        return False
    try:
        done = subprocess.run([*argv, "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


@contextlib.contextmanager
def run_lock(run: RunPaths):
    """The run's own lock (exclusive, blocking, across processes): held while a helper is added (`start_one`) and
    by `finish` for its last listing of the helpers and the write of `stopped_at`, so a Start that was already
    building its helper when the stop came is waited for and ended, and none can begin after. The stopping mark
    itself is written without it."""
    run.root.mkdir(parents=True, exist_ok=True)
    with open(run.lock, "a") as held:
        oscompat.flock(held, oscompat.LOCK_EX)
        try:
            yield
        finally:
            oscompat.flock(held, oscompat.LOCK_UN)


TAKING_RETRY = 10  # seconds before a Taking that could not be recorded is tried again
ROOM_EVERY = 60.0   # seconds between readings of this laptop's own room files (the room cap)
CHANGES_EVERY = 15.0   # seconds between looks at the changes people made in Talk
STOP_TRIES = 5  # how often the checker thread tries to stop one helper's group (`finish` tries on after that)
STOPPING_LINE = "The run is stopping, so no agent can be added now."
TIME_UP_LINE = "The run's stop time has passed, so no agent can be added now."
CAP_REACHED_LINE = "The run's usage cap has been reached, so no agent can be added now."


def _runner_alive(data: dict) -> bool:
    """The one rule for "the run's process lives" (`summary.runner_alive`)."""
    return summary.runner_alive(data)


def _records(run: RunPaths) -> list[dict]:
    out = []
    try:
        folders = sorted(p for p in run.helpers.iterdir() if p.is_dir())
    except OSError:
        return out
    for folder in folders:
        record = read_json(folder / "record.json")
        if record is not None:
            out.append(record)
    out.sort(key=lambda r: r.get("n") if isinstance(r.get("n"), int) else 10 ** 6)
    return out


def _is_running(record: dict) -> bool:
    return bool(record.get("pid")) and not record.get("ended_at")


def refs_of(project: Path, run_id: str) -> dict[str, str]:
    """Every ref of the project's repo (they are shared by every worktree) with its commit, except the
    run's own branches `refs/heads/overnight/<run id>/`. Empty when git cannot say."""
    try:
        done = subprocess.run(safety.git_args("-C", str(project), "for-each-ref", "--format=%(refname) %(objectname)"),
                              capture_output=True, text=True, timeout=60, env=safety.git_env())
    except (OSError, subprocess.SubprocessError):
        return {}
    own = f"refs/heads/overnight/{run_id}/"
    out = {}
    for line in done.stdout.splitlines():
        name, _, sha = line.partition(" ")
        if name and sha and not name.startswith(own):
            out[name] = sha.strip()
    return out


def _claude_ready(claude_cmd: str, environ: dict) -> None:
    """Raises OvernightError with the plain line when a Claude helper cannot start."""
    claude.helper_env(environ, claude_cmd)


# ---- parts ---------------------------------------------------------------------------------

def cmd_parts(args) -> int:
    """`all-nighter parts [--idea ID] [--project DIR] [--home DIR] [--json]`: lists the parts a run could
    pick. Returns the exit code."""
    project, home = _where(args)
    kit = find_kit(project, home)
    the_plan = plan.read_plan(kit.copy, getattr(args, "idea", None))
    tonight = {"stale_sessions": stale_sessions(kit.home)}
    rows = []
    for part in the_plan["parts"]:
        reason = plan.why_not(the_plan, part, tonight)
        rows.append((part, reason))
    if getattr(args, "json", False):
        shown = dict(the_plan)
        shown["parts"] = [dict(p, can_start=r is None, why_not=r) for p, r in rows]
        print(json.dumps(shown, indent=2, sort_keys=True))
        return 0
    if the_plan["fork"]:
        print("The idea has two current versions: a person must pick a version first, so nothing can start.")
    elif not rows:
        print("The current plan has no parts.")
    else:
        print(f"Parts of the current plan ({the_plan['idea']}):")
        for part, reason in rows:
            print(f"  {part['id']}  {part['title']}: " + ("can start" if reason is None else reason))
    if the_plan["not_live"]:
        print("No longer in the plan: " + "; ".join(f"{p['id']} ({p['title']})" for p in the_plan["not_live"]))
    return 0


# ---- start ---------------------------------------------------------------------------------

def cmd_laptop(args) -> int:
    """`all-nighter laptop [--helpers N] [--browsers N] [--test-runs N] [--load-line X]`: shows what helpers may use of this
    laptop, or sets the numbers given (the others kept) and shows them. Kept in the kit home (`slots.settings_path`)."""
    project, home = _where(args)
    kit = find_kit(project, home)
    changes = {"helpers": args.helpers, "browsers": args.browsers, "test_runs": args.test_runs, "load_line": args.load_line}
    try:
        values = (slots.write_settings(kit.home, changes) if any(v is not None for v in changes.values())
                  else slots.read_settings(kit.home))
    except slots.SlotError as error:
        raise OvernightError(str(error)) from None
    for line in slots.settings_lines(values):
        print(line)
    reading = slots.load_per_core()
    if reading is not None:
        print(f"Load now: {reading:.2f} per core")  # stand-in words (picks page)
    return 0


PERCENT_WITH_SIGNINS = ("a percent cap reads the week of the stored Claude sign-in only, and this laptop has Claude sign-ins "   # stand-in words (picks page)
                        "of its own that the reading does not cover; give helper-hours such as 6")   # stand-in words (picks page)


def _claude_signins(kit) -> bool:
    """Whether the work list applies to a run that takes parts itself (the switch `work_list` on) and this laptop's
    signins file holds a Claude sign-in. A file that cannot be read counts as none (it names no sign-in to start under)."""
    if not switches.is_on(SWITCH_WORK_LIST, kit.copy):
        return False
    try:
        return any(e["tool"] == "claude" for e in signins.load(kit.home))
    except signins.SignInError:
        return False


def takes_next_mode(args, project, home) -> bool:
    """True when the run takes the plan's next ready parts itself: no `--parts` and the switch `runner_next` on for the
    kit's copy (read as the `overnight` switch is, with the copy folder the kit names)."""
    if getattr(args, "parts", None):
        return False
    try:
        copy = find_kit(project, home).copy
    except (OvernightError, OSError):
        copy = None
    return switches.is_on(SWITCH_NEXT, copy)


def decides_mode(args, project, home) -> bool:
    """True when All-Nighter chooses the run's settings itself: the switch `orchestrator_decides` on for the kit's copy and
    neither `--until` nor `--cap` given."""
    if getattr(args, "until", None) or getattr(args, "cap", None):
        return False
    try:
        copy = find_kit(project, home).copy
    except (OvernightError, OSError):
        copy = None
    return choose.is_on(copy)


def _local_clock(when: datetime, now: datetime | None = None) -> str:
    """A time in local words: `6:00 AM`, with `tomorrow ` before it when it is not today."""
    now = (now or datetime.now(timezone.utc)).astimezone()
    local = when.astimezone()
    day = "" if local.date() == now.date() else "tomorrow " if (local.date() - now.date()).days == 1 else local.strftime("%A ")
    return f"{day}{local.strftime('%I:%M %p').lstrip('0')}"


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def say_in_talk(kit: Kit, line: str, now: datetime) -> str | None:
    """Records `line` once as a Talk turn of kind `says` for everyone (the laptop's helper writes it). None when it was
    recorded, else one plain line that says why not: never an error."""
    try:
        if not switches.is_on("talk", kit.copy):
            return "what it chose was not said in Talk: the switch talk is off here"  # stand-in words (picks page)
        name = client.copy_name(kit.copy)
        if name is None:
            return "what it chose was not said in Talk: the copy's name could not be read"  # stand-in words (picks page)
        turn = {"at": _stamp(now), "by": "", "asked": "", "answered": True,
                "sentences": [{"text": _cut(line, talkrecords.SENTENCE_MAX), "rests": [0]}],
                "rests_on": [{"kind": "", "item": "", "line": _cut(line, talkrecords.LINE_MAX)}],
                "drafted": "", "version": ""}
        talkrecords.record_turn(kit.copy, talkrecords.turn_id(name), turn, "", kind="says")
    except Exception as problem:  # TalkRecordError, or anything the gatekeeper call raises: the run goes on
        return f"what it chose was not said in Talk: {problem}"  # stand-in words (picks page)
    return None


def run_changes_now(kit: Kit, now: datetime) -> dict:
    """{setting: RunChange row} in force for this laptop now, read from the plan (`runchange.for_laptop(in_force(...))`)."""
    from ..pagedata import PageData
    data = PageData(kit.copy)
    try:
        rows = runchange.read(data)
    finally:
        data.close()
    name = client.copy_name(kit.copy) or ""
    return runchange.for_laptop(runchange.in_force(rows, now, name), name)


def _codex_ready(codex_cmd: str, environ: dict) -> bool:
    """Whether Codex is installed and signed in here: `codex --version` and `codex login status` both succeed."""
    if not _command_ok(codex_cmd):
        return False
    try:
        done = subprocess.run([*shlex.split(codex_cmd), "login", "status"], capture_output=True, text=True, timeout=60,
                              env=environ)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _need_settings(args, project, home, takes_next: bool = False) -> None:
    """The three settings have no defaults: one `error:` line says what is missing, with an example. With `takes_next` the
    parts are not a setting: the run takes them itself."""
    idea = getattr(args, "idea", None)
    parts_cmd = layout.command("parts", project, home, idea)
    missing = {}
    if not getattr(args, "parts", None) and not takes_next:
        missing["--parts"] = ("the parts the helpers may work on, by id or exact title, "
                              f"for example --parts \"Add a greeting function\" ({parts_cmd} lists them)")
    if not getattr(args, "until", None):
        missing["--until"] = "the time the run stops, in your local time, for example --until 08:00"
    if not getattr(args, "cap", None):
        missing["--cap"] = ("the most the helpers may use, in helper-hours (all together), for example --cap 6")
    if len(missing) == 1:
        (name, what), = missing.items()
        raise OvernightError(f"{name} is needed: {what}")
    if missing:
        example = layout.command('start --parts "Add a greeting function" --until 08:00 --cap 6', project, home, idea)
        raise OvernightError(f"{_names(list(missing))} are needed, for example: {example} (helper-hours). "
                             f"{parts_cmd} lists the parts.")


RUN_GOING = "A run is already going: stop it or wait for it to end first."
START_BUSY = "Another start is still going on here; try again in a moment."  # stand-in words (picks page)
START_LOCK_WAIT = 60.0   # seconds a second start waits for the first (its checks, its worktree and the runner's first write take about 40)


@contextlib.contextmanager
def _start_lock(home: Path, wait: float = START_LOCK_WAIT):
    """The one exclusive start lock of a kit home: an `flock` on `overnight/start.lock`, taken from the check that no run is
    going until the run's process id is written, so two starts (the screen, Talk, the terminal, a second page server) never
    both find the home free. The kernel frees it when its holder ends, a crash too. A second start waits for it with one
    blocking wait (a thread blocks in `flock`, as `slots` does) for up to `wait` seconds; when that passes it looks itself
    whether a run is going (`RUN_GOING`), else says another start is still busy (`START_BUSY`)."""
    folder = Path(home) / "overnight"
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / "start.lock", os.O_RDWR | os.O_CREAT, 0o600)
    got, guard, state = threading.Event(), threading.Lock(), {"over": False, "held": False, "failed": False}

    def take() -> None:   # this thread owns the descriptor until the start has it or has given up
        try:
            oscompat.flock(fd, oscompat.LOCK_EX)
        except OSError:
            os.close(fd)
            state["failed"] = True
            got.set()
            return
        with guard:
            if not state["over"]:
                state["held"] = True
                got.set()
                return
        oscompat.flock(fd, oscompat.LOCK_UN)   # the start gave up before this: let it go
        os.close(fd)

    threading.Thread(target=take, name="start-lock", daemon=True).start()
    got.wait(wait)
    with guard:
        held = state["held"]
        if not held and not state["failed"]:
            state["over"] = True   # still waiting: the thread frees and closes it if it ever gets it
    if not held:
        if not state["failed"]:
            _check_no_run(home)
        raise OvernightError(START_BUSY)
    try:
        yield
    finally:
        oscompat.flock(fd, oscompat.LOCK_UN)
        os.close(fd)


def _check_no_run(home: Path) -> None:
    """Refuses (with the line for a run that is going) when a run of this home has not stopped and its runner lives."""
    for root in layout.list_runs(home):
        data = read_json(root / "run.json") or {}
        if not data.get("stopped_at") and _runner_alive(data):
            raise OvernightError(RUN_GOING)


def cmd_start(args) -> int:
    """`all-nighter start ...`: checks the settings, makes the run folder and detaches the runner (or
    runs it here with --foreground). Returns the exit code. Holds the kit home's start lock from the check that no run
    is going until the runner's process id is written."""
    with contextlib.ExitStack() as held:
        return _start_locked(args, held)


def _start_locked(args, held: contextlib.ExitStack) -> int:
    project, home = _where(args)
    decides = decides_mode(args, project, home)
    takes_next = (not getattr(args, "parts", None)) if decides else takes_next_mode(args, project, home)
    if not decides:
        _need_settings(args, getattr(args, "project", None), getattr(args, "home", None), takes_next)
    kit = find_kit(project, home)
    if not up_running(kit):
        raise OvernightError(layout.not_running_line(kit.project))
    held.enter_context(_start_lock(kit.home))
    _check_no_run(kit.home)
    choice, changes_note = None, None
    if decides:  # All-Nighter chooses until, cap, test, helpers and Codex itself; a flag given still wins
        now_utc = datetime.now(timezone.utc)
        try:
            changes = run_changes_now(kit, now_utc)
        except Exception as problem:  # a plan that cannot be read for changes is a note: the choice is made without them
            changes, changes_note = {}, f"the changes made in Talk could not be read: {problem}"  # stand-in words (picks page)
        try:
            choice = choose.decide(kit, now_utc, changes=changes, environ=dict(os.environ),
                                   claude_cmd=getattr(args, "claude", None) or "claude",
                                   codex_cmd=getattr(args, "codex_cmd", None) or "codex")
        except Exception as problem:
            raise OvernightError(f"{DISPLAY} could not choose its settings: {problem}; give --until and --cap") from None  # stand-in words (picks page)
        takes_next = takes_next and bool(choice.get("takes_next", True))
    if takes_next:
        for ok, why in (taking.may_record(kit.copy), handout.may_record(kit.copy)):
            if not ok:
                raise OvernightError(why)

    # the three settings, which have no defaults
    if getattr(args, "modal", False):
        raise OvernightError("running helpers on a Modal machine is not built yet")
    the_plan = plan.read_plan(kit.copy, getattr(args, "idea", None))
    if the_plan["fork"]:
        raise OvernightError("the idea has two current versions: a person must pick a version first")
    if takes_next:
        picked = []
    else:
        picked, errors = plan.pick(the_plan, list(args.parts or []))
        if errors:
            raise OvernightError("; ".join(errors) + layout.parts_hint(errors, getattr(args, "project", None),
                                                                      getattr(args, "home", None), getattr(args, "idea", None)))
        if not picked:
            raise OvernightError("no part was picked")
    if decides:
        until, cap = parse_utc(choice["until"]), dict(choice["cap"])
        span = (until - datetime.now(timezone.utc)).total_seconds()
        if span <= 0 or span > MAX_HOURS * 3600:
            raise OvernightError(f"{DISPLAY} chose a stop time that is not within the next {MAX_HOURS} hours; give --until and --cap")  # stand-in words (picks page)
    else:
        until = parse_until(args.until)
        cap = usage.parse_cap(args.cap)
    timeout_min = getattr(args, "test_timeout", layout.DEFAULT_TEST_TIMEOUT_MIN)
    if not isinstance(timeout_min, int) or isinstance(timeout_min, bool) or timeout_min < 1:
        raise OvernightError("the test time limit must be at least 1 minute")
    if timeout_min > MAX_TEST_TIMEOUT_MIN:
        raise OvernightError(f"the test time limit is at most {MAX_TEST_TIMEOUT_MIN} minutes")

    # the helpers' programs
    claude_cmd = getattr(args, "claude", None) or "claude"
    codex_cmd = getattr(args, "codex_cmd", None) or "codex"
    codex_only = bool(getattr(args, "codex_only", False))
    want_codex = bool(getattr(args, "codex", False)) or codex_only
    notes: list[str] = []
    if changes_note:
        notes.append(changes_note)
    if decides and not want_codex and choice.get("codex"):
        if _command_ok(codex_cmd):
            want_codex = True
        else:
            notes.append(f"`{codex_cmd} --version` could not be run, so no Codex tonight")  # stand-in words (picks page)
    use_claude = not codex_only
    try:
        if use_claude:
            claude.helper_env(dict(os.environ), claude_cmd)
    except OvernightError as error:
        if not want_codex:
            raise
        use_claude = False
        notes.append(f"{error}; only Codex helpers run tonight")
    if use_claude:
        ok, line = claude.preflight(claude_cmd, dict(os.environ))
        if not ok:
            raise OvernightError(line)
    if want_codex and not _command_ok(codex_cmd):
        raise OvernightError(f"`{codex_cmd} --version` could not be run; is codex installed?")
    if not use_claude and cap["kind"] == "percent":
        raise OvernightError("a percent cap reads the week of the Claude subscription, and no Claude helper runs "
                             "under a stored token tonight; give helper-hours such as 6")
    if cap["kind"] == "percent" and takes_next and _claude_signins(kit):
        raise OvernightError(PERCENT_WITH_SIGNINS)
    if cap["kind"] == "percent":
        week = claude.weekly_reading(claude_cmd, dict(os.environ))
        if week is None:
            raise OvernightError(f"{claude.NO_WEEK}; give an hours cap such as --cap 6")
        if week >= cap["value"]:
            raise OvernightError(f"Claude's week is already at {usage._shown(round(week))}%, at or past the cap of "
                                 f"{usage._shown(cap['value'])}%, so no run starts")

    # notes for the summary
    if not hooks.decide_allowed(kit.copy):
        notes.append("this copy cannot record Decided lines yet")

    # helpers at once: with the switch laptop_slots on, this laptop's own number is the default and the most
    laptop_on = slots.is_on(kit.copy)
    asked = getattr(args, "helpers", None)
    helpers = int(asked) if asked is not None else int(choice["helpers"]) if decides else 2
    if laptop_on and decides and asked is None:
        if "helpers" in slots.owner_set(kit.home):   # the number its owner saved is the most a run may have
            helpers = min(helpers, slots.read_settings(kit.home)["helpers"])
    elif laptop_on:
        allowed = slots.read_settings(kit.home)["helpers"]
        if asked is None:
            helpers = allowed
        elif helpers > allowed and "helpers" in slots.owner_set(kit.home):
            notes.append(f"this laptop allows {allowed} helper{'' if allowed == 1 else 's'} at once "
                         f"(all-nighter laptop), so the run has {allowed}, not {helpers}")  # stand-in words (picks page)
            helpers = allowed

    # the run
    run_id = new_run_id()
    root = run_root(kit.home, run_id)
    run = RunPaths(root)
    if root.exists():
        raise OvernightError("another run started in this second; try again")
    root.mkdir(parents=True)
    try:
        integration = workspace.make_integration(kit, run, run_id)
    except OvernightError:
        shutil.rmtree(root, ignore_errors=True)
        raise
    settings = {
        "parts": [{"id": p["id"], "title": p["title"]} for p in picked],
        "until": _stamp(until), "cap": cap,
        "test": (getattr(args, "test", None) or None) if getattr(args, "test", None) is not None or not decides else choice.get("test") or None,
        "test_timeout_min": timeout_min, "codex": want_codex, "helpers": helpers,
        "model": getattr(args, "model", None) or claude.DEFAULT_MODEL, "idea": getattr(args, "idea", None),
        "claude_cmd": claude_cmd, "codex_cmd": codex_cmd, "modal": False, "claude": use_claude,
        "done_when": {p["id"]: items for p in picked if (items := donewhen.accepted_items(kit.home, p["id"]))},
        "checks": checks.on(kit.copy)}
    if takes_next:
        settings["takes_next"] = True
    if decides:
        shown = dict(choice, test=settings["test"], helpers=helpers, codex=want_codex)   # the line says what runs, flags included
        said = choose.line(shown, datetime.now(timezone.utc), parts=[p["title"] for p in picked] or None)
        settings["decided"] = True
        settings["changes_read_at"] = _stamp(now_utc)
        settings["choice"] = {"why": dict(choice.get("why") or {}), "line": said}
    if laptop_on:
        settings["laptop_slots"] = True   # the run keeps to this laptop's limits (`slots`), read again at each look
    data = {
        "id": run_id, "display_name": DISPLAY, "project": str(kit.project), "home": str(kit.home),
        "copy": str(kit.copy), "mode": kit.mode, "person": kit.person, "settings": settings,
        "started_at": utc_now(), "runner_pid": None, "caffeinate_pid": None,
        "base_branch": integration["base_branch"], "base_commit": integration["base_commit"],
        "integration_branch": integration["branch"], "integration_worktree": str(integration["worktree"]),
        "stopped_at": None, "stop_reason": None, "notes": notes, "boot_at_start": power.boot_time(),
        "refs_at_start": refs_of(kit.project, run_id)}
    write_json(run.run_json, data)
    write_json(run.demo_start, summary.demo_snapshot(kit, settings["idea"]))
    log(run, f"run {run_id} made: " + ("it takes the plan's next ready parts itself" if takes_next else f"{len(picked)} parts")
        + f", stops {settings['until']}, cap {_cap_text(cap)}")  # stand-in words (picks page)

    if decides:  # said once in Talk for everyone, as the laptop's helper; a note when it cannot be
        problem = say_in_talk(kit, settings["choice"]["line"], datetime.now(timezone.utc))
        if problem:
            notes.append(problem)
            write_json(run.run_json, data)

    # the start line
    stop_cmd = layout.command("stop", getattr(args, "project", None), getattr(args, "home", None))
    if decides:
        print(settings["choice"]["line"])
    if takes_next:
        print(f"{DISPLAY} starts now and takes the plan's next ready parts itself. It stops {when_text(settings['until'])}, "
              f"{usage.cap_clause(cap)}, or when no parts are left.")  # stand-in words (picks page)
    else:
        print(f"{DISPLAY} starts now on {len(picked)} part{'' if len(picked) == 1 else 's'} "
              f"({_names([p['title'] for p in picked])}). It stops {when_text(settings['until'])}, "
              f"{usage.cap_clause(cap)}, or when no parts are left.")
    if cap["kind"] == "hours":
        count = settings["helpers"] if takes_next else min(settings["helpers"], len(picked))  # no more helpers than parts can run at once
        room = count * (until - datetime.now(timezone.utc)).total_seconds() / 3600
        if cap["value"] > room:
            about = _room_text(room)
            unit = "helper-hour" if cap["value"] == 1 else "helper-hours"
            line = (f"Note: the cap of {cap['value']:g} {unit} is more than {count} helper{'' if count == 1 else 's'} "
                    f"can use before {_hm(settings['until'])} ({about}), so the stop time will end "
                    f"the run first.")
            print(line)
    for line in power.start_lines(power.on_battery()):
        print(line)
    if settings["test"]:
        print("The test command runs offline, in a fresh copy of the code.")
    else:
        print("No test command was given, so nothing merges tonight: each helper's branch waits for you, "
              "by name, in the morning summary.")
    for line in notes:
        print(f"Note: {line}.")
    print(f"The run's folder: {root}")
    where = (getattr(args, "project", None), getattr(args, "home", None))
    print(f"See how it stands: {layout.command('status', *where)}")
    print(f"Stop it: {stop_cmd}")
    print(f"Read the morning summary: {layout.command('summary', *where)}")
    sys.stdout.flush()

    if getattr(args, "foreground", False):
        data["runner_pid"] = os.getpid()   # this process is the runner: written before the lock goes, so a second start sees it
        write_json(run.run_json, data)
        held.close()
        return run_loop(root)
    return _detach(root)


def _detach(root: Path) -> int:
    run = RunPaths(root)
    src = str(Path(__file__).resolve().parents[2])
    env = dict(os.environ)
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["DO_NOT_TRACK"] = "1"
    env["RELATE_NO_BROWSER"] = "1"
    env["PYTHONSAFEPATH"] = "1"  # the runner loads no module from its working folder
    with open(root / "runner.txt", "ab") as out:
        proc = oscompat.popen_group([sys.executable, "-P", "-m", "gatekeeper.overnight", "_run", str(root)],
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, outlive=True)
    end = time.monotonic() + START_WAIT
    while time.monotonic() < end:
        data = read_json(run.run_json) or {}
        if data.get("runner_pid") == proc.pid:
            return 0
        if proc.poll() is not None:
            tail = ""
            try:
                lines = (root / "runner.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
                tail = lines[-1] if lines else ""
            except OSError:
                pass
            raise OvernightError(f"the runner stopped as it started (exit {proc.returncode})" + (f": {tail}" if tail else ""))
        time.sleep(0.1)
    data = read_json(run.run_json) or {}
    if data.get("runner_pid") is None and procs.alive(proc.pid):
        data["runner_pid"] = proc.pid
        write_json(run.run_json, data)
    return 0


# ---- the night -----------------------------------------------------------------------------

def stale_sessions(home: Path, exclude_run: Path | None = None) -> set[str]:
    """Session ids of the helpers recorded under `home` (outside the run folder `exclude_run`, when one is
    given) whose record is not running (it has an end time or no process id) or whose process groups are gone,
    so a run that stopped them without an Ended record never keeps a part taken. `ps` is read once for all the
    records."""
    out: set[str] = set()
    try:
        found = sorted((Path(home) / "overnight").glob("*/helpers/*/record.json"))
    except OSError:
        return out
    records = []
    for path in found:
        if exclude_run is not None and exclude_run in path.parents:
            continue
        record = read_json(path)
        if isinstance(record, dict) and record.get("session"):
            records.append(record)
    if not records:
        return out
    listing = subprocess.run(["ps", "-ax", "-o", "pgid=,stat="], capture_output=True, text=True).stdout.splitlines()
    live = set()
    for line in listing:
        parts = line.split()
        if len(parts) == 2 and not parts[1].startswith("Z"):
            live.add(parts[0])
    for record in records:
        pid = record.get("pid")
        if not _is_running(record) or not isinstance(pid, int) or str(pid) not in live:
            out.add(record["session"])
    return out


class Night:
    """One run's state in the runner's process (or, for `start_one`, in the caller's)."""

    def __init__(self, run: RunPaths):
        self.run = run
        data = read_json(run.run_json)
        if data is None:
            raise OvernightError(f"{run.root} has no readable run.json")
        self.data = data
        self.settings = data["settings"]
        self.kit = find_kit(Path(data["project"]), Path(data["home"]))
        self.environ = dict(os.environ)
        if merge.token_expected(self.settings):
            safety.stored_token()  # read once now and kept in memory: the safety checks need it all night
        self.stop_reason: str | None = None
        self.reason_lock = threading.RLock()  # re-entrant: the signal handler runs on the main thread, which may hold it
        self.stopped_early: dict[int, str] = {}  # helper -> when its group was stopped by the run's stop (not its own end)
        self.stop_done: set[int] = set()        # the helpers whose group the stop checks have seen gone
        self.stop_tries: dict[int, int] = {}    # helper -> how many times the stop checks tried to stop its group
        self.last_check = 0.0
        self.mark_problem: int | str | None = None    # the last reason the stopping mark could not be written (logged once)
        self.check_guard = threading.Lock()  # one stop check at a time: the checker thread and the merge's own poll share it
        self.cause: str | None = None   # why a "cap" stop came: "usage-cap", "claude-limit" or "codex-limit"
        self.rights: dict | None = None  # the team's Rights in force, as last read from the copy (`read_rights`)
        self.skipped: set[str] = set()
        self.claim_ok: set[int] = set()
        self.no_codex = False           # no Codex helper starts tonight: its limit, or its hooks check failed
        self.codex_limit = False        # Codex said its usage limit was reached
        self.claude_limit = False       # Claude said a limit was reached (any window)
        self.no_program_line = "no helper program can start"
        self.skip_lines: dict[str, str] = {}
        self.last_live = time.monotonic()
        self.usage_line = None
        self.taking_until: datetime | None = None   # the `until` of the last Taking recorded (takes-next mode only)
        self.taking_failed: float | None = None  # monotonic time of the last Taking that could not be recorded (tried again after `TAKING_RETRY`)
        self.taking_free: int | None = None   # the free slots the last Taking recorded said
        self.taking_said: set[str] = set()    # the Taking problems already logged (each is said once)
        self.taking_ended = False       # the ending Taking is written: no refresh may follow it
        self.taking_lock = threading.Lock()   # the main thread and the Taking thread both record
        self.signin_read: dict[str, tuple] = {}   # sign-in id -> (when read, the reading): the lines' reading, at most once in SIGNIN_READ_EVERY seconds
        self.signin_unread: set[str] = set()   # the sign-ins whose missing reading was said (said again only after they had one)
        self.handout_said: set[str] = set()   # the hand-out problems already logged (each is said once)
        self.load_said = False          # the load is over the line and the log said so (said again only after it came down)
        self.at_line: set[str] = set()   # the tools at their usage line (the room cap): none of their helpers start
        self.data_lock = threading.RLock()      # every change to the run's data and every save of run.json
        self.room_lock = threading.Lock()
        self.room_cache: dict | None = None     # {tool: left or None} as last read from this laptop's own files
        self.room_at = 0.0                      # monotonic time of that reading
        self.changes_at: float | None = None    # monotonic time of the last look at the changes made in Talk
        self.changes_lock = threading.Lock()
        self.changes_said: set[str] = set()
        self.stale_sessions = self._stale_sessions()

    def _stale_sessions(self) -> set[str]:
        """Session ids of helpers in earlier runs whose process groups are gone: the run that stopped them may
        never have written an Ended record, and the plan would show their parts as taken for good."""
        return stale_sessions(self.kit.home, self.run.root)

    # -- run.json

    def save(self) -> None:
        with self.data_lock:   # the main thread and the changes thread both save: one at a time, so the file is whole
            write_json(self.run.run_json, self.data)

    def note(self, line: str) -> None:
        with self.data_lock:
            if line not in self.data["notes"]:
                self.data["notes"].append(line)
                self.save()
        self.say(line)

    # -- what is true tonight

    def tonight(self, records: list[dict]) -> dict:
        running, finished, merged, skipped, sessions = set(), set(), set(), set(self.skipped), set()
        gave: dict[str, int] = {}   # parts a helper's end gave back to the open list (the work list): not skipped while they may still be carried on
        for record in records:
            if record.get("gave_back"):
                pid = (record.get("part") or {}).get("id")
                gave[pid] = gave.get(pid, 0) + 1
        for record in records:
            pid = (record.get("part") or {}).get("id")
            if record.get("session"):
                sessions.add(record["session"])
            if _is_running(record):
                running.add(pid)
            elif record.get("merge"):
                merged.add(pid)
                finished.add(pid)
            elif record.get("ended_at") and not record.get("hooks_check_failed"):
                if record.get("gave_back") and gave.get(pid, 0) < MAX_GIVE_BACKS:
                    continue   # given back: open again for another sign-in, as the plan says
                skipped.add(pid)
                if record.get("end_reason") in ("finished", "needs-person"):
                    finished.add(pid)
        return {"running": running, "finished": finished, "merged": merged, "skipped": skipped,
                "sessions": sessions, "stale_sessions": self.stale_sessions}

    def programs(self) -> list[str]:
        out = []
        if self.settings.get("claude", True) and not self.claude_limit and "claude" not in self.at_line:
            out.append("claude")
        if (self.settings.get("codex") and not self.no_codex and not self.settings.get("codex_paused")
                and "codex" not in self.at_line):
            out.append("codex")
        return out

    # -- the usage line of each account (the room cap)

    def room_tools(self) -> list[str]:
        """The tools that run tonight: Claude when its helpers may start, Codex when it is on and not paused by a change."""
        return [t for t, on in (("claude", self.settings.get("claude", True)),
                                ("codex", self.settings.get("codex") and not self.settings.get("codex_paused"))) if on]

    def room_left(self, now: datetime) -> dict | None:
        """{tool: percent left or None} from this laptop's own readers, read at most every `ROOM_EVERY` seconds; None when
        the cap is not the room cap."""
        if (self.settings.get("cap") or {}).get("kind") != usage.ROOM:
            return None
        with self.room_lock:
            if self.room_cache is None or time.monotonic() - self.room_at >= ROOM_EVERY:
                self.room_cache = usage.room_lefts(self.kit.copy, self.kit.project, self.environ, now)
                self.room_at = time.monotonic()
            return dict(self.room_cache)

    def usage_check(self, records: list[dict], now: datetime, write: bool = True) -> dict:
        """`usage.check` with this laptop's own room readings and the tools that run tonight (for the room cap)."""
        return usage.check(self.run, self.settings, records, now, write, room=self.room_left(now), tools=self.room_tools())

    def apply_lines(self, check: dict, records: list[dict], stop_helpers: bool = True) -> None:
        """For the room cap: a tool that reached its usage line has its helpers stopped (ended "usage-line") and gets no new
        helper; one back above it starts again. Each change is said once."""
        for tool, line in (check.get("tools") or {}).items():
            name = usage.TOOL_NAMES.get(tool, tool)
            if line["at_line"] and tool not in self.at_line:
                self.at_line.add(tool)
                self.note(f"{name} is at its usage line ({line['words']}): its helpers stop and no new {name} helper "
                          "starts tonight")  # stand-in words (picks page)
            elif not line["at_line"] and tool in self.at_line:
                self.at_line.discard(tool)
                self.say(f"{name} is back above its usage line, so it starts helpers again")  # stand-in words (picks page)
            if line["at_line"] and stop_helpers:
                for record in [r for r in records if _is_running(r) and (r.get("program") or "claude") == tool]:
                    self.stop_and_end(record, "usage-line")

    # -- changes people make in Talk while the run goes (switch orchestrator_decides)

    def refresh_changes(self) -> None:
        """Called every second from the changes thread of `run_loop`: about every `CHANGES_EVERY` seconds reads the RunChange rows
        for this laptop and applies each one not applied yet that was made after the run started (`apply_change`). A plan that
        cannot be read is said once; never a stop. One look at a time, so it never holds the stop checks."""
        if self.stop_reason is not None or not choose.is_on(self.kit.copy):
            return
        if self.changes_at is not None and time.monotonic() - self.changes_at < CHANGES_EVERY:
            return
        if not self.changes_lock.acquire(blocking=False):
            return
        try:
            self.changes_at = time.monotonic()
            now = datetime.now(timezone.utc)
            try:
                mine = run_changes_now(self.kit, now)
            except Exception as problem:
                line = f"the changes made in Talk could not be read: {problem}"  # stand-in words (picks page)
                if line not in self.changes_said:
                    self.changes_said.add(line)
                    self.say(line)
                return
            read_at = self.settings.get("changes_read_at")   # when the decided start read the changes: what it read is in its choice
            cutoff = parse_utc(read_at) if read_at else parse_utc(self.data["started_at"])
            done = self.data.setdefault("applied_changes", [])
            for row in sorted(mine.values(), key=lambda r: (r["at"], r["id"])):
                try:
                    made = parse_utc(row["at"])
                except (ValueError, TypeError):
                    continue
                if row["id"] in done or (made < cutoff if read_at else made <= cutoff):
                    continue
                done.append(row["id"])   # applied or refused, each row is looked at once
                by = row.get("by") or "a person"
                try:
                    what = self.apply_change(row, now)
                except OvernightError as refused:
                    self.note(f"A change made in Talk by {by} was not applied: {refused}.")  # stand-in words (picks page)
                    continue
                self.note(f"Changed in Talk by {by}: {what}.")  # stand-in words (picks page)
        finally:
            self.changes_lock.release()

    def apply_change(self, row: dict, now: datetime) -> str:
        """Applies one RunChange row to the run's settings and saves run.json; returns what changed, in a plain clause.
        Raises OvernightError with one plain clause when the row fails its checks (nothing is changed then)."""
        with self.data_lock:
            return self._apply_change(row, now)

    def _apply_change(self, row: dict, now: datetime) -> str:
        setting, value = row["setting"], row["value"]
        if setting == "until":
            when = parse_utc(value)
            if when - now > timedelta(hours=MAX_HOURS):
                raise OvernightError(f"{_local_clock(when, now)} is more than {MAX_HOURS} hours away")
            self.settings["until"] = _stamp(when)
            what = (f"it now stops at {_local_clock(when, now)}" if when > now
                    else f"{_local_clock(when, now)} has already passed, so it stops now")
        elif setting == "keep":
            cap = self.settings.get("cap") or {}
            if cap.get("kind") != usage.ROOM:
                raise OvernightError("this run has no usage line to change")
            cap["keep"] = int(value)
            what = f"it now keeps {int(value)}% of each account's usage free"
        elif setting == "helpers":
            number = int(value)
            own = slots.read_settings(self.kit.home)["helpers"] if self.laptop_slots else layout.MAX_HELPERS
            self.settings["helpers"] = min(number, own)
            what = f"it now runs {min(number, own)} helper{'' if min(number, own) == 1 else 's'} at once" + (
                f" (this laptop allows {own})" if number > own else "")
        elif setting == "codex":
            if value == "off":
                self.settings["codex_paused"] = True
                what = "no new Codex helper starts tonight; the ones running finish"
            else:
                if not self.settings.get("codex") and not _codex_ready(self.settings.get("codex_cmd") or "codex", self.environ):
                    raise OvernightError("Codex is not installed and signed in here, so it stays off")
                self.settings["codex"] = True
                self.settings.pop("codex_paused", None)
                what = "Codex helpers may start again"
        else:   # test
            self.settings["test"] = value or None
            what = (f"merges now use `{value}`" if value else
                    "nothing merges from now on: each helper's branch waits for you, by name, in the morning summary")
        self.save()
        if setting == "helpers" and self.takes_next:
            self.record_taking()
        return what

    # -- taking work (takes-next mode only)

    @property
    def takes_next(self) -> bool:
        return bool(self.settings.get("takes_next"))

    def free_slots(self) -> int:
        """How many of the run's helper slots are free now: `helper_limit` minus the helpers running, and none while the
        laptop's load is over its line (switch `laptop_slots`), so the hand-out counts the laptop as full."""
        if self.laptop_slots and slots.over_line(self.kit.home)[0]:
            return 0
        return max(0, self.helper_limit() - len([r for r in _records(self.run) if _is_running(r)]))

    # -- this laptop's limits (switch laptop_slots, kept in the run's settings at its start)

    @property
    def laptop_slots(self) -> bool:
        return bool(self.settings.get("laptop_slots"))

    def helper_limit(self) -> int:
        """Helpers at once: the run's number, and never more than the laptop's own when its owner saved one, read again
        each time (its owner may lower it during the night)."""
        limit = int(self.settings["helpers"])
        if self.laptop_slots and "helpers" in slots.owner_set(self.kit.home):
            limit = min(limit, int(slots.read_settings(self.kit.home)["helpers"]))
        return limit

    def load_over_line(self) -> bool:
        """Whether this laptop's load is over its line now; the log says so once each time it goes over and comes down."""
        if not self.laptop_slots:
            return False
        values = slots.read_settings(self.kit.home)
        over, reading = slots.over_line(self.kit.home, values)
        if over and not self.load_said:
            self.load_said = True
            self.say(slots.over_line_words(reading, values["load_line"]))
        elif not over and self.load_said:
            self.load_said = False
            self.say("this laptop's load is back under its load line, so it takes parts again")  # stand-in words (picks page)
        return over

    def test_slot(self):
        """Takes a full-test-run slot for a merge's test command (`merge.try_merge`'s `test_slot`), waiting no longer than the
        test command itself may take; None when none came free by then. A stop does not end the wait: a helper that finished
        before the stop is still merged at the end, and at a stop the helpers holding slots are stopped, which frees them."""
        return slots.take(self.kit.home, "test", timeout=60 * float(self.settings.get("test_timeout_min", layout.DEFAULT_TEST_TIMEOUT_MIN)),
                          on_wait=lambda: self.say(
                              "a merge waits for a free full-test-run slot: this laptop's full test runs are all going"))  # stand-in words (picks page)

    def taking_due(self) -> bool:
        """Whether a fresh Taking is due: none yet, the free slots changed since the last one, or the last one runs out in
        less than `taking.FOR_SECONDS - taking.EVERY_SECONDS` seconds by the wall clock (so a long merge test or the Mac
        waking from sleep cannot let it pass), unless it already reaches the run's stop time. A failed try waits
        `TAKING_RETRY` seconds. Called with `taking_lock` held."""
        if self.taking_failed is not None and time.monotonic() - self.taking_failed < TAKING_RETRY:  # a failed try is not repeated every second
            return False
        last = self.taking_until
        if last is None or self.free_slots() != self.taking_free:
            return True
        return (last < parse_utc(self.settings["until"])
                and (last - datetime.now(timezone.utc)).total_seconds() < taking.FOR_SECONDS - taking.EVERY_SECONDS)

    def record_taking(self, ended: bool = False, only_if_due: bool = False) -> None:
        """Records that this laptop takes work until the earlier of now plus `taking.FOR_SECONDS` and the run's stop time, with
        the free slots (`free_slots`), or, with `ended`, until now with none free (its turn is over). One at a time, from
        any thread: with `only_if_due` the check is made again inside the lock, so two threads never write the same refresh.
        A failed record is a run-log line, said once for each message, never a stop."""
        with self.taking_lock:
            if self.taking_ended or (only_if_due and not self.taking_due()):
                return
            self.taking_ended = ended   # an ending record is the last: no refresh follows it, even when it could not be written
            now = datetime.now(timezone.utc)
            until = now if ended else min(now + timedelta(seconds=taking.FOR_SECONDS), parse_utc(self.settings["until"]))
            free = 0 if ended else self.free_slots()
            try:
                taking.record(self.kit.copy, _stamp(until), self.helper_limit(), free)
            except Exception as problem:  # TakingError, or anything the gatekeeper call raises: the run goes on
                self.taking_failed = time.monotonic()
                line = f"this laptop's taking of work could not be recorded: {problem}"  # stand-in words (picks page)
                if line not in self.taking_said:   # once for each message, as for the hand-out notes
                    self.taking_said.add(line)
                    self.say(line)
                return
            self.taking_failed = None
            self.taking_until, self.taking_free = until, free

    def refresh_taking(self) -> None:
        """Called every second from the Taking thread of `run_loop` (the first call records it at the start): records a fresh Taking when one is due
        (`taking_due`). A call that finds the lock busy returns (the other thread is writing one), so the round of the main
        thread never waits on a slow gatekeeper; `record_taking` looks again inside the lock."""
        if not self.takes_next or self.taking_ended or self.taking_lock.locked():
            return
        self.record_taking(only_if_due=True)

    # -- helpers

    def claim_number(self) -> int:
        self.run.helpers.mkdir(parents=True, exist_ok=True)
        n = 1
        while True:
            try:
                (self.run.helpers / f"{n:02d}").mkdir()
                return n
            except FileExistsError:
                n += 1

    def read_rights(self) -> dict:
        """Reads the team's Rights in force from the copy again (the starter's when it cannot be read), keeps it and saves it in the run's folder."""
        self.rights = plan.read_rights(self.kit.copy)
        plan.save_rights(self.run.root, self.rights)  # the summary's cards read the record the run read
        return self.rights

    def rights_in_force(self) -> dict:
        """The Rights the run last read; the first call reads them."""
        return self.rights if self.rights is not None else self.read_rights()

    def person_words(self, key: str) -> str:
        """The words of the Rights line `key` in the record the run read (the starter's when it lacks the line)."""
        return prompt.line_words(self.rights_in_force(), key)

    def context(self, record: dict, version: dict | None = None) -> HelperContext:
        return HelperContext(kit=self.kit, run=self.run, n=int(record["n"]), part=dict(record.get("part") or {}),
                             version=version or {}, worktree=Path(record["worktree"]), branch=record["branch"],
                             settings=self.settings, environ=self.environ)

    def skip(self, part: dict, line: str) -> None:
        self.skipped.add(part["id"])
        self.skip_lines[part["id"]] = line
        self.note(f"{part['title']} is skipped tonight: {line}")

    # -- the shared work list (switch `work_list`, takes-next runs only)

    def work_list_on(self) -> bool:
        return self.takes_next and switches.is_on(SWITCH_WORK_LIST, self.kit.copy)

    def signin_for(self, taken: dict | None) -> dict | None:
        """The sign-in entry (`signins.load`'s shape) a part was handed to, when this run can start a helper under it: the
        switch is on, `taken` carries a `signin` of a tool this run starts (claude or codex, and not switched off
        tonight) with a folder. None otherwise, and a sign-in that cannot be used is a run-log line, once."""
        entry = (taken or {}).get("signin")
        if not self.work_list_on() or not isinstance(entry, dict):
            return None
        tool = entry.get("tool")
        if tool not in ("claude", "codex") or not entry.get("folder") or not entry.get("label"):
            line = f"the sign-in the part was handed to ({entry.get('label')}) is not one a helper starts under here"   # stand-in words (picks page)
        elif tool not in self.programs():
            line = f"the sign-in {entry['label']} is for {tool}, which does not start tonight, so its part starts on the usual program"   # stand-in words (picks page)
        else:
            return entry
        if line not in self.handout_said:
            self.handout_said.add(line)
            self.note(line)
        return None

    def signin_reading(self, entry: dict, now: datetime, only_claude: bool) -> dict:
        """The sign-in's room reading for the lines (`signins.read_now`), read at most once in `SIGNIN_READ_EVERY` seconds."""
        key = signins.signin_id(client.copy_name(self.kit.copy) or "", entry["tool"], entry["label"])
        kept = self.signin_read.get(key)
        if kept is None or (now - kept[0]).total_seconds() >= SIGNIN_READ_EVERY:
            kept = (now, signins.read_now(entry, self.kit.copy, self.kit.project, now, only_claude))
            self.signin_read[key] = kept
        return kept[1]

    def keep_signin_lines(self, records: list[dict], now: datetime) -> bool:
        """Switch `signin_lines` (docs/work-list.md "Lines per sign-in"), once a round of a takes-next run: says once that a
        sign-in has no reading (so its lines do not apply), and stops the helpers of a sign-in past its give-back line once
        `GIVE_BACK_GRACE_MINUTES` have passed since the line was first seen crossed (kept in the run's data, so a restart keeps
        it), with reason `near`: the part is then given back by `give_back_part` as for the cap. A reading back below the line
        cancels the wait. "Finishes its step" is that wait: the helper is left running (so it can end on its own: finished,
        given back by itself, or dead, and the usual end paths handle that) until the grace is over. Returns whether a helper
        was ended. Never raises: a sign-in that cannot be read is one with no reading."""
        if not self.takes_next or not signins.lines_on(self.kit.copy):
            return False
        try:
            entries = signins.load(self.kit.home)
            readings_on = signins.readings_on(self.kit.copy)
            only_claude = sum(e["tool"] == "claude" for e in entries) == 1
            copy = client.copy_name(self.kit.copy) or ""
            states: dict[str, str] = {}
            for entry in entries:
                key = signins.signin_id(copy, entry["tool"], entry["label"])
                reading = self.signin_reading(entry, now, only_claude) if readings_on else {"reading": "unknown", "left": None}
                states[key] = signins.line_state(reading, entry)
                if states[key] != "unknown":
                    self.signin_unread.discard(key)
                elif key not in self.signin_unread:
                    line = signins.NO_READING_LINE.format(tool=entry["tool"], label=entry["label"])
                    if self.signin_unread or line in self.data["notes"]:   # said before and the reading came back and went again: said again
                        self.data["notes"].append(line)
                        self.save()
                        self.say(line)
                    else:
                        self.note(line)
                    self.signin_unread.add(key)
            since = self.data.setdefault("give_back_since", {})   # helper number -> when its sign-in was first seen past the line
            ended = False
            for record in [r for r in records if _is_running(r) and (r.get("signin") or {}).get("id") in states]:
                key, n = record["signin"]["id"], str(int(record["n"]))
                if states[key] != "give_back":
                    if states[key] != "unknown" and since.pop(n, None) is not None:
                        self.save()
                    continue
                if n not in since:
                    since[n] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.save()
                    self.note(f"{record['signin'].get('label')} is past its give-back line: its helpers have "   # stand-in words (picks page)
                              f"{GIVE_BACK_GRACE_MINUTES} minutes to finish their step and give their parts back.")   # stand-in words (picks page)
                elif now >= parse_utc(since[n]) + timedelta(minutes=GIVE_BACK_GRACE_MINUTES):
                    self.stop_and_end(record, "near")
                    ended = True
            return ended
        except Exception as problem:   # the lines never stop the night
            line = f"the sign-in lines could not be kept: {problem}"   # stand-in words (picks page)
            if line not in self.handout_said:   # once for each message, not every round
                self.handout_said.add(line)
                self.say(line)
            return False

    def carried_from(self, taken: dict | None) -> dict | None:
        """Where a part carried on starts: `{"giveback", "branch", "tip"}` for the branch it was given back on, when the
        part's `taken["carries"]` names a GiveBack (its row, or its id), that branch is here in the project's repository,
        and the same two checks the merge runs find nothing wrong with it (they read everything on it since the run's own
        start commit, which the new branch keeps as its `start_commit`). None otherwise: the part then starts from the
        run's own commit as any part does, and a branch that was refused is one run-log line."""
        carries = (taken or {}).get("carries")
        if not self.work_list_on() or not carries:
            return None
        try:
            row = carries
            if isinstance(carries, str):
                from gatekeeper.pagedata import PageData
                data = PageData(self.kit.copy)
                try:
                    row = next((g for g in giveback.every(data) if g["id"] == carries), None)
                finally:
                    data.close()
            branch = row.get("branch") if isinstance(row, dict) else None
            if not isinstance(branch, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,200}", branch) or ".." in branch:
                return None
            try:
                tip = workspace.git(self.kit.project, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
            except OvernightError:
                return None   # the branch is not on this laptop: the part starts from the run's own commit
            shallow = self.run.shallow_at_start
            reason, checked = merge.unsafe_check(
                self.kit.project, branch, self.data.get("integration_branch") or "", self.data.get("base_commit"),
                start=workspace.recorded_commit(self.run), expected_token=self.token_expected(),
                shallow_file=str(shallow) if shallow.is_file() else None)
            if reason:
                self.note(f"{branch} was not used to carry the part on: {reason}")   # stand-in words (picks page)
                return None
            return {"giveback": row.get("id"), "branch": branch, "tip": checked}
        except Exception as error:   # a branch that cannot be read or checked is not used; the part still starts
            self.note(f"the branch a part was given back on could not be used ({error}); the part starts from the run's own commit")   # stand-in words (picks page)
            return None

    def note_blob(self, ref: str, part_id: str) -> str | None:
        """The id of the state note's file at `ref` (read in the project's own folder), None when it is not there."""
        try:
            return workspace.git(self.kit.project, "rev-parse", "--verify", "--quiet", f"{ref}:{giveback.note_path(part_id)}")
        except OvernightError:
            return None

    def give_back_part(self, record: dict, reason: str) -> str:
        """The work list's end-of-helper step. Returns the helper's end reason (`reason`, or `given-back`).

        A part that already has a GiveBack since the helper started (the helper gave it back itself with
        `hooks give-back`) is marked in the record (`gave_back`), so it is open again tonight; a helper that gave its
        part back and then finished is ended `given-back` and its branch is not merged (the part is not done).

        A helper that ended unmerged because its run stopped it at the cap (`cap`) or its process died (`error`) and has
        no GiveBack since it started: the part goes back to the open list. A note the helper committed itself on its
        branch (one it wrote after it started: a carried part's earlier note does not count) is recorded as the
        helper's; else the program writes the note from the record (`giveback.program_note`) in the helper's folder,
        commits it on the branch and records it as the program's. Never raises and never stops the night: one note line
        for the give-back, or one saying why there is none."""
        n, part, branch = int(record["n"]), record.get("part") or {}, record.get("branch")
        pid, title = part.get("id"), part.get("title") or ""
        if not pid or not branch or record.get("merge") or not self.work_list_on():
            return reason
        given = GIVE_BACK_REASONS.get(reason)

        def fail(why: str) -> str:
            if given is not None:   # a helper that ended another way had nothing to give back: its read failing is no news
                self.note(f"Helper {n}'s part, {title}, could not be given back: {why}")   # stand-in words (picks page)
            return reason
        try:
            mine = record.get("gave_back")   # this record was ended before: the give-back it made then
            if not isinstance(mine, dict) and record.get("session"):   # else one this helper's own Agent made (it ran the command itself)
                from gatekeeper.pagedata import PageData
                agent = hooks.agent_item_id(client.copy_name(self.kit.copy) or "", record["session"])
                data = PageData(self.kit.copy)
                try:   # by the Agent, not by the time: the gatekeeper's times have one-second steps, and a part given back is started again at once
                    found = [g for g in giveback.every(data) if g["part"] == pid and g["agent"] == agent]
                finally:
                    data.close()
                mine = ({"id": found[-1]["id"], "reason": found[-1]["reason"], "by": found[-1]["by"], "note": found[-1]["note"]}
                        if found else None)
            if isinstance(mine, dict):   # given back already: by the helper itself, or by the program in an earlier end of this record
                record["gave_back"] = mine
                return "given-back" if reason == "finished" else reason
            if given is None:
                return reason
            ok, why = giveback.may_record(self.kit.copy)
            if not ok:
                return fail(why)
            worktree = Path(record["worktree"])
            paths = self.run.helper(n)
            head = workspace.git(self.kit.project, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
            carried = (record.get("carried_from") or {}).get("tip")
            blob = self.note_blob(head, pid)
            own = blob is not None and (not carried or blob != self.note_blob(carried, pid))
            tests = ""
            try:
                lines = [x for x in paths.root.joinpath("tests.txt").read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
                tests = lines[-1].strip()[:giveback.TESTS_MAX] if lines else ""
            except OSError:
                pass
            path = giveback.note_path(pid)
            if own:
                by, commit, agent = "helper", head, None
                if record.get("session"):
                    agent = hooks.agent_item_id(client.copy_name(self.kit.copy) or "", record["session"])
            else:
                if not worktree.is_dir():
                    return fail("its working folder is gone, so no state note could be written")   # stand-in words (picks page)
                text = giveback.program_note(title, pid, given, branch, head, tests, f"helper {n:02d}")
                commit = giveback.write_note(worktree, pid, text, f"{DISPLAY}: state note for {title} (given back, {given})", branch)
                by, agent = "program", None
            gid = giveback.record(self.kit.copy, pid, given, path, branch, commit, tests, by=by, agent=agent)
        except Exception as error:   # GiveBackError, a git failure, a gatekeeper that is down: the night goes on
            return fail(str(error) or type(error).__name__)
        record["gave_back"] = {"id": gid, "reason": given, "by": by, "note": path}
        self.note(f"Helper {n} gave {title} back ({giveback.REASON_WHY[given]}); its state note is {path} on {branch}.")   # stand-in words (picks page)
        return reason

    def report_end(self, record: dict, result: dict | None = None) -> None:
        """The part reports (switch `part_reports`): one `PartReport` for the end of a helper that had a part, written
        after the give-back step, the "done when" check and the merge attempt (`result`: the merge's answer, None when
        none was tried), saved in the helper's record under `report` (`partreport.as_saved`). Never raises and never stops
        the night: a report that cannot be recorded is saved with no id and one note line says why."""
        try:
            if not switches.is_on(partreport.SWITCH, self.kit.copy) or isinstance(record.get("report"), dict):
                return
            n, part, branch = int(record["n"]), record.get("part") or {}, record.get("branch")
            if not part.get("id") or not branch:
                return
            saved = self.part_report(record, result, n, part, branch)
            if saved is not None:
                record["report"] = saved
                write_json(self.run.helper(n).record, record)
        except Exception as error:
            self.note(f"A report on a helper's part could not be made: {str(error) or type(error).__name__}")   # stand-in words (picks page)

    def blob_at(self, ref: str, path: str) -> str | None:
        try:
            return workspace.git(self.kit.project, "rev-parse", "--verify", "--quiet", f"{ref}:{path}")
        except OvernightError:
            return None

    def part_report(self, record: dict, result: dict | None, n: int, part: dict, branch: str) -> dict | None:
        from gatekeeper.pagedata import PageData
        pid, title = part["id"], part.get("title") or ""
        name = client.copy_name(self.kit.copy) or ""
        gave = record.get("gave_back") if isinstance(record.get("gave_back"), dict) else None
        reason = record.get("end_reason") or ""
        failed_words = {   # stand-in words (picks page)
            "stopped": "the run stopped it before it finished",   # stand-in words (picks page)
            "cap": "the run stopped it at its usage cap",   # stand-in words (picks page)
            "usage-line": "the run stopped it at the usage line of its account",   # stand-in words (picks page)
            "near": "it stopped when its sign-in passed its give-back line, and its part was given back",   # stand-in words (picks page)
            "error": "its process ended without finishing",   # stand-in words (picks page)
            "needs-person": "it stopped to ask a person",   # stand-in words (picks page)
            "checklist-failed": "it finished, but its “done when” list was not all met",   # stand-in words (picks page)
            "checks-failed": "it finished, but the run's own check of its work failed, so the part was given back and its branch was not merged"   # stand-in words (picks page)
                             + (f" ({(record.get('given_back') or {}).get('line')})" if (record.get("given_back") or {}).get("line") else ""),   # stand-in words (picks page)
            "max-turns": "it ran out of turns before it finished",   # stand-in words (picks page)
            "stop-time": "the run stopped it at the stop time",   # stand-in words (picks page)
            "dropped": "its part left the plan, so the run stopped it",   # stand-in words (picks page)
            "claim-missing": "it did not take its part, so the run stopped it"}   # stand-in words (picks page)
        if gave:
            end, why = "given-back", giveback.REASON_WHY.get(gave.get("reason"), "")
        elif reason == "finished" and record.get("merge"):
            end, why = "done", "finished and merged"   # stand-in words (picks page)
        elif reason == "finished" and not (result and not result.get("merged") and result.get("reason") != merge.NO_TEST):
            end, why = "done", "finished; " + merge.NO_TEST + ", so the work waits on its branch"   # stand-in words (picks page)
        elif reason == "finished":
            end, why = "failed", f"it finished, but its branch was not merged: {result.get('reason')}"   # stand-in words (picks page)
        else:
            end, why = "failed", failed_words.get(reason, f"it ended as {reason or 'unknown'}")
        found = None
        if gave:   # one report for one end: the one already made for this record's own give-back (the helper's own `hooks give-back` makes one) is the one saved, never one found by part, branch or time
            try:
                data = PageData(self.kit.copy)
                try:
                    found = partreport.for_giveback(data, gave.get("id"))
                finally:
                    data.close()
            except Exception:
                found = None   # not readable now: record tries on its own
        if found is not None:
            return partreport.as_saved(found)
        head = workspace.git(self.kit.project, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
        start = record.get("start_commit")
        tests = ""
        try:
            lines = [x for x in self.run.helper(n).root.joinpath("tests.txt").read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
            tests = lines[-1].strip()[:giveback.TESTS_MAX] if lines else ""
        except OSError:
            pass
        text, by, note = None, "program", ""
        if gave:
            note = giveback.note_path(pid)
            text = partreport.read_on_branch(self.kit.project, branch, note)
            by = gave.get("by") if gave.get("by") in partreport.BYS and text else "program"
            if not text:
                note = ""
        else:
            path = partreport.report_path(pid)
            blob = self.blob_at(head, path)
            carried = (record.get("carried_from") or {}).get("tip")
            if blob is not None and blob != (self.blob_at(start, path) if start else None) and (not carried or blob != self.blob_at(carried, path)):
                text = partreport.read_on_branch(self.kit.project, branch, path)
                if text:
                    by, note = "helper", path
        if not text:
            subjects = []
            if start:
                try:
                    subjects = workspace.git(self.kit.project, "log", "-20", "--format=%s", f"{start}..refs/heads/{branch}").splitlines()
                except OvernightError:
                    pass
            text = partreport.program_report(title, pid, end, why, branch, head, tests, f"helper {n:02d}", subjects)
        agent = hooks.agent_item_id(name, record["session"]) if record.get("session") else None
        if agent is not None and not partreport.agent_in_plan(self.kit.copy, agent):
            agent = None   # the helper died before its SessionStart: no Agent of its own in the plan, so the program's report is the talk box's
        rid, error = None, ""
        try:
            rid = partreport.record(self.kit.copy, pid, end, text, branch, head, tests, by=by, agent=agent,
                                    giveback_id=gave.get("id") if gave else None, title=title, note=note)
        except Exception as problem:
            error = str(problem) or type(problem).__name__
        if error:
            self.note(f"Helper {n}'s report on {title} was not recorded: {error}")   # stand-in words (picks page)
        return partreport.as_saved({"id": rid, "at": utc_now(), "end": end, "by": by, "title": title, "branch": branch, "commit": head,
                                    "tests": giveback.clean_tests(tests), "text": partreport.clean_text(text, copy=self.kit.copy),
                                    "note": note, "part": pid})

    def start_helper(self, the_plan: dict, part: dict, program: str, taken: dict | None = None) -> dict | None:
        """The same steps for the loop and for `start_one`: a worktree, the hooks, the helper. Returns the
        helper's record, None when the part was skipped before a helper existed. `taken` is `takenext.next_for`'s answer
        when the run took the part itself: its hand-off's brief goes into the helper's prompt and the part is kept in
        `took`."""
        signin = self.signin_for(taken)   # the work list: the sign-in a part was handed to, and the branch it was given back on
        if signin:
            program = signin["tool"]
        carried = self.carried_from(taken)
        n = self.claim_number()
        folder = self.run.helper(n).root
        try:
            made = workspace.make_helper_worktree(self.kit, self.run, self.data["id"],
                                                  self.data["integration_branch"], n, part,
                                                  from_commit=carried["tip"] if carried else None)
        except OvernightError as error:
            folder.rmdir()
            self.skip(part, str(error))
            return None
        worktree = made["worktree"]
        ok, line = workspace.ensure_hooks(self.kit, worktree, program)
        if not ok:
            folder.rmdir()
            workspace.remove_worktree(self.kit, worktree)
            self.skip(part, line)
            return None
        start_commit = made.get("start_commit")
        version = (the_plan["versions"] or [{}])[0]
        if self.takes_next and part["id"] not in (self.settings.get("done_when") or {}):
            # no part was picked at the start: the accepted list is read now, and kept where the end check reads it
            items = donewhen.accepted_items(self.kit.home, part["id"])
            if items:
                self.settings.setdefault("done_when", {})[part["id"]] = items
                self.save()
        rights = self.read_rights()  # read again at each start: a helper hears the record in force now
        slot_words = {}
        if self.laptop_slots:
            slots.ensure_slot_files(self.kit.home)
            values = slots.read_settings(self.kit.home)
            slot_words = {kind: slots.slot_command(self.kit.home, kind) for kind in slots.KINDS}
            slot_words.update({f"{kind}_count": values[key] for kind, key in slots.KINDS.items()})
        ctx = HelperContext(
            kit=self.kit, run=self.run, n=n,
            part={"id": part["id"], "title": part["title"], "note": part.get("note", ""),
                  "done_when": (self.settings.get("done_when") or {}).get(part["id"], []), "rights": rights,
                  "brief": (taken or {}).get("brief") or "", "checks": bool(self.settings.get("checks")),
                  "slots": slot_words},
            version={"id": version.get("id"), "sentence": version.get("sentence"), "signer": version.get("signer")},
            worktree=worktree, branch=made["branch"], settings=self.settings,
            environ={**self.environ, **signins.environ_for(signin)} if signin else self.environ,
            signin=signin)
        digest = self.hooks_digest(worktree) if program == "codex" else None
        git_digest = self.git_file_digest(worktree) if program == "codex" else None
        record = (codex if program == "codex" else claude).start(ctx)
        if ctx.part["done_when"]:  # the list this helper was given stays in its own record: the end check reads it there
            record = self.add_to_record(n, record, given_done_when=list(ctx.part["done_when"]))
        if start_commit:  # where its branch started: the safety checks start there, not at a branch it can move
            record = self.add_to_record(n, record, start_commit=start_commit)
        if signin:   # the label and id only: never the folder
            record = self.add_to_record(n, record, signin={"id": signins.signin_id(client.copy_name(self.kit.copy) or "", signin["tool"], signin["label"]),
                                                           "label": signin["label"]})
        if carried:
            record = self.add_to_record(n, record, carried_from={"giveback": carried["giveback"], "branch": carried["branch"],
                                                                 "tip": carried["tip"]})
        if digest and not record.get("end_reason"):
            record = self.add_to_record(n, record, hooks_json_sha256=digest, git_file_sha256=git_digest)
        if record.get("end_reason") and record.get("pid"):  # it did start: the run's stop ended it while the Start was still adding to its record
            log(self.run, f"helper {n:02d} ({part['title']}): started {program}, process {record['pid']}, then stopped: {record['end_reason']}")
        elif record.get("end_reason"):
            line = record.get("claim_line") or record["end_reason"]
            log(self.run, f"helper {n:02d} ({part['title']}): not started: {line}")
            ok, text = workspace.remove_worktree(self.kit, worktree)
            log(self.run, text)
            self.skip_lines[part["id"]] = line
            if program == "codex" and not record.get("pid") and "claim command" not in line:
                return self.codex_hooks_failed(the_plan, part, record, line)
        else:
            log(self.run, f"helper {n:02d} ({part['title']}): started {program}, process {record['pid']}")
        if taken is not None and record.get("pid"):
            self.data.setdefault("took", []).append({"id": part["id"], "title": part["title"], "handout": taken["handout"],
                                                     "why": taken["why"], "by": taken["by"]})
            self.save()
        return record

    def add_to_record(self, n: int, record: dict, **fields) -> dict:
        """Adds fields to the helper's record as it is on disk now, not as the Start holds it: the checker thread or
        `finish` may have ended the helper since `claude.start` wrote it, and writing the Start's own copy back would
        make an ended helper run again. Returns the record written."""
        path = self.run.helper(n).record
        merged = dict(read_json(path) or record)
        merged.update(fields)
        write_json(path, merged)
        return merged

    def codex_hooks_failed(self, the_plan: dict, part: dict, record: dict, line: str) -> dict | None:
        """The hooks check refused a Codex helper: Codex is off for the rest of the night and the part is not
        lost. It starts with Claude when Claude may start; else it waits in `not_started` with the reason."""
        why = line.removeprefix("did not start: ")
        self.no_codex = True
        self.skipped.discard(part["id"])
        self.skip_lines.pop(part["id"], None)
        record["hooks_check_failed"] = True
        write_json(self.run.helper(int(record["n"])).record, record)
        self.note(f"Codex helpers are off for the rest of the night: {why}")
        if "claude" in self.programs():
            log(self.run, f"{part['title']} starts with Claude instead")
            return self.start_helper(the_plan, part, "claude")
        self.no_program_line = f"Codex's hooks check failed ({why}) and no Claude helper can start"
        return None

    def stop_group_of(self, record: dict) -> None:
        pid = record.get("pid")
        if not isinstance(pid, int):
            return
        matched = procs.stop_group(pid, STAMP)
        end = time.monotonic() + GROUP_WAIT
        while time.monotonic() < end and procs.any_left(pid):
            time.sleep(0.1)
        if procs.any_left(pid):
            if not matched:  # the leader's command line was not the stamp wrapper's: the id may be another program's
                self.say(f"helper {int(record['n']):02d}: process group {pid} was left running: its leader is "
                              "gone or is not this helper's wrapper, so it was not signalled")
                return
            try:
                oscompat.kill_group(pid, procs.KILL)
            except (ProcessLookupError, PermissionError):
                pass
            end = time.monotonic() + GROUP_KILL_WAIT
            while time.monotonic() < end and procs.any_left(pid):
                time.sleep(0.1)

    def group_names_helper(self, record: dict) -> bool:
        """True when some live process in the helper's group has a command line that names the helper's own
        folder or worktree: the proof the group is the helper's and not another program's after an id was reused."""
        pid = record.get("pid")
        needles = set()
        for path in (self.run.helper(int(record["n"])).root, Path(record.get("worktree") or "")):
            if str(path) not in ("", "."):
                needles.add(str(path))
                needles.add(str(path.resolve()))
        out = subprocess.run(["ps", "-axww", "-o", "pgid=,stat=,command="], capture_output=True, text=True).stdout
        for line in out.splitlines():
            parts = line.split(None, 2)
            if len(parts) == 3 and parts[0] == str(pid) and not parts[1].startswith("Z") \
                    and any(needle in parts[2] for needle in needles):
                return True
        return False

    def stop_leftovers(self, record: dict) -> None:
        """Stops what a helper left in its process group when it ended (a server it started). Only when the
        group still has members, the leader (when alive) is the stamp wrapper, the laptop has not restarted
        since the run started (an id could be another program's after a restart) and some live member's command
        line names the helper's own folder or worktree. Anything else is left alone and the log says so."""
        pid = record.get("pid")
        if not isinstance(pid, int) or pid <= 1 or pid == os.getpid() or not procs.any_left(pid):
            return
        n = int(record["n"])
        leader = procs.command_of(pid)
        if leader and STAMP not in leader:
            return
        before, now = self.data.get("boot_at_start"), power.boot_time()
        if not isinstance(before, (int, float)) or now is None or abs(now - before) > power.BOOT_TOLERANCE:
            self.say(f"helper {n:02d}: process group {pid} was left running: the laptop restarted since the "
                          "run started (or the boot time is unknown), so it may not be this helper's")
            return
        if not self.group_names_helper(record):
            self.say(f"helper {n:02d}: process group {pid} was left running: no process in it names this "
                          "helper's folder, so it was not signalled")
            return
        self.say(f"helper {n:02d}: left processes running in its group {pid}; stopping them")
        for sig, wait in ((signal.SIGTERM, TERM_WAIT), (signal.SIGKILL, KILL_WAIT)):
            try:
                oscompat.kill_group(pid, sig)
            except (ProcessLookupError, PermissionError):
                return
            end = time.monotonic() + wait
            while time.monotonic() < end and procs.any_left(pid):
                time.sleep(0.1)
            if not procs.any_left(pid):
                return

    @staticmethod
    def hooks_digest(worktree: Path) -> str | None:
        try:
            return hashlib.sha256((Path(worktree) / hooks.CODEX_SETTINGS).read_bytes()).hexdigest()
        except OSError:
            return None

    @staticmethod
    def git_file_digest(worktree: Path) -> str | None:
        """The hash of the worktree's `.git` file (a pointer to its git folder): a helper could point it at a
        folder of its own, and the launcher would then be read from another kit file."""
        try:
            return hashlib.sha256((Path(worktree) / ".git").read_bytes()).hexdigest()
        except OSError:
            return None

    def hook_tampered(self, record: dict) -> bool:
        """True for a Codex helper whose worktree's `.relate-hook` (when it has one) is no longer the launcher's
        own text, or whose `.codex/hooks.json` or `.git` file no longer matches the hash saved at its start.
        Codex runs hooks outside its sandbox, so a launcher the helper wrote would run at the next hook event."""
        if record.get("program") != "codex":
            return False
        worktree = Path(record["worktree"])
        launcher = worktree / LAUNCHER_PATH
        if launcher.exists() or launcher.is_symlink():
            try:
                if launcher.is_symlink() or launcher.read_bytes() != LAUNCHER.encode("utf-8"):
                    return True
            except OSError:
                return True
        saved = record.get("hooks_json_sha256")
        if saved and self.hooks_digest(worktree) != saved:
            return True
        saved_git = record.get("git_file_sha256")
        return bool(saved_git) and self.git_file_digest(worktree) != saved_git

    def tampered_card(self, record: dict) -> None:
        n, part = int(record["n"]), record.get("part") or {}
        text = f"Helper {n} changed the hook launcher in its folder, so it was stopped; its branch is not merged."
        self.say(f"helper {n:02d} ({part.get('title', '')}): {text}")
        cards.save(self.run, [cards._card(part, n, text, "`.relate-hook`, `.codex/hooks.json` or `.git` in the helper's "
                                          f"folder changed: {record.get('worktree')}", cards.NOT_ALLOWED,
                                          "refused-call", None)])

    def stop_tampered(self, record: dict) -> None:
        """Stops a Codex helper that changed the hook launcher in its folder: ended "stopped", a card, no merge."""
        self.tampered_card(record)
        self.stop_group_of(record)
        self.end_helper(record, "stopped")

    def check_refs(self) -> None:
        """Compares the repo's refs with `refs_at_start`: each ref outside the run's branches that moved, appeared
        or went is a card and is saved in run.json as `ref_changes` (for the summary)."""
        before = self.data.get("refs_at_start")
        if not isinstance(before, dict):
            return
        now = refs_of(self.kit.project, self.data["id"])
        changes = []
        for ref in sorted(set(before) | set(now)):
            was, is_now = before.get(ref), now.get(ref)
            if was == is_now:
                continue
            old = f"it was {was[:10]}" if was else "it did not exist"
            new = is_now[:10] if is_now else "gone"
            text = (f"{ref} moved during the night ({old}, now {new}): a helper or something else on this "
                    "laptop moved it. Check it.")
            changes.append({"ref": ref, "was": was, "now": is_now, "text": text})
            cards.save(self.run, [cards._card({"id": "", "title": "the whole run"}, 0, text, text,
                                              cards.NOT_ALLOWED, "refused-call", None)])
            self.say(text)
        if changes != self.data.get("ref_changes", []):
            self.data["ref_changes"] = changes
            self.save()

    def end_helper(self, record: dict, reason: str, leftovers: bool = True, ended_at: str | None = None) -> dict:
        """Records the end of a helper whose processes are gone: reason, cards, work in progress, merge.
        `ended_at` is the time it really ended when that is known and is not now (a run that died)."""
        n = int(record["n"])
        paths = self.run.helper(n)
        part = record.get("part") or {}
        done = read_json(paths.exit) or {}
        ended_before = bool(record.get("ended_at")) or bool(record.get("resumed_at"))  # a helper sent back keeps its first commit
        if leftovers:
            self.stop_leftovers(record)
        record["end_reason"] = reason
        record["ended_at"] = ended_at or utc_now()
        record["exit_code"] = done.get("code")
        try:
            found = (cards.from_codex if record.get("program") == "codex" else cards.from_claude)(
                paths.stream, part, n, self.rights_in_force())
            new = cards.save(self.run, found)
            if new:
                self.say(f"helper {n:02d}: {len(new)} card{'' if len(new) == 1 else 's'} for a person")
        except Exception as error:  # cards are a help; a stream that cannot be read must not stop the night
            self.say(f"helper {n:02d}: cards could not be made: {error}")
        worktree = Path(record["worktree"])
        held: list[str] = []
        failed: list[str] = []
        keyed: list[str] = []
        record["wip_commit"] = (merge.commit_wip(
            worktree, f"{DISPLAY}: {part.get('title', '')} (helper {n}, {reason})", held,
            failed, keyed) if worktree.is_dir() else None) or (record.get("wip_commit") if ended_before else None)  # an end done twice keeps the first one's commit
        if failed:
            self.say(f"helper {n:02d}: its work could not be committed: {failed[0]}")
            self.note(f"Helper {n}'s work could not be committed ({failed[0]}); it stays uncommitted in its folder, "
                      f"{worktree}.")
        if held:
            names = ", ".join(sorted(set(held)))
            self.say(f"helper {n:02d}: files holding the Claude token were not committed: {names}")
            cards.save(self.run, [cards._card(
                part, n, f"Helper {n} wrote the Claude token into {names}; they were not committed. Delete them.",
                f"files left uncommitted in {worktree}: {names}", self.person_words("signin"), "refused-call", None)])
        if keyed:
            names = ", ".join(sorted(set(keyed)))
            self.say(f"helper {n:02d}: files holding a private key of the kit were not committed: {names}")
            cards.save(self.run, [cards._card(
                part, n, f"Helper {n} wrote a private key of the kit into {names}; they were not committed. Delete them.",
                f"files left uncommitted in {worktree}: {names}", self.person_words("signin"), "refused-call", None)])
        if reason == "finished" and self.hook_tampered(record):
            reason = record["end_reason"] = "stopped"
            self.tampered_card(record)
        reason = record["end_reason"] = self.give_back_part(record, reason)   # the work list: a part the cap or a dead process stopped goes back to open, with its note
        reason = self.check_done_when(record, reason)
        write_json(paths.record, record)
        self.say(f"helper {n:02d} ({part.get('title', '')}): ended, {reason}")
        result = None
        if reason == "finished":
            more = checks.more_for(self, record) if self.settings.get("checks") else None
            result = merge.try_merge(Path(self.data["integration_worktree"]), record["branch"], self.settings.get("test"),
                                     self.settings.get("test_timeout_min", layout.DEFAULT_TEST_TIMEOUT_MIN), paths.root / "tests.txt",
                                     start=self.start_of(record), expected_token=self.token_expected(),
                                     poll=self.stop_check, copy=self.kit.copy,
                                     test_slot=self.test_slot if self.laptop_slots else None, more_checks=more)
            at = utc_now()
            append_jsonl(self.run.merges, {"n": n, "branch": record["branch"], "merged": result["merged"],
                                           "commit": result["commit"], "tests_passed": result["tests_passed"],
                                           "reason": result["reason"], "at": at})
            if result.get("card_question"):  # a branch the merge refused that a person must see
                cards.save(self.run, [cards._card(part, n, result["card_question"], result.get("reason") or "",
                                                  (self.person_words(result["card_line"]) if result.get("card_line")
                                                   else result.get("card_why") or cards.NOT_ALLOWED), "refused-call", None)])
            if result["merged"]:
                record["merge"] = {"commit": result["commit"], "at": at, "tests_passed": result["tests_passed"]}
            elif (on_disk := (read_json(paths.record) or {}).get("merge")):  # read, then update: a person's merge on disk stays
                record["merge"] = on_disk
            write_json(paths.record, record)
            self.say(f"helper {n:02d}: " + ("merged" if result["merged"] else "not merged") + f": {result['reason']}")
            if more is not None and checks.after_merge(self, record, result, more):
                return record  # sent back to the same helper: it is running again
            if result["merged"] and worktree.is_dir():
                removed, text = workspace.remove_worktree(self.kit, worktree)
                self.say(text)
        self.report_end(record, result)   # the part reports: one report for this end, when the switch is on
        if not record.get("merge") and record.get("branch"):
            self.check_unsafe(record, part, worktree)
        return record

    def start_of(self, record: dict) -> str | None:
        """Where the helper's branch started: the commit it was made from (`start_commit` in its record), else
        the run's `base_commit` (a record made before it was saved). Both were saved by the run."""
        return record.get("start_commit") or self.data.get("base_commit")

    def token_expected(self) -> bool:
        """Whether this run's Claude helpers use the stored token (so a token that cannot be read is a check
        that cannot be made)."""
        return merge.token_expected(self.settings)

    def check_unsafe(self, record: dict, part: dict, worktree: Path) -> None:
        """For a branch that stays unmerged: the two checks the merge runs (the hooks' own files, the stored
        token in its history, both from where the branch started, never from a branch a helper can move), once, in the project's own folder (never the helper's: a helper controls its own
        folder, and with its `.git` link gone every git call there fails), saved in the record as `unsafe`
        ({"reason": text or None, "tip": the commit id the branch pointed at, which both checks read}), so the summary never offers a `git merge` line for a branch that holds
        either. A hit also saves the card a refused merge would. A check that cannot be made (a git command
        failed, the history read took more than a few minutes, the branch or its start is not found) is saved
        as {"reason": None, "checked": false, "why": words}, and the summary says the branch was not checked."""
        n = int(record["n"])
        branch = record.get("branch")
        try:
            shallow = self.run.shallow_at_start
            reason, tip = merge.unsafe_check(self.kit.project, branch, self.data.get("integration_branch") or "",
                                             self.data.get("base_commit"), start=record.get("start_commit"),
                                             expected_token=self.token_expected(),
                                             shallow_file=str(shallow) if shallow.is_file() else None)
        except Exception as error:  # a check that cannot run must not stop the night
            why = str(error) if isinstance(error, merge.CouldNotCheck) else "the check itself failed"
            self.say(f"helper {n:02d}: its branch could not be checked for safety: {why}")
            record["unsafe"] = {"reason": None, "checked": False, "why": why}
            write_json(self.run.helper(n).record, record)
            return
        record["unsafe"] = {"reason": reason, "tip": tip}  # the commit that was checked: the summary offers a merge only while the branch still points at it
        write_json(self.run.helper(n).record, record)
        if reason:
            self.say(f"helper {n:02d}: its branch is not safe to merge: {reason}")
            hooks = reason.startswith(merge.HOOKS_REASON)
            question = (f"{branch} changes {reason[len(merge.HOOKS_REASON):]}; may that stay out of the merge?" if hooks
                        else f"{branch} holds a private key of the kit in its history; it is not merged. Who removes it?"
                        if reason == merge.KEYS_REASON
                        else f"{branch} holds the stored Claude token in its history; it is not merged. Who removes it?")
            cards.save(self.run, [cards._card(part, n, question, reason, merge.NOT_A_HELPER_CALL if hooks
                                              else self.person_words("signin"), "refused-call", None)])

    def last_message(self, record: dict) -> str:
        """The text of the helper's last message ("" when it left none)."""
        paths = self.run.helper(int(record["n"]))
        if record.get("program") == "codex":
            return codex.last_message(paths)
        text = ""
        for _, line in procs.read_stamped(paths.stream):
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("type") == "result":
                text = str(item.get("result") or "")
        return text

    def given_items(self, record: dict) -> list:
        """The 'done when' list the helper was given: the one in its own record (a Start from the Agents screen runs in
        another process, and the runner's own copy of run.json never holds what that one saved), else the run's."""
        given = record.get("given_done_when")
        if isinstance(given, list) and given:
            return given
        return (self.settings.get("done_when") or {}).get((record.get("part") or {}).get("id")) or []

    def check_done_when(self, record: dict, reason: str) -> str:
        """The part's checklist for a helper that ended on its own: saves the helper's draft when the part
        has no accepted list, and when it has one and the helper finished, stores the verdict in the record
        as `done_when`. Returns the end reason: "checklist-failed" when an item did not pass, else `reason`."""
        if reason not in ("finished", "needs-person"):
            return reason
        part = record.get("part") or {}
        n = int(record["n"])
        try:
            items = self.given_items(record)
            text = self.last_message(record)
            if not items:
                found = donewhen.draft_lines(text)
                if found and donewhen.save_draft(self.kit.home, part, found):
                    record["drafted_done_when"] = True
                    self.say(f"helper {n:02d} ({part.get('title', '')}): drafted a 'done when' list of {len(found)}")
                return reason
            if reason != "finished":
                return reason
            result = donewhen.verdict(items, donewhen.report_lines(text, len(items)))
        except Exception as error:  # a message that cannot be read must not stop the night
            self.say(f"helper {n:02d}: the 'done when' lines could not be read: {error}")
            items = self.given_items(record)
            if items and reason == "finished":  # a verdict that cannot be read is not a pass
                record["done_when"] = {"all_passed": False, "items": [
                    {"k": k, "item": item, "passed": None, "proof": ""} for k, item in enumerate(items, 1)]}
                record["end_reason"] = "checklist-failed"
                self.skipped.add(part.get("id"))
                return "checklist-failed"
            return reason
        record["done_when"] = result
        if result["all_passed"]:
            self.say(f"helper {n:02d} ({part.get('title', '')}): all {len(items)} 'done when' items passed")
            return reason
        record["end_reason"] = "checklist-failed"
        failed = [f"{r['k']} ({r['item']})" + ("" if r["passed"] is False else " not reported") for r in result["items"]
                  if r["passed"] is not True]
        self.say(f"helper {n:02d} ({part.get('title', '')}): 'done when' items failed: " + "; ".join(failed))
        self.skipped.add(part.get("id"))
        return "checklist-failed"

    def natural_end(self, record: dict) -> str | None:
        paths = self.run.helper(int(record["n"]))
        return (codex if record.get("program") == "codex" else claude).end_reason(paths)

    def stop_and_end(self, record: dict, reason: str) -> None:
        """Ends a running helper: its own reason when it had already ended, else it is stopped by its
        group and ends with `reason`."""
        n = int(record["n"])
        stopped = n in self.stopped_early  # read first: the checker thread sets it before it signals the group
        natural = self.natural_end(record)
        done = read_json(self.run.helper(n).exit) or {}
        ended_at = self.stopped_early.get(n)
        if stopped or done.get("by_wrapper"):
            natural = None  # the run (or the wrapper, at the stop time) stopped it: that is not the helper's own end
            ended_at = ended_at or done.get("at")
        if natural is not None:  # it ended on its own: its own reason and time, then the end of any finished helper
            self.end_helper(record, natural, ended_at=done.get("at") if isinstance(done.get("at"), str) else None)
            return
        self.stop_group_of(record)
        if stopped or ended_at is not None:  # the checker's stop may still have been under way: the wrapper's note has the true time
            at = (read_json(self.run.helper(n).exit) or {}).get("at")
            if isinstance(at, str):
                ended_at = at
        self.end_helper(record, reason, ended_at=ended_at)

    def look_for_stop(self) -> None:
        """Looks at the stop request, the stop time and the cap; when one has come the run's stop reason is set.
        Once a stop reason is set (here, or by the signal handler) the stopping mark is written, so a Start from
        the Agents screen is refused from that moment, not only when `finish` runs."""
        if self.stop_reason is None:
            now = datetime.now(timezone.utc)
            if self.run.stop_request.is_file():
                self.set_stop_reason("stopped")
            elif now >= parse_utc(self.settings["until"]):
                self.set_stop_reason("stop-time")
            elif self.usage_check(_records(self.run), now)["over"]:
                self.set_stop_reason("cap", self.cap_cause())
        reason = self.stop_reason
        if reason is not None:
            try:
                self.mark_stopping(reason)
            except Exception as problem:  # the mark must never keep the checker from stopping the helpers; the next check tries it again
                self.say_mark_problem(problem)

    def cap_cause(self) -> str:
        return "usage-line" if (self.settings.get("cap") or {}).get("kind") == usage.ROOM else "usage-cap"

    def say_mark_problem(self, problem: Exception) -> None:
        """Logs that the stopping mark could not be written, once per kind of problem: the checker thread and
        `finish` both come here."""
        kind = getattr(problem, "errno", None) or type(problem).__name__  # not the text: it holds each thread's own temporary file name
        with self.reason_lock:
            if self.mark_problem == kind:
                return
            self.mark_problem = kind
        self.say(f"the stopping mark could not be written: {problem}")

    def set_stop_reason(self, reason: str, cause: str | None = None) -> str:
        """The one place the run's stop reason is set: the first reason stays (the checker thread, the signal
        handler, the tick and `finish` all come here). Returns the reason that stands."""
        with self.reason_lock:
            if self.stop_reason is None:
                self.stop_reason = reason
                if cause:
                    self.cause = cause
            return self.stop_reason

    def mark_stopping(self, reason: str) -> None:
        """Writes the stopping mark, once, without waiting on any lock: another process (a Start, the Agents
        screen's Merge click) can hold the run's lock for minutes, and the mark must exist from the moment a stop
        is noticed. The mark is made whole in a temporary file and linked into place, which fails when it exists,
        so a reader never sees half of it and the first reason stays. On a disk that cannot make hard links
        (exFAT, some network shares) the mark is created with `O_CREAT | O_EXCL`, which also fails when it exists.
        A Start that passed its check before the mark holds `run_lock` until its helper is written; `finish` waits
        for that lock and ends the helper (a Start never begins after the mark: it is refused)."""
        mark = self.run.stopping
        if mark.exists():
            return
        temp = mark.with_name(f"{mark.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            temp.write_text(reason + "\n", encoding="utf-8")
            try:
                os.link(temp, mark)
            except FileExistsError:
                pass
            except OSError:  # no hard links here: the same "only the first makes it" with an exclusive create
                try:
                    handle = os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                except FileExistsError:
                    return
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    out.write(reason + "\n")
        finally:
            temp.unlink(missing_ok=True)

    def stop_running_helpers(self) -> None:
        """Stops the process group of every running helper that has no exit note, and records for each the time
        it really stopped (the wrapper's exit note when it is written, else now) in `stopped_early`, which
        `stop_and_end` uses later. A helper whose own exit note is already written had ended before and is left to
        end with its own reason. Safe on any thread; listed again on every call, so a helper whose group is not
        seen gone (the stop raised, or `ps` was too slow) is tried again by the next call, up to `STOP_TRIES`
        times from the checker thread (`finish` goes on after that), and a helper that appeared after an earlier
        call is stopped by the next one. `stopped_early[n]` is set before the stop, so `watch` never ends a helper
        with its own reason for a stop the run made."""
        for record in [r for r in _records(self.run) if _is_running(r) and int(r["n"]) not in self.stop_done]:
            n = int(record["n"])
            if self.run.helper(n).exit.is_file() and n not in self.stopped_early:  # it ended on its own before the stop
                continue
            if self.stop_tries.get(n, 0) >= STOP_TRIES:
                continue
            self.stop_tries[n] = self.stop_tries.get(n, 0) + 1
            if n not in self.stopped_early:
                self.stopped_early[n] = utc_now()
                stopped_now = True
            else:
                stopped_now = False
            try:
                self.stop_group_of(record)
            finally:
                if stopped_now:  # after the stop, and a log that cannot be written never keeps a helper from being stopped
                    try:
                        log(self.run, f"helper {n:02d}: stopped now, the run is stopping ({self.stop_reason})")
                    except Exception:
                        pass
            at = (read_json(self.run.helper(n).exit) or {}).get("at")
            if isinstance(at, str):
                self.stopped_early[n] = at
            pid = record.get("pid")
            if not isinstance(pid, int) or not procs.any_left(pid):
                self.stop_done.add(n)

    def stop_check(self) -> None:
        """The stop request, the stop time and the cap are looked at here, about once a second: on the checker
        thread (`run_loop`), which works whatever the main thread is doing, and in the loop that waits for a
        merge's test command. When one has come the run's stop reason is set, the stopping mark is written, and
        the running helpers' groups are stopped at once (they are ended, with the run's reason, by `finish`).
        One check at a time: a call that finds another running returns. The tests themselves go on within their
        own time limit."""
        if time.monotonic() - self.last_check < 1.0 and self.stop_reason is None:
            return
        if not self.check_guard.acquire(blocking=False):
            return
        try:
            self.last_check = time.monotonic()
            self.look_for_stop()
            if self.stop_reason is None:
                return
            self.stop_running_helpers()
        finally:
            self.check_guard.release()

    # -- the tick

    def watch(self, records: list[dict]) -> None:
        for record in [r for r in records if _is_running(r)]:
            if self.stop_reason is not None:  # a merge's tests ran so long that the run's stop came meanwhile
                return
            n, part = int(record["n"]), record.get("part") or {}
            if n in self.stopped_early:  # the run's stop has this one: `finish` ends it with the run's reason
                continue
            if record.get("program") == "codex" and self.hook_tampered(record):
                self.stop_tampered(record)
                continue
            if record.get("program") == "codex" and n not in self.claim_ok:
                seen, line = codex.claim_seen(self.context(record), record)
                if seen is True:
                    self.claim_ok.add(n)
                elif seen is False:
                    if n in self.stopped_early or self.stop_reason is not None:
                        return
                    self.say(f"helper {n:02d} ({part.get('title', '')}): {line}")
                    self.stop_group_of(record)
                    self.end_helper(record, "claim-missing")
                    continue
            reason = self.natural_end(record)
            if reason is not None and (n in self.stopped_early or self.stop_reason is not None):
                continue  # read after the exit note: the checker sets `stopped_early` before it signals, so this exit is the run's stop
            if reason is not None:  # the time it really ended, not the time this loop noticed (a merge may have held the loop)
                at = (read_json(self.run.helper(n).exit) or {}).get("at")
                self.end_helper(record, reason, ended_at=at if isinstance(at, str) else None)
        if self.stop_reason is None and time.monotonic() - self.last_live >= LIVE_EVERY:
            self.last_live = time.monotonic()
            for record in [r for r in _records(self.run) if _is_running(r)]:
                try:
                    live = plan.still_live(self.kit.copy, record["part"]["id"], self.settings.get("idea"))
                except OvernightError:
                    continue
                if not live:
                    self.say(f"helper {int(record['n']):02d}: its part is no longer in the plan")
                    self.stop_group_of(record)
                    self.end_helper(record, "dropped")

    def note_not_started(self, the_plan: dict, picked: list[dict], tonight: dict, records: list[dict],
                         about_to_start: bool) -> None:
        """Writes `not_started` in run.json: each picked part no helper has started on, with the latest line
        saying why (`plan.why_not`, or the fork line). A part about to start is left out."""
        started = {(r.get("part") or {}).get("id") for r in records if r.get("pid")}
        by_id = {p["id"]: p for p in picked}
        old = self.data.get("not_started") or {}
        found: dict[str, dict] = {}
        for item in self.settings["parts"]:
            pid = item["id"]
            if pid in started:
                continue
            part = by_id.get(pid)
            if the_plan["fork"]:
                why = FORK_LINE
            elif part is None:
                why = "it is no longer in the current plan"
            else:
                why = plan.why_not(the_plan, part, tonight, picked)
                if why is not None and why.startswith("skipped"):
                    detail = self.skip_lines.get(pid) or next(
                        (str(r.get("claim_line")) for r in records if (r.get("part") or {}).get("id") == pid
                         and r.get("claim_line")), "")
                    why = f"skipped: {detail}" if detail else why
                elif why is None:
                    if about_to_start:
                        continue
                    why = self.no_program_line if not self.programs() else "waits for a free helper"
            title = item.get("title") or (part or {}).get("title") or pid
            same = old.get(pid) if isinstance(old.get(pid), dict) and old[pid].get("reason") == why else None
            found[pid] = {"title": title, "reason": why, "at": (same or {}).get("at") or utc_now()}
        if found != self.data.get("not_started"):
            self.data["not_started"] = found
            self.save()

    def fill(self) -> str | None:
        """Starts helpers while fewer than `helpers` run. Returns "no-parts" when nothing can start and
        nothing runs, "cap" when a usage limit left no program to start. Writes `not_started` each time it
        looks."""
        while self.stop_reason is None:
            records = _records(self.run)
            running = [r for r in records if _is_running(r)]
            try:
                the_plan = plan.read_plan(self.kit.copy, self.settings.get("idea"))
            except OvernightError as error:
                self.note(f"the plan could not be read: {error}")
                return None
            self.read_rights()  # the record is read again at each look, with the plan
            takes_next = self.takes_next
            picked, _ = plan.pick(the_plan, [p["id"] for p in self.settings["parts"]])
            tonight = self.tonight(records)
            ready = [] if takes_next else plan.next_parts(the_plan, picked, tonight)
            programs = self.programs()
            free = len(running) < self.helper_limit()
            if not takes_next:  # a takes-next run picked nothing, so there is nothing to say about a part not started
                self.note_not_started(the_plan, picked, tonight, records, free and bool(programs))
            if not free:
                return None
            if self.load_over_line():  # the laptop counts as full: nothing new starts until the load comes down
                return None
            if not programs and (self.claude_limit or self.codex_limit):
                if running:
                    return None
                done = tonight["merged"] | tonight["finished"]  # a usage limit left parts undone: the run ends on the cap
                if any(p["id"] not in done for p in (the_plan["parts"] if takes_next else picked)):
                    return self.set_stop_reason("cap", "claude-limit" if self.claude_limit else "codex-limit")
                return "no-parts"
            if not ready and not takes_next:
                return None if running else "no-parts"
            if not programs:
                return None if running else "no-parts"
            n = (records[-1]["n"] if records else 0) + 1
            self.look_for_stop()  # an earlier slow step of this round (or reading the plan) may have run past the stop time or the cap
            if self.stop_reason is not None:
                return None
            if takes_next:
                try:
                    taken = takenext.next_for(self.kit.copy, the_plan, tonight, running_parts(running),
                                              datetime.now(timezone.utc), self.kit.home)
                except handout.HandoutError as error:
                    if str(error) not in self.handout_said:  # once for each message, not every round
                        self.handout_said.add(str(error))
                        self.note(f"no part could be handed out: {error}")  # stand-in words (picks page)
                    return None
                if taken is None:
                    return None if running or self.left_in_plan(the_plan, tonight, running) else "no-parts"
                self.start_helper(the_plan, taken["part"], programs[(n - 1) % len(programs)], taken)
                continue
            self.start_helper(the_plan, ready[0], programs[(n - 1) % len(programs)])
        return None

    def left_in_plan(self, the_plan: dict, tonight: dict, running: list) -> bool:
        """Whether a takes-next run that has nothing to start must wait: another laptop may give a part back, a need may
        merge, a person may hand one over (`takenext.anything_left`). A problem reading is a wait, said once."""
        try:
            return takenext.anything_left(self.kit.copy, the_plan, tonight, running_parts(running), datetime.now(timezone.utc),
                                       self.kit.home)
        except handout.HandoutError as error:
            if str(error) not in self.handout_said:
                self.handout_said.add(str(error))
                self.note(f"no part could be handed out: {error}")  # stand-in words (picks page)
            return True

    def tick(self) -> str | None:
        """One round of the loop. Returns the reason to stop, None to go on."""
        if self.run.stop_request.is_file():
            return self.set_stop_reason("stopped")
        now = datetime.now(timezone.utc)
        if now >= parse_utc(self.settings["until"]):
            return self.set_stop_reason("stop-time")
        records = _records(self.run)
        check = self.usage_check(records, now)
        if check["line"] != self.usage_line:
            self.usage_line = check["line"]
            self.data["usage_line"], self.data["usage_at"] = check["line"], utc_now()
            self.save()
        if check["codex_limit"] and not self.codex_limit:
            self.codex_limit = True
            if not self.no_codex:
                self.no_codex = True
                log(self.run, "Codex has reached its usage limit: no more Codex helpers tonight")
        self.apply_lines(check, records, stop_helpers=not check["over"])
        if check["over"]:
            return self.set_stop_reason("cap", self.cap_cause())
        records = _records(self.run)
        if check.get("claude_limit") and not self.claude_limit:
            self.claude_limit = True
            self.note(f"Claude's {check['claude_limit']} limit was reached: no more Claude helpers start tonight "
                      "and the running ones stop")
            for record in [r for r in records if _is_running(r) and r.get("program") != "codex"]:
                self.stop_and_end(record, "cap")
            records = _records(self.run)
        if self.keep_signin_lines(records, now):
            records = _records(self.run)
        self.watch(records)
        if self.stop_reason is not None:
            return self.stop_reason
        return self.fill()

    # -- the stop

    def end_running(self, reason: str, tried: set[int]) -> None:
        """Stops and ends every helper still running that is not in `tried` (which it adds to): all the groups are
        stopped before any helper's end steps begin; listed again until none is left."""
        while True:
            self.stop_running_helpers()
            running = [r for r in _records(self.run) if _is_running(r) and int(r["n"]) not in tried]
            if not running:
                break
            for record in running:
                tried.add(int(record["n"]))
                try:
                    self.stop_and_end(record, reason if reason in ("stop-time", "cap", "stopped") else "stopped")
                except Exception as problem:  # one helper's trouble must not leave the others running
                    self.say(f"helper {int(record['n']):02d}: could not be ended cleanly: {problem}")
                    try:
                        self.stop_group_of(record)
                    except Exception:
                        pass

    def say(self, line: str) -> None:
        """A run-log line that never raises: `finish` must end the helpers and write the stop record and the
        summary even when the log cannot be written."""
        try:
            log(self.run, line)
        except Exception:
            pass

    def finish(self, reason: str, error: str | None = None) -> None:
        """The stop steps: stop every helper, the closing demo check, the stop record, the summary."""
        self.say(f"stopping: {reason}")
        if error:
            try:
                self.note(f"the run stopped with an error: {error}")
            except Exception:  # the note is kept in run.json when it can be saved; a log that cannot be written must not stop `finish`
                pass
        reason = self.set_stop_reason(reason)  # the first stop reason stands, whoever set it
        try:
            self.mark_stopping(reason)  # no lock: a Start already building its helper is waited for below
        except Exception as problem:  # the mark must never keep the helpers from being stopped and the summary written
            self.say_mark_problem(problem)
        tried: set[int] = set()
        self.end_running(reason, tried)
        if self.takes_next:
            self.record_taking(ended=True)  # this laptop's turn is over: the others stop counting it now (after the helpers are stopped: a slow gatekeeper never delays that)
        try:
            self.check_refs()
        except Exception as problem:
            self.say(f"the refs could not be compared: {problem}")
        try:
            write_json(self.run.demo_end, summary.demo_snapshot(self.kit, self.settings.get("idea")))
        except Exception as problem:
            self.say(f"the closing demo check could not be saved: {problem}")
        with run_lock(self.run):  # waits for a Start that was building its helper when the stop came, which then has its record
            self.end_running(reason, set())  # one last listing: ends any helper that appeared, and any record a Start wrote again as running after the first pass
            self.data["stopped_at"] = utc_now()  # written under the lock: no Start can add a helper after this
            self.data["stop_reason"] = reason
            if reason == "cap" and self.cause:
                self.data["stop_cause"] = self.cause
            self.save()
        try:
            summary.write(self.run)
            self.say("the morning summary is written")
        except Exception as problem:
            self.say(f"the morning summary could not be written: {problem}")
        pid = self.data.get("caffeinate_pid")
        if isinstance(pid, int) and "caffeinate" in procs.command_of(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        worktree = Path(self.data["integration_worktree"])
        if worktree.is_dir():
            with merge.merge_lock(worktree):  # a merge the app's Merge click has begun finishes first
                removed, text = workspace.remove_worktree(self.kit, worktree)
            self.say(text)


def clean_after_crash(night: "Night") -> None:
    """At the runner's start (switch `laptop_slots`): makes the slot files, and cleans up after earlier runs of this kit home
    that crashed (`slots.clean_leftovers`), saying each thing it did or left in the log and keeping the whole answer in the
    run folder's `leftovers.json`. A problem here is a log line, never a stop."""
    try:
        slots.ensure_slot_files(night.kit.home)
        found = slots.clean_leftovers(night.kit.home, night.kit.project, night.run.root)
    except Exception as problem:
        night.say(f"the clean-up after earlier runs could not be done: {problem}")  # stand-in words (picks page)
        return
    for line in found["lines"]:
        night.say(line)
    if found["removed"] or found["listed"] or found["stopped"] or found["lines"]:
        write_json(night.run.root / slots.LEFTOVERS, {k: found[k] for k in ("stopped", "removed", "listed", "lines")})
    if found["listed"]:
        night.note(f"{len(found['listed'])} working folder{'' if len(found['listed']) == 1 else 's'} of earlier runs that "
                   f"stopped without ending were left as they are (see {slots.LEFTOVERS} in this run's folder)")  # stand-in words (picks page)


def running_parts(records: list[dict]) -> set[str]:
    """The ids of the parts the run's running helpers work on."""
    return {(r.get("part") or {}).get("id") for r in records}


def run_loop(run_root: Path) -> int:
    """The detached runner's entry: works the run folder at `run_root` until it stops. Returns the exit code."""
    run = RunPaths(Path(run_root))
    night = Night(run)
    night.data["runner_pid"] = os.getpid()
    night.data["runner_started"] = procs.started_of(os.getpid())  # with the id: what the helpers' wrappers watch for
    if night.data.get("boot_at_start") is None:
        night.data["boot_at_start"] = power.boot_time()
    night.save()
    night.data["caffeinate_pid"] = power.start_caffeinate(os.getpid())
    night.save()
    log(run, f"the runner is running, process {os.getpid()}")

    def asked_to_stop(signum, frame):
        night.set_stop_reason("stopped")

    saved = {}
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):  # SIGHUP: the Terminal of a foreground run closed
        try:
            saved[sig] = signal.signal(sig, asked_to_stop)
        except ValueError:  # not the main thread
            pass
    try:
        tick = float(os.environ.get("RELATE_OVERNIGHT_TICK") or DEFAULT_TICK)
    except ValueError:
        tick = DEFAULT_TICK
    beat_every = tick if tick < HEARTBEAT_EVERY and os.environ.get("RELATE_OVERNIGHT_TICK") else HEARTBEAT_EVERY
    reason, error = None, None
    power.heartbeat(run)
    beat_stop = threading.Event()

    def beats():  # its own thread: a test command, a claim or a hooks install must not leave a gap
        while not beat_stop.wait(beat_every):
            try:
                power.heartbeat(run)
            except Exception:
                pass

    beater = threading.Thread(target=beats, name="heartbeat", daemon=True)
    beater.start()

    def checks():  # its own thread: the stop time, the cap and a stop must hold whatever the main thread is waiting on
        while not beat_stop.wait(1.0):
            try:
                night.stop_check()
            except Exception as problem:
                try:
                    log(run, f"the stop check failed: {problem}")
                except Exception:
                    pass

    checker = threading.Thread(target=checks, name="stop-check", daemon=True)
    checker.start()
    taking_said: set[str] = set()

    def takings():  # its own thread: a slow gatekeeper must never delay the stop-time and cap checks, and a long merge test must not let the Taking pass
        while not beat_stop.wait(1.0):
            try:
                night.refresh_taking()
            except Exception as problem:
                line = f"the Taking refresh failed: {problem}"  # stand-in words (picks page)
                if line not in taking_said:   # once for each message
                    taking_said.add(line)
                    try:
                        log(run, line)
                    except Exception:
                        pass

    refresher = threading.Thread(target=takings, name="taking-refresh", daemon=True)
    refresher.start()
    changes_said: set[str] = set()

    def changes():  # its own thread: reading the plan for changes made in Talk must never delay the stop checks
        while not beat_stop.wait(1.0):
            try:
                night.refresh_changes()
            except Exception as problem:
                line = f"the look at the changes made in Talk failed: {problem}"  # stand-in words (picks page)
                if line not in changes_said:
                    changes_said.add(line)
                    try:
                        log(run, line)
                    except Exception:
                        pass

    changer = threading.Thread(target=changes, name="talk-changes", daemon=True)
    changer.start()
    if night.laptop_slots:
        clean_after_crash(night)   # after the stop handling and the threads: a stop during it is still a clean stop
    try:
        try:
            while reason is None:
                reason = night.stop_reason or night.tick()
                if reason is not None:
                    reason = night.set_stop_reason(reason)  # the checker may have set another reason during the tick: the first stands
                    break
                end = time.monotonic() + tick
                while time.monotonic() < end and night.stop_reason is None:
                    time.sleep(min(0.1, max(0.0, end - time.monotonic())))
                if night.stop_reason is not None:
                    reason = night.stop_reason
        except Exception as problem:
            reason = "error"
            error = " ".join(f"{type(problem).__name__}: {problem}".split())[:300]
        reason = night.set_stop_reason(reason)
        night.finish(reason, error)
    finally:
        beat_stop.set()
        beater.join(5)
        checker.join(5)
        for sig, handler in saved.items():
            signal.signal(sig, handler)
    return 1 if error else 0


# ---- one helper, for the Agents screen -----------------------------------------------------

def start_one(kit: Kit, run: RunPaths, part_id: str, program: str) -> dict:
    """One helper on one part (for the app's Agents screen). Returns the helper's record."""
    if program not in ("claude", "codex"):
        raise OvernightError(f"the program is claude or codex, not {program}")
    with run_lock(run):  # `finish` waits for this lock before it writes `stopped_at`, so a Start that has begun is ended with the run
        return _start_one_locked(kit, run, part_id, program)


def _refuse_start(night: "Night", program: str | None = None) -> str | None:
    """The line that says why no agent can be added to this run now, None when one can. `program` is the tool the agent
    would run: one at its usage line, or Codex when a change in Talk turned it off, is refused."""
    if night.data.get("stopped_at"):
        return "this run has ended"
    if night.run.stopping.exists():
        return STOPPING_LINE
    now = datetime.now(timezone.utc)
    if now >= parse_utc(night.settings["until"]):
        return TIME_UP_LINE
    check = night.usage_check(_records(night.run), now, write=False)
    if check["over"]:
        return CAP_REACHED_LINE
    if program in (check.get("tools") or {}) and check["tools"][program]["at_line"]:
        name = usage.TOOL_NAMES[program]
        return f"{name} is at its usage line, so no {name} helper can be added now."  # stand-in words (picks page)
    if program == "codex" and night.settings.get("codex_paused"):
        return "Codex is off tonight (changed in Talk), so no Codex helper can be added now."  # stand-in words (picks page)
    return None


def _start_one_locked(kit: Kit, run: RunPaths, part_id: str, program: str) -> dict:
    night = Night(run)
    why = _refuse_start(night, program)
    if why:
        raise OvernightError(why)
    if not up_running(kit):
        raise OvernightError(layout.not_running_line(kit.project))
    the_plan = plan.read_plan(kit.copy, night.settings.get("idea"))
    part = next((p for p in the_plan["parts"] if p["id"] == part_id), None)
    if part is None:
        raise OvernightError(f"{part_id} is not in the current plan")
    if program == "claude":
        _claude_ready(night.settings.get("claude_cmd") or "claude", night.environ)
    elif not _command_ok(night.settings.get("codex_cmd") or "codex"):
        raise OvernightError("codex could not be run; is codex installed?")
    # tonight's parts: the run's picked parts, the parts its helpers work or worked on, and the clicked part
    records = _records(run)
    ids = {p["id"] for p in night.settings["parts"]} | {(r.get("part") or {}).get("id") for r in records} | {part_id}
    tonight_parts = [p for p in the_plan["parts"] if p["id"] in ids]
    reason = plan.why_not(the_plan, part, night.tonight(records), tonight_parts)
    if reason is not None:
        raise OvernightError(f"{part['title']} cannot start: {reason}")
    record = night.start_helper(the_plan, part, program)
    if record is None:
        raise OvernightError(night.data["notes"][-1] if night.data["notes"] else f"{part['title']} could not start")
    return record


# ---- status and stop -----------------------------------------------------------------------

def state_of(run: RunPaths) -> dict:
    """What `status --json` prints: the run, its settings, each helper with its record and last stream
    line time, the cards, the usage line and whether the runner is alive."""
    data = read_json(run.run_json)
    if data is None:
        raise OvernightError(f"{run.root} has no readable run.json")
    helpers = []
    for record in _records(run):
        last = procs.last_stamped(run.helper(int(record["n"])).stream)
        if _is_running(record):
            state = "running"
        else:
            state = record.get("end_reason") or "not started"
        helpers.append({"n": record["n"], "record": record, "state": state, "last_line_at": last[0] if last else None,
                        "merged": bool(record.get("merge"))})
    return {"run": data, "settings": data.get("settings"), "running": _runner_alive(data) and not data.get("stopped_at"),
            "helpers": helpers, "cards": cards.load(run),
            "usage": {"line": data.get("usage_line"), "at": data.get("usage_at")}}


def cmd_status(args) -> int:
    """`all-nighter status [RUN] [--home DIR] [--project DIR] [--json]`: prints how a run stands."""
    project, home = _where(args)
    kit = find_kit(project, home)
    run = open_run(kit.home, getattr(args, "run", None), getattr(args, "project", None))
    state = state_of(run)
    if getattr(args, "json", False):
        print(json.dumps(state, indent=2, sort_keys=True))
        return 0
    data, settings = state["run"], state["settings"]
    if state["running"]:
        head = "running"
    elif data.get("stopped_at"):
        head = f"ended at {_hm(data['stopped_at'])}. {summary._stop_sentence(data)}"
    else:
        head = "not running: its process is gone and it left no stop record"
    print(f"{DISPLAY} run {data['id']}: {head}")
    until = settings.get("until")
    try:
        passed = parse_utc(until) <= datetime.now(timezone.utc)
    except (ValueError, TypeError, AttributeError):  # a stop time that cannot be read shows nothing
        passed, until = False, None
    if not until:
        stop_line = ""
    elif state["running"] and passed:
        stop_line = f"Its stop time, {_hm(until)}, has passed; it is stopping."
    elif state["running"]:
        stop_line = f"Stops {when_text(until)}."
    else:
        stop_line = f"Was set to stop at {_hm(until)}."
    print(f"Started {_hm(data.get('started_at'))}." + (f" {stop_line}" if stop_line else "") + f" Cap: {usage.cap_words(settings['cap'])}.")
    print("Usage: " + (state["usage"]["line"] or "no reading yet"))
    if settings.get("takes_next"):
        took = data.get("took") or []
        print(f"It takes the plan's next ready parts itself; so far it took {len(took)}"
              + (": " + _names([t.get("title") or t.get("id") for t in took]) if took else "") + ".")  # stand-in words (picks page)
    if not state["helpers"]:
        print("No helper has started yet.")
    for item in state["helpers"]:
        record = item["record"]
        part = (record.get("part") or {}).get("title", "")
        line = f"  helper {int(record['n']):02d}: {part} ({record.get('program')}): {item['state']}"
        if record.get("ended_at"):
            line += ", merged" if item["merged"] else ", not merged"
        print(line)
    print(f"Waiting for you: {len(state['cards'])}")
    return 0


def _stop_orphans(run: RunPaths, kit: Kit) -> bool:
    """For a run whose process is gone: stops each helper still recorded as running (only a group whose
    leader's command line holds the stamp module and that helper's own folder), commits its work in
    progress, ends its record "stopped", writes the stop record when it is missing and the summary. Says
    what it did. Returns False, having done nothing, when no helper was recorded as running."""
    running = [r for r in _records(run) if _is_running(r)]
    if not running:
        return False
    print("The run's process is not running, so stop is ending its helpers itself.")
    night = Night(run)
    for record in running:
        n, pid = int(record["n"]), record["pid"]
        title = (record.get("part") or {}).get("title", "")
        command = procs.command_of(pid)
        leave = False
        # the run died before this: the helper's time ends at the run's last sign of life (read before the
        # helper is stopped, which can add stream lines), not now
        last = usage.died_end(run, record, datetime.now(timezone.utc))
        began = usage.time_of(record.get("started_at"))
        last = max(last, began) if last and began else last or began
        if STAMP in command and str(run.helper(n).root) in command:
            procs.stop_group(pid, STAMP)
            end = time.monotonic() + GROUP_WAIT
            while time.monotonic() < end and procs.any_left(pid):
                time.sleep(0.1)
            said = f"Stopped helper {n:02d} ({title})."
        elif procs.any_left(pid):
            said = (f"Helper {n:02d} ({title}): process group {pid} is still there but its leader is not this "
                    "helper's wrapper, so it was left alone.")
            leave = True
        else:
            said = f"Helper {n:02d} ({title}) had already gone."
        night.say(said)
        try:
            night.end_helper(record, "stopped", leftovers=not leave,
                             ended_at=last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else None)
            if record.get("wip_commit"):
                said += " Its work in progress is committed on its branch."
        except Exception as problem:
            said += f" Its record could not be closed: {problem}"
        print(said)
    try:
        night.check_refs()
    except Exception as problem:
        night.say(f"the refs could not be compared: {problem}")
    data = read_json(run.run_json) or {}
    if not data.get("stopped_at"):
        data["stopped_at"] = utc_now()
    if not data.get("stop_reason"):
        data["stop_reason"] = "stopped"
    write_json(run.run_json, data)
    try:
        summary.write(run)
        print("The morning summary is written.")
    except Exception as problem:
        print(f"The morning summary could not be written: {problem}")
    return True


def cmd_stop(args) -> int:
    """`all-nighter stop [RUN] [--home DIR] [--project DIR]`: stops a run, or writes stop-request.json
    when its process is not answering."""
    project, home = _where(args)
    kit = find_kit(project, home)
    run = open_run(kit.home, getattr(args, "run", None), getattr(args, "project", None))
    data = read_json(run.run_json) or {}
    if data.get("stopped_at"):
        print(f"The run had already ended. {summary._stop_sentence(data)}")
    elif _runner_alive(data):
        try:
            os.kill(data["runner_pid"], signal.SIGTERM)
            print("Asked the run to stop; it stops its helpers and writes the summary.")
        except ProcessLookupError:  # it ended between the check and the signal
            print("The run's process had just ended.")
        sys.stdout.flush()
        end = time.monotonic() + STOP_WAIT
        while time.monotonic() < end:
            if (read_json(run.run_json) or {}).get("stopped_at"):
                print("The run has stopped.")
                break
            if not procs.alive(data["runner_pid"]):
                _stop_orphans(run, kit)  # it ended without the stop steps
                break
            time.sleep(0.5)
        else:
            print(f"The run is still stopping after {STOP_WAIT} seconds; it is finishing a helper's work. "
                  f"Look again with {layout.command('status', getattr(args, 'project', None), getattr(args, 'home', None))}.")
    else:
        write_json(run.stop_request, {"at": utc_now(), "by": "all-nighter stop"})
        if not _stop_orphans(run, kit):
            print("The run's process is not running, so there is nothing to stop; "
                  "the summary says where each helper stopped.")
    if run.summary_txt.is_file():
        print(f"The summary: {run.summary_txt}")
    else:
        print(f"The summary is built by {layout.command('summary', getattr(args, 'project', None), getattr(args, 'home', None))} "
              f"(it will be at {run.summary_txt}).")
    return 0
