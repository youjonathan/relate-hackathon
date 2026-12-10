"""Writes the two graph fixtures the Bloom tests read.

  graph-example.json  the example's real /api/graph?version=version-jonathan-2 answer, plus `parts`
                      (the data does not carry it yet): dropped = Background saver, Copy alerts, Account sign-in;
                      new = Keyboard row; kept = the rest.
  graph-short.json    the example with its helpers renamed to 5-8 characters ("Codex 2"), so a helper's second line is
                      wider than its name
  graph-large.json    a larger graph in the same shape: 12 helpers, 20 parts, tasks under them, names up to 40
                      characters, three paths through a shared file and two through NEEDS.

Run from the repo root:  PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python tests/fixtures/make_graph_fixtures.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def example():
    from gatekeeper.pagedata import PageData
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "gatekeeper.session", "play", str(ROOT / "demo/sessions/example"),
                        "--into", tmp + "/play"], check=True, capture_output=True)
        with PageData(tmp + "/play/jonathan") as pd:
            g = pd.graph("version-jonathan-2")
    names = {i["id"]: i["name"] for i in g["items"] if i["kind"] == "Choice"}
    dropped = {"Background saver", "Copy alerts", "Account sign-in"}
    g["parts"] = {cid: ("dropped" if n in dropped else "new" if n == "Keyboard row" else "kept") for cid, n in names.items()}
    return g


SHORT_NAMES = ["Codex 2", "Claude 1", "Claude 2", "Codex 1", "Gemini"]


def short(g):
    """the example's answer with each helper renamed (in its items and in every path), in the order the helpers come"""
    ids = [i["id"] for i in g["items"] if i["kind"] == "Agent"]
    new = dict(zip(ids, SHORT_NAMES))
    g = json.loads(json.dumps(g))
    for i in g["items"]:
        if i["id"] in new:
            i["name"] = new[i["id"]]
    for p in g["paths"]:
        p["name"] = new[p["helper"]]
        for i in p["path"]["items"]:
            if i["id"] in new:
                i["name"] = new[i["id"]]
    return g


def large():
    items, links, paths = [], [], []
    V, OLD = "version-big-5", "version-big-4"

    def item(i, kind, name):
        items.append({"id": i, "kind": kind, "name": name})

    def link(a, b, kind):
        links.append({"from": a, "to": b, "link": kind})

    item(V, "Version", "version-big-5")
    item(OLD, "Version", "version-big-4")
    item("idea-big", "Idea", "Clipboard")
    item("person-big", "Person", "jonathan")
    link(V, OLD, "REPLACES"); link(V, "idea-big", "OF"); link(OLD, "idea-big", "OF")
    link(V, "person-big", "SIGNED_BY"); link(OLD, "person-big", "SIGNED_BY")

    parts = [  # id, name, state, parent (a part it sits under), needs (a part it needs)
        ("p01", "Copy catching", "dropped", None, None),
        ("p02", "Copy pop-ups", "dropped", "p01", None),
        ("p03", "Sign in by key", "dropped", None, None),
        ("p04", "Sync link", "kept", None, "p03"),
        ("p05", "Copy history", "kept", None, None),
        ("p06", "Pin board", "kept", None, None),
        ("p07", "Paste", "new", None, None),
        ("p08", "Tap to paste a copy from the panel", "new", "p07", None),
        ("p09", "Groundwork", "kept", None, None),
        ("p10", "List of linked devices", "kept", None, None),
        ("p11", "Weekly email digest of past copies", "dropped", None, None),
        ("p12", "Setup screen for first-time copy users", "kept", None, None),
        ("p13", "Share your copies", "dropped", None, None),
        ("p14", "No passwords needed", "new", "p07", None),
        ("p15", "Pin using the keys", "new", None, "p07"),
        ("p16", "Weekly report of what you have copied", "kept", None, None),
        ("p17", "Menu-bar list on a Macbook", "kept", None, None),
        ("p18", "Export history to file", "dropped", None, None),
        ("p19", "Dark mode for the keyboard row window", "kept", None, None),
        ("p20", "Backups", "kept", None, None),
    ]
    state = {}
    for pid, name, st, parent, needs in parts:
        cid = "choice-" + pid
        state[cid] = st
        item(cid, "Choice", name)
        if st == "dropped" and not parent:
            link(V, cid, "DROPS")
        elif parent:
            link(cid, "choice-" + parent, "PART_OF")
        else:
            link(cid, V, "PART_OF")
        link(cid, OLD, "PART_OF")
        if needs:
            link(cid, "choice-" + needs, "NEEDS")
    files = ["clipboard.py", "copied.py", "keyboard.swift"]
    for f in files:
        item("file-" + f, "File", f)

    # (helper name, tool, part id, work name, extra)  extra: None, ("file", other helper index) or ("needs", needed part)
    helpers = [
        ("jonathan-opencode", "p01", "Copy catching", None),
        ("emma-claude", "p02", "Copy pop-ups", None),
        ("emma-claude-2", "p06", "Pin board", ("file", 3)),
        ("matthew-codex-1", "p03", "Sign in by key", None),
        ("matthew-codex-2", "p05", "Copy history", None),
        ("Dana's Claude Code helper for paste", "p07", "Paste", ("file", 7)),
        ("Dana's second Claude Code helper (paste)", "p08", "Tap to paste a copy from the panel", None),
        ("Omar's Cursor helper", "p15", "Pin using the keys", None),
        ("Omar's second Cursor helper", "p04", "Sync link", ("needs", "p03")),
        ("Lena's Codex helper for the report", "p16", "Weekly report of what you have copied", ("file", 10)),
        ("Lena's second Codex helper", "p12", "Setup screen for first-time copy users", None),
        ("Sam's Claude Code helper", "p19", "Dark mode for the keyboard row window", ("needs", "p12")),
    ]
    works = {}
    for i, (hname, pid, wname, extra) in enumerate(helpers):
        wid, aid = "work-big-%02d" % i, "agent-big-%02d" % i
        works[i] = (wid, "choice-" + pid)
        item(aid, "Agent", hname)
        item(wid, "Work", wname)
        link(wid, "choice-" + pid, "SERVES"); link(aid, wid, "TOOK")
        hid = "heard-big-%02d" % i
        item(hid, "Heard", hid); link(aid, hid, "HEARD"); link(hid, V, "OF")
    # two more tasks that no helper took
    for k, (pid, wname) in enumerate([("p09", "Groundwork"), ("p17", "Menu-bar list on a Macbook")]):
        item("work-big-x%d" % k, "Work", wname); link("work-big-x%d" % k, "choice-" + pid, "SERVES")
    # files shared by pairs of work
    for a, b, f in ((2, 3, "clipboard.py"), (5, 7, "keyboard.swift"), (9, 10, "copied.py")):
        for i in (a, b):
            link(works[i][0], "file-" + f, "CHANGED")

    def first_stops(pid):
        """items and links from the version to a part"""
        cid = "choice-" + pid
        p = next(x for x in parts if x[0] == pid)
        if p[3]:
            par = "choice-" + p[3]
            pp = next(x for x in parts if x[0] == p[3])
            top = ([V, par], [{"link": "DROPS" if pp[2] == "dropped" else "PART_OF", "from": V if pp[2] == "dropped" else par, "to": par if pp[2] == "dropped" else V}])
            return top[0] + [cid], top[1] + [{"link": "PART_OF", "from": cid, "to": par}]
        if p[2] == "dropped":
            return [V, cid], [{"link": "DROPS", "from": V, "to": cid}]
        return [V, cid], [{"link": "PART_OF", "from": cid, "to": V}]

    by_id = {i["id"]: i for i in items}
    for i, (hname, pid, wname, extra) in enumerate(helpers):
        its, lks = first_stops(pid)
        wid, cid = works[i]
        aid = "agent-big-%02d" % i
        if extra and extra[0] == "needs":   # version, needed part, this part, work
            nid = "choice-" + extra[1]
            its, lks = first_stops(extra[1])
            its = its + [cid]; lks = lks + [{"link": "NEEDS", "from": cid, "to": nid}]
        if extra and extra[0] == "file":     # reaches the other work's part first, then crosses a file to this work
            ow, ocid = works[extra[1]]
            pid2 = ocid[len("choice-"):]
            its, lks = first_stops(pid2)
            f = {2: "clipboard.py", 5: "keyboard.swift", 9: "copied.py"}.get(i) or {3: "clipboard.py", 7: "keyboard.swift", 10: "copied.py"}[i]
            its = its + [ow, "file-" + f, wid]
            lks = lks + [{"link": "SERVES", "from": ow, "to": ocid}, {"link": "CHANGED", "from": ow, "to": "file-" + f},
                         {"link": "CHANGED", "from": wid, "to": "file-" + f}]
            its.append(aid); lks.append({"link": "TOOK", "from": aid, "to": wid})
        else:
            its = its + [wid, aid]
            lks = lks + [{"link": "SERVES", "from": wid, "to": cid}, {"link": "TOOK", "from": aid, "to": wid}]
        lit = i not in (3, 6)
        paths.append({"helper": aid, "name": hname, "answer": "stop" if i % 3 == 0 else "warning" if i % 3 == 1 else "carry on",
                      "lit": lit, "heard_at": "2026-11-28T11:02:07Z" if lit else None,
                      "path": {"items": [{"id": x, "kind": by_id[x]["kind"] if x in by_id else "Version", "name": by_id[x]["name"] if x in by_id else x} for x in its],
                               "links": lks}})
    assert max(len(i["name"]) for i in items) == 40, max(len(i["name"]) for i in items)
    items.sort(key=lambda x: (x["kind"], x["id"]))
    links.sort(key=lambda x: (x["from"], x["to"], x["link"]))
    return {"items": items, "links": links, "version": V, "paths": paths,
            "parts": state, "coverage": "all %d items and %d links of the team kinds; 12 of 12 helpers with a path, 10 lit and 2 dark" % (len(items), len(links))}


def main():
    ex = example()
    (HERE / "graph-example.json").write_text(json.dumps(ex, indent=1, sort_keys=True) + "\n")
    (HERE / "graph-short.json").write_text(json.dumps(short(ex), indent=1, sort_keys=True) + "\n")
    (HERE / "graph-large.json").write_text(json.dumps(large(), indent=1, sort_keys=True) + "\n")
    print("wrote graph-example.json, graph-short.json and graph-large.json")


if __name__ == "__main__":
    main()
