"""Room readings: how much room each laptop's own Claude Code and Codex sign-ins have left (docs/room.md).

The contract between the pieces, written as stubs by the seam build and filled in by the builders:

- the readers (`read_codex`, `read_claude`, `coarse`, `status_file`, `statusline`) read local files on the
  laptop and nothing else;
- `up` writes `coarse`'s records as `Room` items through the gatekeeper (`always_on.room_tick`), only when a
  reading changes and at most every `EVERY_SECONDS`;
- `for_assign` turns the plan's readings into the `laptops` input of `handout.assign`.

Only a coarse reading ever leaves the laptop: `tool`, `reading`, `left` and `at`. No sign-in, token, key, path
or file content is read into a record, written to the plan or put in a message. `resets_at` stays on the laptop
(it is a reader's output for `coarse`, never a field of a `Room`).

A reading is a dict `{"tool": "claude" | "codex", "reading": "room" | "near" | "unknown", "left": 0 to 100 or
None, "at": UTC time text, "resets_at": UTC time text or None}`. `at` of a written `Room` is the gatekeeper's own time (a writer cannot set it), so it is the time of writing. Times are `2026-12-08T17:00:00Z` text, the
form every `at` in the plan has; `now` is a timezone-aware `datetime` in UTC.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

import contextlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

KIND = "Room"
FIELDS = ("tool", "reading", "left", "at")
LINK = "READ_ROOM"

# the slip lines the laptop's helper needs to record a reading
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent {LINK} {KIND}")

TOOLS = ("claude", "codex")
READINGS = ("room", "near", "unknown")

NEAR_BELOW = 10      # a percent left below this is "near"
STALE_HOURS = 12     # a source written longer ago than this reads "unknown"
EVERY_SECONDS = 300  # `up` looks at most this often, and writes only a changed reading

NO_KINDS = "This copy's kinds have no room readings yet; ./start offers the upgrade."
NO_SLIP = "This laptop's helper slip does not allow room readings yet; ./start offers a newer one."

STATUS_FILE_NAME = "claude-room.json"  # in the copy folder, which is never synced: what the status line command last wrote
STATUS_LABEL = "room"  # the word the status line prints before the percent left
LIMIT_SCAN_FILES = 5   # the newest transcript files looked at for a limit hit
CODEX_SCAN_FILES = 12  # the newest rollout files looked at for the newest event
CODEX_DAYS = 7         # the date folders this many days back are looked in
TAIL_BYTES = 262144    # only this much of the end of a file is read


def _text(when) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value):
    """A timezone-aware UTC datetime from ISO text (a trailing Z is fine), or None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _number(value):
    """A finite number (never a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _epoch(value):
    """A reset time in Unix seconds (a value in milliseconds is read as such), as a UTC datetime, or None."""
    value = _number(value)
    if value is None or value <= 0:
        return None
    if value > 1e11:
        value /= 1000
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _unknown(tool, now) -> dict:
    return {"tool": tool, "reading": "unknown", "left": None, "at": _text(now), "resets_at": None}


def _windows_left(windows, now):
    """`(left, resets_at)` from `[(used percent, reset datetime or None)]`: windows whose reset time has passed are
    left out; `left` is 100 minus the highest used percent of the rest (100 when every window has reset), floored and
    kept between 0 and 100; `resets_at` the reset time of the most used live window (None when none is live or it
    has no time)."""
    live = [(used, reset) for used, reset in windows if reset is None or reset > now]
    if not live:
        return 100, None
    used, reset = max(live, key=lambda w: w[0])
    return max(0, min(100, math.floor(100 - used))), reset


def _tail_lines(path):
    """The lines in the last `TAIL_BYTES` of a file (a cut first line is dropped); nothing when it cannot be read."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - TAIL_BYTES))
            data = f.read()
            cut = size > TAIL_BYTES
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if cut and lines else lines


def _newest(paths, count):
    stamped = []
    for p in paths:
        with contextlib.suppress(OSError):
            stamped.append((os.stat(p).st_mtime, str(p)))
    return [p for _, p in sorted(stamped, reverse=True)[:count]]


def _codex_files(codex_home, now) -> list:
    """The newest rollout files: every rollout file in the date folders of the last `CODEX_DAYS` days (a day either side
    of the laptop's own date and the UTC one, for the folder a session started in) is stat-ed, never read, and the
    `CODEX_SCAN_FILES` changed most recently are returned, so a session that has run for days is still found and the
    whole history is never listed."""
    root = os.path.join(os.fspath(codex_home), "sessions")
    days = set()
    for back in range(-1, CODEX_DAYS + 1):
        when = now - timedelta(days=back)
        days.add(when.strftime("%Y/%m/%d"))
        days.add(when.astimezone().strftime("%Y/%m/%d"))
    found = []
    for day in days:
        try:
            for e in os.scandir(os.path.join(root, *day.split("/"))):
                if e.name.startswith("rollout-") and e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False):
                    found.append(e.path)
        except OSError:
            continue
    return _newest(found, CODEX_SCAN_FILES)


def _codex_event(path):
    """`(at, rate_limits)` of the last `token_count` event in a file that carries `rate_limits`, or None."""
    for line in reversed(_tail_lines(path)):
        if "rate_limits" not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        limits = payload.get("rate_limits")
        if not isinstance(limits, dict):
            continue
        at = _parse_time(entry.get("timestamp"))
        if at is None:
            with contextlib.suppress(OSError):
                at = datetime.fromtimestamp(os.stat(path).st_mtime, timezone.utc)
        if at is not None:
            return at, limits
    return None


def read_codex(codex_home, now) -> dict:
    """Codex's room from its own session files under `codex_home` (`CODEX_HOME`, default `~/.codex`):
    the newest `token_count` event in `sessions/**/rollout-*.jsonl` carries `rate_limits.primary` and
    `.secondary` with `used_percent`, `window_minutes` and `resets_at`, and `rate_limit_reached_type` /
    `spend_control_reached`. Returns `{"tool": "codex", "reading", "left", "at", "resets_at"}`:
    `left` is 100 minus the highest `used_percent` of a window that has not yet reset (a window whose
    `resets_at` is before `now` counts as reset and is left out), `at` the time that event was written,
    `resets_at` the time the limiting window resets (UTC text) or None. `near` when `left` is below
    `NEAR_BELOW` or a limit was reached and has not reset (then `left` is 0): `rate_limit_reached` belongs to the windows
    at 100 percent or more and ends when each has reset (the other windows then decide); the credits and usage-limit
    types (`workspace_owner_credits_depleted`, `workspace_member_credits_depleted`, `workspace_owner_usage_limit_reached`,
    `workspace_member_usage_limit_reached`) and `spend_control_reached` name no reset time, so they hold while the newest
    event has them (the staleness rule ends it); `unknown` (left None, `resets_at`
    None, `at` is `now`) when there is no file, no event, nothing readable or the event is older than `STALE_HOURS`.
    Opens only the `CODEX_SCAN_FILES` rollout files changed most recently in the last `CODEX_DAYS` days' date folders and reads only the last `TAIL_BYTES` of each; keeps
    only those numbers and times: no message text, path or account. Never raises on a missing or bad file."""
    try:
        events = [e for e in (_codex_event(p) for p in _codex_files(codex_home, now)) if e]
        if not events:
            return _unknown("codex", now)
        at, limits = max(events, key=lambda e: e[0])
        if now - at > timedelta(hours=STALE_HOURS):
            return _unknown("codex", now)
        windows = {}
        for name in ("primary", "secondary"):
            w = limits.get(name)
            used = _number(w.get("used_percent")) if isinstance(w, dict) else None
            if used is not None:
                windows[name] = (used, _epoch(w.get("resets_at")))
        reached_type = limits.get("rate_limit_reached_type")
        reached = limits.get("spend_control_reached") is True or bool(reached_type)
        if not windows and not reached:
            return _unknown("codex", now)
        left, resets = _windows_left(list(windows.values()), now)
        limited = False
        if reached:
            if reached_type == "rate_limit_reached" and windows and limits.get("spend_control_reached") is not True:
                # the windows at 100 percent are the ones that were reached (the fullest one when none is); once each
                # has reset the rest decide
                mine = [w for w in windows.values() if w[0] >= 100] or [max(windows.values(), key=lambda w: w[0])]
                live = [(u, r) for u, r in mine if r is None or r > now]
                limited = bool(live)
                if live:
                    resets = max((r for _, r in live if r), default=None) or resets
            else:
                limited = True  # credits or usage limit (or spend control): nothing says when it resets; the staleness rule ends it
        if limited:
            left = 0
        return {"tool": "codex", "reading": "near" if limited or left < NEAR_BELOW else "room", "left": left,
                "at": _text(at), "resets_at": _text(resets) if resets else None}
    except Exception:
        return _unknown("codex", now)


_CLOCK = re.compile(r"resets?\s+(?:at\s+)?(?:(?:on\s+)?(?P<mon>[A-Z][a-z]{2})[a-z]*\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s*(?:at\s+)?)?"
                    r"(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>[ap]m)", re.I)
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _reset_after(text, entry_at):
    """The reset time a limit-hit message names ("resets 3:20pm", "resets Dec 12, 3pm"), as a UTC datetime: the local
    clock time's next occurrence after the entry's own time, or the named date. None when the text has none."""
    m = _CLOCK.search(text)
    if not m:
        return None
    hour, minute = int(m["hour"]) % 12 + (12 if m["ampm"].lower() == "pm" else 0), int(m["min"] or 0)
    if int(m["hour"]) > 12 or minute > 59:
        return None
    local = entry_at.astimezone()  # the laptop's own clock, the one the message was written in
    try:
        if m["mon"] and m["mon"].lower() in _MONTHS:
            cand = datetime(local.year, _MONTHS[m["mon"].lower()], int(m["day"]), hour, minute)
            if cand.astimezone() <= entry_at:
                cand = cand.replace(year=cand.year + 1)
        else:
            cand = datetime(local.year, local.month, local.day, hour, minute)
            if cand.astimezone() <= entry_at:
                cand += timedelta(days=1)
        return cand.astimezone().astimezone(timezone.utc)
    except ValueError:
        return None


def _transcript_files(dirs) -> list:
    found = []
    for d in dirs or []:
        try:
            for e in os.scandir(d):
                if e.name.endswith(".jsonl") and e.is_file():
                    found.append(e.path)
                elif e.is_dir(follow_symlinks=False):
                    found.extend(f.path for f in os.scandir(e.path) if f.name.endswith(".jsonl") and f.is_file())
        except OSError:
            continue
    return _newest(found, LIMIT_SCAN_FILES)


def _limit_hit(dirs):
    """`(entry time, reset time)` of the newest limit-hit error entry in the newest few transcripts, or None. Only
    entries flagged `isApiErrorMessage` are looked at, only for the time they name; no text is kept."""
    best = None
    for path in _transcript_files(dirs):
        for line in _tail_lines(path):
            if '"isApiErrorMessage"' not in line or "limit" not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or entry.get("isApiErrorMessage") is not True:
                continue
            at = _parse_time(entry.get("timestamp"))
            content = (entry.get("message") or {}).get("content") if isinstance(entry.get("message"), dict) else None
            texts = [c.get("text") for c in content if isinstance(c, dict)] if isinstance(content, list) else [content]
            text = " ".join(t for t in texts if isinstance(t, str))
            if at is None or "limit" not in text.lower():
                continue
            reset = _reset_after(text, at)
            if reset and (best is None or at > best[0]):
                best = (at, reset)
    return best


def _read_status(path):
    """`(at, [(used, reset)])` from the status file, or None when it is missing or not what `statusline` wrote."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    at = _parse_time(data.get("at")) if isinstance(data, dict) else None
    limits = data.get("rate_limits") if isinstance(data, dict) else None
    if at is None or not isinstance(limits, dict):
        return None
    windows = []
    for name in ("five_hour", "seven_day"):
        w = limits.get(name)
        used = _number(w.get("used_percentage")) if isinstance(w, dict) else None
        if used is not None:
            windows.append((used, _epoch(w.get("resets_at"))))
    return at, windows


def read_claude(status_file, transcripts_dirs, now) -> dict:
    """Claude Code's room: the file `status_file` (where `statusline` wrote the last status line's
    `rate_limits.five_hour` and `.seven_day` `used_percentage` and `resets_at`) and, for a limit hit, the
    "You've hit your ... limit - resets 3:20pm" error entries (`isApiErrorMessage`) in the transcripts under
    `transcripts_dirs` (a list of folders: a project's transcript folder, or a folder of them such as
    `~/.claude/projects`; the time has no date and is the local clock). Returns `{"tool": "claude", "reading",
    "left", "at", "resets_at"}` as `read_codex` does: `left` from the file (100 minus the highest
    `used_percentage` of a window not yet reset), `near` when below `NEAR_BELOW` or when a limit-hit entry is
    newer than the file and its reset time has not come, `unknown` when neither source gives a reading or the
    file is older than `STALE_HOURS` (a limit hit alone has `left` 0 and `near`). `at` is when the source was
    written, not `now` (`now` for `unknown`). Opens the one status file and only the newest `LIMIT_SCAN_FILES`
    transcript files, the last `TAIL_BYTES` of each, and keeps only a time from a flagged error entry: no text,
    path or account. Never raises on a missing or bad file."""
    try:
        status = _read_status(status_file)
        if status and now - status[0] > timedelta(hours=STALE_HOURS):
            status = None
        hit = _limit_hit(transcripts_dirs)
        if hit and not (hit[1] > now and (status is None or hit[0] > status[0])):
            hit = None
        if hit:
            return {"tool": "claude", "reading": "near", "left": 0, "at": _text(hit[0]), "resets_at": _text(hit[1])}
        if not status or not status[1]:
            return _unknown("claude", now)
        left, resets = _windows_left(status[1], now)
        return {"tool": "claude", "reading": "near" if left < NEAR_BELOW else "room", "left": left,
                "at": _text(status[0]), "resets_at": _text(resets) if resets else None}
    except Exception:
        return _unknown("claude", now)


def coarse(readings: list[dict]) -> list[dict]:
    """The records to write: one `{"tool", "reading", "left", "at"}` per tool in `readings` (no `resets_at`),
    `left` rounded down to a multiple of 10 (or None), `reading` one of `READINGS`, `at` the reading's own time.
    A reading whose `left` is below `NEAR_BELOW` is `near`; an `unknown` reading has `left` None; a tool with no
    reading in `readings` is not listed (an `unknown` reading is a reading and is listed). A dict
    with any other key has the key left out; nothing but those four fields ever goes on.
    A writer sends `tool`, `reading` and `left` only (the gatekeeper sets a `Room`'s `at` itself); `at` stays here
    so `up` can tell whether a reading is a new one, and the first reading of a tool wins when a tool is listed twice."""
    out, seen = [], set()
    for r in readings:
        tool = r.get("tool") if isinstance(r, dict) else None
        if tool not in TOOLS or tool in seen:
            continue
        seen.add(tool)
        reading, left = r.get("reading"), _number(r.get("left"))
        if reading not in READINGS:
            reading = "unknown"
        if reading == "unknown" or left is None:
            left = None
        else:
            left = max(0, min(100, int(left // 10 * 10)))
            if r.get("left") < NEAR_BELOW:
                reading = "near"
        out.append({"tool": tool, "reading": reading, "left": left, "at": r.get("at")})
    return out


def status_file(copy_dir):
    """Where Claude Code's status line command writes what it is given: a file inside the laptop's kit folder
    (`copy_dir`'s own folder, the one that is never synced), as a `pathlib.Path`. The path only; nothing is read
    or made here."""
    return Path(copy_dir) / STATUS_FILE_NAME


def _used_percent(data):
    """How much of the conversation window is used, a whole number 0..100, from the status line input: its
    `context_window.used_percentage`, else the input tokens now held (`current_usage`: input, cache creation and cache
    read) over `context_window_size`; None when neither is there."""
    window = data.get("context_window")
    if not isinstance(window, dict):
        return None
    used = _number(window.get("used_percentage"))
    if used is None:
        usage, size = window.get("current_usage"), _number(window.get("context_window_size"))
        if not isinstance(usage, dict) or not size or size <= 0:
            return None
        parts = [_number(usage.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        if all(p is None for p in parts):
            return None
        used = 100 * sum(p for p in parts if p is not None) / size
    return int(max(0, min(100, used)))


def _record_context(data, copy_dir) -> None:
    """With the switch `fresh_helper` on, write how full this session's conversation is where `freshhelper.fullness`
    reads it (`<copy>/context/<agent id>.json`: the time and the percent, nothing else). Never raises."""
    try:
        from . import freshhelper, switches
        if not isinstance(data, dict) or not switches.is_on("fresh_helper", copy_dir):
            return
        used = _used_percent(data)
        session = data.get("session_id")
        if used is None or not isinstance(session, str) or not session:
            return
        from . import client
        name = client.copy_name(copy_dir)
        if not name:
            return
        freshhelper.write_fullness(copy_dir, freshhelper.agent_id_of(name, session), used)
    except Exception:
        pass


def statusline(stdin_json, copy_dir) -> str:
    """The status line command: `stdin_json` is the text Claude Code gives a status line command. Writes
    `rate_limits` (`five_hour` and `seven_day`, each `used_percentage` and `resets_at`) and the time to
    `status_file(copy_dir)` atomically (mode 600), and nothing else of the input (no path, session or account), and,
    with the switch `fresh_helper` on, the percent of the conversation used and the time to `<copy>/context/<agent id>.json`
    (`freshhelper.write_fullness`; nothing else of the input, and `hooks` is not imported), and
    returns the one short line for Claude Code to print: the product's display name and the room left
    (`All-Nighter room 70%`), or the display name alone when the input has no limits. Never raises: bad input
    writes nothing and returns the line without numbers."""
    from .name import DISPLAY_NAME
    try:
        data = json.loads(stdin_json)
        _record_context(data, copy_dir)
        limits = data["rate_limits"]
        now = datetime.now(timezone.utc)
        keep, windows = {}, []
        for name in ("five_hour", "seven_day"):
            w = limits.get(name)
            used = _number(w.get("used_percentage")) if isinstance(w, dict) else None
            if used is None:
                continue
            used = max(0, min(100, used))
            reset = _number(w.get("resets_at"))
            keep[name] = {"used_percentage": used, "resets_at": reset}
            windows.append((used, _epoch(reset)))
        if not keep:
            return DISPLAY_NAME
        path = status_file(copy_dir)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"at": _text(now), "rate_limits": keep}, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        left, _ = _windows_left(windows, now)
        return f"{DISPLAY_NAME} {STATUS_LABEL} {left}%"
    except Exception:
        return DISPLAY_NAME


def for_assign(rows: list[dict]) -> dict:
    """The plan's readings as `handout.assign`'s `laptops` input. `rows` are what `PageData.rooms()` returns,
    `{"copy", "tool", "reading", "left", "at"}` (the newest per laptop and tool; of two rows for one laptop and tool
    the later `at` is used). Returns
    `{copy: {"room": "room" | "near" | "unknown", "left": 0 to 100 or None, "holds": [], "lent": []}}` for every
    copy named in `rows`: the laptop's `room` is `room` when any of its tools reads `room`, else `unknown` when
    any reads `unknown`, else `near`; `left` is the most `left` among the tools that give the laptop's `room`
    (None when none does); `holds` and `lent` are empty lists for the caller to fill (the parts the laptop has
    and the parts it lent). Pure: reads and writes nothing."""
    newest = {}
    for r in rows:
        if not isinstance(r, dict) or not r.get("copy") or r.get("tool") not in TOOLS:
            continue
        key = (r["copy"], r["tool"])
        if key not in newest or str(r.get("at") or "") >= str(newest[key].get("at") or ""):
            newest[key] = r
    by_copy = {}
    for (copy, _), r in newest.items():
        by_copy.setdefault(copy, []).append(r)
    out = {}
    for copy, rs in by_copy.items():
        readings = [r["reading"] if r.get("reading") in READINGS else "unknown" for r in rs]
        room = "room" if "room" in readings else "unknown" if "unknown" in readings else "near"
        lefts = [r["left"] for r, g in zip(rs, readings) if g == room and _number(r.get("left")) is not None]
        out[copy] = {"room": room, "left": max(lefts) if lefts else None, "holds": [], "lent": []}
    return out
