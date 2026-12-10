"""A finished sub-helper (an Agent with an ENDED link and no REGISTERED link, docs/sessions.md) is out of the counts of
a change it has not heard, everywhere (`endings.finished_out`): the change page, the helpers list, the graph, `./try`
and the draft preview. One that heard the change stays in; so do a running sub-helper and an ended main session.
Raw helper writes into a real copy; no real Claude Code or OpenCode runs here."""

import re

import relate

from gatekeeper import endings, sorting, trycmd
from gatekeeper.pagedata import PageData
from test_listed_helpers import MATCHING, with_idea, world  # noqa: F401  (world is a fixture)
from test_changes import L

V1 = "version-laptop-v1"
SUB, MAIN = "agent-laptop-sub00000000001", "agent-laptop-main0000000001"
ENDED_AT = "2026-11-28T11:20:00Z"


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
    if ended:
        steps += [("add_item", {"kind": "Ended", "item_id": "ended-laptop-" + tag, "fields": {"at": ENDED_AT}}),
                  ("add_link", {"link": "ENDED", "from_id": agent, "to_id": "ended-laptop-" + tag})]
    for action, body in steps:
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
    assert SUB not in [h["id"] for h in change["helpers"]] and "0 of 0" in change["coverage"].replace("helpers", "") or change["helpers"] == []
    assert change["counts"]["with_work"] == 0
    assert row_of(helpers, SUB)["finished"] == {"at": ENDED_AT, "out_of": [V1]} and row_of(helpers, SUB)["ended"] is None
    assert "0 of 0 have heard " + V1 in helpers["coverage"]
    assert SUB not in {p["helper"] for p in graph["paths"]} and SUB not in {i["id"] for i in graph["items"]}
    assert "1 finished sub-helper left out" in graph["coverage"]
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


def test_a_copy_whose_kinds_cannot_say_has_no_finished_helper():
    def broken(statement, params):
        raise RuntimeError("no such link")
    assert endings.finished_in(broken) == {}


# ---- the screen (node) ------------------------------------------------------------------------

def test_the_screen_shows_finished_for_a_helper_out_of_the_version_and_does_not_count_it_as_not_heard():
    import copy
    import test_screen_helpers as hp
    h = hp.helper("agent-sub-1", "sub-explore", "claude-code", "maya", "maya", ["Reminders"])
    h["heard"] = [{"version": hp.VER, "heard": False, "at": None}]
    h["finished"] = {"at": ENDED_AT, "out_of": [hp.VER]}
    spec = hp.spec(helpers=copy.deepcopy(hp.HELPERS) + [h], hash="#/helpers/agent-sub-1")
    out = hp.go(spec)
    row = next(r for r in hp.rows(out["screen"]) if "sub-explore" in r["text"])
    t = hp.text(row["text"])
    assert "pr-gone" in out["screen"] and "Finished" in t and "Finished at 11:20, before it heard this change." in t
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
    h["finished"] = {"at": ENDED_AT, "out_of": []}        # it heard an earlier change only: this one still counts it
    assert "Finished at" not in hp.text(hp.go(spec)["screen"])
