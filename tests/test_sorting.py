"""The sorting queries (docs/sorting.md): the example's answers, the preview, the read-only server, speed."""

import asyncio
import os
import subprocess
import time
from pathlib import Path

import pytest
import relate

from gatekeeper import sorting
from gatekeeper.team_example import write_example

ROOT = Path(__file__).parent.parent
RELATE = ROOT / ".tools" / "relate"


@pytest.fixture
def conn():
    c = relate.connect(":memory:")
    write_example(c)
    try:
        yield c
    finally:
        c.close()


def snapshot(conn):
    """Every node and every link, as sorted plain values."""
    nodes = sorted(
        (tuple(r["labels"]), tuple(sorted(r["props"].items())))
        for r in (x.data() for x in conn.execute(
            "MATCH (n) RETURN labels(n) AS labels, properties(n) AS props").fetchall()))
    links = sorted(
        (r["a"], r["t"], r["b"]) for r in (x.data() for x in conn.execute(
            "MATCH (a)-[r]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b").fetchall()))
    return nodes, links


def answers(res):
    return {a["id"]: a["answer"] for a in res["agents"]}


EXPECTED = {
    "priya-claude-1": "stop", "theo-codex-1": "stop",
    "priya-claude-2": "warning", "maya-opencode": "warning",
    "theo-codex-2": "carry on",
}


def test_every_read_query_starts_with_match():
    for name, text in sorting.READ_QUERIES.items():
        assert text.startswith("MATCH"), name
        for word in ("CREATE", "SET ", "DELETE", "MERGE", "REMOVE"):
            assert word not in text, (name, word)


def test_current_version_and_choices(conn):
    assert [v["id"] for v in sorting.current_versions(conn)] == ["version-2"]
    live = {c["id"] for c in sorting.live_choices(conn)}
    assert live == {"shift-matching", "dashboard", "reminders", "groundwork", "texts"}
    assert {c["id"] for c in sorting.dropped_choices(conn, "version-2")} == {
        "calendar-view", "drag-to-swap", "google-sign-in"}


def test_the_example_answers(conn):
    res = sorting.sort_version(conn, "version-2")
    assert answers(res) == EXPECTED
    by = {a["id"]: a for a in res["agents"]}
    assert res["version"]["signer"] == "Maya"
    assert res["version"]["sentence"] == "by text message; no app for volunteers"
    # warnings say which way and name the file or the needed choice
    why = by["priya-claude-2"]["why"]
    assert {w["way"] for w in why} == {"shared file"} and {w["file"] for w in why} == {"app.py"}
    assert {w["dropped_choice"] for w in why} == {"drag-to-swap", "google-sign-in"}
    assert [(w["way"], w["needed"]) for w in by["maya-opencode"]["why"]] == [("needs", "google-sign-in")]
    assert by["priya-claude-1"]["works"][0]["title"] == "drag-to-swap"
    # heard
    assert {a["id"] for a in res["agents"] if not a["heard"]} == {"theo-codex-1"}
    assert by["theo-codex-2"]["heard_at"] == "2026-11-28T11:02:07Z"
    assert by["theo-codex-1"]["heard_at"] is None
    assert res["coverage"] == {"with_work": 5, "sorted": 5, "heard": 4}


def test_paths(conn):
    by = {a["id"]: a for a in sorting.sort_version(conn, "version-2")["agents"]}

    def ids(a):
        return [i["id"] for i in by[a]["path"]["items"]], [l["link"] for l in by[a]["path"]["links"]]

    assert ids("priya-claude-1") == (
        ["version-2", "calendar-view", "drag-to-swap", "work-drag-to-swap", "priya-claude-1"],
        ["DROPS", "PART_OF", "SERVES", "TOOK"])
    assert ids("theo-codex-1") == (
        ["version-2", "google-sign-in", "work-google-sign-in", "theo-codex-1"], ["DROPS", "SERVES", "TOOK"])
    assert ids("priya-claude-2") == (
        ["version-2", "google-sign-in", "work-google-sign-in", "file-app-py", "work-dashboard", "priya-claude-2"],
        ["DROPS", "SERVES", "CHANGED", "CHANGED", "TOOK"])
    assert ids("maya-opencode") == (
        ["version-2", "google-sign-in", "reminders", "work-reminders", "maya-opencode"],
        ["DROPS", "NEEDS", "SERVES", "TOOK"])
    assert ids("theo-codex-2") == (
        ["version-2", "shift-matching", "work-shift-matching", "theo-codex-2"], ["PART_OF", "SERVES", "TOOK"])
    # every link is drawn in its real direction
    first = by["priya-claude-1"]["path"]["links"]
    assert (first[1]["from"], first[1]["to"]) == ("drag-to-swap", "calendar-view")


def test_several_works_take_the_most_serious_answer(conn):
    conn.execute("MATCH (a:Agent {id: 'theo-codex-2'}) CREATE (a)-[:TOOK]->(:Work {id: 'extra', title: 'extra'})"
                 "-[:SERVES]->(:Choice {id: 'x'})")
    conn.execute("MATCH (w:Work {id: 'extra'}), (c:Choice {id: 'google-sign-in'}) CREATE (w)-[:SERVES]->(c)")
    res = sorting.sort_version(conn, "version-2")
    a = {x["id"]: x for x in res["agents"]}["theo-codex-2"]
    assert a["answer"] == "stop"
    assert {w["id"] for w in a["works"]} == {"work-shift-matching", "extra"}


def test_a_replaced_version_cannot_be_sorted(conn):
    with pytest.raises(ValueError):
        sorting.sort_version(conn, "version-1")
    with pytest.raises(ValueError):
        sorting.sort_version(conn, "nope")


def test_what_if_leaves_the_graph_exactly_as_it_was(conn):
    before = snapshot(conn)
    res = sorting.what_if(conn, "version-2", "no dashboard for now", ["dashboard"])
    assert snapshot(conn) == before
    assert conn.autocommit is True
    assert res["draft"] and res["version"]["id"] == sorting.DRAFT_ID
    assert answers(res) == {
        "priya-claude-1": "stop", "theo-codex-1": "stop", "priya-claude-2": "stop",
        "maya-opencode": "warning", "theo-codex-2": "carry on"}
    by = {x["id"]: x for x in res["agents"]}
    assert by["priya-claude-1"]["why"][0]["dropped_by"] == "version-2"
    assert by["priya-claude-2"]["why"][0]["dropped_by"] == sorting.DRAFT_ID
    assert [(w["way"], w["needed"]) for w in by["maya-opencode"]["why"]] == [("needs", "google-sign-in")]
    assert [i["id"] for i in by["theo-codex-1"]["path"]["items"]] == [
        sorting.DRAFT_ID, "version-2", "google-sign-in", "work-google-sign-in", "theo-codex-1"]
    assert [l["link"] for l in by["theo-codex-1"]["path"]["links"]] == ["REPLACES", "DROPS", "SERVES", "TOOK"]
    assert res["coverage"] == {"with_work": 5, "sorted": 5, "heard": 0}
    # still usable, and the real answers are unchanged
    assert answers(sorting.sort_version(conn, "version-2")) == EXPECTED


def test_what_if_drops_a_nested_choice_and_rolls_back_after_an_error(conn):
    before = snapshot(conn)
    with pytest.raises(ValueError):
        sorting.what_if(conn, "version-2", "", ["dashboard"])
    with pytest.raises(ValueError):
        sorting.what_if(conn, "version-2", "x", ["no-such-choice"])
    # an error from inside the batch still rolls it back
    real = sorting.sort_version
    sorting.sort_version = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        with pytest.raises(RuntimeError):
            sorting.what_if(conn, "version-2", "x", ["dashboard"])
    finally:
        sorting.sort_version = real
    assert snapshot(conn) == before and conn.autocommit is True
    sorting.what_if(conn, "version-2", "x", ["reminders", "texts"])
    assert snapshot(conn) == before


def test_through_the_read_only_server(tmp_path):
    """Every read query, sent through `relate serve --mcp stdio --read-only=live`, gives the embedded answers."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    import json

    store = tmp_path / "store"
    c = relate.connect(str(store))
    try:
        write_example(c)
        embedded = sorting.sort_version(c, "version-2")
        embedded_queries = {
            "current_versions": sorting.current_versions(c), "live_choices": sorting.live_choices(c),
            "dropped": sorting.dropped_choices(c, "version-2"),
        }
    finally:
        c.close()
    assert embedded["coverage"] == {"with_work": 5, "sorted": 5, "heard": 4}
    closed = {}

    async def main():
        params = StdioServerParameters(
            command=str(RELATE), args=["serve", "--mcp", "stdio", "--database", str(store), "--read-only=live"],
            env=dict(os.environ, DO_NOT_TRACK="1"))
        loop = asyncio.get_running_loop()
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as session:
                await session.initialize()
                assert "write_cypher" not in [t.name for t in (await session.list_tools()).tools]

                def runner(statement, parameters):
                    async def call():
                        res = await session.call_tool("read_cypher", {"statement": statement, "parameters": parameters})
                        text = "".join(getattr(x, "text", "") for x in res.content)
                        assert not res.is_error, (statement, text)
                        return json.loads(text)["rows"]
                    return asyncio.run_coroutine_threadsafe(call(), loop).result(timeout=30)

                def work():
                    deadline = time.time() + 15
                    while True:  # the server lags a fraction of a second behind the writer
                        got = sorting.sort_version(runner, "version-2")
                        if got == embedded or time.time() > deadline:
                            break
                        time.sleep(0.25)
                    return got, {
                        "current_versions": sorting.current_versions(runner),
                        "live_choices": sorting.live_choices(runner),
                        "dropped": sorting.dropped_choices(runner, "version-2")}

                return await asyncio.to_thread(work)

    got, queries = asyncio.run(main())
    assert got == embedded
    assert queries == embedded_queries
    # stdio_client closed stdin on leaving the block, so the server exits
    out = subprocess.run(["pgrep", "-f", f"--database {store}"], capture_output=True, text=True)
    deadline = time.time() + 10
    while out.stdout.strip() and time.time() < deadline:
        time.sleep(0.2)
        out = subprocess.run(["pgrep", "-f", f"--database {store}"], capture_output=True, text=True)
    assert out.stdout.strip() == "", "the read-only server is still running"


def _big_graph(conn):
    levels, per_level = 10, 200
    choices = [{"id": f"c-{lv}-{i}", "lv": lv, "i": i} for lv in range(1, levels + 1) for i in range(per_level)]
    conn.execute("CREATE (:Idea {id: 'big'}), (:Version {id: 'old'}), (:Version {id: 'big-v'})")
    conn.execute("MATCH (o:Version {id: 'old'}), (n:Version {id: 'big-v'}) CREATE (n)-[:REPLACES]->(o)")
    conn.execute("UNWIND $rows AS r CREATE (:Choice {id: r.id, title: r.id})", {"rows": choices})
    top = [{"c": c["id"]} for c in choices if c["lv"] == 1]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (v:Version {id: 'big-v'}) CREATE (c)-[:PART_OF]->(v)",
                 {"rows": top})
    nested = [{"c": c["id"], "p": f"c-{c['lv'] - 1}-{c['i']}"} for c in choices if c["lv"] > 1]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (p:Choice {id: r.p}) CREATE (c)-[:PART_OF]->(p)",
                 {"rows": nested})
    drops = [{"c": f"c-1-{i}"} for i in range(0, 200, 5)]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (v:Version {id: 'big-v'}) CREATE (v)-[:DROPS]->(c)",
                 {"rows": drops})
    needs = [{"a": f"c-3-{i}", "b": f"c-2-{(i + 1) % 200}"} for i in range(0, 200, 3)]
    conn.execute("UNWIND $rows AS r MATCH (a:Choice {id: r.a}), (b:Choice {id: r.b}) CREATE (a)-[:NEEDS]->(b)",
                 {"rows": needs})
    conn.execute("UNWIND range(0, 2999) AS i CREATE (:File {id: 'f' + toString(i), path: 'f' + toString(i) + '.py'})")
    agents = [{"a": f"ag{i}", "w": f"wk{i}", "c": choices[(i * 7) % len(choices)]["id"]} for i in range(500)]
    conn.execute("UNWIND $rows AS r CREATE (a:Agent {id: r.a, name: r.a, tool: 'codex'}), (w:Work {id: r.w, title: r.w}), "
                 "(a)-[:TOOK]->(w)", {"rows": agents})
    conn.execute("UNWIND $rows AS r MATCH (w:Work {id: r.w}), (c:Choice {id: r.c}) CREATE (w)-[:SERVES]->(c)",
                 {"rows": agents})
    changed = [{"w": f"wk{i}", "f": f"f{(i * 6 + k) % 3000}"} for i in range(500) for k in range(6)]
    conn.execute("UNWIND $rows AS r MATCH (w:Work {id: r.w}), (f:File {id: r.f}) CREATE (w)-[:CHANGED]->(f)",
                 {"rows": changed})
    conn.execute("MATCH (a:Agent), (v:Version {id: 'big-v'}) WHERE a.id < 'ag25' "
                 "CREATE (a)-[:HEARD]->(:Heard {at: 'x'})-[:OF]->(v)")


def test_speed_on_a_larger_graph():
    conn = relate.connect(":memory:")
    try:
        _big_graph(conn)
        n = conn.execute("MATCH (c:Choice) RETURN count(c) AS n").fetchall()[0]["n"]
        assert n >= 2000
        start = time.perf_counter()
        res = sorting.sort_version(conn, "big-v")
        elapsed = time.perf_counter() - start
        print(f"\nwhole sorting of {n} choices, 500 agents with work, 3000 files: {elapsed:.2f} s")
        assert elapsed < 2.0
        assert res["coverage"]["with_work"] == 500
        assert {a["answer"] for a in res["agents"]} >= {"stop", "carry on"}
    finally:
        conn.close()


def test_the_doc_shows_every_query():
    doc = (ROOT / "docs" / "sorting.md").read_text()
    for name, text in sorting.READ_QUERIES.items():
        if name != "version":
            assert text in doc, name
    assert "freed" not in doc
