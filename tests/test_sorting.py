"""The sorting queries (docs/sorting.md): the example's answers, the preview, the read-only server, speed."""

import asyncio
import os
import subprocess
import time
from pathlib import Path

import pytest
import relate

from gatekeeper import sorting, trycmd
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
    "emma-claude-1": "stop", "matthew-codex-1": "stop",
    "emma-claude-2": "warning", "jonathan-opencode": "warning",
    "matthew-codex-2": "carry on",
}


def test_every_read_query_starts_with_match():
    for name, text in sorting.READ_QUERIES.items():
        assert text.startswith("MATCH"), name
        for word in ("CREATE", "SET ", "DELETE", "MERGE", "REMOVE"):
            assert word not in text, (name, word)


def test_current_version_and_choices(conn):
    assert [v["id"] for v in sorting.current_versions(conn)] == ["version-2"]
    live = {c["id"] for c in sorting.live_choices(conn)}
    assert live == {"history", "pins", "laptop-link", "groundwork", "keyboard-row"}
    assert {c["id"] for c in sorting.dropped_choices(conn, "version-2")} == {
        "background-saver", "copy-alerts", "account-sign-in"}


def test_the_example_answers(conn):
    res = sorting.sort_version(conn, "version-2")
    assert answers(res) == EXPECTED
    by = {a["id"]: a for a in res["agents"]}
    assert res["version"]["signer"] == "Jonathan"
    assert res["version"]["sentence"] == "You paste earlier copies from the keyboard, not from an app."
    # warnings say which way and name the file or the needed choice
    why = by["emma-claude-2"]["why"]
    assert {w["way"] for w in why} == {"shared file"} and {w["file"] for w in why} == {"clipboard.py"}
    assert {d["choice"] for w in why for d in w["dropped"]} == {"copy-alerts", "account-sign-in"}
    assert [(w["way"], w["needed"]) for w in by["jonathan-opencode"]["why"]] == [("needs", "account-sign-in")]
    assert by["emma-claude-1"]["works"][0]["title"] == "Copy alerts"
    # heard
    assert {a["id"] for a in res["agents"] if not a["heard"]} == {"matthew-codex-1", "jonathan-opencode"}   # OpenCode has no hooks: it never hears
    assert by["matthew-codex-2"]["heard_at"] == "2026-11-28T11:02:07Z"
    assert by["matthew-codex-1"]["heard_at"] is None
    assert res["coverage"] == {"with_work": 5, "sorted": 5, "heard": 3}


def test_paths(conn):
    by = {a["id"]: a for a in sorting.sort_version(conn, "version-2")["agents"]}

    def ids(a):
        return [i["id"] for i in by[a]["path"]["items"]], [l["link"] for l in by[a]["path"]["links"]]

    assert ids("emma-claude-1") == (
        ["version-2", "background-saver", "copy-alerts", "work-copy-alerts", "emma-claude-1"],
        ["DROPS", "PART_OF", "SERVES", "TOOK"])
    assert ids("matthew-codex-1") == (
        ["version-2", "account-sign-in", "work-account-sign-in", "matthew-codex-1"], ["DROPS", "SERVES", "TOOK"])
    assert ids("emma-claude-2") == (
        ["version-2", "account-sign-in", "work-account-sign-in", "file-clipboard-py", "work-pins", "emma-claude-2"],
        ["DROPS", "SERVES", "CHANGED", "CHANGED", "TOOK"])
    assert ids("jonathan-opencode") == (
        ["version-2", "account-sign-in", "laptop-link", "work-laptop-link", "jonathan-opencode"],
        ["DROPS", "NEEDS", "SERVES", "TOOK"])
    assert ids("matthew-codex-2") == (
        ["version-2", "history", "work-history", "matthew-codex-2"], ["PART_OF", "SERVES", "TOOK"])
    # every link is drawn in its real direction
    first = by["emma-claude-1"]["path"]["links"]
    assert (first[1]["from"], first[1]["to"]) == ("copy-alerts", "background-saver")


def test_several_works_take_the_most_serious_answer(conn):
    conn.execute("MATCH (a:Agent {id: 'matthew-codex-2'}) CREATE (a)-[:TOOK]->(:Work {id: 'extra', title: 'extra'})"
                 "-[:SERVES]->(:Choice {id: 'x'})")
    conn.execute("MATCH (w:Work {id: 'extra'}), (c:Choice {id: 'account-sign-in'}) CREATE (w)-[:SERVES]->(c)")
    res = sorting.sort_version(conn, "version-2")
    a = {x["id"]: x for x in res["agents"]}["matthew-codex-2"]
    assert a["answer"] == "stop"
    assert {w["id"] for w in a["works"]} == {"work-history", "extra"}


def test_a_replaced_version_cannot_be_sorted(conn):
    with pytest.raises(ValueError):
        sorting.sort_version(conn, "version-1")
    with pytest.raises(ValueError):
        sorting.sort_version(conn, "nope")


def test_what_if_leaves_the_graph_exactly_as_it_was(conn):
    before = snapshot(conn)
    res = sorting.what_if(conn, "version-2", "no pins for now", ["pins"])
    assert snapshot(conn) == before
    assert conn.autocommit is True
    assert res["draft"] and res["version"]["id"] == sorting.DRAFT_ID
    assert answers(res) == {
        "emma-claude-1": "stop", "matthew-codex-1": "stop", "emma-claude-2": "stop",
        "jonathan-opencode": "warning", "matthew-codex-2": "carry on"}
    by = {x["id"]: x for x in res["agents"]}
    assert by["emma-claude-1"]["why"][0]["fate"] == {"kind": "dropped", "version": "version-2"}
    assert by["emma-claude-2"]["why"][0]["fate"] == {"kind": "dropped", "version": sorting.DRAFT_ID}
    assert [(w["way"], w["needed"]) for w in by["jonathan-opencode"]["why"]] == [("needs", "account-sign-in")]
    assert [i["id"] for i in by["matthew-codex-1"]["path"]["items"]] == [
        sorting.DRAFT_ID, "version-2", "account-sign-in", "work-account-sign-in", "matthew-codex-1"]
    assert [l["link"] for l in by["matthew-codex-1"]["path"]["links"]] == ["REPLACES", "DROPS", "SERVES", "TOOK"]
    assert res["coverage"] == {"with_work": 5, "sorted": 5, "heard": 0}
    # still usable, and the real answers are unchanged
    assert answers(sorting.sort_version(conn, "version-2")) == EXPECTED


def test_what_if_drops_a_nested_choice_and_rolls_back_after_an_error(conn):
    before = snapshot(conn)
    with pytest.raises(ValueError):
        sorting.what_if(conn, "version-2", "", ["pins"])
    with pytest.raises(ValueError):
        sorting.what_if(conn, "version-2", "x", ["no-such-choice"])
    # an error from inside the batch still rolls it back
    real = sorting.sort_version
    sorting.sort_version = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        with pytest.raises(RuntimeError):
            sorting.what_if(conn, "version-2", "x", ["pins"])
    finally:
        sorting.sort_version = real
    assert snapshot(conn) == before and conn.autocommit is True
    sorting.what_if(conn, "version-2", "x", ["laptop-link", "keyboard-row"])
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
    assert embedded["coverage"] == {"with_work": 5, "sorted": 5, "heard": 3}
    closed = {}
    quiet = open(os.devnull, "w")  # the server's errors go nowhere, as in pagedata.py

    async def main():
        params = StdioServerParameters(
            command=str(RELATE), args=["serve", "--mcp", "stdio", "--database", str(store), "--read-only=live"],
            env=dict(os.environ, DO_NOT_TRACK="1"))
        loop = asyncio.get_running_loop()
        async with stdio_client(params, errlog=quiet) as (r, w):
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
    quiet.close()
    assert got == embedded
    assert queries == embedded_queries
    # stdio_client closed stdin on leaving the block, so the server exits
    out = subprocess.run(["pgrep", "-f", f"--database {store}"], capture_output=True, text=True)
    deadline = time.time() + 10
    while out.stdout.strip() and time.time() < deadline:
        time.sleep(0.2)
        out = subprocess.run(["pgrep", "-f", f"--database {store}"], capture_output=True, text=True)
    assert out.stdout.strip() == "", "the read-only server is still running"


def _big_graph(conn, versions=1):
    levels, per_level = 10, 200
    choices = [{"id": f"c-{lv}-{i}", "lv": lv, "i": i} for lv in range(1, levels + 1) for i in range(per_level)]
    conn.execute("CREATE (:Idea {id: 'big'})")
    vs = [{"id": f"big-v{k}"} for k in range(versions)]
    conn.execute("UNWIND $vs AS v CREATE (:Version {id: v.id})", {"vs": vs})
    if versions > 1:
        conn.execute("UNWIND $r AS r MATCH (a:Version {id: r.a}), (b:Version {id: r.b}) CREATE (a)-[:REPLACES]->(b)",
                     {"r": [{"a": f"big-v{k + 1}", "b": f"big-v{k}"} for k in range(versions - 1)]})
    last = f"big-v{versions - 1}"
    conn.execute("UNWIND $rows AS r CREATE (:Choice {id: r.id, title: r.id})", {"rows": choices})
    top = [{"c": f"c-1-{i}", "v": v["id"]} for i in range(per_level) for v in vs]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (v:Version {id: r.v}) CREATE (c)-[:PART_OF]->(v)",
                 {"rows": top})
    nested = [{"c": c["id"], "p": f"c-{c['lv'] - 1}-{c['i']}"} for c in choices if c["lv"] > 1]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (p:Choice {id: r.p}) CREATE (c)-[:PART_OF]->(p)",
                 {"rows": nested})
    drops = [{"c": f"c-1-{i}", "v": last} for i in range(0, 200, 5)]
    conn.execute("UNWIND $rows AS r MATCH (c:Choice {id: r.c}), (v:Version {id: r.v}) CREATE (v)-[:DROPS]->(c)",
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
    conn.execute("MATCH (a:Agent), (v:Version {id: $v}) WHERE a.id < 'ag25' "
                 "CREATE (a)-[:HEARD]->(:Heard {at: 'x'})-[:OF]->(v)", {"v": last})
    return last


def _timed(conn, version, label):
    # CPU time of this process (Relate's engine runs in it), so other programs on a busy machine do not fail it
    wall, cpu = time.perf_counter(), time.process_time()
    res = sorting.sort_version(conn, version)
    wall, cpu = time.perf_counter() - wall, time.process_time() - cpu
    print(f"\nwhole sorting, {label}: {cpu:.2f} s of CPU, {wall:.2f} s on the clock")
    assert cpu < 2.0, (label, cpu, wall)
    return res


def test_speed_on_a_larger_graph():
    conn = relate.connect(":memory:")
    try:
        last = _big_graph(conn)
        n = conn.execute("MATCH (c:Choice) RETURN count(c) AS n").fetchall()[0]["n"]
        assert n >= 2000
        res = _timed(conn, last, f"{n} choices nested 10 deep, 500 agents with work, 3000 files")
        assert res["coverage"]["with_work"] == 500
        assert {a["answer"] for a in res["agents"]} >= {"stop", "carry on"}
        assert not any(a["path_missing"] for a in res["agents"])
    finally:
        conn.close()


def test_speed_with_one_file_changed_by_every_work():
    conn = relate.connect(":memory:")
    try:
        last = _big_graph(conn)
        conn.execute("CREATE (:File {id: 'app', path: 'clipboard.py'})")
        conn.execute("MATCH (w:Work), (f:File {id: 'app'}) CREATE (w)-[:CHANGED]->(f)")
        res = _timed(conn, last, "clipboard.py changed by all 500 works, about half serving choices that are not live")
        warned = [a for a in res["agents"] if a["answer"] == "warning"]
        assert warned and all(a["path"] for a in warned)
    finally:
        conn.close()


def test_speed_with_a_layered_needs_graph():
    conn = relate.connect(":memory:")
    try:
        write_example(conn)
        layers = 12
        ids = [[f"n{k}-{j}" for j in range(2)] for k in range(layers)]
        flat = [i for layer in ids for i in layer]
        conn.execute("UNWIND $ids AS i CREATE (:Choice {id: i, title: i})", {"ids": flat})
        conn.execute("UNWIND $ids AS i MATCH (ch:Choice {id: i}), (v:Version {id: 'version-2'}) "
                     "CREATE (ch)-[:PART_OF]->(v)", {"ids": flat})
        pairs = [{"a": a, "b": b} for k in range(layers - 1) for a in ids[k] for b in ids[k + 1]]
        pairs += [{"a": a, "b": "account-sign-in"} for a in ids[-1]]
        conn.execute("UNWIND $p AS r MATCH (a:Choice {id: r.a}), (b:Choice {id: r.b}) CREATE (a)-[:NEEDS]->(b)",
                     {"p": pairs})
        conn.execute("CREATE (:Agent {id: 'top', name: 'Top'})-[:TOOK]->(:Work {id: 'w-top', title: 'top'})")
        conn.execute("MATCH (w:Work {id: 'w-top'}), (c:Choice {id: 'n0-0'}) CREATE (w)-[:SERVES]->(c)")
        res = _timed(conn, "version-2", f"12 layers of 2 choices, each needing both on the next ({len(pairs)} NEEDS links)")
        top = {a["id"]: a for a in res["agents"]}["top"]
        assert top["answer"] == "warning"
        assert top["why"][0]["needed"] == "account-sign-in" and top["why"][0]["through"] == 11
        assert [l["link"] for l in top["path"]["links"]].count("NEEDS") == 12
        assert res["needs_runs"] == 13
    finally:
        conn.close()


def test_speed_with_a_chain_of_fifty_versions():
    conn = relate.connect(":memory:")
    try:
        last = _big_graph(conn, versions=50)
        res = _timed(conn, last, "50 versions, each keeping all the top-level choices")
        assert res["coverage"]["with_work"] == 500 and not any(a["path_missing"] for a in res["agents"])
        assert {a["answer"] for a in res["agents"]} >= {"stop", "carry on"}
    finally:
        conn.close()


# ---- other shapes of graph (each case from the reviewer's scripts) ----

def x(c, q, p=None):
    c.execute(q, p or {})


def add_choice(c, cid, parent, title=None):
    x(c, "CREATE (:Choice {id: $c, title: $t})", {"c": cid, "t": title or cid})
    x(c, "MATCH (a:Choice {id: $c}), (b {id: $p}) CREATE (a)-[:PART_OF]->(b)", {"c": cid, "p": parent})


def add_helper(c, aid, work, choice, files=()):
    x(c, "CREATE (:Agent {id: $a, name: $a, tool: 'codex'})-[:TOOK]->(:Work {id: $w, title: $w})", {"a": aid, "w": work})
    x(c, "MATCH (w:Work {id: $w}), (ch:Choice {id: $c}) CREATE (w)-[:SERVES]->(ch)", {"w": work, "c": choice})
    for f in files:
        x(c, "MERGE (f:File {id: $f}) ON CREATE SET f.path = $f", {"f": f})
        x(c, "MATCH (w:Work {id: $w}), (f:File {id: $f}) CREATE (w)-[:CHANGED]->(f)", {"w": work, "f": f})


def add_version(c, vid, replaces, keeps=(), drops=(), sentence="s"):
    x(c, "CREATE (:Version {id: $v, sentence: $s})", {"v": vid, "s": sentence})
    if replaces:
        x(c, "MATCH (a:Version {id: $v}), (b:Version {id: $r}) CREATE (a)-[:REPLACES]->(b)", {"v": vid, "r": replaces})
    for k in keeps:
        x(c, "MATCH (ch:Choice {id: $c}), (v:Version {id: $v}) CREATE (ch)-[:PART_OF]->(v)", {"c": k, "v": vid})
    for d in drops:
        x(c, "MATCH (ch:Choice {id: $c}), (v:Version {id: $v}) CREATE (v)-[:DROPS]->(ch)", {"c": d, "v": vid})


KEPT = ["history", "pins", "laptop-link", "groundwork", "keyboard-row"]


def by_id(res):
    return {a["id"]: a for a in res["agents"]}


def test_a_nested_choice_dropped_while_its_parent_stays(conn):
    add_version(conn, "v3", "version-2", keeps=KEPT + ["background-saver"], drops=["copy-alerts"])
    add_helper(conn, "cal", "w-cal", "background-saver")
    res = sorting.sort_version(conn, "v3")
    a = by_id(res)
    assert a["cal"]["answer"] == "carry on"
    assert a["emma-claude-1"]["answer"] == "stop"
    assert a["emma-claude-1"]["why"][0]["fate"] == {"kind": "dropped", "version": "v3"}
    assert "background-saver" in {c["id"] for c in sorting.live_choices(conn)}
    assert "copy-alerts" not in {c["id"] for c in sorting.live_choices(conn)}


def test_a_choice_two_levels_under_a_dropped_one(conn):
    add_choice(conn, "grand", "copy-alerts")
    add_helper(conn, "g", "w-grand", "grand")
    a = by_id(sorting.sort_version(conn, "version-2"))["g"]
    assert a["answer"] == "stop"
    assert [i["id"] for i in a["path"]["items"]] == [
        "version-2", "background-saver", "copy-alerts", "grand", "w-grand", "g"]


def test_a_needs_chain_of_three_is_followed(conn):
    for cid in ("n1", "n2", "n3"):
        add_choice(conn, cid, "version-2")
    for a, b in (("n1", "n2"), ("n2", "n3"), ("n3", "account-sign-in")):
        x(conn, "MATCH (a:Choice {id: $a}), (b:Choice {id: $b}) CREATE (a)-[:NEEDS]->(b)", {"a": a, "b": b})
    add_helper(conn, "n-agent", "w-n1", "n1")
    res = sorting.sort_version(conn, "version-2")
    a = by_id(res)["n-agent"]
    assert a["answer"] == "warning"
    assert (a["why"][0]["way"], a["why"][0]["needed"], a["why"][0]["through"]) == ("needs", "account-sign-in", 2)
    assert [i["id"] for i in a["path"]["items"]] == [
        "version-2", "account-sign-in", "n3", "n2", "n1", "w-n1", "n-agent"]
    assert [l["link"] for l in a["path"]["links"]] == ["DROPS", "NEEDS", "NEEDS", "NEEDS", "SERVES", "TOOK"]
    assert res["needs_runs"] >= 4
    assert {w["choice"] for w in sorting.warnings_needs(conn)} == {"n1", "n2", "n3", "laptop-link"}


def test_a_needs_cycle_ends(conn):
    for cid in ("c1", "c2"):
        add_choice(conn, cid, "version-2")
    x(conn, "MATCH (a:Choice {id: 'c1'}), (b:Choice {id: 'c2'}) CREATE (a)-[:NEEDS]->(b), (b)-[:NEEDS]->(a)")
    x(conn, "MATCH (a:Choice {id: 'c2'}), (b:Choice {id: 'account-sign-in'}) CREATE (a)-[:NEEDS]->(b)")
    add_helper(conn, "cy", "w-cy", "c1")
    assert by_id(sorting.sort_version(conn, "version-2"))["cy"]["answer"] == "warning"


def test_an_agent_with_two_works_gets_the_most_serious_and_lists_both(conn):
    x(conn, "MATCH (a:Agent {id: 'matthew-codex-2'}), (w:Work {id: 'work-laptop-link'}) CREATE (a)-[:TOOK]->(w)")
    a = by_id(sorting.sort_version(conn, "version-2"))["matthew-codex-2"]
    assert a["answer"] == "warning" and a["why"][0]["way"] == "needs"
    assert {w["id"]: w["answer"] for w in a["works"]} == {"work-history": "carry on", "work-laptop-link": "warning"}


def test_hand_off_helpers_on_the_same_work_are_each_sorted(conn):
    x(conn, "CREATE (:Agent {id: 'aaa-handoff', name: 'Hand-off helper', tool: 'codex'}), "
            "(:Agent {id: 'zzz-handoff', name: 'Late hand-off helper', tool: 'codex'})")
    x(conn, "MATCH (a:Agent {id: 'aaa-handoff'}), (w:Work {id: 'work-copy-alerts'}) CREATE (a)-[:TOOK]->(w)")
    x(conn, "MATCH (a:Agent {id: 'zzz-handoff'}), (w:Work {id: 'work-account-sign-in'}) CREATE (a)-[:TOOK]->(w)")
    res = sorting.sort_version(conn, "version-2")
    a = by_id(res)
    assert a["aaa-handoff"]["answer"] == "stop" and a["zzz-handoff"]["answer"] == "stop"
    assert [w["id"] for w in a["aaa-handoff"]["works"]] == ["work-copy-alerts"]
    assert [w["id"] for w in a["emma-claude-1"]["works"]] == ["work-copy-alerts"]
    assert a["aaa-handoff"]["path"]["items"][-1]["id"] == "aaa-handoff"
    assert res["coverage"] == {"with_work": 7, "sorted": 7, "heard": 3}
    assert [r["agent"] for r in sorting.stops(conn)].count("aaa-handoff") == 1


def test_repeated_reasons_are_dropped(conn):
    x(conn, "MATCH (a:Agent {id: 'emma-claude-2'}), (w:Work {id: 'work-account-sign-in'}) CREATE (a)-[:TOOK]->(w)")
    x(conn, "MATCH (a:Agent {id: 'emma-claude-2'}), (w:Work {id: 'work-copy-alerts'}) CREATE (a)-[:TOOK]->(w)")
    a = by_id(sorting.sort_version(conn, "version-2"))["emma-claude-2"]
    assert a["answer"] == "stop"
    assert [w["choice"] for w in a["why"]] == ["account-sign-in", "copy-alerts"]


def test_a_fork_keeps_a_choice_live_under_either_current_version(conn):
    add_version(conn, "v3a", "version-2", keeps=["history", "pins", "laptop-link", "groundwork"],
                drops=["keyboard-row"], sentence="a")
    add_version(conn, "v3b", "version-2", keeps=["history", "laptop-link", "groundwork", "keyboard-row"],
                drops=["pins"], sentence="b")
    add_choice(conn, "only-b", "v3b")
    add_helper(conn, "b-agent", "w-b", "only-b")
    x(conn, "MATCH (p:Person {id: 'matthew'}), (v:Version {id: 'v3b'}) CREATE (v)-[:SIGNED_BY]->(p)")
    assert [v["id"] for v in sorting.current_versions(conn)] == ["v3a", "v3b"]
    res = sorting.sort_version(conn, "v3a")
    a = by_id(res)
    assert res["fork"] and len(res["current_versions"]) == 2
    assert a["b-agent"]["answer"] == "carry on"          # live under v3b
    assert a["emma-claude-2"]["answer"] == "warning"    # live under v3a though v3b drops it: not a stop
    assert a["emma-claude-1"]["answer"] == "stop"
    assert a["b-agent"]["path"]["items"][0]["id"] == "v3b"
    text = "\n".join(trycmd.report(res))
    assert text.startswith("FORK: this idea has 2 current versions")
    assert "A person must pick one" in text and "made by Matthew" in text


def test_what_if_in_a_fork_uses_only_that_versions_choices(conn):
    add_version(conn, "v3a", "version-2", keeps=["history", "pins"], sentence="a")
    add_version(conn, "v3b", "version-2", keeps=["laptop-link", "keyboard-row"], sentence="b")
    before = snapshot(conn)
    with pytest.raises(ValueError):
        sorting.what_if(conn, "v3a", "draft", ["keyboard-row"])
    res = sorting.what_if(conn, "v3a", "draft", ["pins"])
    assert snapshot(conn) == before
    assert res["fork"]
    stay = [r for r in sorting.live_choices(conn) if r["version"] == "v3a"]
    assert {r["id"] for r in stay} == {"history", "pins"}
    a = by_id(res)
    assert a["matthew-codex-2"]["answer"] == "carry on"      # History stays in the draft
    assert a["jonathan-opencode"]["answer"] == "warning"      # live under v3b, which still stands: not a stop


def test_an_empty_version_stops_everyone_and_names_the_version_that_dropped(conn):
    add_version(conn, "empty", "version-2", sentence="nothing")
    res = sorting.sort_version(conn, "empty")
    a = by_id(res)
    assert {x_["answer"] for x_ in res["agents"]} == {"stop"}
    assert a["matthew-codex-1"]["why"][0]["fate"] == {"kind": "dropped", "version": "version-2"}
    assert a["matthew-codex-2"]["why"][0]["fate"] == {"kind": "left out", "version": "empty"}
    assert [i["id"] for i in a["matthew-codex-2"]["path"]["items"]] == [
        "empty", "version-2", "history", "work-history", "matthew-codex-2"]
    assert [l["link"] for l in a["matthew-codex-2"]["path"]["links"]] == ["REPLACES", "PART_OF", "SERVES", "TOOK"]
    text = "\n".join(trycmd.report(res))
    assert "left out of empty" in text and "dropped by version 2" in text and "(no path found)" not in text


def test_a_choice_both_kept_and_dropped_is_not_live(conn):
    x(conn, "MATCH (ch:Choice {id: 'pins'}), (v:Version {id: 'version-2'}) CREATE (v)-[:DROPS]->(ch)")
    assert by_id(sorting.sort_version(conn, "version-2"))["emma-claude-2"]["answer"] == "stop"


def test_a_choice_the_new_version_leaves_out_stops_its_helper(conn):
    add_choice(conn, "left-out", "version-1")
    add_helper(conn, "lo", "w-lo", "left-out")
    res = sorting.sort_version(conn, "version-2")
    a = by_id(res)["lo"]
    assert a["answer"] == "stop" and a["why"][0]["fate"] == {"kind": "left out", "version": "version-2"}
    assert [i["id"] for i in a["path"]["items"]] == [
        "version-2", "version-1", "left-out", "w-lo", "lo"]
    assert [l["link"] for l in a["path"]["links"]] == ["REPLACES", "PART_OF", "SERVES", "TOOK"]
    assert "left out of version 2" in "\n".join(trycmd.report(res))


def test_a_choice_in_no_version_has_no_path_and_the_report_does_not_crash(conn):
    x(conn, "CREATE (:Choice {id: 'loose', title: 'loose'})")
    add_helper(conn, "lz", "w-lz", "loose")
    res = sorting.sort_version(conn, "version-2")
    a = by_id(res)["lz"]
    assert a["answer"] == "stop" and a["path"] is None and a["path_missing"]
    assert "(no path found)" in "\n".join(trycmd.report(res))


def test_a_drop_a_later_version_undid_is_never_named(conn):
    # a drops X and Y; b puts X back; c replaces b and says nothing of X or Y
    for cid in ("kx", "ky", "kk"):
        x(conn, "CREATE (:Choice {id: $c, title: $c})", {"c": cid})
    add_version(conn, "va", None, keeps=["kk"], drops=["kx", "ky"])
    add_version(conn, "vb", "va", keeps=["kx", "kk"])
    add_version(conn, "vc", "vb", keeps=["kk"])
    add_helper(conn, "hx", "w-x", "kx")
    add_helper(conn, "hy", "w-y", "ky")
    res = sorting.sort_version(conn, "vc")
    a = by_id(res)
    assert a["hx"]["why"][0]["fate"] == {"kind": "left out", "version": "vc"}
    assert a["hy"]["why"][0]["fate"] == {"kind": "dropped", "version": "va"}
    assert [i["id"] for i in a["hx"]["path"]["items"]] == ["vc", "vb", "kx", "w-x", "hx"]
    assert [i["id"] for i in a["hy"]["path"]["items"]] == ["vc", "vb", "va", "ky", "w-y", "hy"]
    text = "\n".join(trycmd.report(res))
    assert 'serves "kx", left out of vc' in text and 'serves "ky", dropped by va' in text
    assert 'serves "kx", dropped by va' not in text


def test_an_agent_with_no_work_is_not_counted_and_a_work_with_no_choice_is_not_sorted(conn):
    x(conn, "CREATE (:Agent {id: 'idle', name: 'Idle helper'})")
    x(conn, "CREATE (:Agent {id: 'nc', name: 'No-choice helper'})-[:TOOK]->(:Work {id: 'w-nc', title: 'nc'})")
    res = sorting.sort_version(conn, "version-2")
    assert "idle" not in by_id(res)
    assert by_id(res)["nc"]["answer"] is None
    assert res["coverage"] == {"with_work": 6, "sorted": 5, "heard": 3}
    lines = trycmd.report(res)
    assert "NOT SORTED (their work serves no part at all): No-choice helper" in lines
    assert not any(l.startswith("NOT SORTED") and "neither" in l for l in lines)


# ---- tests that guard the rules (each fails when its query is cut down) ----

def test_warning_b_follows_every_needs_link(conn):
    # three links: laptop-link-like choice n1 needs n2 needs n3 needs a dropped choice
    test_a_needs_chain_of_three_is_followed(conn)


def test_warning_a_is_measured_against_what_is_live_not_this_versions_drops(conn):
    # version 3 drops nothing itself; Account sign-in went out with version 2
    add_version(conn, "v3", "version-2", keeps=KEPT)
    res = sorting.sort_version(conn, "v3")
    a = by_id(res)
    assert a["emma-claude-2"]["answer"] == "warning"
    assert {d["choice"] for w in a["emma-claude-2"]["why"] for d in w["dropped"]} == {"copy-alerts", "account-sign-in"}
    assert a["jonathan-opencode"]["answer"] == "warning"
    assert a["matthew-codex-1"]["answer"] == "stop" and a["emma-claude-1"]["answer"] == "stop"
    assert res["dropped"] == []


def test_a_shared_file_with_work_of_an_earlier_version_that_came_back_does_not_warn(conn):
    # version 1 dropped Y, version 2 put Y back and is current; Y's work and the live work share a file
    for cid in ("ky", "kk"):
        x(conn, "CREATE (:Choice {id: $c, title: $c})", {"c": cid})
    add_version(conn, "va", None, keeps=["kk"], drops=["ky"])
    add_version(conn, "vb", "va", keeps=["kk", "ky"])
    add_helper(conn, "hy", "w-y", "ky", files=["shared.py"])
    add_helper(conn, "hk", "w-k", "kk", files=["shared.py"])
    res = sorting.sort_version(conn, "vb")
    assert {k: by_id(res)[k]["answer"] for k in ("hy", "hk")} == {"hy": "carry on", "hk": "carry on"}
    assert [r for r in sorting.warnings_shared_file(conn) if r["agent"] in ("hy", "hk")] == []


def test_the_doc_shows_every_query():
    doc = (ROOT / "docs" / "sorting.md").read_text()
    for name, text in sorting.READ_QUERIES.items():
        if name != "version":
            assert text in doc, name
    assert "freed" not in doc


# ---- second review: the draft, nested parents, long histories, and what is named ----

def _two_parents(c, version="v1"):
    """C nested under both P1 and P2, which are both part of the version."""
    x(c, "CREATE (:Version {id: $v})", {"v": version})
    for p in ("P1", "P2"):
        x(c, "CREATE (:Choice {id: $p, title: $p})", {"p": p})
        x(c, "MATCH (p:Choice {id: $p}), (v:Version {id: $v}) CREATE (p)-[:PART_OF]->(v)", {"p": p, "v": version})
    add_choice(c, "C", "P1")
    x(c, "MATCH (a:Choice {id: 'C'}), (b:Choice {id: 'P2'}) CREATE (a)-[:PART_OF]->(b)")


def _answers(res):
    return {a["id"]: (a["answer"], [w["fate"] for w in a["why"] if "fate" in w]) for a in res["agents"]}


def test_a_draft_that_drops_nothing_new_gives_the_versions_own_answers(conn):
    own = sorting.sort_version(conn, "version-2")
    draft = sorting.what_if(conn, "version-2", "same", [])
    assert {k: v[0] for k, v in _answers(draft).items()} == {k: v[0] for k, v in _answers(own).items()} == EXPECTED
    # and the stop lines still name version 2, not the draft
    assert {w["fate"]["version"] for a in draft["agents"] if a["answer"] == "stop" for w in a["why"]} == {"version-2"}


def test_a_draft_keeps_a_nested_drop_of_the_version(conn):
    c = relate.connect(":memory:")
    try:
        x(c, "CREATE (:Version {id: 'v1'}), (:Choice {id: 'P', title: 'P'})")
        x(c, "MATCH (p:Choice {id: 'P'}), (v:Version {id: 'v1'}) CREATE (p)-[:PART_OF]->(v)")
        add_choice(c, "S", "P")
        add_version(c, "v2", "v1", keeps=["P"], drops=["S"])
        add_helper(c, "hS", "wS", "S")
        before = snapshot(c)
        assert by_id(sorting.sort_version(c, "v2"))["hS"]["answer"] == "stop"
        assert by_id(sorting.what_if(c, "v2", "same", []))["hS"]["answer"] == "stop"
        assert snapshot(c) == before
    finally:
        c.close()


def test_a_drop_counts_only_if_the_choice_was_not_live_under_that_version():
    c = relate.connect(":memory:")
    try:
        _two_parents(c, "u2")
        add_version(c, "u1", "u2", keeps=["P1"], drops=["P2"])
        x(c, "CREATE (:Choice {id: 'Q', title: 'Q'})")
        add_version(c, "V", "u1", keeps=["Q"])
        add_helper(c, "hC", "wC", "C")
        res = sorting.sort_version(c, "V")
        a = by_id(res)["hC"]
        assert a["why"][0]["fate"] == {"kind": "left out", "version": "V"}
        assert "left out of V" in "\n".join(trycmd.report(res))
        assert "dropped by u1" not in "\n".join(trycmd.report(res))
        assert [i["id"] for i in a["path"]["items"]] == ["V", "u1", "P1", "C", "wC", "hC"]
    finally:
        c.close()


def test_it_drops_lists_only_choices_that_are_not_live():
    c = relate.connect(":memory:")
    try:
        _two_parents(c, "v1")
        add_version(c, "v2", "v1", keeps=["P1", "P2"], drops=["P2"])
        add_helper(c, "hC", "wC", "C")
        res = sorting.sort_version(c, "v2")
        assert [d["id"] for d in res["dropped"]] == ["P2"]
        assert by_id(res)["hC"]["answer"] == "carry on"
        assert "It drops: P2." in trycmd.report(res)
    finally:
        c.close()


def _lattice(conn, layers, width, versions=1, leave=False):
    vs = [f"v{k}" for k in range(versions)]
    conn.execute("UNWIND $v AS v CREATE (:Version {id: v})", {"v": vs})
    if versions > 1:
        conn.execute("UNWIND $r AS r MATCH (a:Version {id: r[0]}), (b:Version {id: r[1]}) CREATE (a)-[:REPLACES]->(b)",
                     {"r": [[vs[k + 1], vs[k]] for k in range(versions - 1)]})
    ids = [[f"c{k}-{j}" for j in range(width)] for k in range(layers)]
    conn.execute("UNWIND $i AS i CREATE (:Choice {id: i, title: i})", {"i": [i for lay in ids for i in lay] + ["Q"]})
    keepers = vs[:-1] if leave else vs
    conn.execute("UNWIND $i AS i UNWIND $v AS v MATCH (c:Choice {id: i}), (n:Version {id: v}) CREATE (c)-[:PART_OF]->(n)",
                 {"i": ids[0], "v": keepers})
    conn.execute("MATCH (c:Choice {id: 'Q'}), (n:Version {id: $v}) CREATE (c)-[:PART_OF]->(n)", {"v": vs[-1]})
    conn.execute("UNWIND $p AS p MATCH (c:Choice {id: p[0]}), (q:Choice {id: p[1]}) CREATE (c)-[:PART_OF]->(q)",
                 {"p": [[cc, q] for k in range(1, layers) for cc in ids[k] for q in ids[k - 1]]})
    conn.execute("UNWIND $i AS i CREATE (:Agent {id: 'h' + i, name: i})-[:TOOK]->(:Work {id: 'w' + i, title: i})",
                 {"i": ids[-1]})
    conn.execute("UNWIND $i AS i MATCH (w:Work {id: 'w' + i}), (c:Choice {id: i}) CREATE (w)-[:SERVES]->(c)",
                 {"i": ids[-1]})
    return vs[-1]


def test_speed_with_a_choice_under_both_choices_one_level_up_16_levels():
    conn = relate.connect(":memory:")
    try:
        last = _lattice(conn, 16, 2)
        res = _timed(conn, last, "16 levels of 2 choices, each nested under both choices one level up")
        assert {a["answer"] for a in res["agents"]} == {"carry on"}
        assert len(res["agents"][0]["path"]["links"]) == 18
    finally:
        conn.close()


def test_speed_with_8_levels_of_3():
    conn = relate.connect(":memory:")
    try:
        last = _lattice(conn, 8, 3)
        res = _timed(conn, last, "8 levels of 3 choices, each nested under all three one level up")
        assert {a["answer"] for a in res["agents"]} == {"carry on"}
    finally:
        conn.close()


def test_speed_with_7_levels_of_3_and_50_versions_the_newest_leaving_them_out():
    conn = relate.connect(":memory:")
    try:
        last = _lattice(conn, 7, 3, versions=50, leave=True)
        res = _timed(conn, last, "7 levels of 3 choices, 50 versions, the newest leaving them out")
        assert {a["answer"] for a in res["agents"]} == {"stop"}
        assert res["agents"][0]["why"][0]["fate"] == {"kind": "left out", "version": last}
        assert not any(a["path_missing"] for a in res["agents"])
    finally:
        conn.close()


def test_speed_with_14_rounds_of_a_version_replacing_two_versions():
    conn = relate.connect(":memory:")
    try:
        x(conn, "CREATE (:Version {id: 'm0'})")
        x(conn, "UNWIND range(0, 9) AS i CREATE (:Choice {id: 'k' + toString(i), title: 'k' + toString(i)})")
        x(conn, "MATCH (c:Choice), (v:Version {id: 'm0'}) CREATE (c)-[:PART_OF]->(v)")
        prev = "m0"
        for i in range(1, 15):
            for v in (f"a{i}", f"b{i}", f"m{i}"):
                x(conn, "CREATE (:Version {id: $v})", {"v": v})
            x(conn, "MATCH (n:Version) WHERE n.id IN [$a, $b] MATCH (p:Version {id: $p}) CREATE (n)-[:REPLACES]->(p)",
              {"a": f"a{i}", "b": f"b{i}", "p": prev})
            x(conn, "MATCH (m:Version {id: $m}), (n:Version) WHERE n.id IN [$a, $b] CREATE (m)-[:REPLACES]->(n)",
              {"m": f"m{i}", "a": f"a{i}", "b": f"b{i}"})
            x(conn, "MATCH (c:Choice), (v:Version) WHERE v.id IN [$a, $b, $m] AND c.id <> 'k0' "
                    "CREATE (c)-[:PART_OF]->(v)", {"a": f"a{i}", "b": f"b{i}", "m": f"m{i}"})
            prev = f"m{i}"
        x(conn, "CREATE (:Agent {id: 'h', name: 'h'})-[:TOOK]->(:Work {id: 'w', title: 'w'})")
        x(conn, "MATCH (w:Work {id: 'w'}), (c:Choice {id: 'k0'}) CREATE (w)-[:SERVES]->(c)")
        res = _timed(conn, prev, "14 rounds of a version replacing two versions")
        a = res["agents"][0]
        assert a["answer"] == "stop" and a["why"][0]["fate"]["kind"] == "left out" and a["path"]
    finally:
        conn.close()


def test_a_version_that_becomes_current_between_two_reads_cannot_raise(conn):
    # sort_version reads the current versions, builds the spreads, then live_choices is given them:
    # a version that became current in between is not in the spreads and must not raise.
    spreads = {v["id"]: sorting.live_under(conn, v["id"])[0] for v in sorting.current_versions(conn)}
    add_version(conn, "late", "version-2", keeps=["pins"], sentence="arrived late")
    assert "late" in [v["id"] for v in sorting.current_versions(conn)]
    rows = sorting.live_choices(conn, spreads)
    assert {r["version"] for r in rows} == set(spreads)
    assert rows == sorted(rows, key=lambda r: (r["id"], r["version"]))


# ---- reading while the store changes (docs/sorting.md, "Reading while the store changes") ----------

class Landing:
    """A connection function that lets `write` land right after the named query (once, or on every
    run of it), as a write by `up` would between two reads through the live read-only server."""

    def __init__(self, conn, after: str, write, every: bool = False):
        self.conn, self.after, self.write, self.every = conn, after, write, every
        self.landed = 0
        self.runs = 0

    def __call__(self, statement, params):
        rows = sorting.run(self.conn, statement, params)
        if statement == sorting.CURRENT_VERSIONS:
            self.runs += 1
        if statement == self.after and (self.every or not self.landed):
            self.landed += 1
            self.write(self.landed)
        return rows


def a_live_choice_and_agent(conn):
    agent = sorting.run(conn, "MATCH (a:Agent) RETURN a.id AS id ORDER BY id LIMIT 1")[0]["id"]
    live = sorted({r["id"] for r in sorting.live_choices(conn)})
    return agent, live[0]


def take_work(conn, agent, choice, n):
    conn.execute("MATCH (a:Agent {id: $a}), (ch:Choice {id: $c}) "
                 "CREATE (a)-[:TOOK]->(:Work {id: $w, title: 'late'})-[:SERVES]->(ch)",
                 {"a": agent, "c": choice, "w": f"work-late-{n}"})


def test_a_work_taken_after_the_works_read_is_read_again_not_a_key_error(conn):
    """sorting.py `tail` (the Work's title) and `note` (the Work's entry) index what WORKS read."""
    quiet = sorting.sort_version(conn, "version-2")
    agent, live = a_live_choice_and_agent(conn)
    land = Landing(conn, sorting.WORKS, lambda n: take_work(conn, agent, live, n))
    res = sorting.sort_version(land, "version-2")
    assert land.landed == 1
    assert any(w["id"] == "work-late-1" for a in res["agents"] for w in a["works"])
    assert len(res["agents"]) == len(quiet["agents"])


def test_a_work_taken_between_the_stops_and_the_carry_on_reads_is_read_again(conn):
    agent, live = a_live_choice_and_agent(conn)
    land = Landing(conn, sorting.STOPS, lambda n: take_work(conn, agent, live, n))
    res = sorting.sort_version(land, "version-2")
    assert land.landed == 1
    assert any(w["id"] == "work-late-1" for a in res["agents"] for w in a["works"])


def test_a_new_choice_and_its_work_after_the_non_live_read_is_read_again(conn):
    """sorting.py `titles[...]` in the stop loop: the Choice is in STOPS but not in the titles read before."""
    agent, _ = a_live_choice_and_agent(conn)

    def write(n):
        conn.execute("MATCH (a:Agent {id: $a}) CREATE (a)-[:TOOK]->(:Work {id: $w, title: 'new'})"
                     "-[:SERVES]->(:Choice {id: $c, title: 'brand new'})",
                     {"a": agent, "w": f"work-new-{n}", "c": f"choice-new-{n}"})
    land = Landing(conn, sorting.NON_LIVE_CHOICES, write)
    res = sorting.sort_version(land, "version-2")
    assert land.landed == 1
    stops = [e for a in res["agents"] for e in a["why"] if e.get("choice") == "choice-new-1"]
    assert stops and stops[0]["choice_title"] == "brand new"


def test_the_current_versions_changing_between_the_reads_is_read_again(conn):
    def write(n):
        conn.execute("CREATE (:Version {id: 'version-other', sentence: 'other'})")
    land = Landing(conn, sorting.CURRENT_VERSIONS, write)
    res = sorting.sort_version(land, "version-2")
    assert land.landed == 1 and land.runs == 4  # two reads each try: the first try is thrown away
    assert [v["id"] for v in res["current_versions"]] == ["version-2", "version-other"]


def test_a_store_that_keeps_changing_raises_the_named_error_after_three_tries(conn):
    agent, live = a_live_choice_and_agent(conn)
    land = Landing(conn, sorting.WORKS, lambda n: take_work(conn, agent, live, n), every=True)
    with pytest.raises(sorting.SortingChanged):
        sorting.sort_version(land, "version-2")
    assert land.landed == sorting.SORT_TRIES == 3


def test_a_quiet_store_is_read_once(conn):
    land = Landing(conn, "never", lambda n: None)
    sorting.sort_version(land, "version-2")
    assert land.landed == 0 and land.runs == 2  # the current versions: once at the start, once to check


def test_a_shared_file_work_taken_after_the_works_read_is_read_again_in_note(conn):
    """sorting.py `note` indexes the Work entry: reached with no path (the dropped choice has no fate)."""
    agent, live = a_live_choice_and_agent(conn)
    conn.execute("MATCH (a:Agent {id: $a}) CREATE (a)-[:TOOK]->(w:Work {id: 'work-orphan', title: 'o'})"
                 "-[:SERVES]->(:Choice {id: 'choice-orphan', title: 'orphan'}), (w)-[:CHANGED]->(:File {id: 'file-x', path: 'x.py'})",
                 {"a": agent})

    def write(n):
        conn.execute("MATCH (a:Agent {id: $a}), (ch:Choice {id: $c}), (f:File {id: 'file-x'}) "
                     "CREATE (a)-[:TOOK]->(w:Work {id: $w, title: 'late'})-[:SERVES]->(ch), (w)-[:CHANGED]->(f)",
                     {"a": agent, "c": live, "w": f"work-late-{n}"})
    land = Landing(conn, sorting.WORKS, write)
    res = sorting.sort_version(land, "version-2")
    assert land.landed == 1
    assert any(w["id"] == "work-late-1" for a in res["agents"] for w in a["works"])
