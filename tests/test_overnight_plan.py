"""The plan read of All-Nighter (`gatekeeper.overnight.plan`): the saved example played into temporary
copies, changed through the embedded graph where a test needs a fork, a second idea or a session.
No `up`, no model, nothing outside the temporary folders."""

from pathlib import Path

import pytest
import relate

from gatekeeper import session, trycmd
from gatekeeper.overnight import layout, plan
from gatekeeper.overnight.plan import next_parts, pick, read_plan, still_live, why_not

CAL = "choice-jonathan-backgroundsaver"
DRAG = "choice-jonathan-copyalerts"
GOOGLE = "choice-jonathan-accountsignin"
REM = "choice-jonathan-laptoplink"
SHIFTS = "choice-jonathan-history"
TEXTS = "choice-jonathan-keyboardrow"
DASH = "choice-jonathan-pins"
GROUND = "choice-jonathan-groundwork"
IDEA = "idea-jonathan-clipboardapp"
AGENT = "agent-jonathan-replay-0123456789abcdef"


@pytest.fixture
def copy(tmp_path) -> Path:
    s = session.play(trycmd.EXAMPLE, tmp_path, pace="instant")
    assert s.ok
    return s.path


def write(copy: Path, *statements):
    """Cypher written straight into the copy's graph (no `up` is running), as (text, params) or text."""
    c = relate.connect(str(copy / "graph"))
    try:
        for st in statements:
            text, params = st if isinstance(st, tuple) else (st, {})
            c.execute(text, params)
    finally:
        c.close()


def by_id(p):
    return {x["id"]: x for x in p["parts"]}


def tonight(**kw):
    t = {"running": set(), "finished": set(), "merged": set(), "skipped": set()}
    t.update(kw)
    return t


def start_session(copy, session_id="s1", agent=AGENT, part=SHIFTS, ended=False, work="w-s1"):
    write(copy,
          ("CREATE (:Agent {id: $a, name: 'claude', tool: 'claude-code'})", {"a": agent}),
          ("MATCH (a:Agent {id: $a}) CREATE (a)-[:REGISTERED]->(:Session {id: $i, session: $s, reach: '', folder: '/x'})",
           {"a": agent, "i": "item-" + session_id, "s": session_id}),
          ("MATCH (a:Agent {id: $a}), (c:Choice {id: $c}) CREATE (a)-[:TOOK]->(w:Work {id: $w, title: 't', at: '2026-12-05T10:00:00Z'})-[:SERVES]->(c)",
           {"a": agent, "c": part, "w": work}))
    if ended:
        write(copy, ("MATCH (a:Agent {id: $a}) CREATE (a)-[:ENDED]->(:Ended {id: $e, at: '2026-12-05T11:00:00Z'})",
                     {"a": agent, "e": "end-" + session_id}))


# ---- the plan ----

def test_the_example_plan(copy):
    p = read_plan(copy)
    assert p["idea"] == IDEA and not p["fork"]
    assert [v["id"] for v in p["versions"]] == ["version-jonathan-2"]
    assert p["versions"][0]["signer"]
    parts = by_id(p)
    assert sorted(parts) == sorted([DASH, GROUND, REM, SHIFTS, TEXTS])
    assert sorted(x["id"] for x in p["not_live"]) == sorted([CAL, DRAG, GOOGLE])
    assert all(x["parent"] is None for x in parts.values())
    assert all(x["leaf"] for x in parts.values())
    assert all(x["taken_by"] is None for x in parts.values())


def test_blocked_by_and_needs(copy):
    parts = by_id(read_plan(copy))
    assert parts[REM]["needs"] == [GOOGLE]
    assert [b["id"] for b in parts[REM]["blocked_by"]] == [GOOGLE]
    assert parts[REM]["blocked_by"][0]["title"] == "Account sign-in"
    assert parts[SHIFTS]["blocked_by"] == [] and parts[SHIFTS]["needs"] == []


def test_blocked_by_follows_needs_at_any_depth(copy):
    write(copy, ("MATCH (a:Choice {id: $a}), (b:Choice {id: $b}) CREATE (a)-[:NEEDS]->(b)", {"a": TEXTS, "b": REM}))
    parts = by_id(read_plan(copy))
    assert parts[TEXTS]["needs"] == [REM]
    assert [b["id"] for b in parts[TEXTS]["blocked_by"]] == [GOOGLE]


def test_note_is_the_newest_signed_one(copy):
    parts = by_id(read_plan(copy))
    assert parts[SHIFTS]["note"] == "Where copies are kept, with when and where each was copied."
    assert parts[REM]["note"] == "What you copy on the laptop shows up on the phone, with no account."


def test_a_part_with_no_note_has_an_empty_one(copy):
    write(copy, ("MATCH (v:Version {id: 'version-jonathan-2'}) CREATE (n:Choice {id: 'choice-bare', title: 'Bare'})"
                 "-[:PART_OF]->(v)", {}))
    assert by_id(read_plan(copy))["choice-bare"]["note"] == ""


def test_nested_part_has_parent_and_the_parent_is_not_a_leaf(copy):
    write(copy, ("MATCH (p:Choice {id: $p}) CREATE (:Choice {id: 'choice-sub', title: 'Sub part'})-[:PART_OF]->(p)",
                 {"p": SHIFTS}))
    parts = by_id(read_plan(copy))
    assert parts["choice-sub"]["parent"] == SHIFTS and parts["choice-sub"]["leaf"]
    assert not parts[SHIFTS]["leaf"] and parts[SHIFTS]["parent"] is None


def test_a_dropped_parts_child_is_not_live(copy):
    p = read_plan(copy)
    assert DRAG in {x["id"] for x in p["not_live"]}
    assert DRAG not in by_id(p)


def test_still_live(copy):
    assert still_live(copy, SHIFTS) and not still_live(copy, CAL) and not still_live(copy, "nope")


# ---- ideas and forks ----

def test_several_ideas_need_a_given_one(copy):
    write(copy, "CREATE (:Idea {id: 'idea-two', title: 'Two'})")
    with pytest.raises(layout.OvernightError) as e:
        read_plan(copy)
    assert str(e.value) == "this copy has 2 ideas; give --idea ID"
    assert read_plan(copy, IDEA)["idea"] == IDEA
    assert read_plan(copy, "idea-two")["parts"] == []
    with pytest.raises(layout.OvernightError, match="there is no idea nope"):
        read_plan(copy, "nope")


def test_a_fork_has_no_parts_but_parts_stay_live(copy):
    write(copy,
          "CREATE (v:Version {id: 'v3a', sentence: 'a'})",
          "MATCH (a:Version {id: 'v3a'}), (b:Version {id: 'version-jonathan-2'}), (i:Idea {id: 'idea-jonathan-clipboardapp'}) "
          "CREATE (a)-[:REPLACES]->(b), (a)-[:OF]->(i)",
          "CREATE (v:Version {id: 'v3b', sentence: 'b'})",
          "MATCH (a:Version {id: 'v3b'}), (b:Version {id: 'version-jonathan-2'}), (i:Idea {id: 'idea-jonathan-clipboardapp'}) "
          "CREATE (a)-[:REPLACES]->(b), (a)-[:OF]->(i)",
          "MATCH (c:Choice {id: 'choice-jonathan-history'}), (v:Version {id: 'v3a'}) CREATE (c)-[:PART_OF]->(v)",
          "MATCH (c:Choice {id: 'choice-jonathan-keyboardrow'}), (v:Version {id: 'v3b'}) CREATE (c)-[:PART_OF]->(v)")
    p = read_plan(copy)
    assert p["fork"] and p["parts"] == []
    assert [v["id"] for v in p["versions"]] == ["v3a", "v3b"]
    assert still_live(copy, SHIFTS) and still_live(copy, TEXTS) and not still_live(copy, DASH)


# ---- taken ----

def test_taken_by_a_running_session_and_not_once_ended(copy):
    start_session(copy, part=SHIFTS)
    t = by_id(read_plan(copy))[SHIFTS]["taken_by"]
    assert t == {"session": "s1", "agent": AGENT, "program": "claude-code"}
    write(copy, ("MATCH (a:Agent {id: $a}) CREATE (a)-[:ENDED]->(:Ended {id: 'e1', at: '2026-12-05T11:00:00Z'})",
                 {"a": AGENT}))
    assert by_id(read_plan(copy))[SHIFTS]["taken_by"] is None


def test_only_the_latest_task_takes_a_part(copy):
    start_session(copy, part=SHIFTS)
    write(copy, ("MATCH (a:Agent {id: $a}), (c:Choice {id: $c}) CREATE (a)-[:TOOK]->(w:Work {id: 'w2', title: 't2', "
                 "at: '2026-12-05T12:00:00Z'})-[:SERVES]->(c)", {"a": AGENT, "c": DASH}))
    parts = by_id(read_plan(copy))
    assert parts[SHIFTS]["taken_by"] is None and parts[DASH]["taken_by"]["session"] == "s1"


# ---- pick ----

def test_pick_by_id_by_title_in_another_case_and_in_order(copy):
    p = read_plan(copy)
    got, errors = pick(p, [TEXTS, "laptop link", "HISTORY", SHIFTS])
    assert errors == []
    assert [x["id"] for x in got] == [TEXTS, REM, SHIFTS]  # the person's order; the same part twice is one


def test_pick_errors_are_one_plain_line_each(copy):
    p = read_plan(copy)
    got, errors = pick(p, ["Nonsense", "Account sign-in", CAL, SHIFTS])
    assert [x["id"] for x in got] == [SHIFTS]
    assert errors == ["no part matches 'Nonsense'", "Account sign-in is not in the current plan",
                      f"{CAL} is not in the current plan"]


def test_pick_two_parts_with_one_title(copy):
    write(copy, "MATCH (v:Version {id: 'version-jonathan-2'}) CREATE (:Choice {id: 'choice-dup', title: 'LAPTOP LINK'})-[:PART_OF]->(v)")
    p = read_plan(copy)
    got, errors = pick(p, ["laptop link"])
    assert got == [] and len(errors) == 1 and "choice-dup" in errors[0] and REM in errors[0]
    got, errors = pick(p, ["choice-dup"])
    assert [x["id"] for x in got] == ["choice-dup"] and errors == []


def test_a_picked_parent_stays_one_part(copy):
    write(copy, ("MATCH (p:Choice {id: $p}) CREATE (:Choice {id: 'choice-sub', title: 'Sub'})-[:PART_OF]->(p)", {"p": SHIFTS}))
    got, errors = pick(read_plan(copy), [SHIFTS])
    assert [x["id"] for x in got] == [SHIFTS] and errors == []


# ---- next_parts and why_not ----

def agree(p, picked, t):
    ok = next_parts(p, picked, t)
    for x in picked:
        assert (x in ok) == (why_not(p, x, t, picked) is None)
    return ok


def test_a_merged_part_that_is_also_finished_reads_merged(copy):
    p = read_plan(copy)
    picked, _ = pick(p, [SHIFTS, DASH])
    t = tonight(finished={SHIFTS, DASH}, merged={SHIFTS})
    assert why_not(p, picked[0], t) == "merged: it is already done tonight"
    assert why_not(p, picked[1], t) == "finished: its helper is done and waits to be merged"


def test_running_finished_merged_skipped_are_left_out(copy):
    p = read_plan(copy)
    picked, _ = pick(p, [SHIFTS, DASH, TEXTS, GROUND])
    t = tonight(running={SHIFTS}, finished={DASH}, merged={TEXTS}, skipped={GROUND})
    assert agree(p, picked, t) == []
    assert why_not(p, picked[0], t).startswith("running")
    assert why_not(p, picked[1], t).startswith("finished")
    assert why_not(p, picked[2], t).startswith("merged")
    assert why_not(p, picked[3], t).startswith("skipped")
    assert [x["id"] for x in agree(p, picked, tonight())] == [SHIFTS, DASH, TEXTS, GROUND]


def test_blocked_part(copy):
    p = read_plan(copy)
    picked, _ = pick(p, [REM, SHIFTS])
    assert [x["id"] for x in agree(p, picked, tonight())] == [SHIFTS]
    assert why_not(p, picked[0], tonight()) == "blocked: it needs Account sign-in, which is no longer in the plan"


def test_taken_part_unless_the_session_is_tonights(copy):
    start_session(copy, part=SHIFTS)
    p = read_plan(copy)
    picked, _ = pick(p, [SHIFTS, DASH])
    assert [x["id"] for x in agree(p, picked, tonight())] == [DASH]
    assert why_not(p, picked[0], tonight()) == "taken: a session that is still running works on it"
    assert [x["id"] for x in agree(p, picked, tonight(sessions={"s1"}))] == [SHIFTS, DASH]


def test_a_part_taken_by_a_stale_session_from_an_earlier_run_is_not_taken(copy):
    start_session(copy, part=SHIFTS)
    p = read_plan(copy)
    picked, _ = pick(p, [SHIFTS, DASH])
    session_id = p["parts"][[x["id"] for x in p["parts"]].index(SHIFTS)]["taken_by"]["session"]
    assert why_not(p, picked[0], tonight(stale_sessions={"another"})).startswith("taken")
    assert why_not(p, picked[0], tonight(stale_sessions={session_id})) is None
    assert [x["id"] for x in agree(p, picked, tonight(stale_sessions={session_id}))] == [SHIFTS, DASH]


def test_waits_for_a_needed_live_part(copy):
    write(copy, ("MATCH (a:Choice {id: $a}), (b:Choice {id: $b}) CREATE (a)-[:NEEDS]->(b)", {"a": TEXTS, "b": SHIFTS}))
    p = read_plan(copy)
    both, _ = pick(p, [TEXTS, SHIFTS])
    assert [x["id"] for x in agree(p, both, tonight())] == [SHIFTS]
    assert why_not(p, both[0], tonight()) == "waits for History to be merged tonight"
    assert [x["id"] for x in agree(p, both, tonight(merged={SHIFTS}))] == [TEXTS]  # SHIFTS itself is merged


def test_needs_a_live_part_that_is_not_picked(copy):
    write(copy, ("MATCH (a:Choice {id: $a}), (b:Choice {id: $b}) CREATE (a)-[:NEEDS]->(b)", {"a": TEXTS, "b": SHIFTS}))
    p = read_plan(copy)
    only, _ = pick(p, [TEXTS])
    assert agree(p, only, tonight()) == []
    line = why_not(p, only[0], tonight(), only)
    assert line == "needs History, which is not in tonight's parts"
    assert agree(p, only, tonight(merged={SHIFTS})) == only
    assert why_not(p, only[0], tonight(skipped={SHIFTS}), only)== "needs History, which was skipped tonight"
    assert why_not(p, only[0], tonight(picked={SHIFTS}), only).startswith("waits for ")
