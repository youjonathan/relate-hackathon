"""The work list's read (switch `work_list`, `GET /api/work`, docs/work-list.md): every part of the current plan, one
row each, in one of five states, and the sign-ins in the plan, worked out from the record on each call.

States, in the order they are decided for a part:
- `done`: a run on this laptop merged the part (`merged_parts`: the helper records of the kit's overnight runs). The
  graph holds no "finished" mark for a part, so a part another laptop merged is not shown as done here; docs/work-list.md
  says so.
- `given_back`: a helper gave it back (`giveback.open_givebacks`: a GiveBack no Handout carries on yet). The note's path
  and branch come with it.
- `held`: a Handout in force names a laptop (`handout.current`, a GiveBack's RETURNS leaves one out) or a helper's
  current task serves the part. Which helper, laptop and sign-in, and since when.
- `waiting`: a part it NEEDS is live and not done; those parts are named.
- `ready`: none of the above.

`build` is pure (the same rows give the same answer); `work_list` reads through `data`'s read-only connection and
writes nothing. A kinds file without `SignIn` or `GiveBack` simply gives no sign-ins and no give-backs."""

from __future__ import annotations

from pathlib import Path

STATES = ("done", "given_back", "held", "waiting", "ready")

NEEDS_ALL = "MATCH (x:Choice)-[:NEEDS]->(y:Choice) RETURN x.id AS id, y.id AS needs ORDER BY id, needs"


def merged_parts(copy_dir) -> set[str]:
    """The ids of the parts a run on this laptop merged: each helper record of each overnight run in the kit's home (the
    folder holding the copy) that says it was merged (the same test the runner's `tonight` uses). Best effort: a folder
    or a file that cannot be read adds nothing."""
    from .overnight import layout
    found: set[str] = set()
    try:
        for root in layout.list_runs(Path(copy_dir).parent):
            paths = layout.RunPaths(root)
            try:
                helpers = sorted(p for p in paths.helpers.iterdir() if p.is_dir())
            except OSError:
                continue
            for folder in helpers:
                record = layout.read_json(folder / "record.json")
                if isinstance(record, dict) and record.get("merge") and isinstance((record.get("part") or {}).get("id"), str):
                    found.add(record["part"]["id"])
    except Exception:
        return found
    return found


def own_lines(copy_dir, signin_rows: list) -> dict:
    """`{SignIn id: lines}` for the rows that are this laptop's own sign-ins (their copy is this copy's name and
    `signins.json` in the copy folder's parent has an entry with the row's tool and label). The lines stay on the laptop.
    A file that cannot be read, or a copy with no name, gives {}: no row then carries lines."""
    from . import client, signins
    try:
        mine = client.copy_name(Path(copy_dir))
        entries = {(e["tool"], e["label"]): e for e in signins.load(Path(copy_dir).parent)}
    except Exception:
        return {}
    return {r["id"]: {k: entries[(r["tool"], r["label"])][k] for k in ("stop_new_at", "give_back_at", "starts")}
            for r in signin_rows if r["copy"] == mine and (r["tool"], r["label"]) in entries}


def tasks_of(helpers: list) -> list[dict]:
    """Each helper's current task (its newest claim; never the talk box's or the crew's, never an ended listing):
    `{"helper", "name", "laptop", "tool", "parts": [ids], "at"}`. Pure, from `PageData.helpers()["helpers"]`."""
    from . import sorting
    out = []
    for h in helpers or []:
        if h.get("tool") in sorting.NON_HELPER_TOOLS or h.get("ended"):
            continue
        works = [w for w in h.get("works") or [] if w.get("id")]
        if not works:
            continue
        w = max(works, key=lambda w: (w.get("at") or "", w["id"]))
        out.append({"helper": h["id"], "name": h.get("name") or h["id"], "laptop": h.get("laptop") or "",
                    "tool": h.get("tool") or "", "parts": [c["id"] for c in w.get("choices") or []],
                    "at": w.get("at") or ""})
    return out


def _signin(sid, by_id: dict) -> dict | None:
    if not sid:
        return None
    row = by_id.get(sid)
    return {"id": sid, "label": row["label"] if row else "", "tool": row["tool"] if row else ""}


def _holder(part: str, handout: dict | None, tasks: list, agent_signin: dict, by_id: dict) -> dict | None:
    """Who holds `part`, or None. A Handout in force that names a laptop says where; the helper on that laptop whose task
    serves the part and was claimed at or after the hand-off is its helper, else the hand-off waits unclaimed. With no
    Handout the newest task that serves the part is the holder."""
    serving = [t for t in tasks if part in t["parts"]]
    if handout is not None and handout.get("laptop"):
        mine = [t for t in serving if t["laptop"] == handout["laptop"] and t["at"] >= (handout.get("at") or "")]
        t = max(mine, key=lambda t: (t["at"], t["helper"])) if mine else None
        sid = (agent_signin.get(t["helper"]) if t else None) or handout.get("signin")
        return {"helper": t["helper"] if t else "", "name": t["name"] if t else "", "laptop": handout["laptop"],
                "signin": _signin(sid, by_id), "tool": t["tool"] if t else "", "since": handout.get("at") or "",
                "claimed": t is not None}
    if serving:
        t = max(serving, key=lambda t: (t["at"], t["helper"]))
        return {"helper": t["helper"], "name": t["name"], "laptop": t["laptop"],
                "signin": _signin(agent_signin.get(t["helper"]), by_id), "tool": t["tool"], "since": t["at"],
                "claimed": True}
    return None


def _taken_again(given: dict, handout: dict | None, serving: list) -> bool:
    """Whether a part with an open give-back is held again: a Handout in force that names a laptop was made at or after the
    give-back (a Handout the give-back RETURNS is not in force, so one that is was made after it; a tie counts, as the times
    have one-second steps), or a helper's task serving the part was claimed after the give-back. An older state than that is
    stale: the part is Held, not Given back."""
    at = given.get("at") or ""
    if handout is not None and handout.get("laptop") and (handout.get("at") or "") >= at:
        return True
    return any((t["at"] or "") > at for t in serving)


def build(parts: list, needs: dict, done: set, handouts: dict, opens: dict, tasks: list, agent_signin: dict,
          signin_rows: list, lines: dict | None = None) -> dict:
    """The answer from rows read already. `parts` is `[{"id", "title"}]` in the plan's order; `needs` `{part: [ids]}`;
    `done` ids; `handouts` as `handout.current` gives; `opens` as `giveback.open_givebacks`; `tasks` as `tasks_of`;
    `agent_signin` as `signins.agents`; `signin_rows` as `signins.rows`.
    `lines` None (switch `signin_lines` off) adds nothing; else `{SignIn id: {"stop_new_at", "give_back_at", "starts"}}`
    for this laptop's own sign-ins, and every row carries `lines` (None for any id not in it)."""
    by_id = {r["id"]: r for r in signin_rows}
    live = {p["id"]: p for p in parts}
    rows, holds = [], {}
    for p in parts:
        pid = p["id"]
        row = {"id": pid, "title": p["title"], "state": "ready", "held": None, "given_back": None, "waiting_for": []}
        row["waiting_for"] = [{"id": n, "title": live[n]["title"]} for n in needs.get(pid, [])
                              if n in live and n not in done and n != pid]
        if pid in done:
            row["state"] = "done"
            row["waiting_for"] = []
        elif pid in opens and not _taken_again(opens[pid], handouts.get(pid), [t for t in tasks if pid in t["parts"]]):
            g = opens[pid]
            row["state"] = "given_back"
            row["given_back"] = {k: g.get(k) or "" for k in ("id", "at", "reason", "why", "note", "branch", "commit",
                                                           "tests", "by", "helper")}
        else:
            holder = _holder(pid, handouts.get(pid), tasks, agent_signin, by_id)
            if holder is not None:
                row["state"] = "held"
                row["held"] = holder
                if holder["signin"]:
                    holds.setdefault(holder["signin"]["id"], []).append(pid)
            elif row["waiting_for"]:
                row["state"] = "waiting"
        rows.append(row)
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in STATES}
    return {"ok": True, "parts": rows, "counts": counts,
            "signins": [{**r, "holds": holds.get(r["id"], []),
                         **({} if lines is None else {"lines": lines.get(r["id"])})} for r in signin_rows]}


def work_list(data, copy_dir) -> dict:
    """`GET /api/work`: every live part of the plan with its state, and the sign-ins with their newest room reading.
    Reads only, through `data`'s read-only connection."""
    from . import giveback, handout, signins, sorting

    def ask():
        seen: dict[str, dict] = {}
        for r in sorting.live_choices(data.conn):
            seen.setdefault(r["id"], {"id": r["id"], "title": r["title"]})
        needs: dict[str, list] = {}
        for r in data._rows(NEEDS_ALL):
            needs.setdefault(r["id"], []).append(r["needs"])
        return list(seen.values()), needs
    parts, needs = data._read(ask)
    helpers = data.helpers().get("helpers", [])
    rows = signins.rows(data)
    return build(parts, needs, merged_parts(copy_dir), handout.current(data), giveback.open_givebacks(data),
                 tasks_of(helpers), signins.agents(data), rows,
                 own_lines(copy_dir, rows) if signins.lines_on(copy_dir) else None)
