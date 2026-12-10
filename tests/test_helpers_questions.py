"""The AI helpers screen counts a helper whose task is on an option as heard (docs/page-data.md, `GET /api/graph`).

A helper whose task serves an Option has no sorting answer (the sorting reads parts only), so its path says `answer`
null and the screen would never show it as heard. With the `questions` switch on, a helper that has heard gets `carry on`
when its option is open or picked and `stop` when it was set aside, whatever the mode; before it hears, and with the
switch off, nothing changes. The copy is the one of tests/test_question_reads.py: Emma's task is on the option picked in
the version v3, Matthew's on the option set aside. The lead sentence is read in node through tests/js/app_harness.cjs."""

import socket

import pytest

import test_always_on

from gatekeeper.changes import build_statement
from test_app_writes import Page
from test_changes import JONATHAN
from test_question_reads import A1, A2, T, clock, heard, picked, world  # noqa: F401
from test_question_statements import IDEA, O1, O2, Q1, TEXTS, TOP, V3
from test_screen_helpers import HEARD, VER, go, helper, spec, text

V4 = "version-laptop-v4"


def port_from_8840() -> int:
    for port in range(8840, 8860):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as the page server's HTTPServer binds, so a port a stopped server left in TIME_WAIT counts as free
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port from 8840 to 8859")


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "home").mkdir()
    monkeypatch.setitem(test_always_on.ENV, "HOME", str(tmp_path / "home"))
    monkeypatch.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON", raising=False)
    return monkeypatch


def paths(world, version, on):
    """{helper id: path row} of /api/graph?version= with the switch on or off."""
    if on:
        test_always_on.ENV["RELATE_SWITCHES_ON"] = "questions"
    else:
        test_always_on.ENV.pop("RELATE_SWITCHES_ON", None)
    page = Page(world.laptop, port_from_8840())
    try:
        status, answer = page.get(f"/api/graph?version={version}")
        assert status == 200
        return {p["helper"]: p for p in answer["paths"]}
    finally:
        page.stop()
        test_always_on.ENV.pop("RELATE_SWITCHES_ON", None)


def test_an_option_helper_is_heard_as_go_or_stop_only_with_the_switch_on_and_only_once_it_heard(world, clock, env):
    gk = picked(world, clock)                      # Emma (picked option) heard v3; Matthew (set aside) has not
    world.close_all()
    before = paths(world, V3, True)
    assert (before[A1]["answer"], before[A1]["lit"]) == ("carry on", True)
    assert (before[A2]["answer"], before[A2]["lit"]) == (None, False)          # not heard yet: soon or late, as now
    assert {h: (p["answer"], p["lit"]) for h, p in paths(world, V3, False).items()} == {A1: (None, True), A2: (None, False)}
    gk = world.open(world.laptop)
    clock.t = "2026-12-06T11:04:00Z"
    heard(gk, A2, V3, 2)
    world.close_all()
    after = paths(world, V3, True)
    assert (after[A1]["answer"], after[A2]["answer"], after[A2]["lit"]) == ("carry on", "stop", True)
    assert {h: p["answer"] for h, p in paths(world, V3, False).items()} == {A1: None, A2: None}   # the switch off: nothing changes
    # a later change: each helper is unheard on it until it hears it, then the same answers
    gk = world.open(world.laptop)
    clock.t = "2026-12-06T11:30:00Z"
    stays = tuple(TOP) + (TEXTS,)
    assert world.submit(gk, build_statement(JONATHAN, "laptop", V4, IDEA, "A small fix", "typo", V3, stays, (), ())).outcome == "accepted"
    world.close_all()
    unheard = paths(world, V4, True)
    assert {h: (p["answer"], p["lit"]) for h, p in unheard.items()} == {A1: (None, False), A2: (None, False)}
    gk = world.open(world.laptop)
    clock.t = "2026-12-06T11:31:00Z"
    heard(gk, A1, V4, 3)
    heard(gk, A2, V4, 4)
    world.close_all()
    later = paths(world, V4, True)
    assert {h: (p["answer"], p["lit"]) for h, p in later.items()} == {A1: ("carry on", True), A2: ("stop", True)}


def test_the_screen_says_every_helper_has_heard_it_once_both_option_helpers_heard(world, clock, env):
    gk = picked(world, clock)
    world.close_all()
    gk = world.open(world.laptop)
    clock.t = "2026-12-06T11:04:00Z"
    heard(gk, A2, V3, 2)
    world.close_all()
    real = list(paths(world, V3, True).values())
    helpers = [helper(A1, "Emma", "claude-code", None, "laptop", ["Build keyboard row paste"], HEARD, HEARD),
               helper(A2, "Matthew", "codex", None, "laptop", ["Build menu bar paste"], HEARD, HEARD)]
    s = spec(helpers=helpers)
    s["answers"]["/api/graph?version=" + VER]["paths"] = real
    t = text(go(s)["screen"])
    assert "Every AI helper has heard it." in t and "Not heard yet" not in t
    assert "Carried on" in t and "Stopped" in t
    # with one not heard the sentence counts
    s = spec(helpers=helpers)
    s["answers"]["/api/graph?version=" + VER]["paths"] = [real[0], {**real[1], "answer": None, "lit": False, "heard_at": None}]
    assert "1 of 2 AI helpers have heard it." in text(go(s)["screen"])


def test_a_helper_with_a_task_on_a_part_and_one_on_a_set_aside_option_is_stop_not_carried_on(world, clock, env):
    from gatekeeper import hooks, questionhooks
    from gatekeeper.pagedata import PageData
    from test_question_reads import work
    gk = picked(world, clock)                      # Matthew's task is on the option set aside in v3
    work(gk, 3, TOP[0], A2, "Fix the background saver")    # and Matthew has a task on a live part: the sorting says carry on
    clock.t = "2026-12-06T11:04:00Z"
    heard(gk, A2, V3, 2)
    world.close_all()
    env.setenv("RELATE_SWITCHES_ON", "questions")
    with PageData(world.laptop) as pd:
        on = {p["helper"]: p for p in pd.graph(V3)["paths"]}
    assert on[A2]["answer"] == "stop" and on[A2]["lit"]
    aside = questionhooks.set_aside(hooks.read_view(world.laptop, A2, None, True))
    assert aside is not None and aside["option"] == O2        # stop mode refuses every call of this helper
    env.delenv("RELATE_SWITCHES_ON")
    with PageData(world.laptop) as pd:
        off = {p["helper"]: p for p in pd.graph(V3)["paths"]}
    assert off[A2]["answer"] == "carry on"                    # with the switch off, the sorting's own answer


@pytest.mark.parametrize("later_id", ["version-laptop-v0", "version-laptop-v9"])
def test_the_pick_and_the_change_after_it_in_the_same_second_both_helpers_first_line_is_the_option_sentence(
        world, clock, env, later_id):
    """The option sentence goes by the replace chain, never by a time tie: whichever of the two ids sorts last."""
    from gatekeeper import questionhooks
    from gatekeeper.pagedata import PageData, ReadOnlyConnection
    from test_question_reads import NOTE1, asked, picking, put, work as work_on
    gk = asked(world, clock)                      # neither helper hears anything before the pick and the change
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    work_on(gk, 1, O1, A1, "Build keyboard row paste")
    work_on(gk, 2, O2, A2, "Build menu bar paste")
    clock.t = T["pick"]
    assert world.submit(gk, picking(picks=((Q1, O1, TEXTS, "evidence"),), rested_on=((Q1, NOTE1),))).outcome == "accepted"
    stays = tuple(TOP) + (TEXTS,)
    out = world.submit(gk, build_statement(JONATHAN, "laptop", later_id, IDEA, "A small fix to the plan", "typo", V3, stays, (), ()))
    assert out.outcome == "accepted", out
    world.close_all()
    env.setenv("RELATE_SWITCHES_ON", "questions")
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        for agent, word in ((A1, "was picked"), (A2, "was set aside")):
            line = questionhooks.first_sentence(conn, agent, [later_id])
            assert line is not None and word in line, (agent, line)
    finally:
        conn.close()
    with PageData(world.laptop) as pd:
        for agent, word in ((A1, "was picked"), (A2, "was set aside")):
            assert word in (pd.change(later_id)["opening"][agent] or ""), agent
