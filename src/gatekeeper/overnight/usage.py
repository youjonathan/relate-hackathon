"""The usage cap: what Claude and Codex report, and helper-hours."""
from __future__ import annotations

import glob
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from .layout import OvernightError, RunPaths, parse_utc, read_json
from .procs import read_stamped

MIN_REPORTED_PERCENT = 75   # Claude Code reports its week only past this percent

WEEK = "seven_day"
ROOM = "room"               # the cap kind All-Nighter chooses itself (switch orchestrator_decides): a usage line for each account
TOOL_NAMES = {"claude": "Claude", "codex": "Codex"}

_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")
_HOURS = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*h?\s*$", re.IGNORECASE)
# Best effort: no real example of a hit limit was found, so the words are matched plainly.
_LIMIT_WORDS = re.compile(r"(usage|rate)[ -]limit|limit reached|hit your .{0,30}limit|quota", re.IGNORECASE)


def parse_cap(text: str) -> dict:
    """`6`, `6h` or `6.5` gives {"kind": "hours", "value": 6.5}; `80%` gives {"kind": "percent", "value": 80}.
    Raises OvernightError with one plain line for anything else, for 0, for more than 100%, and for a
    percent below what Claude reports (MIN_REPORTED_PERCENT). Every line names helper-hours first."""
    raw = str(text or "")
    found = _HOURS.match(raw)
    if found:
        value = float(found.group(1))
        if value <= 0:
            raise OvernightError("the cap in helper-hours must be more than 0, such as 6")
        return {"kind": "hours", "value": value}
    found = _PERCENT.match(raw)
    if found:
        value = float(found.group(1))
        if value <= 0 or value > 100:
            raise OvernightError("the cap must be helper-hours such as 6 (they work for any program); a percent cap is "
                                 f"possible only when Claude reports its week under this sign-in, from {MIN_REPORTED_PERCENT}% to 100%")
        if value < MIN_REPORTED_PERCENT:
            raise OvernightError(
                f"give helper-hours such as 6; Claude reports how full its week is only past {MIN_REPORTED_PERCENT}%, "
                f"so a percent cap below that cannot be checked")
        return {"kind": "percent", "value": int(value) if value == int(value) else value}
    raise OvernightError("the cap is helper-hours such as 6 (all helpers together); a percent cap is possible only "
                         "when Claude reports its week under this sign-in")


def keep_words(keep) -> str:
    """How much usage the room cap keeps free, in words: `a tenth`, `a quarter`, `half` or `35%`."""
    try:
        keep = int(keep)
    except (TypeError, ValueError):
        keep = 10
    return {10: "a tenth", 25: "a quarter", 50: "half"}.get(keep, f"{keep}%")


def cap_words(cap) -> str:
    """The cap in a sentence: `75% of Claude's week` or `6h of helper time` (all helpers together), or for the room
    cap `keeping a tenth of each account's usage free`; an empty line when the cap holds no number."""
    cap = cap if isinstance(cap, dict) else {}
    if cap.get("kind") == ROOM:
        return f"keeping {keep_words(cap.get('keep', 10))} of each account's usage free"  # stand-in words (picks page)
    try:
        value = f"{float(cap.get('value')):g}"
    except (TypeError, ValueError):
        return ""
    return f"{value}% of Claude's week" if cap.get("kind") == "percent" else f"{value}h of helper time"


def cap_clause(cap) -> str:
    """The cap as the end of a sentence about when the run stops: `at the cap of 6h of helper time`, or for the room cap
    `when every account is down to its usage line (keeping a tenth of each account's usage free)`."""
    if isinstance(cap, dict) and cap.get("kind") == ROOM:
        return f"when every account is down to its usage line ({cap_words(cap)})"  # stand-in words (picks page)
    return f"at the cap of {cap_words(cap)}"


def _json_pairs(pairs):
    """(stamp, parsed object) for each (stamp, line) pair that is a JSON object."""
    for when, line in pairs:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield when, obj


def _json_lines(stream: Path):
    """(stamp, parsed object) for each line of a stamped stream that is a JSON object."""
    return _json_pairs(read_stamped(stream))


def _iso(epoch) -> str | None:
    try:
        return datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def claude_readings(stream: Path) -> list[dict]:
    """The readings in a Claude helper's stream, oldest first, each
    {"at" (the line's stamp), "window" (such as seven_day or five_hour),
     "percent" (utilization x 100, or None when not given), "status", "resets_at" (UTC or None)}.

    Real shape of a `rate_limit_event` line: `rate_limit_info` with `status`, `resetsAt`, `rateLimitType` and
    `unifiedWindows`, a dict of each window's own `{"utilization", "resetsAt", "status"}` (such as
    `five_hour`; the week would be `seven_day`); there is no top-level `utilization`. Each window in
    `unifiedWindows` is its own reading. The top-level status, `utilization` and `resetsAt` belong to the
    window named by `rateLimitType` alone (an older shape has only these): that window is one reading, and
    it is rejected when either its own status or the top-level one is; another window with no status of its
    own has none. A top-level status that is not "rejected" and has no percent adds no reading when
    `unifiedWindows` gives some. A hit limit is a reading with status "rejected": either a
    `rate_limit_event` whose status is `rejected` for the window it names, or one window's own status (the
    status word is Claude's own), or, best effort since no real example was found, a `result` line that is an error (`is_error`,
    or `api_error_status` 429) whose text mentions a usage or rate limit; that reading has window
    "unknown" and percent 100."""
    return _readings_of(_json_lines(stream))


def _percent_of(util):
    return round(float(util) * 100, 2) if isinstance(util, (int, float)) and not isinstance(util, bool) else None


def _event_readings(when: str, info: dict) -> list[dict]:
    windows = info.get("unifiedWindows")
    windows = {str(k): v for k, v in windows.items() if isinstance(v, dict)} if isinstance(windows, dict) else {}
    status = str(info.get("status") or "")
    top_percent = _percent_of(info.get("utilization"))
    name = str(info.get("rateLimitType") or "unknown")
    out = []
    # the top-level form, when the window it names is not given on its own below
    if not windows or (name not in windows and (top_percent is not None or status == "rejected")):
        out.append({"at": when, "window": name, "percent": top_percent, "status": status,
                    "resets_at": _iso(info.get("resetsAt"))})
    for key, win in windows.items():
        percent = _percent_of(win.get("utilization"))
        own = str(win.get("status") or "")
        resets = win.get("resetsAt")
        if key == name:  # only the named window takes the top-level reading; it stays one reading
            if percent is None:
                percent = top_percent
            if resets is None:
                resets = info.get("resetsAt")
            own = "rejected" if "rejected" in (own, status) else own or status
        out.append({"at": when, "window": key, "percent": percent, "status": own, "resets_at": _iso(resets)})
    return out


def _readings_of(objects) -> list[dict]:
    out = []
    for when, obj in objects:
        kind = obj.get("type")
        if kind == "rate_limit_event":
            info = obj.get("rate_limit_info")
            if isinstance(info, dict):
                out.extend(_event_readings(when, info))
        elif kind == "result" and (obj.get("is_error") or obj.get("api_error_status") == 429):
            if _LIMIT_WORDS.search(str(obj.get("result") or "")):
                out.append({"at": when, "window": "unknown", "percent": 100.0,
                            "status": "rejected", "resets_at": None})
    return out


def codex_limit_hit(stream: Path) -> bool:
    """True when a Codex helper's stream shows its usage limit was reached. Best effort: no real example
    was found, so this is an `error` or `turn.failed` event (or an error item) whose message mentions a
    usage or rate limit, or a reached limit. Codex's startup warnings, which are also error items, do not
    mention one."""
    return _codex_hit_of(_json_lines(stream))


def _codex_hit_of(objects) -> bool:
    for _when, obj in objects:
        kind = obj.get("type")
        text = ""
        if kind == "error":
            text = str(obj.get("message") or "")
        elif kind == "turn.failed":
            err = obj.get("error")
            text = str(err.get("message") if isinstance(err, dict) else err or "")
        elif kind in ("item.completed", "item.started"):
            item = obj.get("item")
            if isinstance(item, dict) and item.get("type") == "error":
                text = str(item.get("message") or "")
        if text and _LIMIT_WORDS.search(text):
            return True
    return False


def time_of(text) -> datetime | None:
    """A UTC time text as a time; None when it is not text or cannot be read."""
    if not isinstance(text, str) or not text:
        return None
    try:
        return parse_utc(text)
    except (ValueError, TypeError, OverflowError):
        return None


def died_end(run: RunPaths, rec: dict, now: datetime) -> datetime | None:
    """Where a helper's time ends in a run whose runner is gone and which wrote no end for it: its wrapper's
    exit note time when there is one (the helper ended then, whenever the runner went); otherwise the later of
    the run's last heartbeat and the helper's last stream line. Never after `now`. None when none can be read
    (the helper then counts no time)."""
    from . import power
    seen = [beat["when"] for beat in power._read_heartbeats(run)[-1:]]
    if isinstance(rec.get("n"), int):
        ended = time_of((read_json(run.helper(rec["n"]).exit) or {}).get("at"))
        if ended is not None:
            return min(ended, now)
        for when, _line in reversed(read_stamped(run.helper(rec["n"]).stream)):
            found = time_of(when)
            if found is not None:
                seen.append(found)
                break
    return min(max(seen), now) if seen else None


def helper_hours(records: list[dict], now: datetime, died: RunPaths | None = None) -> float:
    """Helper-hours so far across `records` (helper records; running ones count up to `now`). A record whose
    start or end cannot be read as a time is left out. `died` is the run's folder when its runner is gone: a
    helper with no end time then counts to `died_end` instead of `now`."""
    total = 0.0
    for rec in records:
        start = time_of(rec.get("started_at"))
        if start is None:
            continue
        if rec.get("ended_at"):
            end = time_of(rec["ended_at"])
        elif died is not None:
            end = died_end(died, rec, now) or start
        else:
            end = now
        if end is None:
            continue
        total += max(0.0, (end - start).total_seconds())
    return total / 3600.0


def _to_exit_notes(run: RunPaths, records: list[dict]) -> list[dict]:
    """The records with each running helper that has an exit note ended at the note's time: a helper that ended
    on its own counts up to then, not up to now, while the run has not yet written its end."""
    out = []
    for rec in records:
        if not rec.get("ended_at") and isinstance(rec.get("n"), int):
            ended = time_of((read_json(run.helper(rec["n"]).exit) or {}).get("at"))
            if ended is not None:
                rec = {**rec, "ended_at": ended.strftime("%Y-%m-%dT%H:%M:%SZ")}
        out.append(rec)
    return out


def _read_lines(path: Path) -> list[dict]:
    out = []
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def _append(run: RunPaths, rows: list[dict], existing: list[dict]) -> None:
    """Adds the rows not already in usage.jsonl, whose rows `existing` holds as just read (the same at, source,
    kind, value and n is one row)."""
    seen = {(r.get("at"), r.get("source"), r.get("kind"), r.get("value"), r.get("n")) for r in existing}
    fresh = []
    for row in rows:
        key = (row["at"], row["source"], row["kind"], row["value"], row["n"])
        if key not in seen:
            seen.add(key)
            fresh.append(row)
    if fresh:
        run.usage.parent.mkdir(parents=True, exist_ok=True)
        with open(run.usage, "a", encoding="utf-8") as handle:
            for row in fresh:
                handle.write(json.dumps(row, sort_keys=True) + "\n")


def _shown(value: float) -> str:
    return f"{value:g}" if value == int(value) else f"{value:.1f}"


# What `check` has read of each stream so far, in this process: path -> {"offset", "readings", "codex",
# "codex_row"}. Each tick reads only the lines written since.
_SEEN: dict[str, dict] = {}


def _new_pairs(stream: Path, state: dict) -> list[tuple[str, str]]:
    """The stamped lines written to `stream` since `state["offset"]` (whole lines only); the offset moves on."""
    try:
        found = Path(stream).stat()
        size = found.st_size
        if size < state["offset"] or state.get("ino", found.st_ino) != found.st_ino:
            state.update(offset=0, readings=[], codex=False)  # the file was replaced: read it again from the start
        state["ino"] = found.st_ino
        if size == state["offset"]:
            return []
        with open(stream, "rb") as handle:
            handle.seek(state["offset"])
            data = handle.read(size - state["offset"])
    except OSError:
        return []
    end = data.rfind(b"\n")
    if end < 0:
        return []
    state["offset"] += end + 1
    out = []
    for line in data[:end].decode("utf-8", errors="replace").splitlines():
        when, tab, rest = line.partition("\t")
        out.append((when, rest) if tab else ("", line))
    return out


def _window_name(window: str) -> str:
    return {"five_hour": "5-hour", "seven_day": "week", "unknown": "usage"}.get(window, window.replace("_", " "))


def room_lefts(copy_root, project, environ, now) -> dict:
    """{tool: percent of the account's usage left, rounded down to a ten, or None} read from this laptop's own Claude
    Code and Codex files (`room.read_claude`, `room.read_codex`, then `room.coarse`). Local files only; never raises: a
    reading that cannot be taken is None."""
    from .. import room
    try:
        home = environ.get("CODEX_HOME") or str(Path.home() / ".codex")
        base = Path(environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser() / "projects"
        name = re.sub(r"[^A-Za-z0-9]", "-", str(project))
        dirs = [str(p) for p in sorted(base.glob(glob.escape(name) + "*")) if p.is_dir()] if project else []
        found = room.coarse([room.read_codex(home, now), room.read_claude(room.status_file(copy_root), dirs, now)])
    except Exception:
        return {}
    return {r["tool"]: r["left"] for r in found}


STALE_MINUTES = 60   # a reading with no reset time is not believed longer than this


def _current(reading: dict, now: datetime) -> bool:
    """Whether a stream reading still holds at `now`: not once its window has reset; one with no reset time is believed
    for `STALE_MINUTES` after the line that gave it."""
    resets = time_of(reading.get("resets_at"))
    if resets is not None:
        return resets > now
    said = time_of(reading.get("at"))
    return said is None or (now - said).total_seconds() < STALE_MINUTES * 60


def stream_left(claude: list[dict], now: datetime | None = None) -> int | None:
    """100 minus the highest percent among the newest reading of each window in the Claude helpers' streams that still
    holds (`_current`), or None when no stream gave one."""
    now = now or datetime.now(timezone.utc)
    newest: dict[str, dict] = {}
    for reading in sorted((r for r in claude if r["percent"] is not None and _current(r, now)), key=lambda r: r["at"]):
        newest[reading["window"]] = reading
    if not newest:
        return None
    return max(0, int(100 - max(r["percent"] for r in newest.values())))


def tool_line(tool: str, left, hours_used: float, keep, hours) -> dict:
    """Where one tool stands against its usage line: `{"left", "hours", "at_line", "words"}`. A tool with a reading is at its
    line when `left <= keep`; a tool with none is at its line when its own helpers' helper-hours reach `hours`."""
    name = TOOL_NAMES.get(tool, tool)
    if left is not None:
        at_line = left <= keep
        words = f"{name} has {_shown(left)}% left" + (f", at or under the {_shown(keep)}% it keeps free" if at_line else "")
    else:
        at_line = hours_used >= hours
        words = (f"{name} gave no reading, so its helpers' {_shown(round(hours_used, 1))} of {_shown(hours)} helper-hours count"
                 + (", at the limit" if at_line else ""))
    return {"left": left, "hours": round(hours_used, 2), "at_line": at_line, "words": words}


_CHECK_LOCK = threading.RLock()  # the runner's main thread and its stop-check thread both call `check`


def check(run: RunPaths, settings: dict, records: list[dict], now: datetime, write: bool = True,
          room: dict | None = None, tools: list[str] | None = None) -> dict:
    """The runner's usage check (`_check` has the details), one caller at a time. `room` ({tool: left or None}, this laptop's
    own readings) and `tools` (the tools that run tonight) matter only for the room cap."""
    with _CHECK_LOCK:  # `_SEEN` and the usage file are changed by each call
        return _check(run, settings, records, now, write, room, tools)


def _check(run: RunPaths, settings: dict, records: list[dict], now: datetime, write: bool = True,
           room: dict | None = None, tools: list[str] | None = None) -> dict:
    """Returns {"over": bool, "line": str, "reading": dict|None, "codex_limit": bool, "claude_limit": str|None}.

    A percent cap: the newest reading of the week window (`seven_day`) across every Claude helper's
    stream; the cap is reached when it is at or past the cap. Readings of other windows (such as
    five_hour) are recorded in usage.jsonl and never compared with the cap. An hours cap: `helper_hours`
    at or past it. Under either cap kind a "rejected" reading of any window is Claude's own word that a
    limit was reached: "claude_limit" then holds that window's name (such as "5-hour") and `line` says so;
    it does not by itself make `over` true (other helpers may go on). A Codex limit is said in `line` and
    in "codex_limit" and does not by itself make `over` true. Each new reading is added once to
    usage.jsonl (not with `write=False`, for a caller that is not the runner: the Agents screen's Start only
    asks whether the cap is reached). Each stream is read only from where the last call stopped.

    The room cap (`{"kind": "room", "keep", "hours", "tools"}`) adds "tools": {tool: `tool_line`} for each tool in `tools`
    (default: the cap's own): a tool's `left` is the smaller of this laptop's own reading (`room`) and, for Claude, 100 minus
    the highest window percent in the helpers' streams; the run is `over` when every one of those tools is at its line."""
    cap = settings.get("cap") or {}
    rows, claude, codex_hit = [], [], False
    for rec in records:
        n = int(rec.get("n") or 0)
        stream = run.helper(n).stream
        state = _SEEN.setdefault(str(stream), {"offset": 0, "readings": [], "codex": False})
        pairs = _new_pairs(stream, state)
        if pairs:
            objects = list(_json_pairs(pairs))
            if rec.get("program") == "codex":
                if not state["codex"] and _codex_hit_of(objects):
                    state["codex"] = True
                    rows.append({"at": pairs[-1][0], "source": "codex", "kind": "limit-reached", "value": 1, "n": n})
            else:
                for reading in _readings_of(objects):
                    reading["n"] = n
                    state["readings"].append(reading)
                    if reading["status"] == "rejected":
                        rows.append({"at": reading["at"], "source": "claude", "kind": "rejected",
                                     "value": reading["percent"], "n": n})
                    elif reading["percent"] is not None:
                        rows.append({"at": reading["at"], "source": "claude", "kind": reading["window"],
                                     "value": reading["percent"], "n": n})
        if rec.get("program") == "codex":
            codex_hit = codex_hit or state["codex"]
        else:
            claude.extend(state["readings"])
    hours = helper_hours(_to_exit_notes(run, records), now)
    if write:  # usage.jsonl is read once per call, and only by a caller that writes to it
        rows.append({"at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "hours",
                     "kind": "helper-hours", "value": round(hours, 2), "n": 0})
        existing = _read_lines(run.usage)
        last_hours = [r for r in existing if r.get("source") == "hours"]
        if last_hours and last_hours[-1].get("value") == rows[-1]["value"]:
            rows.pop()
        _append(run, [r for r in rows if r["at"]], existing)

    week = sorted((r for r in claude if r["window"] == WEEK and r["percent"] is not None),
                  key=lambda r: r["at"])
    rejected = sorted((r for r in claude if r["status"] == "rejected"), key=lambda r: r["at"])
    limit_window = _window_name(rejected[-1]["window"]) if rejected else None
    value = cap.get("value", 0)
    tail = "; Codex has reached its usage limit" if codex_hit else ""
    out = {"over": False, "line": "", "reading": None, "codex_limit": codex_hit, "claude_limit": limit_window}
    limit_text = f"Claude's {limit_window} limit was reached" if limit_window else ""
    if cap.get("kind") == ROOM:
        names = list(tools) if tools is not None else list(cap.get("tools") or {})
        keep, allowed = cap.get("keep", 10), cap.get("hours", 6.0)
        per = {}
        for tool in names:
            lefts = [r for r in [(room or {}).get(tool), stream_left(claude, now) if tool == "claude" else None] if r is not None]
            own = [r for r in _to_exit_notes(run, records) if (r.get("program") or "claude") == tool]
            per[tool] = tool_line(tool, min(lefts) if lefts else None, helper_hours(own, now), keep, allowed)
        over = bool(per) and all(p["at_line"] for p in per.values())
        line = "; ".join(p["words"] for p in per.values()) + (", every account is at its usage line" if over else "")
        out.update(over=over, tools=per, reading={"kind": ROOM, "value": {t: p["left"] for t, p in per.items()}})
    elif cap.get("kind") == "hours":
        over = hours >= value
        line = f"{hours:.1f} helper-hours of {_shown(value)}" + (", at or past the cap" if over else "")
        out.update(over=over, reading={"kind": "hours", "value": round(hours, 2)})
    elif week:
        percent = week[-1]["percent"]
        over = percent >= value
        line = (f"Claude's week is at {_shown(round(percent))}%, "
                + (f"at or past the cap of {_shown(value)}%" if over else f"under the cap of {_shown(value)}%"))
        out.update(over=over, reading=week[-1])
    else:
        line = "" if limit_text else f"no reading from Claude yet: it reports only past {MIN_REPORTED_PERCENT}%"
        out["reading"] = rejected[-1] if rejected else None
    if limit_text:
        line = f"{line}; {limit_text}" if line else limit_text
    out["line"] = line + tail
    return out


def newest_readings(run: RunPaths, records: list[dict]) -> dict:
    """What the summary says of Claude's usage, read from every Claude helper's stream:
    {"week": the newest `seven_day` reading with a percent or None, "five_hour": the same for the 5-hour
    window}. Newest by the line's stamp."""
    found = []
    for rec in records:
        if rec.get("program") == "codex" or not isinstance(rec.get("n"), int):
            continue
        found.extend(r for r in claude_readings(run.helper(rec["n"]).stream) if r["percent"] is not None)
    found.sort(key=lambda r: r["at"])
    return {"week": next((r for r in reversed(found) if r["window"] == WEEK), None),
            "five_hour": next((r for r in reversed(found) if r["window"] == "five_hour"), None)}


def _last_stamp(stream: Path) -> str:
    lines = read_stamped(stream)
    return lines[-1][0] if lines else ""
