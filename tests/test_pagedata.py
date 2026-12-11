"""The page's data layer (docs/page-data.md): every answer through the real read-only server."""

import json
import re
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
    "emma-claude-1": "stop", "matthew-codex-1": "stop",
    "emma-claude-2": "warning", "jonathan-opencode": "warning",
    "matthew-codex-2": "carry on",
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
    (root / "copy.toml").write_text('name = "jonathan-laptop"\n', encoding="utf-8")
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
    assert got["coverage"] == "5 of 5 helpers with work sorted; 3 of 5 have heard version-2; 1 cannot hear"
    assert {h["id"]: h["answer"] for h in got["helpers"]} == EXPECTED
    for h, a in zip(got["helpers"], want["agents"]):
        assert (h["id"], h["answer"], h["why"], h["works"], h["heard"], h["heard_at"], h["path"]) == (
            a["id"], a["answer"], a["why"], a["works"], a["heard"], a["heard_at"], a["path"])
    assert got["counts"] == {"with_work": 5, "sorted": 5, "heard": 3, "cannot_hear": 1}
    assert [d["id"] for d in got["dropped"]] == ["account-sign-in", "background-saver", "copy-alerts"]
    assert got["version"]["signer"] == "Jonathan" and got["fork"] is False
    json.dumps(got)  # plain JSON-safe data


def test_change_paths_and_heard(data):
    by = {h["id"]: h for h in data.change("version-2")["helpers"]}
    assert by["matthew-codex-1"]["heard"] is False and by["matthew-codex-1"]["heard_at"] is None
    assert by["emma-claude-1"]["heard_at"] == "2026-11-28T11:02:07Z"
    path = by["emma-claude-1"]["path"]
    assert path["items"][0]["id"] == "version-2" and path["items"][-1]["id"] == "emma-claude-1"
    assert len(path["links"]) == len(path["items"]) - 1
    assert "Copy alerts" in by["emma-claude-1"]["why_text"]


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
        "Jonathan", "2026-11-28T11:02:00Z", ["version-1"], True, "Clipboard")
    assert v1["current"] is False and v1["replaces"] == []
    assert v2["idea_forked"] is False and got["forked_ideas"] == []
    assert got["coverage"] == "all 2 versions, newest first (1 current)"


def test_two_changes_in_one_second_list_the_later_log_record_first(tmp_path):
    """Both made at the same second; the later one's id sorts before the earlier one's, so only the
    change log's order puts it on top. A version the log has no record of goes below both."""
    from gatekeeper.changes import build_statement
    d = make_copy(tmp_path / "same-second")
    same = "2026-11-28T11:50:00Z"
    c = relate.connect(str(d / "graph"))
    try:
        for v in ("version-zzz-earlier", "version-aaa-later", "version-not-in-log"):
            c.execute(f"CREATE (:Version {{id: '{v}', sentence: 's', at: '{same}'}})")
    finally:
        c.close()
    lines = ""
    for n, v in enumerate(("version-zzz-earlier", "version-aaa-later"), 1):
        text = build_statement("jonathan", "jonathan-laptop", v, "idea-jonathan", "s", "r")
        act = {"action": "change_of_mind", "statement": text, "assertion": ASSERTION, "credential": "x"}
        lines += records.entry_line(records.own_entry(n, records.make_record(n, "jonathan-laptop", "jonathan", same, act, KEY)))
    (d / "changes.jsonl").write_text(lines, encoding="utf-8")
    with PageData(d) as data:
        got = [c["id"] for c in data.changes()["changes"]]
    assert got[:3] == ["version-aaa-later", "version-zzz-earlier", "version-not-in-log"]


def test_a_fork_is_named(tmp_path):
    d = make_copy(tmp_path / "forked")
    c = relate.connect(str(d / "graph"))
    try:  # the page's own test writer: a second version that also replaces version 1
        c.execute("CREATE (:Version {id: 'version-3', sentence: 'by pairing', at: '2026-11-28T11:30:00Z'})")
        c.execute("MATCH (a:Version {id: 'version-3'}), (b:Version {id: 'version-1'}) CREATE (a)-[:REPLACES]->(b)")
        c.execute("MATCH (a:Version {id: 'version-3'}), (b:Idea {id: 'clipboard-app'}) CREATE (a)-[:OF]->(b)")
    finally:
        c.close()
    with PageData(d) as data:
        got = data.changes()
    assert got["forked_ideas"] == ["clipboard-app"]
    assert [c["id"] for c in got["changes"]][0] == "version-3"
    assert all(c["idea_forked"] for c in got["changes"] if c["current"])
    assert "more than one current version" in got["coverage"]


def test_helpers(data):
    got = data.helpers()
    assert got["coverage"] == "5 of 5 helpers; 3 of 5 have heard version-2; 1 cannot hear"
    assert "only work taken and changes heard" in got["last_seen_note"]
    by = {h["id"]: h for h in got["helpers"]}
    assert set(by) == set(EXPECTED)
    h = by["emma-claude-1"]
    assert (h["name"], h["tool"], h["person"]) == ("emma-claude", "claude-code", "Emma")
    assert h["works"][0]["id"] == "work-copy-alerts"
    assert h["works"][0]["choices"] == [{"id": "copy-alerts", "title": "Copy alerts"}]
    assert h["heard"] == [{"version": "version-2", "heard": True, "at": "2026-11-28T11:02:07Z",
                           "said": None, "said_at": None, "said_id": None, "said_overturned": None}]
    assert h["last_seen"] == "2026-11-28T11:02:07Z"
    late = by["matthew-codex-1"]
    assert late["heard"] == [{"version": "version-2", "heard": False, "at": None, "said": None, "said_at": None, "said_id": None, "said_overturned": None}]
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
    assert names["account-sign-in"] == ("Choice", "Account sign-in")
    assert names["jonathan"] == ("Person", "Jonathan")
    assert names["file-clipboard-py"] == ("File", "clipboard.py")
    assert names["version-2"] == ("Version", "You paste earlier copies from the keybo…")
    assert names["version-1"] == ("Version", "version-1")
    assert got["paths"] == []


def test_graph_with_a_version_lights_the_heard_helpers(data):
    got = data.graph("version-2")
    assert {p["helper"]: p["lit"] for p in got["paths"]} == {
        "emma-claude-1": True, "emma-claude-2": True, "matthew-codex-2": True, "jonathan-opencode": False,
        "matthew-codex-1": False}
    ids = {i["id"] for i in got["items"]}
    pairs = {(l["from"], l["link"], l["to"]) for l in got["links"]}
    for p in got["paths"]:
        assert p["path"]["items"][0]["id"] == "version-2"
        assert {i["id"] for i in p["path"]["items"]} <= ids
        for l in p["path"]["links"]:
            assert (l["from"], l["link"], l["to"]) in pairs
    assert "3 lit and 2 dark" in got["coverage"] and "5 of 5 helpers with a path" in got["coverage"]


def test_copies_from_the_change_log(tmp_path):
    log = (entry(1, "own", "jonathan-laptop", 1, "2026-11-28T10:00:00Z")
           + entry(2, "own", "jonathan-laptop", 2, "2026-11-28T10:05:00Z")
           + entry(3, "received", "matthew-laptop", 1, "2026-11-28T09:00:00Z", "2026-11-28T10:06:00Z")
           + entry(4, "received", "matthew-laptop", 2, "2026-11-28T09:30:00Z", "2026-11-28T10:07:00Z")
           + entry(5, "stale", "emma-laptop", 1, "2026-11-28T09:45:00Z", "2026-11-28T10:08:00Z"))
    malformed = '{"n": 6, "kind": "received", "record": {"seq": 3, "copy": "matthew-laptop", "at": "2027-01-01T00:00:00Z"}}\n'
    unfinished = '{"n": 6, "kind": "received", "record": {"seq": 3, "copy": "matthew-laptop", "at": "2027-01-01T00:00:00Z"}}'
    d = make_copy(tmp_path / "copy", log + malformed + unfinished)  # the last line has no newline
    before = (d / "changes.jsonl").read_bytes()
    with PageData(d) as data:
        got = data.copies()
    assert got["copy"] == "jonathan-laptop" and got["kinds"] == "team"
    assert got["own_newest_at"] == "2026-11-28T10:05:00Z" and got["own_records"] == 2
    assert got["others"] == [
        {"copy": "emma-laptop", "highest_seq": 1, "records": 1, "newest_record_at": "2026-11-28T09:45:00Z",
         "last_received_at": "2026-11-28T10:08:00Z"},
        {"copy": "matthew-laptop", "highest_seq": 2, "records": 2, "newest_record_at": "2026-11-28T09:30:00Z",
         "last_received_at": "2026-11-28T10:07:00Z"}]
    assert got["coverage"].startswith("all 5 log entries") and "1 unreadable line skipped" in got["coverage"]
    assert (d / "changes.jsonl").read_bytes() == before  # read only


def test_graph_parts_for_version_2(data):
    got = data.graph("version-2")["parts"]
    assert got == {"background-saver": "dropped", "copy-alerts": "dropped", "account-sign-in": "dropped",
                   "keyboard-row": "new", "groundwork": "kept", "history": "kept", "pins": "kept",
                   "laptop-link": "kept"}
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
    assert "keyboard-row" not in got and "background-saver" in got
    assert data.graph()["parts"] == {}


def test_helpers_say_which_laptop_added_them(tmp_path):
    def add(seq, copy, agent_id, at):
        act = {"action": "add_item", "kind": "Agent", "item_id": agent_id, "fields": {"name": "n", "tool": "t"}}
        rec = records.make_record(seq, copy, "helper-a", at, act, KEY)
        return records.entry_line(records.received_entry(seq, "2026-11-28T10:06:00Z", rec))
    log = add(1, "matthew-laptop", "emma-claude-1", "2026-11-28T09:00:00Z") \
        + add(2, "emma-laptop", "matthew-codex-1", "2026-11-28T09:01:00Z") \
        + add(3, "jonathan-laptop", "matthew-codex-1", "2026-11-28T09:02:00Z")  # the first record counts
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        by = {h["id"]: h["laptop"] for h in data.helpers()["helpers"]}
    assert by == {"emma-claude-1": "matthew-laptop", "matthew-codex-1": "emma-laptop", "emma-claude-2": None,
                  "jonathan-opencode": None, "matthew-codex-2": None}


def test_a_refused_record_does_not_say_which_laptop_added_a_helper(tmp_path):
    act = {"action": "add_item", "kind": "Agent", "item_id": "emma-claude-1", "fields": {"name": "n", "tool": "t"}}
    verdict = {"step": "slip", "headline": "h", "reason": "r", "missing": [], "slip_version": None}
    first = records.make_record(1, "emma-laptop", "helper-a", "2026-11-28T09:00:00Z", act, KEY)
    second = records.make_record(1, "matthew-laptop", "helper-a", "2026-11-28T09:01:00Z", act, KEY)
    log = records.entry_line(records.refused_entry(1, "2026-11-28T10:06:00Z", first, verdict)) \
        + records.entry_line(records.received_entry(2, "2026-11-28T10:07:00Z", second))
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        by = {h["id"]: h["laptop"] for h in data.helpers()["helpers"]}
    assert by["emma-claude-1"] == "matthew-laptop"  # the record the copy took, not the refused one


def test_a_replay_copy_has_no_records_of_its_own_and_the_helpers_name_three_laptops(tmp_path):
    def add(n, seq, copy, agent_id):
        act = {"action": "add_item", "kind": "Agent", "item_id": agent_id, "fields": {"name": "n", "tool": "t"}}
        rec = records.make_record(seq, copy, "helper-a", f"2026-11-28T09:0{n}:00Z", act, KEY)
        return records.entry_line(records.received_entry(n, "2026-11-28T10:06:00Z", rec))
    log = add(1, 1, "jonathan-laptop", "emma-claude-1") + add(2, 1, "matthew-laptop", "matthew-codex-1") \
        + add(3, 1, "emma-laptop", "emma-claude-2")
    d = make_copy(tmp_path / "copy", log)
    with PageData(d) as data:
        got = data.copies()
        laptops = {h["laptop"] for h in data.helpers()["helpers"] if h["laptop"]}
    assert got["own_records"] == 0
    assert sorted(o["copy"] for o in got["others"]) == sorted(["jonathan-laptop", "emma-laptop", "matthew-laptop"])
    assert len(laptops) == 3  # the side bar lists these three and leaves the viewing copy out (app.js)


def test_copies_gives_replay_of_only_for_a_session_replay_copy(tmp_path):
    def copies_of(root, name, marker):
        d = make_copy(root / "copy", "")
        (d / "copy.toml").write_text(f'name = "{name}"\n', encoding="utf-8")
        if marker:
            (root / ".relate-session-root").write_text("{}\n", encoding="utf-8")
        with PageData(d) as data:
            return data.copies()
    assert copies_of(tmp_path / "a", "jonathan-laptop-replay", True)["replay_of"] == "jonathan-laptop"
    assert copies_of(tmp_path / "b", "x-replay", False)["replay_of"] is None  # no marker beside the copy
    assert copies_of(tmp_path / "c", "jonathan-laptop", True)["replay_of"] is None  # not named as a replay
    got = copies_of(tmp_path / "d", "jonathan-laptop", False)  # no records of its own, reads others: still listed
    assert got["replay_of"] is None and got["own_records"] == 0


def test_the_played_example_lists_three_laptops_and_never_its_replay_copy_where_ever_its_folder_is(tmp_path):
    inside = played_example(tmp_path)   # in its play folder: the session marker is beside it
    moved = tmp_path / "moved" / "copy"   # taken out of the play folder (no marker beside it), as a film or a copy of it may do
    shutil.copytree(inside, moved)
    assert not (moved.parent / ".relate-session-root").exists()
    for d in (inside, moved):
        with PageData(d) as data:
            got = data.copies()
            helpers = data.helpers()["helpers"]
            laptops = [l["copy"] for l in data.change("version-jonathan-2")["laptops"]]
        assert got["copy"] == "jonathan-replay" and got["replay_of"] == "jonathan"
        assert [o["copy"] for o in got["others"]] == ["emma", "jonathan", "matthew"]
        assert "records read from 3 other copies" in got["coverage"]
        assert {h["laptop"] for h in helpers if h["laptop"]} <= {"jonathan", "emma", "matthew"}
        assert laptops == ["jonathan", "emma", "matthew"]


def test_a_played_copy_served_through_a_symlink_is_still_known_as_a_replay(tmp_path):
    played = played_example(tmp_path)
    link = tmp_path / "elsewhere" / "current"   # the film serves the copy through a link in a folder with no session marker
    link.parent.mkdir()
    link.symlink_to(played, target_is_directory=True)
    with PageData(link) as data:
        got = data.copies()
    assert got["replay_of"] == "jonathan" and [o["copy"] for o in got["others"]] == ["emma", "jonathan", "matthew"]
    with PageData(link) as data:   # a viewer that wrote a record of its own is known by the marker beside the real folder, not by the fallback
        assert data._replay_of(True, set()) == "jonathan"
    assert PageData(played)._replay_of(True, set()) == "jonathan"
    moved = tmp_path / "moved"
    shutil.copytree(played, moved)
    with PageData(moved) as data:
        assert data._replay_of(True, set()) is None   # no marker anywhere and a record of its own: a real laptop


def test_a_record_naming_the_replay_copy_is_no_laptop_and_a_viewer_helper_stands_for_the_laptop_it_replays(tmp_path):
    d = played_example(tmp_path)
    with PageData(d) as data:
        entries, bad = data._log_entries()
        copy = dict(next(e for e in entries if e["record"]["copy"] == "emma"))
        copy["record"] = {**copy["record"], "copy": "jonathan-replay"}   # a record of the viewer's name that arrived as a received one
        data._log_entries = lambda: (entries + [copy], bad)
        got = data.copies()
        assert [o["copy"] for o in got["others"]] == ["emma", "jonathan", "matthew"]
        assert data._viewer_laptop("jonathan-replay") == "jonathan" and data._viewer_laptop("emma") == "emma"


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
        assert len(data.graph()["items"]) == 38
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
            c.execute("CREATE (:Version {id: 'version-5', sentence: 'pairing', at: '2026-11-28T11:40:00Z'})")
            c.execute("MATCH (a:Version {id: 'version-5'}), (b:Version {id: 'version-1'}) CREATE (a)-[:REPLACES]->(b)")
            c.execute("MATCH (a:Version {id: 'version-5'}), (b:Idea {id: 'clipboard-app'}) CREATE (a)-[:OF]->(b)")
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
    assert got["forked_ideas"] == ["clipboard-app"]
    forked = {c["id"]: c["idea_forked"] for c in got["changes"]}
    assert forked == {"version-5": True, "version-4": False, "version-3": False, "version-2": True, "version-1": True}  # the flag belongs to the idea


def test_helpers_tolerates_items_that_appear_between_queries(data):
    real = data._rows

    def racing(statement, params=None):
        rows = real(statement, params)
        if statement == pagedata_queries.AGENTS:
            rows = rows + [{"id": "new-agent", "name": "New", "tool": "codex", "person": None}]
        if statement == pagedata_queries.WORK_TIMES:
            rows = rows + [{"agent": "emma-claude-1", "work": "work-new", "at": "2026-11-28T12:00:00Z"},
                           {"agent": "ghost", "work": "work-ghost", "at": "2026-11-28T12:00:00Z"}]
        if statement == pagedata_queries.HEARD_TIMES:
            rows = rows + [{"agent": "ghost", "at": "2026-11-28T12:00:01Z"}]
        return rows

    data._rows = racing
    got = data.helpers()
    by = {h["id"]: h for h in got["helpers"]}
    assert "new-agent" in by and by["new-agent"]["heard"] == [
        {"version": "version-2", "heard": False, "at": None, "said": None, "said_at": None, "said_id": None, "said_overturned": None}]
    assert by["emma-claude-1"]["last_seen"] == "2026-11-28T12:00:00Z"
    assert len(by["emma-claude-1"]["works"]) == 1  # the unknown work shows on the next read


def test_a_replaced_graph_folder_is_followed(tmp_path):
    d = make_copy(tmp_path / "copy")
    with PageData(d) as data:
        assert len(data.graph()["items"]) == 38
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
        assert len(data.graph()["items"]) == 38  # restarted on the next request
        assert len(relate_pids(copy_dir / "graph")) == 1


def test_a_failure_inside_a_query_is_a_plain_error(copy_dir):
    with PageData(copy_dir) as data:
        with pytest.raises(PageDataError):
            data.conn.execute("MATCH (n RETURN")  # a refused statement is a plain error, not a crash
        assert data.conn.broken is False


# ---- which laptops have a change, and what each helper built before it heard ----

EXAMPLE_SESSION = ROOT / "demo" / "sessions" / "example"


def played_example(tmp_path):
    """The saved example played into a fresh copy (as tests/test_session.py plays it); its copy
    folder is the viewer `jonathan-replay`, which writes no record of its own."""
    from gatekeeper.session import play
    root = tmp_path / "root"
    play(EXAMPLE_SESSION, root, out=lambda line: None)
    return root / "jonathan"


def log_records(copy_dir):
    return [json.loads(l)["record"] for l in (copy_dir / "changes.jsonl").read_text().splitlines()]


def test_the_played_example_says_which_laptops_have_the_change(tmp_path):
    d = played_example(tmp_path)
    recs = log_records(d)
    sign = next(r for r in recs if r["copy"] == "jonathan" and r["action"]["action"] == "change_of_mind"
                and "version-jonathan-2" in r["action"]["statement"])
    with PageData(d) as data:
        got = data.change("version-jonathan-2")
    version_at = next(v["at"] for v in data_changes(d) if v["id"] == "version-jonathan-2")
    assert [l["copy"] for l in got["laptops"]] == ["jonathan", "emma", "matthew"]  # no viewer copy
    assert got["laptops"][0] == {"copy": "jonathan", "signed_here": True, "has_it_at": version_at}
    for l in got["laptops"][1:]:
        first = min((r for r in recs if r["copy"] == l["copy"] and r["seen"].get("jonathan", 0) >= sign["seq"]),
                    key=lambda r: r["seq"])
        assert l["signed_here"] is False and l["has_it_at"] == first["at"]
    times = [l["has_it_at"] for l in got["laptops"][1:]]
    assert times == sorted(times)
    assert "3 laptops found in 321 log records read" in got["coverage"]


def data_changes(d):
    with PageData(d) as data:
        return data.changes()["changes"]


def test_in_the_played_example_every_helper_built_its_work_before_the_change_but_two_tasks_after(tmp_path):
    """The demo story gives emma-claude-2 a second task, "Pin search", taken after the
    change and after it heard it; matthew-codex-1 takes "Sign-in button" after the change and
    before it heard it; every other helper has its one work, built before the change."""
    with PageData(played_example(tmp_path)) as data:
        got = data.change("version-jonathan-2")
    assert len(got["helpers"]) == 5
    for h in got["helpers"]:
        if h["id"] == "agent-jonathan-listedopencode":   # listed, never hooked: it cannot hear, so nothing of its is built before or after hearing
            assert [w["id"] for w in h["works"]] == ["work-jonathan-listedlaptoplink"] and h["built"] == []
            continue
        assert [w["id"] for w in h["works"]] == [b["work"] for b in h["built"]]
        assert [w["title"] for w in h["works"]] == [b["title"] for b in h["built"]]
        assert h["built_before_heard"] == (1 if h["id"] == "agent-matthew-codex1" else 0)
        if h["id"] == "agent-emma-claude2":
            assert [(b["title"], b["label"]) for b in h["built"]] == [
                ("Pins", "built before the change"), ("Pin search", "built after it heard")]
        elif h["id"] == "agent-matthew-codex1":
            assert [(b["title"], b["label"]) for b in h["built"]] == [
                ("Account sign-in", "built before the change"), ("Sign-in button", "built before it heard")]
        else:
            assert len(h["built"]) == 1 and h["built"][0]["label"] == "built before the change"
    # the listed helper's task counts in the total (it serves a part) but has no label: 6 of 7
    assert "6 of 7 pieces of work labelled" in got["coverage"]


def sign_record(seq, copy, at, seen, version="version-jonathan-2"):
    from gatekeeper.changes import build_statement
    text = build_statement("jonathan", copy, version, "idea-jonathan", "by pairing", "no app", "", (), (),
                           [("choice-jonathan-m", version, "History")], "Clipboard app")
    act = {"action": "change_of_mind", "statement": text, "assertion": ASSERTION, "credential": "x"}
    return records.make_record(seq, copy, "jonathan", at, act, KEY, seen)


def plain_record(seq, copy, at, seen, action):
    return records.make_record(seq, copy, f"{copy}-helper", at, action, KEY, seen)


def log_of(recs):
    lines = ""
    for n, r in enumerate(recs, 1):
        lines += json.dumps({"at": "2026-11-28T13:00:00Z", "kind": "received", "n": n, "record": r},
                            sort_keys=True, separators=(",", ":")) + "\n"
    return lines


ASSERTION = {"authenticator_data": "a", "client_data_json": "b", "signature": "c"}
ITEM = lambda kind, item_id, **f: {"action": "add_item", "kind": kind, "item_id": item_id, "fields": f}
LINK = lambda name, a, b: {"action": "add_link", "link": name, "from_id": a, "to_id": b}


def test_a_laptop_that_has_sent_nothing_since_the_change_has_no_time_and_comes_last():
    recs = [sign_record(1, "jonathan", "2026-11-28T11:00:00Z", {}),
            plain_record(1, "matthew", "2026-11-28T10:00:00Z", {}, ITEM("Task", "task-matthew-aaaaaaaa", title="t")),
            plain_record(2, "matthew", "2026-11-28T11:05:00Z", {"jonathan": 1}, ITEM("Task", "task-matthew-bbbbbbbb", title="t")),
            plain_record(3, "matthew", "2026-11-28T11:06:00Z", {"jonathan": 1}, ITEM("Task", "task-matthew-cccccccc", title="t")),
            plain_record(1, "emma", "2026-11-28T11:30:00Z", {}, ITEM("Task", "task-emma-aaaaaaaa", title="t"))]
    from gatekeeper.pagedata import _laptops_of
    out, note = _laptops_of(recs, "version-jonathan-2", "2026-11-28T11:00:00Z")
    assert out == [{"copy": "jonathan", "signed_here": True, "has_it_at": "2026-11-28T11:00:00Z"},
                   {"copy": "matthew", "signed_here": False, "has_it_at": "2026-11-28T11:05:00Z"},
                   {"copy": "emma", "signed_here": False, "has_it_at": None}]
    assert note == "3 laptops found in 5 log records read"


def test_a_version_the_log_has_no_signing_record_for_lists_no_laptops(tmp_path):
    recs = [plain_record(1, "matthew", "2026-11-28T10:00:00Z", {}, ITEM("Task", "task-matthew-aaaaaaaa", title="t"))]
    d = make_copy(tmp_path / "copy", log_of(recs))
    with PageData(d) as data:
        got = data.change("version-2")
    assert got["laptops"] == []
    assert "no laptops listed" in got["coverage"] and "1 laptop found in 1 log record read" in got["coverage"]
    assert all(h["built"] == [] and h["built_before_heard"] == 0 for h in got["helpers"])


def test_a_replaced_version_has_laptops_and_no_helpers(tmp_path):
    d = played_example(tmp_path)
    with PageData(d) as data:
        got = data.change("version-jonathan-1")
    assert got["current"] is False and got["helpers"] == []
    assert got["laptops"][0]["copy"] == "jonathan" and got["laptops"][0]["signed_here"] is True
    assert sorted(l["copy"] for l in got["laptops"]) == sorted(["jonathan", "emma", "matthew"])


def test_a_helper_that_took_work_after_the_change_and_before_it_heard_built_before_it_heard(tmp_path):
    """The same records as tests/test_labels.py: Laptop's first version, an agent, a work under it; then
    the cloud's second version, then work Laptop took having read only the first records."""
    from gatekeeper.changes import build_statement
    idea = "idea-laptop-i1"

    def change(version, replaces, copy, title=None):
        text = build_statement("matthew", copy, version, idea, "from the keyboard", "no app", replaces,
                               ("choice-laptop-history",) if replaces else (), (),
                               [] if replaces else [("choice-laptop-history", version, "History")], title)
        return {"action": "change_of_mind", "statement": text, "assertion": ASSERTION, "credential": "x"}

    def work(first, w):
        return [plain_record(first, "laptop", f"2026-11-28T11:0{first}:00Z", {"cloud": 1}, ITEM("Work", w, title="new")),
                plain_record(first + 1, "laptop", f"2026-11-28T11:0{first}:30Z", {"cloud": 1},
                             LINK("SERVES", w, "choice-laptop-history")),
                plain_record(first + 2, "laptop", f"2026-11-28T11:0{first}:40Z", {"cloud": 1},
                             LINK("TOOK", "agent-laptop-a1", w))]
    recs = [plain_record(1, "laptop", "2026-11-28T10:00:00Z", {}, change("version-laptop-v1", "", "laptop", "Clipboard")),
            plain_record(2, "laptop", "2026-11-28T10:01:00Z", {}, ITEM("Agent", "agent-laptop-a1", name="a", tool="codex")),
            plain_record(1, "cloud", "2026-11-28T10:30:00Z", {"laptop": 2}, change("version-cloud-v2", "version-laptop-v1", "cloud"))]
    recs += work(3, "work-laptop-w3")
    d = make_copy(tmp_path / "copy", log_of(recs))
    with PageData(d) as data:
        from gatekeeper import labels
        entries = data._log_entries()[0]
        assert [w.label for w in labels.labels_of(entries, "version-cloud-v2").labels] == [labels.BEFORE_HEARD]
        # the page's own answer gives the same label to the helper that took the work
        helper = {"id": "agent-laptop-a1", "works": [{"id": "work-laptop-w3", "title": "new"}]}
        found = {"helpers": [helper], "coverage": ""}
        data._add_built(found, entries, "version-cloud-v2")
    assert helper["built"] == [{"work": "work-laptop-w3", "title": "new", "label": "built before it heard"}]
    assert helper["built_before_heard"] == 1


def test_a_work_taken_after_the_change_and_before_the_agent_heard_it_is_built_before_it_heard_through_change(tmp_path):
    """The same label as above, reached through change() on a real copy (the played example) whose log gets
    three more records from emma's laptop: a piece of work, its part and its taker (matthew's helper), written
    having seen nothing, so not the Heard records of matthew's laptop."""
    d = played_example(tmp_path)
    recs = log_records(d)
    top = max(r["seq"] for r in recs if r["copy"] == "emma")
    w = "work-matthew-latepiece"
    more = [plain_record(top + 1, "emma", "2026-11-28T11:03:00Z", {}, ITEM("Work", w, title="Late piece")),
            plain_record(top + 2, "emma", "2026-11-28T11:03:01Z", {}, LINK("SERVES", w, "choice-jonathan-history")),
            plain_record(top + 3, "emma", "2026-11-28T11:03:02Z", {}, LINK("TOOK", "agent-matthew-codex2", w))]
    lines = (d / "changes.jsonl").read_text(encoding="utf-8")
    n = len(lines.splitlines())
    for i, r in enumerate(more, 1):
        lines += json.dumps({"at": "2026-11-28T13:00:00Z", "kind": "received", "n": n + i, "record": r},
                            sort_keys=True, separators=(",", ":")) + "\n"
    (d / "changes.jsonl").write_text(lines, encoding="utf-8")
    with PageData(d) as data:
        got = data.change("version-jonathan-2")
    by = {h["id"]: h for h in got["helpers"]}
    codex2 = by["agent-matthew-codex2"]
    assert {b["work"]: b["label"] for b in codex2["built"]} == {
        "work-matthew-history": "built before the change", w: "built before it heard"}
    assert codex2["built_before_heard"] == 1
    assert all(h["built_before_heard"] == (1 if k == "agent-matthew-codex1" else 0)  # matthew-codex-1 has its own record
               for k, h in by.items() if k != "agent-matthew-codex2")
    assert "7 of 8 pieces of work labelled" in got["coverage"]   # the listed task counts, unlabelled


# ---- "say it back": a helper's own line beside its heard ----

def add_said(d: Path, agent: str, version: str, line, at="2026-11-28T11:03:00Z"):
    """A SaidBack item, the Agent's SAID link to it and its OF link to the version, as the command writes them."""
    c = relate.connect(str(d / "graph"))
    try:
        sid = f"said-{agent}-{version}"
        c.execute("CREATE (:SaidBack {id: $id, line: $line, at: $at})", {"id": sid, "line": line, "at": at})
        c.execute("MATCH (a:Agent {id: $a}), (s:SaidBack {id: $s}) CREATE (a)-[:SAID]->(s)", {"a": agent, "s": sid})
        c.execute("MATCH (s:SaidBack {id: $s}), (v:Version {id: $v}) CREATE (s)-[:OF]->(v)", {"s": sid, "v": version})
    finally:
        c.close()


def test_a_line_shows_on_helpers_and_on_the_change(tmp_path):
    d = make_copy(tmp_path / "copy")
    add_said(d, "emma-claude-1", "version-2", "Copies sync by pairing only.")
    with PageData(d) as pd:
        by = {h["id"]: h for h in pd.helpers()["helpers"]}
        assert by["emma-claude-1"]["heard"] == [{
            "version": "version-2", "heard": True, "at": "2026-11-28T11:02:07Z",
            "said": "Copies sync by pairing only.", "said_at": "2026-11-28T11:03:00Z",
            "said_id": "said-emma-claude-1-version-2", "said_overturned": None}]
        for other in ("emma-claude-2", "matthew-codex-1", "jonathan-opencode"):
            assert by[other]["heard"][0]["said"] is None and by[other]["heard"][0]["said_at"] is None
        hs = {h["id"]: h for h in pd.change("version-2")["helpers"]}
        assert (hs["emma-claude-1"]["said"], hs["emma-claude-1"]["said_at"]) == (
            "Copies sync by pairing only.", "2026-11-28T11:03:00Z")
        assert all(h["said"] is None and h["said_at"] is None for k, h in hs.items() if k != "emma-claude-1")


def test_a_line_is_for_its_own_version_only(tmp_path):
    d = make_copy(tmp_path / "copy")
    add_said(d, "emma-claude-1", "version-1", "About the old one.")
    with PageData(d) as pd:
        assert all(h["heard"][0]["said"] is None for h in pd.helpers()["helpers"])
        assert all(h["said"] is None for h in pd.change("version-2")["helpers"])


@pytest.mark.parametrize("raw, want", [
    ("plain words", "plain words"),
    ("one\nline\r\nbreak\tand\x00ctl\x85x y z", "one line break and ctl x y z"),
    ("a‪b‫c‬d‭e‮f⁦g⁧h⁨i⁩j", "a b c d e f g h i j"),
    ("  many    spaces \n\n here  ", "many spaces here"),
    ("a\u200eb\u200fc\u061cd", "a b c d"),
    ("\u200e\u061c", None),
    ("\n‮ \x00", None),
    ("", None),
    ("<img src=x onerror=alert(1)>", "<img src=x onerror=alert(1)>"),
    ("x" * 200, "x" * 200),
    ("x" * 201, "x" * 199 + "…"),
    ("x" * 5000, "x" * 199 + "…"),
    (None, None), (7, None),
])
def test_clean_said(raw, want):
    assert pagedata_queries.clean_said(raw) == want


def test_a_long_or_hostile_line_is_cleaned_on_both_endpoints(tmp_path):
    d = make_copy(tmp_path / "copy")
    add_said(d, "emma-claude-1", "version-2", "x" * 5000)
    add_said(d, "jonathan-opencode", "version-2", "a\nb‮c  d")
    add_said(d, "matthew-codex-2", "version-2", "\n‮")
    with PageData(d) as pd:
        by = {h["id"]: h["heard"][0] for h in pd.helpers()["helpers"]}
        assert by["emma-claude-1"]["said"] == "x" * 199 + "…" and len(by["emma-claude-1"]["said"]) == 200
        assert by["jonathan-opencode"]["said"] == "a b c d"
        assert by["matthew-codex-2"]["said"] is None
        hs = {h["id"]: h for h in pd.change("version-2")["helpers"]}
        assert hs["emma-claude-1"]["said"] == by["emma-claude-1"]["said"]
        assert hs["jonathan-opencode"]["said"] == "a b c d" and hs["matthew-codex-2"]["said"] is None


def test_a_copy_whose_kinds_have_no_said_back_gives_null_everywhere(tmp_path):
    d = make_copy(tmp_path / "copy")
    add_said(d, "emma-claude-1", "version-2", "never read")
    # a kinds file from before the kind: no SaidBack kind, no SAID link, no OF pair for it
    from test_demo_statements import kinds_without
    text = kinds_without(tmp_path, ["SaidBack"], "no-said-back.toml").read_text(encoding="utf-8")
    assert "SaidBack" not in text.split("[signed]")[0]
    (d / "kinds.toml").write_text(text, encoding="utf-8")
    with PageData(d) as pd:
        assert "SaidBack" not in pd.kinds.fields
        assert all(h["heard"][0]["said"] is None and h["heard"][0]["said_at"] is None for h in pd.helpers()["helpers"])
        assert all(h["said"] is None and h["said_at"] is None for h in pd.change("version-2")["helpers"])


def test_a_copy_with_no_lines_at_all_gives_null(data):
    assert all(h["heard"][0]["said"] is None for h in data.helpers()["helpers"])
    assert all(h["said"] is None for h in data.change("version-2")["helpers"])


def test_said_back_items_and_links_are_not_drawn_on_the_graph(tmp_path):
    plain = make_copy(tmp_path / "plain")
    said = make_copy(tmp_path / "said")
    add_said(said, "emma-claude-1", "version-2", "Copies sync by pairing only.")
    add_said(said, "jonathan-opencode", "version-2", "Mine too.")
    with PageData(plain) as a, PageData(said) as b:
        assert b.graph() == a.graph()
        assert b.graph("version-2") == a.graph("version-2")
        got = b.graph()
        assert not [i for i in got["items"] if i["kind"] == "SaidBack"]
        assert not [l for l in got["links"] if l["link"] == "SAID" or l["from"].startswith("said-")]


# ---- the first line each helper hears (the change answer's `opening`) -------------------------------

def _write(copy_dir, *statements):
    """Run (statement, params) pairs on the copy's graph before a PageData opens it."""
    c = relate.connect(str(copy_dir / "graph"))
    try:
        for q, p in statements:
            c.execute(q, p)
    finally:
        c.close()


def _took(agent, work, choice, title="more", at=None):
    return [("CREATE (:Work {id: $w, title: $t, at: $at})", {"w": work, "t": title, "at": at}),
            ("MATCH (w:Work {id: $w}), (c:Choice {id: $c}) CREATE (w)-[:SERVES]->(c)", {"w": work, "c": choice}),
            ("MATCH (a:Agent {id: $a}), (w:Work {id: $w}) CREATE (a)-[:TOOK]->(w)", {"a": agent, "w": work})]


def _hook_line(copy_dir, agent, version="version-2"):
    from gatekeeper import hooks
    return hooks.opening_text(hooks.read_view(copy_dir, agent, None, True)["versions"][version])


def _later(d, *acts, at="2026-11-28T11:30:00Z"):
    """Write each (action, graph statements) into the played copy as a record logged at `at` by emma's laptop
    and into its graph, as a later record would be."""
    recs = log_records(d)
    top = max(r["seq"] for r in recs if r["copy"] == "emma")
    lines = (d / "changes.jsonl").read_text(encoding="utf-8")
    n = len(lines.splitlines())
    for i, (action, statements) in enumerate(acts, 1):
        r = plain_record(top + i, "emma", at, {}, action)
        lines += json.dumps({"at": "2026-11-28T13:00:00Z", "kind": "received", "n": n + i, "record": r},
                            sort_keys=True, separators=(",", ":")) + "\n"
    (d / "changes.jsonl").write_text(lines, encoding="utf-8")
    _write(d, *[st for _, sts in acts for st in sts])


NEEDS_GS = (LINK("NEEDS", "choice-jonathan-history", "choice-jonathan-accountsignin"),
            [("MATCH (a:Choice {id: 'choice-jonathan-history'}), (b:Choice {id: 'choice-jonathan-accountsignin'}) CREATE (a)-[:NEEDS]->(b)", {})])


def test_every_helpers_opening_is_the_hooks_line_on_the_played_example(tmp_path):
    d = played_example(tmp_path)
    with PageData(d) as pd:
        opening = pd.change("version-jonathan-2")["opening"]
        helpers = [h["id"] for h in pd.helpers()["helpers"]]
    assert sorted(opening) == sorted(helpers) and len(helpers) >= 5
    for agent in helpers:
        assert opening[agent] == _hook_line(d, agent, "version-jonathan-2"), agent   # emma-claude-2's new work at 11:26 changes nothing it heard
    assert opening["agent-matthew-codex2"].endswith(" carries on.")
    assert opening["agent-matthew-codex1"].endswith("That was your task. Stop.")


def test_a_helper_whose_shared_file_link_was_logged_before_it_heard_is_shown_its_quoted_line(tmp_path):
    from test_web_answers import _cut_session, _play
    d = _play(_cut_session(tmp_path / "cut", "2026-11-28T11:03:30Z"), tmp_path / "root")
    with PageData(d) as pd:
        change = pd.change("version-jonathan-2")
    by = {h["id"]: h for h in change["helpers"]}
    assert by["agent-emma-claude2"]["answer"] == "warning" and all(w["way"] == "shared file" for w in by["agent-emma-claude2"]["why"])
    assert change["opening"]["agent-emma-claude2"] == _hook_line(d, "agent-emma-claude2", "version-jonathan-2")
    assert change["opening"]["agent-emma-claude2"].endswith("Check it still makes sense before you go on.")
    assert change["opening"]["agent-jonathan-listedopencode"].endswith("Check it still makes sense before you go on.")   # its need was logged before it heard


def test_a_need_added_after_a_helper_heard_hides_the_line_it_never_heard(tmp_path):
    d = played_example(tmp_path)
    _later(d, NEEDS_GS)
    with PageData(d) as pd:
        change = pd.change("version-jonathan-2")
    assert {h["id"]: h["answer"] for h in change["helpers"]}["agent-matthew-codex2"] == "warning"   # now
    assert change["opening"]["agent-matthew-codex2"] is None                                         # it heard "carries on"
    assert change["opening"]["agent-emma-claude2"].endswith("Check it still makes sense before you go on.")        # the need changes nothing it heard
    assert change["opening"]["agent-matthew-codex1"].endswith("Stop.")                               # not heard: the line it will hear


def test_a_record_that_cannot_change_an_answer_leaves_the_line(tmp_path):
    d = played_example(tmp_path)
    _later(d, (ITEM("Task", "task-emma-aaaaaaaa", title="t"), []))
    with PageData(d) as pd:
        assert pd.change("version-jonathan-2")["opening"]["agent-matthew-codex2"].endswith(" carries on.")


def _own_work(d, agent, choice, work):
    took = (ITEM("Work", work, title="w"), [("CREATE (:Work {id: $w, title: 'w', at: '2026-11-28T11:30:00Z'})", {"w": work})])
    link = lambda name, a, b, ka, kb: (LINK(name, a, b), [(f"MATCH (a:{ka} {{id: $a}}), (b:{kb} {{id: $b}}) CREATE (a)-[:{name}]->(b)", {"a": a, "b": b})])
    _later(d, took, link("SERVES", work, choice, "Work", "Choice"), link("TOOK", agent, work, "Agent", "Work"))


def test_new_work_after_a_helper_heard_changes_its_line_only_when_the_answer_grew(tmp_path):
    d = played_example(tmp_path)
    _own_work(d, "agent-matthew-codex2", "choice-jonathan-keyboardrow", "work-x1")   # a live part: it still hears "carries on"
    with PageData(d) as pd:
        assert pd.change("version-jonathan-2")["opening"]["agent-matthew-codex2"].endswith(" carry on.")
    d2 = played_example(tmp_path / "again")
    _own_work(d2, "agent-matthew-codex2", "choice-jonathan-accountsignin", "work-x2")   # a dropped part: it was never told to stop
    with PageData(d2) as pd:
        change = pd.change("version-jonathan-2")
    assert [h["answer"] for h in change["helpers"] if h["id"] == "agent-matthew-codex2"] == ["stop"]
    assert change["opening"]["agent-matthew-codex2"] is None


def test_a_record_made_earlier_on_another_laptop_but_logged_after_the_hearing_counts_as_after(tmp_path):
    """The need is stamped 11:01, before matthew-codex-2 heard (11:02:07), but reaches the log as emma's newest record,
    which matthew's laptop had not seen: the log, not the clock, says it came after."""
    d = played_example(tmp_path)
    _later(d, NEEDS_GS, at="2026-11-28T11:01:00Z")
    with PageData(d) as pd:
        change = pd.change("version-jonathan-2")
    assert {h["id"]: h["answer"] for h in change["helpers"]}["agent-matthew-codex2"] == "warning"
    assert change["opening"]["agent-matthew-codex2"] is None


def test_a_version_logged_after_the_hearing_hides_the_line_even_when_it_is_stamped_before(tmp_path):
    d = played_example(tmp_path)
    recs = log_records(d)
    top = max(r["seq"] for r in recs if r["copy"] == "emma")
    r = sign_record(top + 1, "emma", "2026-11-28T11:05:00Z", {}, version="version-emma-fork")
    lines = (d / "changes.jsonl").read_text()
    lines += json.dumps({"at": "2026-11-28T11:30:00Z", "kind": "received", "n": len(lines.splitlines()) + 1, "record": r},
                        sort_keys=True, separators=(",", ":")) + "\n"
    (d / "changes.jsonl").write_text(lines)
    _write(d,
        ("CREATE (:Version {id: 'version-emma-fork', sentence: 'Keep Account sign-in', at: '2026-11-28T11:05:00Z'})", {}),
        ("MATCH (n:Version {id: 'version-emma-fork'}), (o:Version {id: 'version-jonathan-1'}) CREATE (n)-[:REPLACES]->(o)", {}),
        ("MATCH (n:Version {id: 'version-emma-fork'}), (:Version {id: 'version-jonathan-2'})-[:OF]->(i:Idea) CREATE (n)-[:OF]->(i)", {}),
        ("MATCH (n:Version {id: 'version-emma-fork'}), (:Version {id: 'version-jonathan-2'})-[:SIGNED_BY]->(p:Person) CREATE (n)-[:SIGNED_BY]->(p)", {}),
        ("MATCH (n:Version {id: 'version-emma-fork'}), (c:Choice {id: 'choice-jonathan-accountsignin'}) CREATE (c)-[:PART_OF]->(n)", {}))
    with PageData(d) as pd:
        change = pd.change("version-jonathan-2")
    assert change["fork"] is True
    assert change["opening"]["agent-matthew-codex1"] is None


def test_a_helper_stopped_by_two_dropped_parts_hears_both_named(copy_dir):
    _write(copy_dir, *_took("matthew-codex-1", "work-extra", "background-saver"))
    with PageData(copy_dir) as pd:
        line = pd.change("version-2")["opening"]["matthew-codex-1"]
    assert re.match(r"(Account sign-in and Background saver|Background saver and Account sign-in) were dropped by Jonathan at \d\d:\d\d\. Those were your tasks\. Stop\.$", line)
    assert line == _hook_line(copy_dir, "matthew-codex-1")


def test_a_helper_with_no_recorded_work_has_the_made_a_change_line(copy_dir):
    _write(copy_dir, ("CREATE (:Agent {id: 'agent-idle', name: 'idle-helper', tool: 'codex'})", {}))
    with PageData(copy_dir) as pd:
        line = pd.change("version-2")["opening"]["agent-idle"]
    assert re.match(r"Jonathan made a change at \d\d:\d\d\.$", line)
    assert line == _hook_line(copy_dir, "agent-idle")


def test_a_name_is_cut_by_characters_as_the_hooks_cut_it(copy_dir):
    title = "Sign-in with a passkey \U0001F511 for people and staff"   # 52 characters, an emoji among them
    _write(copy_dir, ("MATCH (c:Choice {id: 'account-sign-in'}) SET c.title = $t", {"t": title}))
    with PageData(copy_dir) as pd:
        line = pd.change("version-2")["opening"]["matthew-codex-1"]
    assert line.startswith(title[:39] + "\u2026 was dropped by Jonathan") and line == _hook_line(copy_dir, "matthew-codex-1")
