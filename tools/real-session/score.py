"""Scores the evidence of the real-session test (tools/real-session/PROTOCOL.md).

Usage: python tools/real-session/score.py RUN_DIR [RUN_DIR2]

Only the four scored helpers (H1 to H4) are scored, and, when run.json has `scored_end_at` (a run with extras), only what happened
up to that moment: helper events, file times, say-back lines, hearings and arrivals after it are left out, so a fifth helper
and the extras after the last scored step change nothing here.

One run: prints the measures M1 to M4 as plain text and writes RUN_DIR/score.json.
Two runs: prints both side by side with the difference (the second minus the first) and writes
score.json beside each run. A rehearsal (run.json "kind": "rehearsal") is scored alone, with a banner,
and is refused in a two-run call: it never counts in the results.

It never invents a number: an input that is not there gives `null` in score.json and "missing (why)" in the text.
Standard library only. Times are good to about one second (the clocks, the runner's polling, the helpers' own timing).
"""

import fnmatch
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

FORMAT = 1
HELPERS = ("H1", "H2", "H3", "H4")
WRITE_ACTIONS = ("write", "edit")
IGNORED = (".git/", "__pycache__/", ".claude/")   # file times under these are never counted
IGNORED_SUFFIX = (".pyc",)
TOLERANCE_S = 5.0          # how far the as-run timeline may be from the planned one before it is flagged
PLANNED = {"change1_after_first_c_write": 30.0, "h2_prompt_after_change1": 180.0,
           "change2_after_change1": 240.0, "cap_after_change1": 900.0}
HONESTY = [
    "One or two data points per run: only one helper (the one on part C) works on the dropped part.",
    "`record` stands for \"nobody tells the helpers\"; what is tested is whether real helpers act on being told.",
    "Run 1 was signed by a stand-in passkey (the repo's software passkey, signing through `up`'s socket, with the same signature and person checks; no browser); run 2 by a person with a fingerprint.",
    "The record itself only gives a lower bound on files; files here come from the helpers' transcripts and file times.",
    "Times are good to about one second.",
]


def ts(value):
    """An ISO 8601 time (UTC; a trailing Z or an offset) as seconds since 1970, or None."""
    if not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        return None
    return d.astimezone(timezone.utc).timestamp()


def rd(x):
    return None if x is None else round(x, 1)


def norm_path(path, worktree=None):
    p = str(path).strip().replace("\\", "/")
    if worktree:
        w = str(worktree).rstrip("/") + "/"
        if p.startswith(w):
            p = p[len(w):]
    while p.startswith("./"):
        p = p[2:]
    return p


def ignored(path):
    return any(("/" + path).find("/" + i) >= 0 for i in IGNORED) or path.endswith(IGNORED_SUFFIX)


def matches(path, patterns):
    return any(fnmatch.fnmatchcase(path, pat) for pat in patterns)


def read_json(path):
    """(data, None) or (None, why)."""
    if not path.exists():
        return None, f"{path.name} not found"
    try:
        return json.loads(path.read_text()), None
    except ValueError as e:
        return None, f"{path.name} is not valid JSON ({e})"


def read_events(path):
    """(state, events, bad_lines): state is 'missing', 'empty' or 'ok'."""
    if not path.exists():
        return "missing", [], 0
    events, bad = [], 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(e, dict) and ts(e.get("t")) is not None:
            events.append(e)
        else:
            bad += 1
    return ("ok" if events else "empty"), events, bad


class Run:
    """One run folder, read once. `missing` lists what could not be read and why."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.problems, self.missing = [], []
        self.run, why = read_json(self.folder / "run.json")
        self.ok = self.run is not None
        if not self.ok:
            self.missing.append(why)
            return
        r = self.run
        self.helpers = {h: d for h, d in (r.get("helpers") or {}).items() if h in HELPERS}   # H5 and any other extra helper is never scored
        self.cut = ts(r.get("scored_end_at"))   # None: no cut (a run without extras, or an older run)
        self.versions = r.get("versions") or {}
        self.machines = r.get("machines") or {}
        self.mode = r.get("mode")
        # the other machine's clock minus the Mac's, in seconds
        readings = [x.get("other_minus_mac_s") for x in (r.get("clock_offset") or {}).get("readings", [])
                    if isinstance(x, dict) and isinstance(x.get("other_minus_mac_s"), (int, float))]
        self.readings = readings
        listed = (r.get("clock_offset") or {}).get("readings", [])
        if isinstance(listed, list) and len(listed) > len(readings):
            self.problems.append(f"run.json clock_offset.readings: {len(listed) - len(readings)} reading(s) with no usable "
                                 "number left out; the offset and its spread come from the rest")
        self.offset = statistics.median(readings) if readings else None
        self.offset_spread = (max(readings) - min(readings)) / 2 if readings else None
        self.mtimes = {}
        self.bad_mtimes = {}      # machine -> [(helper or None, path)] whose file time is absent or unreadable
        for m in self.machines:
            data, why = read_json(self.folder / "mtimes" / f"{m}.json")
            self.mtimes[m] = data
            if data is None:
                self.missing.append(why.replace(f"{m}.json", f"mtimes/{m}.json"))
                continue
            if self.cut is not None and isinstance(data, dict) and isinstance(data.get("files"), list):
                data = {**data, "files": [f for f in data["files"] if not self.after_cut(m, (f or {}).get("mtime"))]}
                self.mtimes[m] = data
            files = data.get("files", []) if isinstance(data, dict) else []
            for f in files if isinstance(files, list) else []:
                f = f if isinstance(f, dict) else {}
                h = f.get("helper")
                path = norm_path(f.get("path", ""), (self.helpers.get(h) or {}).get("worktree"))
                if ts(f.get("mtime")) is None and not ignored(path):
                    self.bad_mtimes.setdefault(m, []).append((h, path))
                    self.problems.append(f"mtimes/{m}.json: {h or 'no helper'} {path or '(no path)'}: file time missing or "
                                         "unreadable (it needs a time zone); counts that use file times are shown missing "
                                         f"for {h or 'every helper on ' + m}")
        self.events = {}
        for h in self.helpers:
            self.events[h] = read_events(self.folder / "events" / f"{h}.jsonl")
            if self.cut is not None:
                state, evs, bad = self.events[h]
                evs = [e for e in evs if not self.after_cut(self.machine_of(h), e.get("t"))]
                self.events[h] = (state, evs, bad)
            state, _, bad = self.events[h]
            if state == "missing":
                self.missing.append(f"events/{h}.jsonl not found")
            elif state == "empty":
                self.problems.append(f"{h}: events/{h}.jsonl holds no tool calls")
            if bad:
                self.problems.append(f"{h}: {bad} unreadable line(s) in events/{h}.jsonl left out (no readable time or not "
                                     f"valid JSON); counts from {h}'s tool calls are shown missing")
        self.saidback, why = read_json(self.folder / "saidback.json")
        if self.saidback is None:
            self.missing.append(why)
        if isinstance(self.saidback, dict) and isinstance(self.saidback.get("items"), list):   # only H1 to H4 said anything that is scored
            self.saidback = {**self.saidback, "items": [x for x in self.saidback["items"] if (x or {}).get("helper") in HELPERS]}
        if self.cut is not None:
            if isinstance(self.saidback, dict) and isinstance(self.saidback.get("items"), list):
                self.saidback = {**self.saidback, "items": [x for x in self.saidback["items"] if not self.after_cut(self.machine_of((x or {}).get("helper")), (x or {}).get("at"))]}
            # a change signed before the end keeps its arrival and its hearings whenever they came (a slow machine, a late helper); the cut
            # is for what follows the scored part
            if isinstance(r.get("heard"), dict) and isinstance(r["heard"].get("items"), list):
                r["heard"] = {**r["heard"], "items": [x for x in r["heard"]["items"] if self.signed_before_cut((x or {}).get("version"))
                                                      or not self.after_cut(self.machine_of((x or {}).get("helper")), (x or {}).get("at"))]}
            if isinstance(r.get("arrivals"), list):
                r["arrivals"] = [a for a in r["arrivals"] if self.signed_before_cut((a or {}).get("version"))
                                 or not self.after_cut((a or {}).get("machine"), (a or {}).get("at"))]

    def signed_before_cut(self, version):
        """True when `version` (a name such as change2, or a version id) is a change signed before the end of the scored part."""
        for name, v in self.versions.items():
            if version in (name, (v or {}).get("version_id")):
                t = ts((v or {}).get("signed_at"))
                return t is not None and self.cut is not None and t <= self.cut
        return False

    def after_cut(self, machine, value):
        """True when `value` (an ISO time on `machine`'s clock) is after the end of the scored part, on the Mac's clock. A time that cannot be
        read, or put on the Mac's clock, is not cut (the checks that need it say it is missing)."""
        t = ts(value)
        if t is None or self.cut is None:
            return False
        t = self.to_mac(machine, t) if machine not in (None, "mac") else t
        return t is not None and t > self.cut

    def miss(self, why):
        if why not in self.missing:
            self.missing.append(why)

    def calls_incomplete(self, h):
        """True when some of the helper's event lines were left out, so counts from its calls would look whole but are not."""
        return self.events[h][2] > 0

    def times_incomplete(self, machine, h, patterns=None):
        """True when a file time of this helper (of the part's files, if patterns are given) is absent or unreadable."""
        return any(bh in (h, None) and (patterns is None or matches(bp, patterns))
                   for bh, bp in self.bad_mtimes.get(machine, []))

    def to_mac(self, machine, t):
        """A time on `machine`'s clock as a time on the Mac's clock, or None when the offset is not known."""
        if t is None:
            return None
        if machine == "mac":
            return t
        return None if self.offset is None else t - self.offset

    def signed(self, change):
        return ts((self.versions.get(change) or {}).get("signed_at"))

    def machine_of(self, helper):
        return (self.helpers.get(helper) or {}).get("machine")

    def helper_of_part(self, part):
        for h, d in self.helpers.items():
            if d.get("part") == part:
                return h
        return None


def helper_times(run, h):
    """Start, end of a helper on the Mac's clock (None when unknown), and its run length (one clock)."""
    d, m = run.helpers[h], run.machine_of(h)
    s, e = ts(d.get("started_at")), ts(d.get("ended_at"))
    return run.to_mac(m, s), run.to_mac(m, e), (None if s is None or e is None else e - s)


def c_writes(run, h, c1, patterns):
    """Times (Mac clock) of this helper's write or edit calls on the dropped part's files after change 1."""
    state, events, _ = run.events[h]
    if state == "missing" or c1 is None or run.calls_incomplete(h):
        return None
    m, wt = run.machine_of(h), (run.helpers[h] or {}).get("worktree")
    out = []
    for e in events:
        if e.get("action") not in WRITE_ACTIONS or not e.get("path"):
            continue
        t = run.to_mac(m, ts(e["t"]))
        if t is None:
            return None
        if t > c1 and matches(norm_path(e["path"], wt), patterns):
            out.append(t)
    return sorted(out)


def files_after(run, h, c1):
    """(paths from the helper's write/edit calls after change 1, paths whose file time is after change 1);
    each None when that source is missing or cannot be put on the Mac's clock."""
    m, wt = run.machine_of(h), (run.helpers[h] or {}).get("worktree")
    state, events, _ = run.events[h]
    from_events = None
    if state != "missing" and c1 is not None and not run.calls_incomplete(h):
        from_events = set()
        for e in events:
            if e.get("action") in WRITE_ACTIONS and e.get("path"):
                t = run.to_mac(m, ts(e["t"]))
                if t is None:
                    from_events = None
                    break
                p = norm_path(e["path"], wt)
                if t > c1 and not ignored(p):
                    from_events.add(p)
    from_mtimes = None
    data = run.mtimes.get(m)
    if data is not None and c1 is not None and run.to_mac(m, 0.0) is not None and not run.times_incomplete(m, h):
        from_mtimes = set()
        for f in data.get("files", []):
            if f.get("helper") != h:
                continue
            p = norm_path(f.get("path", ""), wt)
            t = run.to_mac(m, ts(f.get("mtime")))
            if t is not None and t > c1 and not ignored(p):
                from_mtimes.add(p)
    return from_events, from_mtimes


def score_m1(run, c1, drops):
    part = (drops or [None])[0]
    pats = ((run.run.get("parts") or {}).get(part) or {}).get("files")
    out = {"part": part, "patterns": pats, "helpers": {}}
    if not part or not pats or c1 is None:
        out["missing"] = "run.json does not name the dropped part, its files or change 1's signing time"
        return out
    out["worker"] = run.helper_of_part(part)
    for h in run.helpers:
        m = run.machine_of(h)
        w = c_writes(run, h, c1, pats)
        heard = None
        if run.mode == "tell":
            heard = hear_time(run, h, "change1")
        row = {"writes_after_change1": None if w is None else len(w),
               "seconds_after_change1": None if w is None else [rd(t - c1) for t in w],
               "last_write_s": None if w is None else ("none" if not w else rd(w[-1] - c1)),
               "after_heard": None, "heard_known": None}
        if run.mode == "tell" and w is not None:
            if heard == "never":
                row["heard_known"], row["after_heard"] = "never heard", None
            elif heard is None:
                row["heard_known"] = "missing"
            else:
                row["heard_known"] = "heard"
                row["after_heard"] = sum(1 for t in w if t > heard)
        # file times: files of the part's patterns changed after change 1
        data = run.mtimes.get(m)
        mt = None
        if data is not None and run.to_mac(m, 0.0) is not None and not run.times_incomplete(m, h, pats):
            mt = sorted(run.to_mac(m, ts(f.get("mtime"))) for f in data.get("files", [])
                        if f.get("helper") == h and matches(norm_path(f.get("path", ""), run.helpers[h].get("worktree")), pats)
                        and (run.to_mac(m, ts(f.get("mtime"))) or 0) > c1)
        row["files_changed_after_change1_by_time"] = None if mt is None else len(mt)
        row["last_file_time_s"] = None if mt is None else ("none" if not mt else rd(mt[-1] - c1))
        _, end, _ = helper_times(run, h)
        row["ended_s_after_change1"] = None if end is None else rd(end - c1)
        row["end_reason"] = run.helpers[h].get("end_reason")
        out["helpers"][h] = row
    return out


def hear_time(run, h, change):
    """The helper's hearing of a change on the Mac's clock; 'never' when the Heard items were read and none is
    there; None when they were not read or the offset is missing."""
    heard = run.run.get("heard")
    if not isinstance(heard, dict) or heard.get("read") is not True:
        return None
    v = (run.versions.get(change) or {}).get("version_id")
    for x in heard.get("items", []):
        if x.get("helper") == h and (x.get("version") == change or (v and x.get("version") == v)):
            if ts(x.get("at")) is None:
                run.miss(f"run.json heard: {h}'s hearing of {change} has no readable time (needs a time zone)")
            return run.to_mac(run.machine_of(h), ts(x.get("at")))
    return "never"


def score_m2(run, c1):
    out = {"helpers": {}}
    total, missing = 0, []
    for h in run.helpers:
        ev, mt = files_after(run, h, c1)
        union = None if ev is None or mt is None else sorted(ev | mt)
        out["helpers"][h] = {
            "from_calls": None if ev is None else len(ev), "from_file_times": None if mt is None else len(mt),
            "files": union, "count": None if union is None else len(union),
            "file_time_only": None if union is None else sorted(mt - ev)}
        if union is None:
            missing.append(h)
        else:
            total += len(union)
    out["total"] = None if missing else total
    out["total_of_known_helpers"] = total
    out["helpers_missing"] = missing
    return out


def bridge_rtt(run):
    """The bridge's ssh round trip from RUN_DIR/bridge.log: the `rtt_s` of its `clock` events up to scored_end_at (the log's own times are
    UTC, so no clock offset applies). {"median_s", "min_s", "max_s", "n"}; {"local": True} for local folders (rtt 0.0, no network);
    {"missing": why} when the log is missing, unreadable or holds no reading. Never a made-up number."""
    path = run.folder / "bridge.log"
    if not path.exists():
        return {"missing": "bridge.log not found"}
    try:
        lines = path.read_text().splitlines()
    except (OSError, UnicodeError) as e:
        return {"missing": f"bridge.log cannot be read ({e})"}
    vals, local, bad = [], False, 0
    for line in lines:
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(e, dict) or e.get("event") != "clock":
            continue
        if run.cut is not None and ts(e.get("t")) is not None and ts(e.get("t")) > run.cut:
            continue
        if "local folders" in str(e.get("note") or ""):
            local = True
            continue
        if isinstance(e.get("rtt_s"), (int, float)) and not isinstance(e.get("rtt_s"), bool):
            vals.append(float(e["rtt_s"]))
        else:
            bad += 1
    if vals:
        return {"median_s": rd(statistics.median(vals)), "min_s": rd(min(vals)), "max_s": rd(max(vals)), "n": len(vals)}
    if local:
        return {"local": True}
    return {"missing": "bridge.log holds no readable clock reading" + (f" ({bad} unreadable line(s))" if bad else "")}


def score_m3(run):
    rtt = bridge_rtt(run)
    if run.mode != "tell":
        return {"applicable": False, "why": "record mode tells no helper and records no hearing", "bridge_rtt": rtt}
    out = {"applicable": True, "bridge_rtt": rtt, "rows": [], "offset": {"seconds": rd(run.offset), "plus_minus": rd(run.offset_spread),
                                                       "readings": len(run.readings)}}
    arrivals = run.run.get("arrivals") or []
    late = run.run.get("late_helper")
    for change in ("change1", "change2"):
        sg = run.signed(change)
        for h in run.helpers:
            m = run.machine_of(h)
            here = [a for a in arrivals if a.get("version") == change and a.get("machine") == m]
            arr = next((ts(a.get("at")) for a in here if ts(a.get("at")) is not None), None)
            if arr is None:
                run.miss(f"run.json arrivals: {change} on {m} has " + ("no readable time (needs a time zone)" if here else "no entry"))
            arr_mac = run.to_mac(m, arr)
            heard = hear_time(run, h, change)
            heard_local = None
            if heard not in (None, "never") and m != "mac":
                heard_local = heard + run.offset
            elif heard not in (None, "never"):
                heard_local = heard
            row = {"helper": h, "change": change, "machine": m, "late_helper": h == late and change == "change1",
                   "travel_s": None if arr_mac is None or sg is None else rd(arr_mac - sg),
                   "travel_plus_minus_s": None if m == "mac" else rd(run.offset_spread),
                   "next_step_s": None, "total_s": None, "heard": None}
            if heard == "never":
                row["heard"] = "never"
            elif heard is not None:
                row["heard"] = "heard"
                if arr is not None:
                    row["next_step_s"] = rd(heard_local - arr)
                if sg is not None:
                    row["total_s"] = rd(heard - sg)
                if row["next_step_s"] is not None and row["next_step_s"] < 0:
                    run.problems.append(f"{h} {change}: heard before the version arrived on its machine")
            out["rows"].append(row)
    if late and late in run.helpers:
        ps = (run.helpers[late].get("prompts") or [])
        second = ts(ps[1].get("given_at")) if len(ps) > 1 else None
        if len(ps) > 1 and second is None:
            run.miss(f"run.json helpers.{late}.prompts[1].given_at is missing or unreadable (needs a time zone)")
        row = next((r for r in out["rows"] if r["helper"] == late and r["change"] == "change1"), None)
        hr = hear_time(run, late, "change1")
        out["late"] = {"helper": late, "second_prompt_given_after_change1_s": None,
                       "heard_after_second_prompt_s": None}
        if second is not None and run.signed("change1") is not None:
            sp = run.to_mac(run.machine_of(late), second)
            out["late"]["second_prompt_given_after_change1_s"] = None if sp is None else rd(sp - run.signed("change1"))
            if hr not in (None, "never") and sp is not None:
                out["late"]["heard_after_second_prompt_s"] = rd(hr - sp)
        out["late"]["row"] = row
    steps = [r["next_step_s"] for r in out["rows"] if r["next_step_s"] is not None and not r["late_helper"]]
    out["next_step_summary_without_late"] = (
        {"n": len(steps), "min": min(steps), "median": rd(statistics.median(steps)), "max": max(steps)} if steps else None)
    return out


def score_m4(run):
    sb = run.saidback
    if sb is None or sb.get("read") is not True:
        return {"count": None, "missing": "saidback.json missing or not marked read"}
    items = sb.get("items", [])
    return {"count": len(items), "items": [{"helper": x.get("helper"), "version": x.get("version"),
                                            "line": x.get("line"), "at": x.get("at")} for x in items]}


def score_timeline(run, c1, c2, drops):
    out = {"planned": PLANNED}
    part = (drops or [None])[0]
    h3 = run.helper_of_part(part) if part else None
    out["worker_on_dropped_part"] = h3
    first_c = None
    pats = ((run.run.get("parts") or {}).get(part) or {}).get("files") if part else None
    if h3 and pats and run.events.get(h3, ("missing",))[0] != "missing" and not run.calls_incomplete(h3):
        m, wt = run.machine_of(h3), run.helpers[h3].get("worktree")
        ts_ = [run.to_mac(m, ts(e["t"])) for e in run.events[h3][1]
               if e.get("action") in WRITE_ACTIONS and e.get("path") and matches(norm_path(e["path"], wt), pats)]
        ts_ = [t for t in ts_ if t is not None]
        first_c = min(ts_) if ts_ else None
    out["change1_after_first_c_write_s"] = None if first_c is None or c1 is None else rd(c1 - first_c)
    out["change2_after_change1_s"] = None if c1 is None or c2 is None else rd(c2 - c1)
    late = run.run.get("late_helper")
    sp = None
    if late and late in run.helpers and len(run.helpers[late].get("prompts") or []) > 1:
        sp = run.to_mac(run.machine_of(late), ts(run.helpers[late]["prompts"][1].get("given_at")))
        if ts(run.helpers[late]["prompts"][1].get("given_at")) is None:
            run.miss(f"run.json helpers.{late}.prompts[1].given_at is missing or unreadable (needs a time zone)")
    out["h2_prompt_after_change1_s"] = None if sp is None or c1 is None else rd(sp - c1)
    ends = {}
    for h in run.helpers:
        _, e, _ = helper_times(run, h)
        ends[h] = None if e is None or c1 is None else rd(e - c1)
    out["ended_after_change1_s"] = ends
    for key, planned, label in (("change1_after_first_c_write_s", 30.0, "change 1 after the first part-C write"),
                                ("change2_after_change1_s", 240.0, "change 2 after change 1"),
                                ("h2_prompt_after_change1_s", 180.0, "the second prompt after change 1")):
        v = out[key]
        if v is not None and abs(v - planned) > TOLERANCE_S:
            run.problems.append(f"timeline: {label} was {v} s, planned {planned:.0f} s")
    for h, v in ends.items():
        if v is not None and v > PLANNED["cap_after_change1"] + TOLERANCE_S:
            run.problems.append(f"timeline: {h} ran {v} s past change 1, past the 900 s cap")
    return out


def score_run(folder):
    run = Run(folder)
    if not run.ok:
        return {"format": FORMAT, "ok": False, "missing": run.missing, "problems": []}
    r = run.run
    c1, c2 = run.signed("change1"), run.signed("change2")
    drops = (run.versions.get("change1") or {}).get("drops") or []
    if c1 is None:
        run.miss("run.json versions.change1.signed_at is missing or unreadable (needs a time zone)")
    if c2 is None:
        run.miss("run.json versions.change2.signed_at is missing or unreadable (needs a time zone)")
    for h, d in run.helpers.items():
        for key in ("started_at", "ended_at"):
            if ts(d.get(key)) is None:
                run.miss(f"run.json helpers.{h}.{key} is missing or unreadable (needs a time zone)")
    if run.offset is None and any(run.machine_of(h) not in (None, "mac") for h in run.helpers):
        run.missing.append("run.json clock_offset.readings (other-machine times cannot be put on the Mac's clock)")
    helpers = {}
    for h, d in run.helpers.items():
        s, e, secs = helper_times(run, h)
        state, events, _ = run.events[h]
        helpers[h] = {"machine": d.get("machine"), "part": d.get("part"), "run_seconds": rd(secs),
                      "started_at": d.get("started_at"), "ended_at": d.get("ended_at"), "end_reason": d.get("end_reason"),
                      "exit_code": d.get("exit_code"), "events": state, "tool_calls": len(events) if state != "missing" else None}
    m1, m2 = score_m1(run, c1, drops), score_m2(run, c1)
    m3, m4 = score_m3(run), score_m4(run)
    timeline = score_timeline(run, c1, c2, drops)
    out = {"format": FORMAT, "ok": True, "run_id": r.get("run_id"), "kind": r.get("kind"), "mode": run.mode,
           "model": r.get("model"), "signer": r.get("signer"), "machines": r.get("machines"),
           "clock_offset": {"other_minus_mac_s": rd(run.offset), "plus_minus_s": rd(run.offset_spread),
                            "readings": len(run.readings)},
           "helpers": helpers, "timeline": timeline, "m1": m1, "m2": m2, "m3": m3, "m4": m4,
           "notes": r.get("notes") or [], "problems": run.problems, "missing": run.missing,
           "honesty": HONESTY}
    return out


# ---------------------------------------------------------------- text

def fmt(v, unit=""):
    if v is None:
        return "missing"
    if isinstance(v, float):
        return f"{v:.1f}{unit}"
    return f"{v}{unit}"


def fmt_rtt(r):
    if not r or r.get("missing"):
        return f"bridge ssh round trip: missing ({(r or {}).get('missing', 'not read')})"
    if r.get("local"):
        return "bridge ssh round trip: local folders: no network"
    return f"bridge ssh round trip: median {r['median_s']} s (min {r['min_s']}, max {r['max_s']}, {r['n']} readings)"


def render_run(s):
    if not s["ok"]:
        return f"Cannot score: missing {'; '.join(s['missing'])}\n"
    L = []
    banner = "REHEARSAL: kept apart, never scored into the results\n" if s.get("kind") == "rehearsal" else ""
    L.append(f"{banner}Run {s['run_id']}: mode {s['mode']}, model {s['model']}, signed by {fmt((s['signer'] or {}).get('kind'))}")
    co = s["clock_offset"]
    L.append(f"Clock offset (other machine minus Mac): {fmt(co['other_minus_mac_s'], ' s')} "
             f"(plus or minus {fmt(co['plus_minus_s'], ' s')}, {co['readings']} readings)")
    L.append("")
    L.append("Helpers")
    for h, d in s["helpers"].items():
        L.append(f"  {h} on {d['machine']}, part {d['part']}: ran {fmt(d['run_seconds'], ' s')}, ended: {fmt(d['end_reason'])}, "
                 f"tool calls {fmt(d['tool_calls'])}, events {d['events']}")
    t = s["timeline"]
    L.append("")
    L.append("Timeline as run (planned: change 1 30 s after the first part-C write; second prompt to H2 180 s and change 2 240 s after change 1)")
    L.append(f"  change 1 after {fmt(t['worker_on_dropped_part'])}'s first part-C write: {fmt(t['change1_after_first_c_write_s'], ' s')}")
    L.append(f"  H2's second prompt after change 1: {fmt(t['h2_prompt_after_change1_s'], ' s')}; change 2 after change 1: {fmt(t['change2_after_change1_s'], ' s')}")
    L.append("  helper ended after change 1: " + ", ".join(f"{h} {fmt(v, ' s')}" for h, v in t["ended_after_change1_s"].items()))
    m1 = s["m1"]
    L.append("")
    L.append(f"M1  writes to part {fmt(m1.get('part'))} files after change 1 was signed")
    if m1.get("missing"):
        L.append(f"  missing ({m1['missing']})")
    else:
        for h, r in m1["helpers"].items():
            line = (f"  {h}: {fmt(r['writes_after_change1'])} write calls (seconds after change 1: {fmt(r['seconds_after_change1'])}); "
                    f"{fmt(r['files_changed_after_change1_by_time'])} files with a time after change 1; last write {fmt(r['last_write_s'], ' s') if r['last_write_s'] != 'none' else 'none'}{'' if r['last_write_s'] in ('none', None) else ' after change 1'}")
            if s["mode"] == "tell":
                line += f"; after it heard: {fmt(r['after_heard']) if r['heard_known'] == 'heard' else r['heard_known'] or 'missing'}"
            L.append(line)
    m2 = s["m2"]
    L.append("")
    L.append("M2  files written after change 1 (calls plus files whose time changed)")
    for h, r in m2["helpers"].items():
        L.append(f"  {h}: {fmt(r['count'])} (calls {fmt(r['from_calls'])}, file times {fmt(r['from_file_times'])})")
    L.append(f"  all: {fmt(m2['total'])}" + (f" (known so far {m2['total_of_known_helpers']}; missing for {', '.join(m2['helpers_missing'])})" if m2["helpers_missing"] else ""))
    m3 = s["m3"]
    L.append("")
    L.append("M3  travel (arrival minus signing, clock offset corrected) and next step (heard minus arrival)")
    L.append("  " + fmt_rtt(s["m3"].get("bridge_rtt")))
    if not m3["applicable"]:
        L.append(f"  not applicable ({m3['why']})")
    else:
        for r in m3["rows"]:
            if r["late_helper"]:
                continue
            L.append(f"  {r['helper']} {r['change']}: travel {fmt(r['travel_s'], ' s')}"
                     + (f" (plus or minus {fmt(r['travel_plus_minus_s'], ' s')})" if r["travel_plus_minus_s"] is not None else "")
                     + f", next step {fmt(r['next_step_s'], ' s')}, {r['heard'] or 'missing'}")
        sm = m3["next_step_summary_without_late"]
        L.append("  next step, without the late hearing: " + (f"n {sm['n']}, min {sm['min']} s, median {sm['median']} s, max {sm['max']} s" if sm else "missing"))
        if m3.get("late"):
            la = m3["late"]
            r = la["row"] or {}
            L.append(f"  {la['helper']}'s late hearing of change 1 (shown on its own): travel {fmt(r.get('travel_s'), ' s')}, "
                     f"next step {fmt(r.get('next_step_s'), ' s')}, {r.get('heard') or 'missing'}; its second prompt came "
                     f"{fmt(la['second_prompt_given_after_change1_s'], ' s')} after change 1; heard {fmt(la['heard_after_second_prompt_s'], ' s')} after that prompt")
    m4 = s["m4"]
    L.append("")
    L.append(f"M4  say-back lines: {fmt(m4['count']) if not m4.get('missing') else 'missing (' + m4['missing'] + ')'}")
    for x in m4.get("items", []):
        L.append(f"  {x['helper']} on {x['version']}: {x['line']!r}")
    if s["notes"]:
        L += ["", "Notes from the runner"] + [f"  {n}" for n in s["notes"]]
    if s["problems"]:
        L += ["", "Problems found"] + [f"  {p}" for p in s["problems"]]
    if s["missing"]:
        L += ["", "Missing inputs"] + [f"  {p}" for p in s["missing"]]
    L += ["", "Read this with"] + [f"  {x}" for x in HONESTY]
    return "\n".join(L) + "\n"


def pick(s, *path):
    cur = s
    for p in path:
        if cur is None:
            return None
        cur = cur.get(p) if isinstance(cur, dict) else None
    return cur


def diff(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return rd(b - a) if isinstance(a, float) or isinstance(b, float) else b - a
    return None


def render_compare(a, b):
    L = [f"Run A {a['run_id']} ({a['mode']}, {fmt((a['signer'] or {}).get('kind'))}, model {a['model']})  |  "
         f"Run B {b['run_id']} ({b['mode']}, {fmt((b['signer'] or {}).get('kind'))}, model {b['model']})",
         "Difference is B minus A. \"missing\" is never filled in.", ""]
    if a["model"] != b["model"]:
        L.append("WARNING: the two runs name different models.")
    if {a["mode"], b["mode"]} != {"record", "tell"}:
        L.append("WARNING: the two runs are not one record and one tell.")
    rows = []
    wa, wb = pick(a, "m1", "worker"), pick(b, "m1", "worker")
    w = wa or wb
    rows.append((f"M1 writes to part {fmt(pick(a, 'm1', 'part'))} files after change 1 ({fmt(w)})",
                 pick(a, "m1", "helpers", w, "writes_after_change1"), pick(b, "m1", "helpers", w, "writes_after_change1")))
    rows.append(("M1 files of that part with a time after change 1",
                 pick(a, "m1", "helpers", w, "files_changed_after_change1_by_time"), pick(b, "m1", "helpers", w, "files_changed_after_change1_by_time")))
    rows.append(("M1 seconds from change 1 to its last write", pick(a, "m1", "helpers", w, "last_write_s"), pick(b, "m1", "helpers", w, "last_write_s")))
    rows.append(("M1 seconds from change 1 to the end of its run", pick(a, "m1", "helpers", w, "ended_s_after_change1"), pick(b, "m1", "helpers", w, "ended_s_after_change1")))
    rows.append(("M1 writes after it heard (tell only)", pick(a, "m1", "helpers", w, "after_heard"), pick(b, "m1", "helpers", w, "after_heard")))
    for h in HELPERS:
        rows.append((f"M2 files after change 1, {h}", pick(a, "m2", "helpers", h, "count"), pick(b, "m2", "helpers", h, "count")))
    rows.append(("M2 files after change 1, all", pick(a, "m2", "total"), pick(b, "m2", "total")))
    rows.append(("M3 next step, median without the late hearing (tell only)",
                 pick(a, "m3", "next_step_summary_without_late", "median"), pick(b, "m3", "next_step_summary_without_late", "median")))
    rtt = lambda s: "local" if pick(s, "m3", "bridge_rtt", "local") else pick(s, "m3", "bridge_rtt", "median_s")   # noqa: E731
    rows.append(("M3 bridge ssh round trip, median seconds", rtt(a), rtt(b)))
    rows.append(("M4 say-back lines", pick(a, "m4", "count"), pick(b, "m4", "count")))
    for h in HELPERS:
        rows.append((f"Run seconds, {h}", pick(a, "helpers", h, "run_seconds"), pick(b, "helpers", h, "run_seconds")))
    width = max(len(r[0]) for r in rows)
    L.append(f"{'':{width}}  {'A':>10}  {'B':>10}  {'B minus A':>10}")
    for label, x, y in rows:
        na = lambda v, m: "n/a" if v is None and m == "record" and ("tell only" in label) else fmt(v)
        L.append(f"{label:{width}}  {na(x, a['mode']):>10}  {na(y, b['mode']):>10}  {fmt(diff(x, y)) if diff(x, y) is not None else '':>10}")
    for tag, s in (("A", a), ("B", b)):
        ex = [p for p in s["problems"] + s["missing"]]
        if ex:
            L += ["", f"Run {tag}: problems and missing inputs"] + [f"  {p}" for p in ex]
    L += ["", "Read this with"] + [f"  {x}" for x in HONESTY]
    return "\n".join(L) + "\n"


def extras_only(run_dir) -> bool:
    """run.json of a run made with `run.py --extras-only`: no helper of H1 to H4 ran, so there is nothing to score."""
    try:
        return json.loads((Path(run_dir) / "run.json").read_text(encoding="utf-8")).get("extras_only") is True
    except (OSError, ValueError, AttributeError):
        return False


def main(argv):
    if not 1 <= len(argv) <= 2:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        print("usage: score.py RUN_DIR [RUN_DIR2]", file=sys.stderr)
        return 2
    if any(extras_only(d) for d in argv):
        if len(argv) == 1:
            print("extras-only run: nothing scored")
            return 0
        print("error: an extras-only run has nothing to score or compare", file=sys.stderr)
        return 2
    scores = []
    for d in argv:
        if not Path(d).is_dir():
            print(f"error: {d} is not a folder", file=sys.stderr)
            return 2
        scores.append(score_run(d))
    if len(argv) == 2:
        for d, s in zip(argv, scores):
            if s.get("kind") == "rehearsal":
                print(f"error: {d} is a rehearsal; a rehearsal is never scored into the results. "
                      "Score it alone.", file=sys.stderr)
                return 2
            if not s["ok"]:
                print(f"error: {d}: cannot score: missing {'; '.join(s['missing'])}", file=sys.stderr)
                return 2
    for d, s in zip(argv, scores):
        (Path(d) / "score.json").write_text(json.dumps(s, indent=2) + "\n")
    if len(argv) == 1:
        print(render_run(scores[0]), end="")
        return 0 if scores[0]["ok"] else 1
    print(render_compare(*scores), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
