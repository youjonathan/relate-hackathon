"""A sub-helper's end is recorded (docs/sessions.md): Claude Code's `SubagentStop` and an OpenCode task child's
`Stop` write an Ended item and the ENDED link from the inner Agent, with no Session item and no REGISTERED link,
and print nothing. Hook JSON fed to `run` against a real running `up`; no real Claude Code or OpenCode runs here."""

import time

from gatekeeper import endings, hooks
from gatekeeper.pagedata import PageData
from test_changes import second
from test_hooks import CHOICE_DRAG, claim, context, folder_of, hook, rows, sign, write_tool
from test_hooks import world  # noqa: F401
from test_opencode_hooks import CHILD, OS, ohook, project
from test_opencode_hooks import begin as obegin
from test_sessions import agent, begin, ended_of, sessions_of, ups  # noqa: F401  (the `ups` fixture)

INNER = {"agent_id": "sub-1", "agent_type": "Explore"}


def inner_works(world, name="inner.py"):
    out, code, err = hook(world, "PostToolUse", extra={**INNER, **write_tool(folder_of(world) / name)})
    assert code == 0, err
    return out


def test_a_subagent_stop_records_the_inner_agents_end_and_prints_nothing(world, ups):
    up = begin(world, ups)
    inner_works(world)
    out, code, err = hook(world, "SubagentStop", extra={**INNER, "last_assistant_message": "done"})
    assert out is None and code == 0 and err == ""
    got = ended_of(world)
    assert [e["agent"] for e in got] == [agent(inner="sub-1")]
    assert got[0]["item"] == hooks.ended_item_id("laptop", agent(inner="sub-1"))
    assert [s["agent"] for s in sessions_of(world)] == [agent()]  # no Session, no REGISTERED for the sub-helper
    assert rows(world, "MATCH (a:Agent {id: $a})-[:REGISTERED]->(:Session) RETURN a.id AS id", a=agent(inner="sub-1")) == []
    # a second one writes nothing new
    assert hook(world, "SubagentStop", extra=INNER)[0] is None
    assert len(ended_of(world)) == 1
    up.stop()


def test_a_subagent_stop_never_marks_or_ends_the_main_session(world, ups):
    up = begin(world, ups)
    inner_works(world)
    hook(world, "SubagentStop", extra=INNER)
    assert agent() not in [e["agent"] for e in ended_of(world)]
    assert hook(world, "SessionEnd", extra={"reason": "other"})[1] == 0  # the main session's own end is unchanged
    assert sorted(e["agent"] for e in ended_of(world)) == sorted([agent(), agent(inner="sub-1")])
    up.stop()


def test_a_subagent_that_was_never_registered_gets_no_end_record(world, ups):
    up = begin(world, ups)
    out, code, err = hook(world, "SubagentStop", extra={"agent_id": "never-seen", "agent_type": "Plan"})
    assert out is None and code == 0 and ended_of(world) == []
    out, code, err = hook(world, "SubagentStop", extra={})  # no agent_id: nothing to end
    assert out is None and code == 0 and ended_of(world) == []
    up.stop()


def test_a_running_subhelper_is_still_told_and_the_end_stops_nothing(world, ups):
    up = begin(world, ups)
    assert claim(world, CHOICE_DRAG, "drag handles").returncode == 0
    inner_works(world)
    sign(world, up, second())
    out = inner_works(world, "inner2.py")  # still running: told what it has not heard
    assert "stop:" in context(out) or "Volunteers sign up" in context(out)
    assert ended_of(world) == []
    up.stop()


def test_a_subagent_stop_with_the_session_lines_not_granted_writes_nothing(world, ups, monkeypatch):
    from test_sessions import SESSION_LINES, install_slip_without
    install_slip_without(world, SESSION_LINES)
    up = begin(world, ups)
    inner_works(world)
    out, code, err = hook(world, "SubagentStop", extra=INNER)
    assert out is None and code == 0 and ended_of(world) == []
    assert not (world.laptop / "pending.jsonl").exists()
    up.stop()


def test_subagent_stop_is_an_installed_moment_with_no_matcher():
    assert "SubagentStop" in hooks.EVENTS and "SubagentStop" not in hooks.CODEX_EVENTS
    assert "SubagentStop" in hooks.events_for(None) and "SubagentStop" not in hooks.events_for(None, True)
    groups = dict(hooks.shared_groups(False))
    assert "matcher" not in groups["SubagentStop"] and groups["SubagentStop"]["hooks"][0]["timeout"] == hooks.HOOK_TIMEOUT


def test_an_opencode_child_stop_records_its_end_and_returns_none(world, ups):
    up, _ = obegin(world, ups)
    top = project(world)
    child = {"parent_session_id": OS}
    ohook(world, "SessionStart", session=CHILD, extra={**child, "source": "startup"})
    out, code, err = ohook(world, "Stop", session=CHILD, extra={**child, "stop_hook_active": False})
    assert out is None and code == 0
    got = rows(world, "MATCH (a:Agent)-[:ENDED]->(e:Ended) RETURN a.id AS a, e.id AS e")
    assert got == [{"a": agent(OS, CHILD), "e": hooks.ended_item_id("laptop", agent(OS, CHILD))}]
    assert rows(world, "MATCH (a:Agent {id: $a})-[:REGISTERED]->(:Session) RETURN a.id AS id", a=agent(OS, CHILD)) == []
    assert ohook(world, "Stop", session=CHILD, extra={**child, "stop_hook_active": False})[0] is None
    assert len(rows(world, "MATCH (e:Ended) RETURN e.id AS id")) == 1  # once
    out, _, _ = ohook(world, "Stop", extra={"stop_hook_active": False})  # the parent's own Stop is unchanged
    assert out is None or out["decision"] == "block"
    assert top.exists()
    up.stop()


def finished_now(world):
    return endings.finished_in(lambda statement, params: rows(world, statement, **params))


MARKS = ("MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard) WHERE NOT EXISTS { MATCH (h)-[:OF]->() } "
         "RETURN h.id AS id ORDER BY id")


def test_a_resumed_subagent_on_the_same_work_is_not_finished_while_a_new_version_waits_unheard(world, ups):
    up = begin(world, ups)
    assert claim(world, CHOICE_DRAG, "drag handles").returncode == 0
    inner_works(world)                                  # hears the first version
    time.sleep(1.1)                                     # the times are whole seconds
    hook(world, "SubagentStop", extra=INNER)
    sub = agent(inner="sub-1")
    assert set(finished_now(world)) == {sub}
    assert [e["item"] for e in ended_of(world)] == [hooks.ended_item_id("laptop", sub)]
    assert rows(world, MARKS, a=sub) == []              # an end alone writes no mark
    time.sleep(1.1)
    out = inner_works(world, "inner2.py")               # resumed: a moment other than its end, on the same Work
    assert out is None                                  # it has heard the only version: nothing to tell, as for a never-ended one
    assert [r["id"] for r in rows(world, MARKS, a=sub)] == [hooks.resume_item_id("laptop", sub, 1)]
    sign(world, up, second())                           # a new version it has not heard yet
    assert finished_now(world) == {}                    # running again, so counted as not heard, not finished
    with PageData(world.laptop) as data:                # the page data says the same: listed, and not heard for the new version
        change, helpers = data.change("version-laptop-v2"), data.helpers()
    listed = [h["id"] for h in change["helpers"]]
    assert sub in listed and change["counts"]["heard"] == 0 and change["counts"]["with_work"] == len(listed)   # the main session is listed too; neither has heard v2
    row = next(h for h in helpers["helpers"] if h["id"] == sub)
    assert row["finished"] is None
    assert [h for h in row["heard"] if h["version"] == "version-laptop-v2"] == [
        {"version": "version-laptop-v2", "heard": False, "at": None}]
    assert "0 of 1 have heard version-laptop-v2" in helpers["coverage"]
    time.sleep(1.1)
    out = inner_works(world, "inner3.py")               # resumed and running: told the new version, as a running sub-helper is
    assert "You paste earlier copies from the keyboard, not from an app." in context(out)
    assert len(rows(world, MARKS, a=sub)) == 1          # being told is no second resume mark
    time.sleep(1.1)
    assert hook(world, "SubagentStop", extra=INNER)[0] is None   # nothing printed on the second end
    assert sorted(e["item"] for e in ended_of(world)) == sorted(
        [hooks.ended_item_id("laptop", sub), hooks.ended_item_id("laptop", sub, 1)])
    assert set(finished_now(world)) == {sub}            # finished again, by the newer end
    assert hook(world, "SubagentStop", extra=INNER)[0] is None
    assert len(ended_of(world)) == 2                    # a repeated end with nothing in between writes nothing
    assert len(rows(world, MARKS, a=sub)) == 1          # one mark per resume
    up.stop()


def test_the_resume_mark_prints_nothing_and_a_main_session_end_is_no_resume(world, ups):
    up = begin(world, ups)
    inner_works(world)
    hook(world, "SubagentStop", extra=INNER)
    sub = agent(inner="sub-1")
    out, code, _ = hook(world, "SessionEnd", extra=INNER)   # an end-type moment is never a resume
    assert code == 0 and out is None
    assert rows(world, MARKS, a=sub) == []
    time.sleep(1.1)
    inner_works(world, "inner2.py")
    assert len(rows(world, MARKS, a=sub)) == 1
    up.stop()
