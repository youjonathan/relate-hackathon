"""The AI helpers screen counts a helper whose task is on an option as heard (docs/page-data.md, `GET /api/graph`).

A helper whose task serves an Option has no sorting answer (the sorting reads parts only), so its path says `answer`
null and the screen would never show it as heard. With the `questions` switch on, a helper that has heard gets `carry on`
when its option is open or picked and `stop` when it was set aside, whatever the mode; before it hears, and with the
switch off, nothing changes. The copy is the one of tests/test_question_reads.py: Priya's task is on the option picked in
the version v3, Theo's on the option set aside. The lead sentence is read in node through tests/js/app_harness.cjs."""

import socket

import pytest

import test_always_on

from gatekeeper.changes import build_statement
from test_app_writes import Page
from test_changes import MAYA
from test_question_reads import A1, A2, T, clock, heard, picked, world  # noqa: F401
from test_question_statements import IDEA, O1, O2, TEXTS, TOP, V3
from test_screen_helpers import HEARD, VER, go, helper, spec, text

V4 = "version-laptop-v4"


def port_from_8840() -> int:
    for port in range(8840, 8860):
        with socket.socket() as sock:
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
    gk = picked(world, clock)                      # Priya (picked option) heard v3; Theo (set aside) has not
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
    assert world.submit(gk, build_statement(MAYA, "laptop", V4, IDEA, "A small fix", "typo", V3, stays, (), ())).outcome == "accepted"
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
    helpers = [helper(A1, "Priya", "claude-code", None, "laptop", ["Build text sign-up"], HEARD, HEARD),
               helper(A2, "Theo", "codex", None, "laptop", ["Build email sign-up"], HEARD, HEARD)]
    s = spec(helpers=helpers)
    s["answers"]["/api/graph?version=" + VER]["paths"] = real
    t = text(go(s)["screen"])
    assert "Every AI helper has heard it." in t and "Not heard yet" not in t
    assert "Carried on" in t and "Stopped" in t
    # with one not heard the sentence counts
    s = spec(helpers=helpers)
    s["answers"]["/api/graph?version=" + VER]["paths"] = [real[0], {**real[1], "answer": None, "lit": False, "heard_at": None}]
    assert "1 of 2 AI helpers have heard it." in text(go(s)["screen"])
