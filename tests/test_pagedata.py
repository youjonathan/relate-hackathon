"""The page's data layer (docs/page-data.md): every answer through the real read-only server."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import relate

from gatekeeper import keys, records, sorting
from gatekeeper import pagedata as pagedata_queries
from gatekeeper.pagedata import NotFound, PageData, PageDataError
from gatekeeper.team_example import example_actions, write_example

ROOT = Path(__file__).parent.parent
EXPECTED = {
    "priya-claude-1": "stop", "theo-codex-1": "stop",
    "priya-claude-2": "warning", "maya-opencode": "warning",
    "theo-codex-2": "carry on",
}
LOG_AT = "2026-11-28T12:00:00Z"


def make_copy(root: Path, log: str = "") -> Path:
    """A minimal copy folder around the team example."""
    (root / "graph").parent.mkdir(parents=True, exist_ok=True)
    c = relate.connect(str(root / "graph"))
    try:
        write_example(c)
    finally:
        c.close()
    (root / "copy.toml").write_text('name = "maya-laptop"\n', encoding="utf-8")
    shutil.copy(ROOT / "kinds" / "team.toml", root / "kinds.toml")
    (root / "changes.jsonl").write_text(log, encoding="utf-8")
    return root


KEY, _ = keys.generate_keypair()
ACTION = {"action": "add_item", "kind": "Task", "item_id": "task-x-aaaaaaaa", "fields": {"title": "t"}}


def entry(n, kind, copy, seq, at, received=None):
    """One real log line, as the gatekeeper writes it (so `records.parse_entry` accepts it)."""
    rec = records.make_record(seq, copy, "helper-a", at, ACTION, KEY)
    if kind == "own":
        e = records.own_entry(n, rec)
    elif kind == "received":
        e = records.received_entry(n, received, rec)
    else:
        e = records.stale_entry(n, received, rec, None)
    return records.entry_line(e)


def relate_pids(graph: Path) -> list[str]:
    """The processes running `relate serve` on this graph folder (`--` so the pattern is not an option)."""
    out = subprocess.run(["pgrep", "-f", "--", f"--database {graph}"], capture_output=True, text=True)
    return out.stdout.split()


@pytest.fixture
def copy_dir(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def data(copy_dir):
    d = PageData(copy_dir)
    try:
        yield d
    finally:
        d.close()


def embedded_sorting():
    c = relate.connect(":memory:")
    try:
        write_example(c)
        return sorting.sort_version(c, "version-2")
    finally:
        c.close()


def test_change_matches_the_sorting_that_try_prints(data):
    want = embedded_sorting()
    got = data.change("version-2")
    assert got["coverage"] == "5 of 5 helpers with work sorted; 4 of 5 have heard version-2"
    assert {h["id"]: h["answer"] for h in got["helpers"]} == EXPECTED
    for h, a in zip(got["helpers"], want["agents"]):
        assert (h["id"], h["answer"], h["why"], h["works"], h["heard"], h["heard_at"], h["path"]) == (
            a["id"], a["answer"], a["why"], a["works"], a["heard"], a["heard_at"], a["path"])
    assert got["counts"] == {"with_work": 5, "sorted": 5, "heard": 4}
    assert [d["id"] for d in got["dropped"]] == ["calendar-view", "drag-to-swap", "google-sign-in"]
    assert got["version"]["signer"] == "Maya" and got["fork"] is False
    json.dumps(got)  # plain JSON-safe data


def test_change_paths_and_heard(data):
    by = {h["id"]: h for h in data.change("version-2")["helpers"]}
    assert by["theo-codex-1"]["heard"] is False and by["theo-codex-1"]["heard_at"] is None
    assert by["priya-claude-1"]["heard_at"] == "2026-11-28T11:02:07Z"
    path = by["priya-claude-1"]["path"]
    assert path["items"][0]["id"] == "version-2" and path["items"][-1]["id"] == "priya-claude-1"
    assert len(path["links"]) == len(path["items"]) - 1
    assert "drag-to-swap" in by["priya-claude-1"]["why_text"]


def test_unknown_and_replaced_change(data):
    with pytest.raises(NotFound):
        data.change("version-99")
    with pytest.raises(NotFound):
        data.graph("version-99")
    replaced = data.change("version-1")
    assert replaced["current"] is False and replaced["helpers"] == []
    assert data.graph("version-1")["paths"] == []


def test_changes_newest_first(data):
    got = data.changes()
    assert [c["id"] for c in got["changes"]] == ["version-2", "version-1"]
    v2, v1 = got["changes"]
    assert (v2["signer"], v2["at"], v2["replaces"], v2["current"], v2["idea"]) == (
        "Maya", "2026-11-28T11:02:00Z", ["version-1"], True, "volunteer shift app")
    assert v1["current"] is False and v1["replaces"] == []
    assert v2["idea_forked"] is False and got["forked_ideas"] == []
    assert got["coverage"] == "all 2 versions, newest first (1 current)"


def test_a_fork_is_named(tmp_path):
    d = make_copy(tmp_path / "forked")
    c = relate.connect(str(d / "graph"))
    try:  # the page's own test writer: a second version that also replaces version 1
        c.execute("CREATE (:Version {id: 'version-3', sentence: 'by phone call', at: '2026-11-28T11:30:00Z'})")
        c.execute("MATCH (a:Version {id: 'version-3'}), (b:Version {id: 'version-1'}) CREATE (a)-[:REPLACES]->(b)")
        c.execute("MATCH (a:Version {id: 'version-3'}), (b:Idea {id: 'shift-app'}) CREATE (a)-[:OF]->(b)")
    finally:
        c.close()
    with PageData(d) as data:
        got = data.changes()
    assert got["forked_ideas"] == ["shift-app"]
    assert [c["id"] for c in got["changes"]][0] == "version-3"
    assert all(c["idea_forked"] for c in got["changes"] if c["current"])
    assert "more than one current version" in got["coverage"]


def test_helpers(data):
    got = data.helpers()
    assert got["coverage"] == "5 of 5 helpers; 4 of 5 have heard version-2"
    assert "only work taken and changes heard" in got["last_seen_note"]
    by = {h["id"]: h for h in got["helpers"]}
    assert set(by) == set(EXPECTED)
    h = by["priya-claude-1"]
    assert (h["name"], h["tool"], h["person"]) == ("Priya's first Claude Code helper", "claude-code", "Priya")
    assert h["works"][0]["id"] == "work-drag-to-swap"
    assert h["works"][0]["choices"] == [{"id": "drag-to-swap", "title": "drag-to-swap"}]
    assert h["heard"] == [{"version": "version-2", "heard": True, "at": "2026-11-28T11:02:07Z"}]
    assert h["last_seen"] == "2026-11-28T11:02:07Z"
    late = by["theo-codex-1"]
    assert late["heard"] == [{"version": "version-2", "heard": False, "at": None}]
    assert late["last_seen"] is None


def test_graph_lists_every_item_and_link(data):
    acts = example_actions()
    items = [a for a in acts if a["action"] == "add_item"]
    links = [a for a in acts if a["action"] == "add_link"]
    got = data.graph()
    assert {i["id"] for i in got["items"]} == {a["item_id"] for a in items}
    assert len(got["items"]) == len(items)
    assert sorted((l["from"], l["link"], l["to"]) for l in got["links"]) == sorted(
        (a["from_id"], a["link"], a["to_id"]) for a in links)
    assert got["coverage"] == f"all {len(items)} items and {len(links)} links of the team kinds"
    names = {i["id"]: (i["kind"], i["name"]) for i in got["items"]}
    assert names["google-sign-in"] == ("Choice", "Google sign-in")
    assert names["maya"] == ("Person", "Maya")
    assert names["file-app-py"] == ("File", "app.py")
    assert names["version-2"] == ("Version", "by text message; no app for volunteers")
    assert names["version-1"] == ("Version", "version-1")
    assert got["paths"] == []


def test_graph_with_a_version_lights_the_heard_helpers(data):
    got = data.graph("version-2")
    assert {p["helper"]: p["lit"] for p in got["paths"]} == {
        "priya-claude-1": True, "priya-claude-2": True, "theo-codex-2": True, "maya-opencode": True,
        "theo-codex-1": False}
    ids = {i["id"] for i in got["items"]}
    pairs = {(l["from"], l["link"], l["to"]) for l in got["links"]}
    for p in got["paths"]:
        assert p["path"]["items"][0]["id"] == "version-2"
        assert {i["id"] for i in p["path"]["items"]} <= ids
        for l in p["path"]["links"]:
            assert (l["from"], l["link"], l["to"]) in pairs
    assert "4 lit and 1 dark" in got["coverage"] and "5 of 5 helpers with a path" in got["coverage"]


def test_copies_from_the_change_log(tmp_path):
    log = (entry(1, "own", "maya-laptop", 1, "2026-11-28T10:00:00Z")
           + entry(2, "own", "maya-laptop", 2, "2026-11-28T10:05:00Z")
           + entry(3, "received", "theo-laptop", 1, "2026-11-28T09:00:00Z", "2026-11-28T10:06:00Z")
           + entry(4, "received", "theo-laptop", 2, "2026-11-28T09:30:00Z", "2026-11-28T10:07:00Z")
           + entry(5, "stale", "priya-laptop", 1, "2026-11-28T09:45:00Z", "2026-11-28T10:08:00Z"))
    malformed = '{"n": 6, "kind": "received", "record": {"seq": 3, "copy": "theo-laptop", "at": "2027-01-01T00:00:00Z"}}\n'
    unfinished = '{"n": 6, "kind": "received", "record": {"seq": 3, "copy": "theo-laptop", "at": "2027-01-01T00:00:00Z"}}'
    d = make_copy(tmp_path / "copy", log + malformed + unfinished)  # the last line has no newline
    before = (d / "changes.jsonl").read_bytes()
    with PageData(d) as data:
        got = data.copies()
    assert got["copy"] == "maya-laptop" and got["kinds"] == "team"
    assert got["own_newest_at"] == "2026-11-28T10:05:00Z" and got["own_records"] == 2
    assert got["others"] == [
        {"copy": "priya-laptop", "highest_seq": 1, "records": 1, "newest_record_at": "2026-11-28T09:45:00Z",
         "last_received_at": "2026-11-28T10:08:00Z"},
        {"copy": "theo-laptop", "highest_seq": 2, "records": 2, "newest_record_at": "2026-11-28T09:30:00Z",
         "last_received_at": "2026-11-28T10:07:00Z"}]
    assert got["coverage"].startswith("all 5 log entries") and "1 unreadable line skipped" in got["coverage"]
    assert (d / "changes.jsonl").read_bytes() == before  # read only


def test_graph_parts_for_version_2(data):
    got = data.graph("version-2")["parts"]
    assert got == {"calendar-view": "dropped", "drag-to-swap": "dropped", "google-sign-in": "dropped",
                   "texts": "new", "groundwork": "kept", "shift-matching": "kept", "dashboard": "kept",
                   "reminders": "kept"}
    c = relate.connect(":memory:")
    try:
        write_example(c)
        assert set(sorting.dropped_under(c, "version-2")) == {k for k, v in got.items() if v == "dropped"}
        live = set(sorting.live_under(c, "version-2")[0])
    finally:
        c.close()
    assert live == {k for k, v in got.items() if v != "dropped"}


def test_graph_parts_for_a_first_version_are_all_new(data):
    got = data.graph("version-1")["parts"]  # version-1 is replaced: no light, but its parts are known
    assert got and set(got.values()) == {"new"}
    assert "texts" not in got and "calendar-view" in got
    assert data.graph()["parts"] == {}


def test_helpers_say_which_laptop_added_them(tmp_path):
    def add(seq, copy, agent_id, at):
        act = {"action": "add_item", "kind": "Agent", "item_id": agent_id, "fields": {"name": "n", "tool": "t"}}
        rec = records.make_record(seq, copy, "helper-a", at, act, KEY)
        return records.entry_line(records.received_entry(seq, "2026-11-28T10:06:00Z", rec))
    log = add(1, "theo-laptop", "priya-claude-1", "2026-11-28T09:00:00Z") \
        + add(2, "priya-laptop", "theo-codex-1", "2026-11-28T09:01:00Z") \
        + add(3, "maya-laptop", "theo-codex-1", "2026-11-28T09:02:00Z")  # the first record counts
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        by = {h["id"]: h["laptop"] for h in data.helpers()["helpers"]}
    assert by == {"priya-claude-1": "theo-laptop", "theo-codex-1": "priya-laptop", "priya-claude-2": None,
                  "maya-opencode": None, "theo-codex-2": None}


def test_a_refused_record_does_not_say_which_laptop_added_a_helper(tmp_path):
    act = {"action": "add_item", "kind": "Agent", "item_id": "priya-claude-1", "fields": {"name": "n", "tool": "t"}}
    verdict = {"step": "slip", "headline": "h", "reason": "r", "missing": [], "slip_version": None}
    first = records.make_record(1, "priya-laptop", "helper-a", "2026-11-28T09:00:00Z", act, KEY)
    second = records.make_record(1, "theo-laptop", "helper-a", "2026-11-28T09:01:00Z", act, KEY)
    log = records.entry_line(records.refused_entry(1, "2026-11-28T10:06:00Z", first, verdict)) \
        + records.entry_line(records.received_entry(2, "2026-11-28T10:07:00Z", second))
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        by = {h["id"]: h["laptop"] for h in data.helpers()["helpers"]}
    assert by["priya-claude-1"] == "theo-laptop"  # the record the copy took, not the refused one


def test_a_replay_copy_has_no_records_of_its_own_and_the_helpers_name_three_laptops(tmp_path):
    def add(n, seq, copy, agent_id):
        act = {"action": "add_item", "kind": "Agent", "item_id": agent_id, "fields": {"name": "n", "tool": "t"}}
        rec = records.make_record(seq, copy, "helper-a", f"2026-11-28T09:0{n}:00Z", act, KEY)
        return records.entry_line(records.received_entry(n, "2026-11-28T10:06:00Z", rec))
    log = add(1, 1, "maya-laptop", "priya-claude-1") + add(2, 1, "theo-laptop", "theo-codex-1") \
        + add(3, 1, "priya-laptop", "priya-claude-2")
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        got = data.copies()
        laptops = {h["laptop"] for h in data.helpers()["helpers"] if h["laptop"]}
    assert got["own_records"] == 0
    assert sorted(o["copy"] for o in got["others"]) == ["maya-laptop", "priya-laptop", "theo-laptop"]
    assert len(laptops) == 3  # the side bar lists these three and leaves the viewing copy out (app.js)


def test_copies_gives_replay_of_only_for_a_session_replay_copy(tmp_path):
    def copies_of(root, name, marker):
        d = make_copy(root / "copy", "")
        (d / "copy.toml").write_text(f'name = "{name}"\n', encoding="utf-8")
        if marker:
            (root / ".relate-session-root").write_text("{}\n", encoding="utf-8")
        with PageData(d) as data:
            return data.copies()
    assert copies_of(tmp_path / "a", "maya-laptop-replay", True)["replay_of"] == "maya-laptop"
    assert copies_of(tmp_path / "b", "x-replay", False)["replay_of"] is None  # no marker beside the copy
    assert copies_of(tmp_path / "c", "maya-laptop", True)["replay_of"] is None  # not named as a replay
    got = copies_of(tmp_path / "d", "maya-laptop", False)  # no records of its own, reads others: still listed
    assert got["replay_of"] is None and got["own_records"] == 0


def test_copies_says_the_servers_clock(data):
    import re
    from datetime import datetime, timezone
    at = data.copies()["served_at"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at)
    assert abs((datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                - datetime.now(timezone.utc)).total_seconds()) < 5


def test_copies_with_an_empty_log(data):
    got = data.copies()
    assert got["others"] == [] and got["own_newest_at"] is None
    assert got["coverage"].startswith("all 0 log entries")


def test_a_write_made_while_open_shows_on_a_later_read(copy_dir):
    with PageData(copy_dir) as data:
        assert len(data.graph()["items"]) == 41
        w = relate.connect(str(copy_dir / "graph"))  # a separate writer, as the gatekeeper is
        try:
            w.execute("CREATE (:Choice {id: 'choice-new', title: 'quiet hours'})")
            deadline = time.time() + 8
            seen = False
            while time.time() < deadline and not seen:  # the server lags a fraction of a second
                seen = any(i["id"] == "choice-new" for i in data.graph()["items"])
                time.sleep(0.25)
        finally:
            w.close()
        assert seen, "a write made while the data layer was open never showed"


def test_never_writes(copy_dir, data):
    with pytest.raises(PageDataError):
        data.conn.execute("CREATE (:Choice {id: 'nope'})")
    assert not any(i["id"] == "nope" for i in data.graph()["items"])


def test_not_a_copy_folder(tmp_path):
    with pytest.raises(PageDataError):
        PageData(tmp_path)
    (tmp_path / "copy.toml").write_text('name = "x"\n')
    with pytest.raises(PageDataError):
        PageData(tmp_path)  # no graph folder


def test_close_stops_the_read_only_server(copy_dir):
    d = PageData(copy_dir)
    d.graph()
    assert len(relate_pids(copy_dir / "graph")) == 1  # the check can see a running server
    d.close()
    deadline = time.time() + 10
    while time.time() < deadline:
        if not relate_pids(copy_dir / "graph"):
            break
        time.sleep(0.2)
    assert relate_pids(copy_dir / "graph") == [], "the read-only server is still running"
    with pytest.raises(PageDataError):
        d.graph()


def add_versions(d: Path, extra_fork: bool):
    """The reviewer's cases: two current versions with no idea, and optionally a real fork beside them."""
    c = relate.connect(str(d / "graph"))
    try:
        for v in ("version-3", "version-4"):
            c.execute(f"CREATE (:Version {{id: '{v}', sentence: 's', at: '2026-11-28T11:3{v[-1]}:00Z'}})")
        if extra_fork:
            c.execute("CREATE (:Version {id: 'version-5', sentence: 'phone', at: '2026-11-28T11:40:00Z'})")
            c.execute("MATCH (a:Version {id: 'version-5'}), (b:Version {id: 'version-1'}) CREATE (a)-[:REPLACES]->(b)")
            c.execute("MATCH (a:Version {id: 'version-5'}), (b:Idea {id: 'shift-app'}) CREATE (a)-[:OF]->(b)")
    finally:
        c.close()


def test_versions_with_no_idea_are_not_a_fork(tmp_path):
    d = make_copy(tmp_path / "no-idea")
    add_versions(d, extra_fork=False)
    with PageData(d) as data:
        got = data.changes()
    assert got["forked_ideas"] == [] and "more than one" not in got["coverage"]
    assert not any(c["idea_forked"] for c in got["changes"])
    assert len(got["changes"]) == 4


def test_a_real_fork_beside_versions_with_no_idea(tmp_path):
    d = make_copy(tmp_path / "no-idea-fork")
    add_versions(d, extra_fork=True)
    with PageData(d) as data:
        got = data.changes()  # used to crash sorting a missing idea against a real one
    assert got["forked_ideas"] == ["shift-app"]
    forked = {c["id"]: c["idea_forked"] for c in got["changes"]}
    assert forked == {"version-5": True, "version-4": False, "version-3": False, "version-2": True, "version-1": True}  # the flag belongs to the idea


def test_helpers_tolerates_items_that_appear_between_queries(data):
    real = data._rows

    def racing(statement, params=None):
        rows = real(statement, params)
        if statement == pagedata_queries.AGENTS:
            rows = rows + [{"id": "new-agent", "name": "New", "tool": "codex", "person": None}]
        if statement == pagedata_queries.WORK_TIMES:
            rows = rows + [{"agent": "priya-claude-1", "work": "work-new", "at": "2026-11-28T12:00:00Z"},
                           {"agent": "ghost", "work": "work-ghost", "at": "2026-11-28T12:00:00Z"}]
        if statement == pagedata_queries.HEARD_TIMES:
            rows = rows + [{"agent": "ghost", "at": "2026-11-28T12:00:01Z"}]
        return rows

    data._rows = racing
    got = data.helpers()
    by = {h["id"]: h for h in got["helpers"]}
    assert "new-agent" in by and by["new-agent"]["heard"] == [{"version": "version-2", "heard": False, "at": None}]
    assert by["priya-claude-1"]["last_seen"] == "2026-11-28T12:00:00Z"
    assert len(by["priya-claude-1"]["works"]) == 1  # the unknown work shows on the next read


def test_a_replaced_graph_folder_is_followed(tmp_path):
    d = make_copy(tmp_path / "copy")
    with PageData(d) as data:
        assert len(data.graph()["items"]) == 41
        old = d / "graph"
        old.rename(d / "graph.before-rebuild")  # what the gatekeeper's rebuild does
        c = relate.connect(str(d / "graph"))
        try:
            write_example(c)
            c.execute("CREATE (:Choice {id: 'choice-rebuilt', title: 'after rebuild'})")
        finally:
            c.close()
        deadline = time.time() + 10
        ids = set()
        while time.time() < deadline and "choice-rebuilt" not in ids:
            ids = {i["id"] for i in data.graph()["items"]}
            time.sleep(0.25)
        assert "choice-rebuilt" in ids, "the data layer kept reading the old folder"
    deadline = time.time() + 10
    while time.time() < deadline and relate_pids(d / "graph"):
        time.sleep(0.2)
    assert relate_pids(d / "graph") == []


def test_a_dead_read_only_server_is_restarted(copy_dir):
    import os
    import signal
    with PageData(copy_dir) as data:
        data.graph()
        pids = relate_pids(copy_dir / "graph")
        assert len(pids) == 1
        os.kill(int(pids[0]), signal.SIGKILL)  # the child this test's data layer started, by its id
        time.sleep(0.5)
        assert len(data.graph()["items"]) == 41  # restarted on the next request
        assert len(relate_pids(copy_dir / "graph")) == 1


def test_a_failure_inside_a_query_is_a_plain_error(copy_dir):
    with PageData(copy_dir) as data:
        with pytest.raises(PageDataError):
            data.conn.execute("MATCH (n RETURN")  # a refused statement is a plain error, not a crash
        assert data.conn.broken is False
