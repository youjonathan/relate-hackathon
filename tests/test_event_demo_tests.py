"""The test results in the home screen's reads (docs/event-check.md, "Test results"): `event_state(...,
tests=True)` carries each step's `state`, `test` and `test_again` and the answer a `tests` part, exactly as
`demostate.demo_state(..., tests=True)` gives them, and with `tests=False` the answer has no new key. The
copies are the ones `test_demo_test_state.py` and `test_event_state.py` build (signed with software
passkeys, the gatekeeper's clock replaced); the people and parts are theirs."""

import copy as copylib
import json

from gatekeeper import demostate, eventstate
from test_changes import JONATHAN
from test_demo_state import CAL, REPORTS, S1, S2, S3, S4, clock, sign_v2, v2_text, world  # noqa: F401
from test_demo_test_state import at, result_of, tworld  # noqa: F401  (a fixture)
from test_event_state import IT1, IT2, LN1, NOW, with_event


def read(gk, **kw):
    """`event_state` through the gatekeeper's own connection, on its writer thread."""
    return gk._call(lambda: eventstate.event_state(gk._store._conn, gk.copy.changes_path, None, now=NOW, **kw))


def demo(gk, **kw):
    return gk._call(lambda: demostate.demo_state(gk._store._conn, gk.copy.changes_path, now=NOW, **kw))


def step_of(answer, step_id):
    return next(s for s in answer["steps"] if s["id"] == step_id)


def scene_with_results(tworld, clock):
    """Four steps and an event whose items are shown by steps 1 and 3: step 1 passed, step 2 failed, step 3 timed
    out and then broken by a cut of the reports, step 4 with no result; a signed change after step 1's result."""
    laptop = with_event(tworld, clock, marks=[(CAL, LN1), (S1, IT1), (S3, IT2)])
    at(clock, "2026-11-28T12:00:00Z")
    result_of(laptop, "a1", S1, "passed", commit="3f2a9c1e5d7b0a4c8e6f1a2b3c4d5e6f7a8b9c0d")
    result_of(laptop, "b1", S2, "failed", commit="")
    result_of(laptop, "c1", S3, "timed out", seconds="60.0", exit_code="")
    sign_v2(tworld, laptop, clock, v2_text((REPORTS,)), when="2026-11-28T12:30:00Z")
    return laptop


def test_the_switch_off_gives_the_old_answer_with_no_new_key(tworld, clock):
    laptop = scene_with_results(tworld, clock)
    plain, off = read(laptop), read(laptop, tests=False)
    assert plain == off and "tests" not in plain
    assert all(set(s) == {"id", "title"} for s in plain["steps"])
    assert demostate.TEST_RUNS not in {q["cypher"] for q in plain["queries"]}
    assert not any(s["state"] == demostate.TEST_FAILED for it in plain["items"] for s in it["shown_by"])


def test_the_switch_on_gives_each_step_its_state_test_and_test_again(tworld, clock):
    laptop = scene_with_results(tworld, clock)
    a, d = read(laptop, tests=True), demo(laptop, tests=True)
    want = {s["id"]: s for s in d["steps"]}
    assert [s["id"] for s in a["steps"]] == [S1, S2, S3, S4]
    for s in a["steps"]:
        w = want[s["id"]]
        assert s == {"id": w["id"], "title": w["text"], "state": w["state"], "test": w["test"],
                     "test_again": w["test_again"]}
    assert a["tests"] == d["tests"]
    assert a["tests"]["line"] == "3 of 4 steps have a test result: 1 passed, 1 failed, 1 timed out."


def test_passed_failed_timed_out_and_no_result(tworld, clock):
    a = read(scene_with_results(tworld, clock), tests=True)
    one, two, three, four = (step_of(a, s) for s in (S1, S2, S3, S4))
    assert one["test"]["result"] == "passed" and one["state"] == demostate.WORKED
    assert one["test"]["line"] == "Test passed at 12:00 on commit 3f2a9c1 on laptop's laptop."
    assert two["test"]["result"] == "failed" and two["state"] == demostate.TEST_FAILED == "broken (test failed)"
    assert two["test"]["line"] == "Test failed at 12:00 outside git on laptop's laptop (exit 1)."
    assert two["test_again"] == []
    assert three["test"]["result"] == "timed out"
    assert four["test"] is None and four["test_again"] is None and four["state"] == demostate.WORKED


def test_a_step_broken_by_a_cut_with_a_failed_test_stays_broken_by_a_cut(tworld, clock):
    laptop = with_event(tworld, clock)
    sign_v2(tworld, laptop, clock, v2_text((REPORTS,)), when="2026-11-28T11:55:00Z")
    at(clock, "2026-11-28T12:10:00Z")
    result_of(laptop, "c1", S3, "failed")
    s = step_of(read(laptop, tests=True), S3)
    assert s["state"] == demostate.BROKEN and s["test"]["result"] == "failed"


def test_a_signed_change_after_a_result_is_a_test_again_reason(tworld, clock):
    a = read(scene_with_results(tworld, clock), tests=True)
    again = step_of(a, S1)["test_again"]
    # the change dropped the reports (under step 3), so step 1's result has nothing to test again; step 3's has it
    assert again == []
    reasons = step_of(a, S3)["test_again"]
    assert reasons and {r["kind"] for r in reasons} == {"part dropped"} and reasons[0]["who"] == JONATHAN
    assert a["tests"]["to_test_again"] == 1


def test_the_states_shown_against_an_item_are_the_tests_on_states(tworld, clock):
    laptop = with_event(tworld, clock, marks=[(CAL, LN1), (S1, IT1), (S2, IT2)])
    at(clock, "2026-11-28T12:00:00Z")
    result_of(laptop, "b1", S2, "failed")
    off, on = read(laptop), read(laptop, tests=True)
    assert [x["state"] for x in next(i for i in off["items"] if i["id"] == IT2)["shown_by"]] == [demostate.WORKED]
    assert [x["state"] for x in next(i for i in on["items"] if i["id"] == IT2)["shown_by"]] == [demostate.TEST_FAILED]
    stripped = copylib.deepcopy(on)
    for s in stripped["steps"]:
        del s["state"], s["test"], s["test_again"]
    del stripped["tests"]
    for i in stripped["items"]:
        for x in i["shown_by"]:
            x["state"] = demostate.WORKED
    assert demostate.TEST_RUNS in {q["cypher"] for q in on["queries"]}
    for x in (stripped, off):   # the extra read is the one thing the switch adds to the reads
        x["reads"] = x["queries"] = None
    assert stripped == off


def test_the_answer_is_json(tworld, clock):
    json.dumps(read(with_event(tworld, clock), tests=True))


def test_the_callers_pass_the_switch_for_the_copy(tworld, clock, monkeypatch, capsys, demo_tests_off):
    from gatekeeper import pagedata
    laptop = with_event(tworld, clock)
    root = laptop.copy.root
    seen = []
    real = eventstate.event_state

    def spy(*a, **kw):
        seen.append(kw.get("tests"))
        return real(*a, **kw)

    monkeypatch.setattr(eventstate, "event_state", spy)
    laptop.close()
    for name in ("on", "off"):
        if name == "on":
            monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
        else:
            monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
        with pagedata.PageData(root) as pd:
            pd.event(None)
    assert seen == [True, False]
