"""What the morning summary and the Agents route say of a helper's `checks` (`checks.py`): run folders built by
hand, as `test_overnight_summary.py` does."""
from gatekeeper import agentroutes
from gatekeeper.overnight import cards, checks, layout, summary

from test_overnight_summary import (CAL, REM, RUN_ID, STOP, add_helper, make_run, pacific,  # noqa: F401  (fixtures)
                                    stand_ins)

REAL_LOAD = cards.load
BRANCH = f"overnight/{RUN_ID}/p-cal"


def own_tests(passed=True):
    return {"kind": "tests", "passed": passed, "line": "the run's test command passed"}


def step(n, passed=True, line=None):
    return {"kind": "step", "step": f"s{n}", "n": n, "title": f"Step {n}", "passed": passed,
            "result": "passed" if passed else "failed", "exit_code": "", "seconds": 1.0,
            "line": line or f"demo step {n} (“Step {n}”): its test passed in 1.0 s"}


def files_line(passed=True):
    return {"kind": "files", "passed": passed, "named": ["a.py"], "not_touched": [],
            "line": "the 1 file its report names is in its branch's changes"}


def rnd(number, results, then, failing=None):
    bad = [r["line"] for r in results if r.get("passed") is False] if failing is None else failing
    return {"round": number, "at": STOP, "passed": not bad, "results": results, "failing": bad, "then": then}


def lines_of(text, head):
    """The lines after the helper's head line, up to the next line that is not indented."""
    rows = text.split("\n")
    at = next(i for i, r in enumerate(rows) if r.startswith(head))
    out = []
    for r in rows[at + 1:]:
        if not r.startswith("  "):
            break
        out.append(r)
    return out


def built(tmp_path, record_extra, end="finished", merged=True, part=CAL):
    run = make_run(tmp_path)
    add_helper(run, 1, part, end=end, **record_extra)
    if merged:
        layout.append_jsonl(run.merges, {"n": 1, "branch": BRANCH, "merged": True, "commit": "deadbee",
                                         "tests_passed": True, "reason": "", "at": STOP})
    s = summary.build(run)
    return run, s, summary.as_text(s)


def test_a_part_that_passed_says_how_many_tests_passed(tmp_path, stand_ins):
    one = [rnd(1, [own_tests(), files_line()], "merged")]
    _, s, text = built(tmp_path, {"checks": one})
    assert s["helpers"][0]["checks"] == {"rounds": 1, "passed": True, "tests_passed": 1, "failing": [],
                                         "sent_back": False, "then": "merged", "notes": [], "given_back": None}
    rows = lines_of(text, "- Helper 1")
    assert rows[1:3] == ["  Merged (commit deadbee); its tests passed.", "  To undo it: git revert -m 1 deadbee  (on overnight/20261205-060000/merged)"]
    assert rows[3] == "  checked: 1 test passed"


def test_three_tests_passed_and_none_were_run(tmp_path, stand_ins):
    three = [rnd(1, [own_tests(), step(1), step(2), files_line()], "merged")]
    _, _, text = built(tmp_path, {"checks": three})
    assert "  checked: 3 tests passed" in text
    none = [rnd(1, [files_line()], "not-merged")]
    _, s, text = built(tmp_path / "b", {"checks": none}, merged=False)
    assert s["helpers"][0]["checks"]["tests_passed"] == 0
    assert "  checked: no test was run" in text


def test_a_part_that_passed_after_one_send_back_says_so(tmp_path, stand_ins):
    two = [rnd(1, [own_tests(), step(1, False, "the test of demo step 1 (“Step 1”) failed")], "sent-back"),
           rnd(2, [own_tests(), step(1)], "merged")]
    _, s, text = built(tmp_path, {"checks": two})
    assert s["helpers"][0]["checks"]["sent_back"] is True and s["helpers"][0]["checks"]["rounds"] == 2
    assert "  checked: 2 tests passed, after one send-back" in text


def test_a_failed_check_says_the_headline_then_each_further_line(tmp_path, stand_ins):
    bad = [own_tests(), step(1, False, "the test of demo step 1 (“Step 1”) failed: boom"),
           step(2, False, "the test of demo step 2 (“Step 2”) failed")]
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, checks=[rnd(1, bad, "not-merged")])
    layout.append_jsonl(run.merges, {"n": 1, "branch": BRANCH, "merged": False, "commit": None, "tests_passed": True,
                                     "reason": "the test of demo step 1 (“Step 1”) failed: boom", "at": STOP})
    text = summary.as_text(summary.build(run))
    rows = lines_of(text, "- Helper 1")
    at = rows.index("  checked: failed: the test of demo step 1 (“Step 1”) failed: boom")
    assert rows[at + 1] == "    the test of demo step 2 (“Step 2”) failed"
    assert not any(r.startswith("  Given back") for r in rows)


def test_a_part_given_back_says_its_note_and_its_card_shows_waiting(tmp_path, stand_ins, monkeypatch):
    head = "the test of demo step 1 (“Step 1”) failed"
    two = [rnd(1, [step(1, False, head)], "sent-back"), rnd(2, [step(1, False, head)], "given-back")]
    given = {"note": "all-nighter-notes/p-cal.md", "commit": "abc1234", "line": head}
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end="checks-failed", checks=two, given_back=given)
    monkeypatch.setattr(cards, "load", REAL_LOAD)
    cards.save(run, [cards._card(CAL, 1, f"“Calendar view” was given back ({head}). Who takes it?", "x", "why", "checks", None)])
    s = summary.build(run)
    h = s["helpers"][0]
    assert h["ended_text"] == "finished, but the run's check of its work failed, so the part was given back"
    assert h["not_merged_reason"] == "the run's check of its work failed, so the part was given back"
    assert h["checks"]["given_back"] == given and h["checks"]["failing"] == [head] and h["checks"]["passed"] is False
    text = summary.as_text(s)
    rows = lines_of(text, "- Helper 1")
    assert "  checked: failed: " + head in rows
    assert rows[rows.index("  checked: failed: " + head) + 1] == f"  Given back: its note is all-nighter-notes/p-cal.md on {BRANCH}."
    waiting = text.split("Waiting for you")[1].split("What got done")[0]
    assert "Who takes it? (part: Calendar view)" in waiting and "Why it is yours: why" in waiting


def given_back_rows(tmp_path, stand_ins, given):
    head = "the test of demo step 1 (“Step 1”) failed"
    two = [rnd(1, [step(1, False, head)], "sent-back"), rnd(2, [step(1, False, head)], "given-back")]
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end="checks-failed", checks=two, given_back={**given, "line": head})
    return lines_of(summary.as_text(summary.build(run)), "- Helper 1")


def test_a_part_given_back_with_no_note_says_no_note_was_written(tmp_path, stand_ins):
    rows = given_back_rows(tmp_path, stand_ins, {"note": None, "commit": None})
    assert "  Given back: no note was written." in rows
    assert not [r for r in rows if "its note is" in r]


def test_a_note_written_but_not_committed_is_said_to_be_in_the_helpers_folder(tmp_path, stand_ins):
    rows = given_back_rows(tmp_path, stand_ins, {"note": "all-nighter-notes/p-cal.md", "commit": None})
    assert "  Given back: its note is all-nighter-notes/p-cal.md in the helper's folder, not committed." in rows
    assert not [r for r in rows if f" on {BRANCH}" in r]


def test_a_part_sent_back_whose_second_run_ended_another_way_says_so(tmp_path, stand_ins):
    one = [rnd(1, [step(1, False, "the test of demo step 1 (“Step 1”) failed")], "sent-back")]
    run = make_run(tmp_path)
    add_helper(run, 1, CAL, end="max-turns", checks=one)
    text = summary.as_text(summary.build(run))
    rows = lines_of(text, "- Helper 1")
    at = rows.index("  checked: failed: the test of demo step 1 (“Step 1”) failed")
    assert rows[at + 1] == "  It was sent back once with that line, then it ran out of turns before it finished."


def test_a_note_result_is_one_indented_line(tmp_path, stand_ins):
    note = {"kind": "note", "passed": None, "line": "demo step 2 (“Step 2”) has no test in demo-tests/tests.toml"}
    _, s, text = built(tmp_path, {"checks": [rnd(1, [own_tests(), note], "merged")]})
    rows = lines_of(text, "- Helper 1")
    assert rows[rows.index("  checked: 1 test passed") + 1] == "    " + note["line"]
    assert s["helpers"][0]["checks"]["notes"] == [note["line"]]


def test_a_record_without_checks_gives_today_s_text_and_json(tmp_path, stand_ins):
    _, s, text = built(tmp_path, {})
    assert s["helpers"][0]["checks"] is None
    assert "checked:" not in text and "Given back" not in text


def test_the_route_gives_checks_only_when_the_record_has_them(tmp_path, stand_ins):
    run = make_run(tmp_path)
    data = layout.read_json(run.root / "run.json")
    name = run.root.name
    ctx = {"merges": {name: []}, "alive": {name: False}, "cards": {name: []}, "decided": {},
           "reads": {"sessions": [], "plan": None, "hidden": None}}
    plain = add_helper(run, 1, CAL)
    given = {"note": "all-nighter-notes/p-rem.md", "commit": None, "line": "bad"}
    seen = add_helper(run, 2, REM, end="checks-failed", given_back=given,
                      checks=[rnd(1, [own_tests(), step(1, False, "bad")], "given-back")])
    assert "checks" not in agentroutes._agent_entry(run, data, plain, ctx)
    assert agentroutes._agent_entry(run, data, seen, ctx)["checks"] == {
        "passed": False, "tests_passed": 1, "failing": ["bad"], "given_back": given}
    assert checks.route_view(plain) is None
