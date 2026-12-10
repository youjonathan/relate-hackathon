"""Power and sleep: keeping the Mac awake, the heartbeat, and finding sleeps afterwards.

The monotonic clock: Python's `time.monotonic()` on macOS is `mach_absolute_time()` (checked here:
`time.get_clock_info("monotonic").implementation` says so for Python 3.12). Apple's `man clock_gettime`
says CLOCK_UPTIME_RAW "does not increment while the system is asleep" and that its value "is identical to
the result of mach_absolute_time()". So the wall-clock gap between two heartbeats minus the `mono` gap
is the time the Mac slept. The clock is shared by every process, so a stopped run does not show as
sleep, and it starts again from zero after a restart (the `boot` value changes too).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator

from .layout import RunPaths, parse_utc, utc_now

BATTERY_LINE = "plugged in is safer overnight"
LID_LINE = "Closing the lid puts a Mac to sleep whatever caffeinate does."

CAFFEINATE = "/usr/bin/caffeinate"
GAP_SECONDS = 90
SLEPT_MARGIN = 60  # wall-clock time the monotonic clock did not count, at least this much
BOOT_TOLERANCE = 5  # seconds: two readings of the boot time this far apart or less are the same boot (Linux's `btime` moves a little when the clock is adjusted; a restart takes far longer)
PROC_STAT = "/proc/stat"
PMSET_SECONDS = 20
PMSET_WORDS = (" Sleep ", " Wake ", " DarkWake ")


# ---- seams: the only places a command runs (tests replace them) ---------------------------

def _command_output(argv: list[str]) -> str | None:
    """The standard output of a short read-only command, None when it cannot run or fails."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _batt_text() -> str | None:
    return _command_output(["pmset", "-g", "batt"])


def _boot_text() -> str | None:
    return _command_output(["sysctl", "-n", "kern.boottime"])


def _proc_stat_text() -> str | None:
    """The text of `/proc/stat` (Linux), None where it cannot be read."""
    try:
        with open(PROC_STAT, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def _pmset_log_lines() -> Iterator[str]:
    """The lines of `pmset -g log`, one at a time; stops after PMSET_SECONDS."""
    try:
        proc = subprocess.Popen(["pmset", "-g", "log"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, errors="replace")
    except OSError:
        return
    deadline = time.monotonic() + PMSET_SECONDS
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            yield line.rstrip("\n")
            if time.monotonic() > deadline:
                break
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


# ---- battery ------------------------------------------------------------------------------

def parse_batt(text: str | None) -> bool | None:
    """True when the first line of `pmset -g batt` says Battery Power, False on AC Power, else None."""
    if not text:
        return None
    first = text.strip().splitlines()[0] if text.strip() else ""
    if "'Battery Power'" in first:
        return True
    if "'AC Power'" in first:
        return False
    return None


def on_battery() -> bool | None:
    """True on battery power (the first line of `pmset -g batt`), False on mains, None when unknown."""
    return parse_batt(_batt_text())


def start_lines(on_batt: bool | None) -> list[str]:
    """The lines the start prints: the lid line always, the battery line only on battery."""
    lines = [LID_LINE]
    if on_batt is True:
        lines.insert(0, f"On battery: {BATTERY_LINE}.")
    return lines


# ---- caffeinate ---------------------------------------------------------------------------

def start_caffeinate(pid: int) -> int | None:
    """Starts `caffeinate -i -s -w <pid>` and returns its process id, None when it cannot start.

    It ends by itself when `pid` ends. `-s` only counts on AC power. It runs in its own process group."""
    try:
        proc = subprocess.Popen([CAFFEINATE, "-i", "-s", "-w", str(pid)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError:
        return None
    return proc.pid


# ---- heartbeat ----------------------------------------------------------------------------

def boot_time() -> float | None:
    """The boot time as seconds since the epoch: macOS's `kern.boottime`, else Linux's `btime` line in
    `/proc/stat`. None when neither can be read."""
    text = _boot_text()
    if text:
        try:
            sec = text.split("sec =", 1)[1].split(",", 1)[0]
            usec = text.split("usec =", 1)[1].split("}", 1)[0]
            return int(sec.strip()) + int(usec.strip()) / 1_000_000
        except (IndexError, ValueError):
            pass
    for line in (_proc_stat_text() or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "btime":
            try:
                return float(int(parts[1]))
            except ValueError:
                return None
    return None


def heartbeat(run: RunPaths) -> None:
    """Appends one {"at","mono","boot"} line to the run's heartbeat.jsonl."""
    line = {"at": utc_now(), "mono": time.monotonic(), "boot": boot_time()}
    run.heartbeat.parent.mkdir(parents=True, exist_ok=True)
    with open(run.heartbeat, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")


def _read_heartbeats(run: RunPaths) -> list[dict]:
    beats: list[dict] = []
    try:
        text = run.heartbeat.read_text(encoding="utf-8")
    except OSError:
        return beats
    for raw in text.splitlines():
        try:
            item = json.loads(raw)
            when = parse_utc(item["at"])
        except (ValueError, KeyError, TypeError):
            continue
        mono = item.get("mono")
        boot = item.get("boot")
        beats.append({"when": when, "mono": mono if isinstance(mono, (int, float)) else None,
                      "boot": boot if isinstance(boot, (int, float)) else None})
    beats.sort(key=lambda b: b["when"])
    return beats


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gap_kind(a: dict, b: dict, wall: float) -> str:
    if a["boot"] is not None and b["boot"] is not None and abs(a["boot"] - b["boot"]) > BOOT_TOLERANCE:
        return "restarted"
    if a["mono"] is not None and b["mono"] is not None:
        mono = b["mono"] - a["mono"]
        if mono < 0:
            return "restarted"
        if wall - mono > SLEPT_MARGIN:
            return "slept"
    return "stopped"


def _pmset_time(line: str) -> datetime | None:
    try:
        return datetime.strptime(line[:25], "%Y-%m-%d %H:%M:%S %z").astimezone(timezone.utc)
    except ValueError:
        return None


def sleep_report(run: RunPaths, now: datetime | None = None, end: datetime | None = None) -> dict:
    """Returns {"last_heartbeat", "gaps": [{"from","to","seconds","kind": "slept"|"stopped"|"restarted"}],
    "restarted": bool, "pmset": [str]} from the heartbeat file and `pmset -g log`.

    A gap is more than 90 seconds between two heartbeats. It is "restarted" when `boot` changed, "slept"
    when the wall-clock gap exceeds the monotonic gap by over 60 seconds (see the module note), else
    "stopped". A final gap runs from the last heartbeat to `now` when that is over 90 seconds: "restarted"
    when the boot time is later than the last heartbeat, else "stopped". That final gap cannot tell a
    stopped run from one still running with a late heartbeat; the summary decides with the run's process.
    `end`, when given, is where the last gap is measured to instead of `now`: the time a run that ended
    normally stopped, so reading the summary later is not a gap.
    `pmset` holds the log's Sleep, Wake and DarkWake lines that fall inside any gap."""
    now = end or now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    beats = _read_heartbeats(run)
    gaps: list[dict] = []
    spans: list[tuple[datetime, datetime]] = []
    for a, b in zip(beats, beats[1:]):
        wall = (b["when"] - a["when"]).total_seconds()
        if wall > GAP_SECONDS:
            gaps.append({"from": _stamp(a["when"]), "to": _stamp(b["when"]), "seconds": int(wall),
                         "kind": _gap_kind(a, b, wall)})
            spans.append((a["when"], b["when"]))
    last = beats[-1]["when"] if beats else None
    if last is not None:
        wall = (now - last).total_seconds()
        if wall > GAP_SECONDS:
            boot = boot_time()
            kind = "restarted" if boot is not None and boot > last.timestamp() else "stopped"
            gaps.append({"from": _stamp(last), "to": _stamp(now), "seconds": int(wall), "kind": kind})
            spans.append((last, now))
    kept: list[str] = []
    if spans:  # the log is read only when there is a gap to explain
        slack = timedelta(seconds=1)
        for line in _pmset_log_lines():
            if not any(word in line for word in PMSET_WORDS):
                continue
            if line[26:].lstrip().startswith("Assertions"):
                continue  # assertion lines mention "Sleep" and "Wake" in their text
            when = _pmset_time(line)
            if when is None:
                continue
            for k, (s, e) in enumerate(spans):
                if s - slack <= when <= e + slack:
                    kept.append(line.strip())
                    gaps[k].setdefault("pmset", []).append({"at": _stamp(when), "line": line.strip()})
                    break
    return {"last_heartbeat": _stamp(last) if last else None, "gaps": gaps,
            "restarted": any(g["kind"] == "restarted" for g in gaps), "pmset": kept}
