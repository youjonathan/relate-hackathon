"""The demo tests' facts (src/gatekeeper/talk.py, `demo_test_facts`): each demo step's test result as numbered
plain lines, so the talk box can answer "is the demo ready?" from them.

The event answer's `tests` part is built here as stand-in data (the shape in docs/demo-check.md, "Test results"),
laid over a real page's reads; the model is the talk stand-in.
"""

import copy
import json

import pytest

from gatekeeper import talk
from gatekeeper.pagedata import PageData
from talk_standin import StandIn
from test_talk_answer import FAKE_KEY
from test_talk_facts import AFTER_MAYA_BEFORE_THEO, played_until, turn

PASSED = {"id": "testrun-ada-1", "result": "passed", "at": "2026-11-28T11:21:00Z", "laptop": "ada",
          "commit": "3f2a9c1aaaa", "short": "3f2a9c1", "dirty": False, "seconds": "4.0", "exit_code": 0,
          "output": "OUTPUT-OF-ADA-NEVER-IN-A-FACT", "line": "Test passed at 11:21 on commit 3f2a9c1 on ada's laptop."}
FAILED = {"id": "testrun-bo-1", "result": "failed", "at": "2026-11-28T11:27:00Z", "laptop": "bo",
          "commit": "9b8d7e6bbbb", "short": "9b8d7e6", "dirty": False, "seconds": "9.0", "exit_code": 1,
          "output": "OUTPUT-OF-BO-NEVER-IN-A-FACT " * 40,
          "line": "Test failed at 11:27 on commit 9b8d7e6 on bo's laptop (exit 1)."}
TESTS = {"on": True, "line": "2 of 3 steps have a test result: 1 passed, 1 failed, 0 timed out.",
         "to_test_again": 2, "cannot_see": ["A test says what its command returned on that laptop's checkout."]}
AGAIN = [{"kind": "part dropped", "source": "the change log", "version": "version-ada-2", "who": "ada",
          "at": "2026-11-28T11:30:00Z", "part": {"id": "p1", "title": "Card form"},
          "cut_part": {"id": "p1", "title": "Card form"}, "nested": False},
         {"kind": "work landed", "source": "this laptop's git history", "commit_from": "3f2a9c1aaaa",
          "commit_to": "c0ffee1234567", "files": ["pay.py", "cart.py"], "at": "2026-11-28T11:40:00Z"},
         {"kind": "no record", "source": "the change log", "at": "2026-11-28T11:21:00Z"}]
STEPS = [{"id": "demostep-1", "title": "Open the shop", "state": "worked", "test": PASSED, "test_again": []},
         {"id": "demostep-2", "title": "Pay by card", "state": "broken (test failed)", "test": FAILED,
          "test_again": AGAIN},
         {"id": "demostep-3", "title": "Send the receipt", "state": "never run", "test": None, "test_again": None}]


class WithTests:
    """A `PageData` whose event answer carries a `tests` part and the steps of `STEPS`; every other read is the real one."""

    def __init__(self, data, steps=STEPS, tests=TESTS):
        self.data, self.steps, self.tests = data, steps, tests

    def __getattr__(self, name):
        return getattr(self.data, name)

    def event(self, *a, **k):
        ev = copy.deepcopy(self.data.event(*a, **k))
        ev["steps"] = copy.deepcopy(self.steps)
        if self.tests is not None:
            ev["tests"] = copy.deepcopy(self.tests)
        return ev


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = PageData(played_until(tmp_path_factory.mktemp("demo-tests"), AFTER_MAYA_BEFORE_THEO))
    yield d
    d.close()


def demo(facts):
    return [f for f in facts if f["read"] == talk.DEMO_READ and (f["line"].startswith("Demo step") or "steps have a test" in f["line"])]


def test_the_tests_line_and_one_fact_for_each_step_with_its_number_title_state_and_test_line(data):
    got = demo(talk.facts(WithTests(data), []))
    lines = [f["line"] for f in got]
    assert lines[0] == TESTS["line"]
    assert lines[1] == f'Demo step 1 (Open the shop): State: worked. {PASSED["line"]}'
    assert lines[2] == f'Demo step 2 (Pay by card): State: broken (test failed). {FAILED["line"]}'
    assert lines[3] == "Demo step 3 (Send the receipt): State: never run. No test result yet."
    assert [f["item"] for f in got[1:4]] == ["demostep-1", "demostep-2", "demostep-3"]


def test_the_laptop_that_ran_each_result_is_kept_and_its_output_is_never_in_a_fact(data):
    every = talk.facts(WithTests(data), [])
    text = "\n".join(f["line"] for f in every)
    assert "on ada's laptop" in text and "on bo's laptop" in text
    assert "OUTPUT-OF" not in text and "exit_code" not in text


def test_each_reason_to_test_again_is_one_fact_in_plain_words(data):
    got = demo_again = [f["line"] for f in talk.facts(WithTests(data), []) if "should be tested again" in f["line"]]
    assert got == [
        "Demo step 2 (Pay by card) should be tested again: a later version dropped Card form (confirmed by ada at 2026-11-28 11:30 UTC).",
        "Demo step 2 (Pay by card) should be tested again: work landed in commit c0ffee1: pay.py, cart.py.",
        "Demo step 2 (Pay by card) should be tested again: the result's own record is not in this copy's change log, so what changed since cannot be told."]
    assert demo_again


def test_every_demo_fact_names_its_read_and_numbers_stay_in_order(data):
    every = talk.facts(WithTests(data), [])
    mine = [f for f in every if f["read"] == talk.DEMO_READ and ("Demo step" in f["line"] or "steps have a test" in f["line"])]
    assert len(mine) == 1 + 3 + 3 and all(f["read"] == "GET /api/event" for f in mine)
    assert [f["id"] for f in every] == [f"f{i}" for i in range(1, len(every) + 1)]


def test_a_long_title_never_cuts_the_test_line(data):
    steps = [dict(STEPS[1], title="A very long step title " * 20)]
    got = [f["line"] for f in talk.facts(WithTests(data, steps), []) if f["line"].startswith("Demo step 1")]
    assert len(got[0]) <= talk.TALK["fact_line_max"] and got[0].endswith(FAILED["line"]) and "…" in got[0]


def test_without_a_tests_part_the_facts_are_what_they_are_today(data):
    plain = talk.facts(data, [])
    assert json.dumps(talk.facts(WithTests(data, steps=[{"id": "demostep-1", "title": "Open the shop"}], tests=None), []),
                      sort_keys=True) == json.dumps(plain, sort_keys=True)
    assert not any("Demo step" in f["line"] for f in plain)
    off = talk.facts(WithTests(data, tests={"on": False}), [])
    assert json.dumps(off, sort_keys=True) == json.dumps(plain, sort_keys=True)


def test_when_there_is_not_room_the_plans_lines_and_the_earlier_turns_stay_and_steps_come_before_reasons(data, monkeypatch):
    turns = [turn(n) for n in range(1, 4)]
    base = talk.facts(data, turns)
    monkeypatch.setitem(talk.TALK, "facts_max", len(base) + 2)   # room for the tests line and one step only
    got = talk.facts(WithTests(data), turns)
    assert len(got) == len(base) + 2
    assert [f["line"] for f in got if f["kind"] != "TalkTurn"][-2:] == [TESTS["line"], f'Demo step 1 (Open the shop): State: worked. {PASSED["line"]}']
    assert [f["line"] for f in got if f["kind"] == "TalkTurn"] == [f["line"] for f in base if f["kind"] == "TalkTurn"]
    monkeypatch.setitem(talk.TALK, "facts_max", len(base))   # no room: exactly today's output
    assert [f["line"] for f in talk.facts(WithTests(data), turns)] == [f["line"] for f in base]


def test_is_the_demo_ready_turns_and_the_stand_in_gets_the_failed_steps_test_line(data, monkeypatch):
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    monkeypatch.delenv("RELATE_RELAY_URL", raising=False)

    def reply(body):
        content = body["messages"][0]["content"]
        failed = next(l.split(": ", 1)[0] for l in content.splitlines() if l.startswith("f") and FAILED["line"] in l)
        return {"answered": True, "wants_change": False, "change": None,
                "sentences": [{"text": "Not yet: Pay by card has a failed test.", "facts": [failed]}]}

    s.reply = reply
    try:
        wrapped = WithTests(data)
        facts = talk.facts(wrapped, [])
        state = talk.state_for(wrapped)
        raw = talk.ask("is the demo ready?", facts, state)
        sent = s.seen[-1][2]["messages"][0]["content"]
        assert FAILED["line"] in sent and "OUTPUT-OF" not in sent
        fid = raw["sentences"][0]["facts"][0]
        cited = next(f for f in facts if f["id"] == fid)
        assert FAILED["line"] in cited["line"] and cited["read"] == "GET /api/event"
        checked = talk.validate_answer(raw, facts, state, "is the demo ready?")
        assert checked["answered"] and checked["sentences"][0]["facts"] == [fid]
    finally:
        s.close()
