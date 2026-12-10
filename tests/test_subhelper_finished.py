"""A finished sub-helper (an Agent with an ENDED link and no REGISTERED link, docs/sessions.md) is out of the counts of
a change it has not heard, everywhere (`endings.finished_out`): the change page, the helpers list, the graph, `./try`
and the draft preview. One that heard the change stays in; so do a running sub-helper and an ended main session.
Raw helper writes into a real copy; no real Claude Code or OpenCode runs here."""

import re

import pytest
import relate

from gatekeeper import endings, hooks, sorting, trycmd
from gatekeeper import gatekeeper as gkmod
from gatekeeper.pagedata import PageData
from test_listed_helpers import MATCHING, with_idea, world  # noqa: F401  (world is a fixture)
from test_changes import L, second

V1 = "version-laptop-v1"
SUB, MAIN = "agent-laptop-sub00000000001", "agent-laptop-main0000000001"
ENDED_AT = "2026-11-28T11:20:00Z"


LATER = "2026-11-28T11:30:00Z"     # after ENDED_AT: the sub-helper's activity once it was resumed
AGAIN = "2026-11-28T11:40:00Z"     # after LATER: its second end
BEFORE = "2026-11-28T11:00:00Z"    # before ENDED_AT: the sub-helper's own work and what it heard

# The team kinds stamp `at` themselves, from the record's own time (`gatekeeper._now`); a request that sends `at` is
# refused. So the tests set that clock instead of sending the time.
CLOCK = {"t": BEFORE}


@pytest.fixture(autouse=True)
def record_clock(monkeypatch):
    CLOCK["t"] = BEFORE
    monkeypatch.setattr(gkmod, "_now", lambda: CLOCK["t"])


def make_agent(laptop, agent, tag, heard=False, ended=False, session=False):
    steps = [("add_item", {"kind": "Agent", "item_id": agent, "fields": {"name": "helper-" + tag, "tool": "claude-code"}}),
             ("add_item", {"kind": "Work", "item_id": "work-laptop-" + tag, "fields": {"title": "Matching"}}),
             ("add_link", {"link": "SERVES", "from_id": "work-laptop-" + tag, "to_id": MATCHING}),
             ("add_link", {"link": "TOOK", "from_id": agent, "to_id": "work-laptop-" + tag})]
    if heard:
        steps += [("add_item", {"kind": "Heard", "item_id": "heard-laptop-" + tag, "fields": {}}),
                  ("add_link", {"link": "OF", "from_id": "heard-laptop-" + tag, "to_id": V1}),
                  ("add_link", {"link": "HEARD", "from_id": agent, "to_id": "heard-laptop-" + tag})]
    if session:
        steps += [("add_item", {"kind": "Session", "item_id": "session-laptop-" + tag, "fields": {"session": "s1", "reach": "none", "folder": "/x"}}),
                  ("add_link", {"link": "REGISTERED", "from_id": agent, "to_id": "session-laptop-" + tag})]
    CLOCK["t"] = BEFORE
    for action, body in steps:
        assert laptop.submit(L, dict(body, action=action)).outcome == "accepted", (action, body)
    if ended:
        CLOCK["t"] = ENDED_AT
        for action, body in [("add_item", {"kind": "Ended", "item_id": "ended-laptop-" + tag, "fields": {}}),
                             ("add_link", {"link": "ENDED", "from_id": agent, "to_id": "ended-laptop-" + tag})]:
            assert laptop.submit(L, dict(body, action=action)).outcome == "accepted", (action, body)


def reads(world):
    with PageData(world.laptop) as data:
        return data.change(V1), data.helpers(), data.graph(V1)


def try_text(world, signed):
    conn = relate.connect(str(world.laptop / "graph"), read_only=True)
    try:
        res = endings.leave_out_ended(conn, sorting.sort_version(conn, V1), world.laptop / "changes.jsonl", signed=signed)
        return "\n".join(trycmd.report(res, [], trycmd._listed_ids(conn)))
    finally:
        conn.close()


def row_of(helpers, agent):
    return next(h for h in helpers["helpers"] if h["id"] == agent)


def test_a_finished_subhelper_that_has_not_heard_is_out_of_every_count(world):
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub", ended=True)
    laptop.close()
    change, helpers, graph = reads(world)
    assert SUB not in [h["id"] for h in change["helpers"]]
    assert change["helpers"] == []
    assert change["counts"]["with_work"] == 0
    assert row_of(helpers, SUB)["finished"] == {"at": ENDED_AT, "out_of": [V1]} and row_of(helpers, SUB)["ended"] is None
    assert "0 of 0 have heard " + V1 in helpers["coverage"]
    assert SUB not in {p["helper"] for p in graph["paths"]} and SUB not in {i["id"] for i in graph["items"]}
    assert "1 finished sub-helper left out" in graph["coverage"]
    assert ended_things(graph) == ([], [])         # its Ended item and the ENDED link are gone with it
    assert "helper-sub" not in try_text(world, True) and "helper-sub" not in try_text(world, False)
    assert "0 of 0 helpers with work sorted" in try_text(world, True)


def test_a_finished_subhelper_that_heard_stays_in_as_heard(world):
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub", heard=True, ended=True)
    laptop.close()
    change, helpers, graph = reads(world)
    assert [h["id"] for h in change["helpers"]] == [SUB] and change["counts"]["heard"] == 1
    assert row_of(helpers, SUB)["finished"] == {"at": ENDED_AT, "out_of": []}
    assert "1 of 1 have heard " + V1 in helpers["coverage"]
    assert SUB in {p["helper"] for p in graph["paths"]}
    assert "helper-sub" in try_text(world, True)
    assert "helper-sub" not in try_text(world, False)      # a draft: nobody has heard it, so every finished helper is out


def test_a_running_subhelper_is_counted_as_not_heard_as_before(world):
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub")
    laptop.close()
    change, helpers, graph = reads(world)
    assert [h["id"] for h in change["helpers"]] == [SUB] and change["counts"]["heard"] == 0
    assert row_of(helpers, SUB)["finished"] is None
    assert "0 of 1 have heard " + V1 in helpers["coverage"]
    assert SUB in {p["helper"] for p in graph["paths"]}
    assert "helper-sub" in try_text(world, True) and "helper-sub" in try_text(world, False)


def test_an_ended_main_session_is_counted_as_before(world):
    laptop = with_idea(world)
    make_agent(laptop, MAIN, "main", ended=True, session=True)
    laptop.close()
    change, helpers, graph = reads(world)
    assert [h["id"] for h in change["helpers"]] == [MAIN]
    assert row_of(helpers, MAIN)["finished"] is None
    assert "0 of 1 have heard " + V1 in helpers["coverage"]
    assert MAIN in {p["helper"] for p in graph["paths"]}
    assert "helper-main" in try_text(world, True)


def resume(laptop, agent, at=LATER):
    """The resumed sub-helper's mark, as the hook writes it (`hooks.resume_item_id`): a dated Heard of no version, linked
    HEARD from the Agent. Its Work and its TOOK link stay as they were: it works on the same Work."""
    CLOCK["t"] = at
    hid = hooks.resume_item_id("laptop", agent, 1)   # the hook's own id (its first end is written, so n is 1): `heard-laptop-` and 16 hex digits (an id's suffix has no hyphen)
    for action, body in [("add_item", {"kind": "Heard", "item_id": hid, "fields": {}}),
                         ("add_link", {"link": "HEARD", "from_id": agent, "to_id": hid})]:
        assert laptop.submit(L, dict(body, action=action)).outcome == "accepted", (action, body)


def end_again(laptop, agent, at=AGAIN):
    CLOCK["t"] = at
    eid = hooks.ended_item_id("laptop", agent, 1)   # the hook's own id for a second end (an id's suffix has no hyphen)
    for action, body in [("add_item", {"kind": "Ended", "item_id": eid, "fields": {}}),
                         ("add_link", {"link": "ENDED", "from_id": agent, "to_id": eid})]:
        assert laptop.submit(L, dict(body, action=action)).outcome == "accepted", (action, body)


def ended_things(graph):
    """The Ended items and ENDED links the graph draws."""
    return ([i["id"] for i in graph["items"] if i["kind"] == "Ended"], [e for e in graph["links"] if e["link"] == "ENDED"])


def test_a_resumed_subhelper_on_the_same_work_has_not_heard_the_change_and_is_counted(world):
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub", heard=True, ended=True)   # heard v1, ended; the Work it took is the one it is still on
    laptop.close()
    _, helpers, _ = reads(world)
    assert row_of(helpers, SUB)["finished"] == {"at": ENDED_AT, "out_of": []}
    laptop = world.open(world.laptop)
    resume(laptop, SUB)                     # resumed: no new Work, only the mark; it has not heard anything new yet
    laptop.close()
    change, helpers, graph = reads(world)
    assert row_of(helpers, SUB)["finished"] is None
    assert [h["id"] for h in change["helpers"]] == [SUB]
    assert SUB in {p["helper"] for p in graph["paths"]}
    assert not any("resumed" in i["id"] for i in graph["items"])        # the mark is no lone dot on the graph
    assert not any("resumed" in e["from"] + e["to"] for e in graph["links"])
    assert "helper-sub" in try_text(world, True)
    laptop = world.open(world.laptop)
    end_again(laptop, SUB)                  # its second end is the latest
    laptop.close()
    change, helpers, graph = reads(world)
    assert row_of(helpers, SUB)["finished"] == {"at": AGAIN, "out_of": []}   # finished again; it heard v1, so it stays in as heard


def test_a_resumed_subhelper_that_never_heard_is_counted_until_it_ends_again(world):
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub", ended=True)
    resume(laptop, SUB)                     # active after its end: running again
    laptop.close()
    change, helpers, graph = reads(world)
    assert [h["id"] for h in change["helpers"]] == [SUB] and change["counts"]["heard"] == 0
    assert row_of(helpers, SUB)["finished"] is None
    assert "0 of 1 have heard " + V1 in helpers["coverage"]
    assert SUB in {p["helper"] for p in graph["paths"]}
    assert "helper-sub" in try_text(world, True)
    laptop = world.open(world.laptop)
    end_again(laptop, SUB)                  # its second end is the latest
    laptop.close()
    change, helpers, graph = reads(world)
    assert change["helpers"] == [] and row_of(helpers, SUB)["finished"] == {"at": AGAIN, "out_of": [V1]}
    assert "0 of 0 have heard " + V1 in helpers["coverage"]
    assert SUB not in {p["helper"] for p in graph["paths"]}
    assert ended_things(graph) == ([], [])         # both Ended items and their ENDED links went with it
    assert not any(SUB in e["from"] + e["to"] for e in graph["links"])


def test_finished_in_compares_the_latest_end_with_the_latest_activity():
    def conn(ends, work=(), heard=()):
        def run(statement, params):
            if "[:ENDED]" in statement:
                return [{"agent": a, "at": at} for a, at in ends]
            rows = work if "[:TOOK]" in statement else heard
            return [{"agent": a, "at": at} for a, at in rows]
        return run
    a = "agent-a"
    assert endings.finished_in(conn([(a, ENDED_AT)])) == {a: ENDED_AT}                                   # no activity at all
    assert endings.finished_in(conn([(a, ENDED_AT)], work=[(a, "2026-11-28T11:00:00Z")], heard=[(a, None)])) == {a: ENDED_AT}
    assert endings.finished_in(conn([(a, ENDED_AT)], work=[(a, ENDED_AT)])) == {a: ENDED_AT}             # the same second: not after it
    assert endings.finished_in(conn([(a, ENDED_AT)], heard=[(a, LATER)])) == {}                            # active after the end
    assert endings.finished_in(conn([(a, None)], work=[(a, LATER)])) == {}                                # cannot compare: not finished
    assert endings.finished_in(conn([(a, None)], work=[(a, None)])) == {a: None}                          # nothing dated to compare with


def test_the_saved_example_has_no_finished_helper_and_its_counts_are_unchanged(tmp_path):
    from test_pagedata import played_example
    with PageData(played_example(tmp_path)) as data:
        got = data.helpers()
        assert got["helpers"] and all(h["finished"] is None for h in got["helpers"])
        assert got["coverage"] == "5 of 5 helpers; 4 of 5 have heard version-jonathan-2; 1 cannot hear"
        assert data.change("version-jonathan-2")["counts"]["with_work"] == 5


def test_a_copy_whose_kinds_cannot_say_has_no_finished_helper():
    def broken(statement, params):
        raise RuntimeError("no such link")
    assert endings.finished_in(broken) == {}


# ---- the screen (node) ------------------------------------------------------------------------

def test_the_screen_shows_finished_for_a_helper_out_of_the_version_and_does_not_count_it_as_not_heard():
    import copy
    import test_screen_helpers as hp
    h = hp.helper("agent-sub-1", "sub-explore", "claude-code", "emma", "emma", ["Reminders"])
    h["heard"] = [{"version": hp.VER, "heard": False, "at": None}]
    h["finished"] = {"at": ENDED_AT, "out_of": [hp.VER]}
    spec = hp.spec(helpers=copy.deepcopy(hp.HELPERS) + [h], hash="#/helpers/agent-sub-1")
    # the server leaves a finished helper out of the change's helpers and the graph's paths (`endings.finished_out`); only /api/helpers lists it.
    # So the lead's counts are unchanged because the server leaves it out, not because the screen decides it; the test removes it by hand, as the server does
    ans = spec["answers"]
    ans["/api/changes/" + hp.VER] = dict(ans["/api/changes/" + hp.VER], helpers=[x for x in ans["/api/changes/" + hp.VER]["helpers"] if x["id"] != h["id"]])
    ans["/api/graph?version=" + hp.VER] = dict(ans["/api/graph?version=" + hp.VER], paths=[x for x in ans["/api/graph?version=" + hp.VER]["paths"] if x["helper"] != h["id"]])
    out = hp.go(spec)
    # `hp.rows` skips a row that carries the extra `pr-gone` class, so find this one by its own class list
    row = re.search(r'<div class="tr h6 (hp-row[^"]*)" data-go="#/helpers/agent-sub-1">(.*?)</div>(?=<div class="(?:tr|thd)|</div>)', out["screen"], re.S)
    assert row, "the finished sub-helper has its row on the screen"
    t = hp.text(row.group(2))
    assert "pr-gone" in row.group(1).split() and "Finished" in t and "Finished at 11:20, before it heard this change." in t
    assert "Not heard" not in t and "Waiting for its next step" not in t and "Listing ended" not in t
    panel = hp.text(hp.panel(out) or "")
    assert "Finished at 11:20, before it heard this change." in panel and "Changes made after that" not in panel
    assert "Not heard for" not in panel
    lead = hp.text(re.search(r'<div class="hp-sub">.*?</div>', out["screen"], re.S).group(0))
    base = hp.text(re.search(r'<div class="hp-sub">.*?</div>', hp.go(hp.spec())["screen"], re.S).group(0))
    assert lead == base                                   # the finished helper adds nothing to "N of M have heard" or "N have not heard yet"
    spec["answers"] = dict(spec["answers"])
    h["finished"] = {"at": None, "out_of": [hp.VER]}
    assert "Finished, before it heard this change." in hp.text(hp.go(spec)["screen"])
    h["finished"] = {"at": ENDED_AT, "out_of": []}        # it heard an earlier change only: this one still counts it, so the server keeps it in the change's helpers and paths
    counted = hp.go(hp.spec(helpers=copy.deepcopy(hp.HELPERS) + [h], hash="#/helpers/agent-sub-1"))
    assert "Finished at" not in hp.text(counted["screen"])
    assert "4 of 6 AI helpers have heard it." in hp.text(re.search(r'<div class="hp-sub">.*?</div>', counted["screen"], re.S).group(0))


def test_a_resumed_subhelper_is_counted_as_not_heard_for_a_new_version_it_has_not_heard(world):
    V2 = "version-laptop-v2"
    laptop = with_idea(world)
    make_agent(laptop, SUB, "sub", heard=True, ended=True)   # heard v1, then ended
    resume(laptop, SUB)                                # resumed: the mark has no OF link
    assert world.submit(laptop, second()).outcome == "accepted"   # a new version, signed after the resume
    laptop.close()
    with PageData(world.laptop) as data:
        change, helpers = data.change(V2), data.helpers()
    assert [h["id"] for h in change["helpers"]] == [SUB] and change["counts"]["heard"] == 0   # listed, not heard
    row = row_of(helpers, SUB)
    assert row["finished"] is None                            # running again, not finished
    assert [(h["heard"], h["at"]) for h in row["heard"] if h["version"] == V2] == [(False, None)]
    assert "0 of 1 have heard " + V2 in helpers["coverage"]    # counted among those that have not heard
