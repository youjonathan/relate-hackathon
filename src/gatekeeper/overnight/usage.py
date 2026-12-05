"""The usage cap: what Claude and Codex report, and helper-hours."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .layout import OvernightError, RunPaths, parse_utc
from .procs import read_stamped

MIN_REPORTED_PERCENT = 75   # Claude Code reports its week only past this percent

WEEK = "seven_day"

_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")
_HOURS = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*h\s*$", re.IGNORECASE)
# Best effort: no real example of a hit limit was found, so the words are matched plainly.
_LIMIT_WORDS = re.compile(r"(usage|rate)[ -]limit|limit reached|hit your .{0,30}limit|quota", re.IGNORECASE)


def parse_cap(text: str) -> dict:
    """`80%` gives {"kind": "percent", "value": 80}; `6h` or `6.5h` gives {"kind": "hours", "value": 6.5}.
    Raises OvernightError with one plain line for anything else, for 0, for more than 100%, and for a
    percent below what Claude reports (MIN_REPORTED_PERCENT)."""
    raw = str(text or "")
    found = _PERCENT.match(raw)
    if found:
        value = float(found.group(1))
        if value <= 0 or value > 100:
            raise OvernightError("the cap must be more than 0% and at most 100%, such as 80%")
        if value < MIN_REPORTED_PERCENT:
            raise OvernightError(
                f"Claude reports how full its week is only past {MIN_REPORTED_PERCENT}%, so a cap below that "
                f"cannot be checked; give {MIN_REPORTED_PERCENT}% or more, or a number of hours such as 6h")
        return {"kind": "percent", "value": int(value) if value == int(value) else value}
    found = _HOURS.match(raw)
    if found:
        value = float(found.group(1))
        if value <= 0:
            raise OvernightError("the cap in hours must be more than 0, such as 6h")
        return {"kind": "hours", "value": value}
    raise OvernightError("the cap is a percent of Claude's week such as 80%, or helper-hours such as 6h")


def _json_lines(stream: Path):
    """(stamp, parsed object) for each line of a stamped stream that is a JSON object."""
    for when, line in read_stamped(stream):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield when, obj


def _iso(epoch) -> str | None:
    try:
        return datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def claude_readings(stream: Path) -> list[dict]:
    """The readings in a Claude helper's stream, oldest first, each
    {"at" (the line's stamp), "window" (`rateLimitType`, such as seven_day or five_hour),
     "percent" (utilization x 100, or None when not given), "status", "resets_at" (UTC or None)}.

    One reading per `rate_limit_event` line (real shape: `rate_limit_info` with `status`, `resetsAt`,
    `rateLimitType`, `utilization`; seen only with status `allowed_warning`, as Claude reports only
    past 75%). A hit limit is a reading with status "rejected": either a `rate_limit_event` whose status
    is `rejected` (the status word is Claude's own), or, best effort since no real example was found, a
    `result` line that is an error (`is_error`, or `api_error_status` 429) whose text mentions a usage or
    rate limit; that reading has window "unknown" and percent 100."""
    out = []
    for when, obj in _json_lines(stream):
        kind = obj.get("type")
        if kind == "rate_limit_event":
            info = obj.get("rate_limit_info")
            if not isinstance(info, dict):
                continue
            util = info.get("utilization")
            out.append({
                "at": when,
                "window": str(info.get("rateLimitType") or "unknown"),
                "percent": round(float(util) * 100, 2) if isinstance(util, (int, float)) else None,
                "status": str(info.get("status") or ""),
                "resets_at": _iso(info.get("resetsAt")),
            })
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
    for _when, obj in _json_lines(stream):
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


def helper_hours(records: list[dict], now: datetime) -> float:
    """Helper-hours so far across `records` (helper records; running ones count up to `now`)."""
    total = 0.0
    for rec in records:
        if not rec.get("started_at"):
            continue
        start = parse_utc(rec["started_at"])
        end = parse_utc(rec["ended_at"]) if rec.get("ended_at") else now
        total += max(0.0, (end - start).total_seconds())
    return total / 3600.0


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


def _append(run: RunPaths, rows: list[dict]) -> None:
    """Adds the rows not already in usage.jsonl (the same at, source, kind, value and n is one row)."""
    seen = {(r.get("at"), r.get("source"), r.get("kind"), r.get("value"), r.get("n"))
            for r in _read_lines(run.usage)}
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


def check(run: RunPaths, settings: dict, records: list[dict], now: datetime) -> dict:
    """Returns {"over": bool, "line": str, "reading": dict|None, "codex_limit": bool}.

    A percent cap: the newest reading of the week window (`seven_day`) across every Claude helper's
    stream; the cap is reached when it is at or past the cap, or when any reading of any window is
    "rejected". Readings of other windows (such as five_hour) are recorded in usage.jsonl and never
    compared with the cap. An hours cap: `helper_hours` at or past it. A Codex limit is said in `line`
    and in "codex_limit" and does not by itself make `over` true. Each new reading is added once to
    usage.jsonl."""
    cap = settings.get("cap") or {}
    rows, claude, codex_hit = [], [], False
    for rec in records:
        n = int(rec.get("n") or 0)
        stream = run.helper(n).stream
        if rec.get("program") == "codex":
            if codex_limit_hit(stream):
                codex_hit = True
                rows.append({"at": _last_stamp(stream), "source": "codex", "kind": "limit-reached",
                             "value": 1, "n": n})
            continue
        for reading in claude_readings(stream):
            reading["n"] = n
            claude.append(reading)
            if reading["status"] == "rejected":
                rows.append({"at": reading["at"], "source": "claude", "kind": "rejected",
                             "value": reading["percent"], "n": n})
            elif reading["percent"] is not None:
                rows.append({"at": reading["at"], "source": "claude", "kind": reading["window"],
                             "value": reading["percent"], "n": n})
    hours = helper_hours(records, now)
    rows.append({"at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "hours",
                 "kind": "helper-hours", "value": round(hours, 2), "n": 0})
    last = _read_lines(run.usage)
    last_hours = [r for r in last if r.get("source") == "hours"]
    if last_hours and last_hours[-1].get("value") == rows[-1]["value"]:
        rows.pop()
    _append(run, [r for r in rows if r["at"]])

    week = sorted((r for r in claude if r["window"] == WEEK and r["percent"] is not None),
                  key=lambda r: r["at"])
    rejected = [r for r in claude if r["status"] == "rejected"]
    latest = week[-1] if week else (rejected[-1] if rejected else None)
    value = cap.get("value", 0)
    tail = "; Codex has reached its usage limit" if codex_hit else ""
    if cap.get("kind") == "hours":
        over = hours >= value
        line = f"{hours:.1f} helper-hours of {_shown(value)}" + (", at or past the cap" if over else "") + tail
        return {"over": over, "line": line, "reading": {"kind": "hours", "value": round(hours, 2)},
                "codex_limit": codex_hit}
    if rejected:
        reading = rejected[-1]
        return {"over": True, "line": "Claude says its usage limit was reached" + tail, "reading": reading,
                "codex_limit": codex_hit}
    if latest is None:
        line = f"no reading from Claude yet: it reports only past {MIN_REPORTED_PERCENT}%"
        return {"over": False, "line": line + tail, "reading": None, "codex_limit": codex_hit}
    percent = latest["percent"]
    over = percent >= value
    line = (f"Claude's week is at {_shown(round(percent))}%, "
            + (f"at or past the cap of {_shown(value)}%" if over else f"under the cap of {_shown(value)}%"))
    return {"over": over, "line": line + tail, "reading": latest, "codex_limit": codex_hit}


def _last_stamp(stream: Path) -> str:
    lines = read_stamped(stream)
    return lines[-1][0] if lines else ""
