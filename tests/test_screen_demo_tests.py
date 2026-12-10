"""The Demo screen with the switch `demo_tests` on (docs/demo-check.md, "Test results" and "The Demo screen"), run in
node through tests/js/app_harness.cjs with stand-in answers in the reads' exact shapes: each step carries `test` and
`test_again`, the answer's `demo` carries a `tests` part. With no `tests` part the screen is what it was before."""

import copy
import hashlib
import re

from test_screen_demo import (CANNOT, LOG, PARTS, RUN1, SCREEN, STEPS, answer, click, part, run, run_open, step, step_rows, text)

TESTS_CANNOT = ["A test says what its command returned on that laptop's checkout at that commit, and no more: it is only as good as the test.",
                "A result from another laptop was run on that laptop's checkout, which this laptop cannot see."]
EVIL = "<img src=x onerror=alert(1)>"


def a_result(result="passed", at="11:21", laptop="kestrel", commit="3f2a9c1e0000", dirty=False, seconds="4.2", exit_code="0", output="3 passed\n"):
    short = commit[:7]
    where = "outside git" if not commit else "on commit " + short + (" with uncommitted changes" if dirty else "")
    who = "on " + laptop + "'s laptop"
    if result == "timed out":
        line = "Test timed out at %s after %s seconds %s %s." % (at, seconds, where, who)
    elif result == "failed":
        line = "Test failed at %s %s %s (exit %s)." % (at, where, who, exit_code)
    else:
        line = "Test passed at %s %s %s." % (at, where, who)
    return {"id": "testrun-%s-ab12" % laptop, "result": result, "at": "2026-11-28T%s:00Z" % at, "laptop": laptop, "commit": commit, "short": short,
            "dirty": dirty, "seconds": seconds, "exit_code": exit_code, "output": output, "line": line}


def with_test(st, test=None, again=(), state=None):
    out = copy.deepcopy(st)
    out["test"] = test
    out["test_again"] = None if test is None else list(again)
    if state:
        out["state"] = state
        out["rank"] = 0
    return out


def with_tests(steps, line="2 of 4 steps have a test result: 1 passed, 1 failed, 0 timed out.", cannot=TESTS_CANNOT, **kw):
    a = answer(steps=steps, **kw)
    a["demo"]["tests"] = {"on": True, "line": line, "to_test_again": sum(1 for s in steps if s.get("test_again")), "cannot_see": list(cannot)}
    return a


VERSION_DROP = {"kind": "part dropped", "source": LOG, "version": "version-kestrel-v2", "part": part("c-bgs"), "who": "juniper", "at": "2026-11-28T11:02:00Z", "nested": False, "cut_part": None}
VERSION_ADD = {"kind": "part added", "source": LOG, "version": "version-kestrel-v2", "part": part("c-alert"), "parent": part("c-bgs"), "who": "juniper", "at": "2026-11-28T11:03:00Z"}
VERSION_NEED = {"kind": "need added", "source": LOG, "version": "version-kestrel-v2", "part": part("c-hist"), "needed": part("c-auth"), "who": "juniper", "at": "2026-11-28T11:04:00Z"}
LANDED = {"kind": "work landed", "source": "this laptop's git history", "commit_from": "3f2a9c1e0000", "commit_to": "9b8d7e6f1111", "files": ["search.py", "store.py"], "at": "2026-11-28T11:40:00Z"}
NO_RECORD = {"kind": "no record", "source": LOG, "at": "2026-11-28T11:21:00Z", "what": "x"}


def two():
    """A worked step with a passing test and a never-run step with a failing one."""
    return [with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), a_result("passed")),
            with_test(step(2, "s2", "Open the reports", "never run", parts=("c-auth",)),
                   a_result("failed", at="11:27", laptop="juniper", commit="9b8d7e6aaaaa", exit_code="1", output="1 failed\n"), state="broken (test failed)")]


def opened(ans, *more):
    return run_open(ans, list(more))["screen"]


# ---- the test line ----

def test_a_passed_test_shows_its_line_and_does_not_change_the_persons_state():
    out = opened(with_tests(two()))
    rows = step_rows(out)
    assert "Test passed at 11:21 on commit 3f2a9c1 on kestrel's laptop." in text(rows[1])
    assert "Worked" in text(rows[1]) and "Broken" not in text(rows[1])


def test_a_failed_test_shows_its_line_and_the_step_is_broken_test_failed():
    out = opened(with_tests(two()))
    row = step_rows(out)[0]
    assert "Test failed at 11:27 on commit 9b8d7e6 on juniper's laptop (exit 1)." in text(row)
    assert "Broken (test failed)" in text(row) and "Its test failed." in text(row)


def test_a_timed_out_test_shows_its_line_and_says_so_in_the_row():
    t = a_result("timed out", seconds="60.0", output="")
    out = opened(with_tests([with_test(step(1, "s1", "Paste from the keyboard row", "never run"), t, state="broken (test failed)")]))
    assert "Test timed out at 11:21 after 60.0 seconds on commit 3f2a9c1 on kestrel's laptop." in text(out)
    assert "Its test timed out." in text(out) and "The test printed no output." in text(out)


def test_a_step_with_no_test_says_no_test_result_yet():
    out = opened(with_tests([with_test(step(1, "s1", "Paste from the keyboard row", "never run"), None)]))
    assert "No test result yet." in text(out) and "To test again" not in text(out)


def test_a_test_with_uncommitted_changes_and_a_test_outside_git_show_the_servers_line():
    dirty = a_result("passed", dirty=True)
    nogit = a_result("passed", commit="", laptop="juniper")
    assert dirty["line"].endswith("on commit 3f2a9c1 with uncommitted changes on kestrel's laptop.")
    assert nogit["line"] == "Test passed at 11:21 outside git on juniper's laptop."
    out = opened(with_tests([with_test(step(1, "s1", "Paste from the keyboard row", "never run"), dirty), with_test(step(2, "s2", "Open the reports", "never run", parts=("c-auth",)), nogit)]))
    t = text(out)
    assert dirty["line"] in t and nogit["line"] in t


# ---- broken by a cut with a failed test ----

def test_a_cut_step_with_a_failed_test_stays_broken_by_a_cut_and_still_shows_its_test():
    st = with_test(step(3, "s3", "See an alert for a copy", "broken by a cut", parts=("c-alert",), reasons=[STEPS[0]["reasons"][0]]),
                a_result("failed", exit_code="2"))
    out = opened(with_tests([st]))
    row = step_rows(out)[0]
    assert "Broken by a cut" in text(row) and "Broken (test failed)" not in text(row)
    assert "Test failed at 11:21" in text(row) and "The step shows" in text(row)


def test_the_test_failed_state_has_its_own_mark_and_label_and_no_run_button():
    out = run(with_tests(two()))["screen"]
    failed = step_rows(out)[0]
    assert 'dot stop dm-sq' in failed and 'dm-tf' in failed
    cut = run(with_tests([with_test(STEPS[0], None)]))["screen"]
    assert 'dot stop"' in cut and 'dm-sq' not in cut
    rows = step_rows(opened(with_tests(two())))
    assert "I ran it and it worked" in text(rows[1]) and "I ran it and it worked" not in text(rows[0])


def test_both_kinds_of_broken_come_first_and_are_counted_in_the_answer():
    steps = [with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), a_result("passed")),
             with_test(step(2, "s2", "Open the reports", "never run", parts=("c-auth",)), a_result("failed"), state="broken (test failed)"),
             with_test(step(3, "s3", "See an alert for a copy", "broken by a cut", parts=("c-alert",), reasons=[STEPS[0]["reasons"][0]]), None)]
    steps[2]["rank"] = 0
    out = run(with_tests(steps))["screen"]
    t = text(out)
    assert "Not yet: 1 step broken by a cut, 1 step broken by a failed test. 1 worked." in t
    order = re.findall(r'data-step="(s\d)"', out)
    assert order == ["s2", "s3", "s1"]   # rank 0 first, then the demo's own order


def test_a_step_that_passes_everything_still_says_yes_only_when_every_step_worked():
    out = run(with_tests([with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), a_result("passed"))]))["screen"]
    assert "Yes: every step worked." in text(out)


# ---- the reasons to test again ----

def test_each_reason_to_test_again_is_one_line_in_the_commands_words():
    t = a_result("passed")
    st = with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), t, again=[VERSION_DROP, VERSION_ADD, VERSION_NEED, LANDED, NO_RECORD])
    out = opened(with_tests([st]))
    lines = [text(x) for x in re.findall(r'<div class="dm-det dm-ta">(.*?)</div>', out)]
    assert lines == [
        "To test again: a change dropped “Background saver” (confirmed by Juniper at 11:02).",
        "To test again: a change added “Copy alerts” under “Background saver” (confirmed by Juniper at 11:03).",
        "To test again: a change added a need: “History” needs “Auth” (confirmed by Juniper at 11:04).",
        "To test again: work landed in commit 9b8d7e6: search.py, store.py.",
        "To test again: the result’s own record is not in this copy’s change log, so what changed since cannot be told."]


def test_a_reason_never_says_sign_or_shows_a_version_id():
    st = with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), a_result("passed"), again=[VERSION_DROP])
    ans = with_tests([st])
    out = opened(ans)
    assert "version-kestrel-v2" not in out and not re.search(r"\bsign", text(out), re.I)


def test_a_test_with_no_reasons_has_no_to_test_again_line():
    out = opened(with_tests([with_test(step(1, "s1", "Paste from the keyboard row", "worked", run=RUN1), a_result("passed"), again=[])]))
    assert "To test again" not in out


# ---- the output toggle ----

def test_the_output_is_one_click_away_and_opens_and_closes_on_that_step():
    ans = with_tests(two())
    closed = opened(ans)
    assert "3 passed" not in closed and "1 failed" not in closed and "Show the test’s output" in closed
    one = opened(ans, click("out-toggle", id="s2"))
    assert re.findall(r'<pre class="dm-code dm-out">(.*?)</pre>', one, re.S) == ["1 failed\n"]
    assert "Hide the test’s output" in step_rows(one)[0] and "Show the test’s output" in step_rows(one)[1]
    both = opened(ans, click("out-toggle", id="s2"), click("out-toggle", id="s1"))
    assert len(re.findall(r"<pre ", both)) == 2
    again = opened(ans, click("out-toggle", id="s2"), click("out-toggle", id="s2"))
    assert "<pre" not in again


def test_the_output_toggle_is_a_keyboard_stop():
    out = opened(with_tests(two()))
    m = re.search(r'<span class="lk dm-link" data-dm="out-toggle" data-id="s2" role="button" tabindex="0" aria-expanded="false">', out)
    assert m
    pressed = run_open(with_tests(two()), [{"keydown": {"key": "Enter", "attrs": {"data-dm": "out-toggle", "data-id": "s2", "role": "button"}}}])["screen"]
    assert "<pre" in pressed


# ---- text, never HTML ----

def test_everything_from_a_record_is_put_on_the_page_as_text_never_html():
    t = a_result("failed", laptop="kes<b>trel", output=EVIL + "\n", commit="abc<i>def")
    t["line"] = "Test failed " + EVIL + "."
    t["short"] = EVIL
    reason = dict(VERSION_DROP, who=EVIL, part={"id": "p", "title": EVIL})
    landed = dict(LANDED, files=[EVIL], commit_to=EVIL)
    st = with_test(step(1, "s1", "Paste from the keyboard row", "never run"), t, again=[reason, landed], state="broken (test failed)")
    ans = with_tests([st], line=EVIL, cannot=[EVIL])
    out = run(ans, [click("step-toggle", id="s1"), click("out-toggle", id="s1"), click("see-toggle")])["screen"]
    assert "<img" not in out and "<b>" not in out and "<i>def" not in out
    assert "&lt;img src=x onerror=alert(1)&gt;" in out


# ---- the right column ----

def test_the_tests_line_and_its_cannot_see_lines_come_with_the_answers_own_lines():
    ans = with_tests(two())
    closed = run(ans)["screen"]
    assert TESTS_CANNOT[0] not in closed
    opened_ = run(ans, [click("see-toggle")])["screen"]
    lines = [text(x) for x in re.findall(r'<span class="dm-lt">(.*?)</span>', opened_)]
    assert lines == CANNOT + [ans["demo"]["tests"]["line"]] + TESTS_CANNOT


# ---- the switch off ----

OFF_SHA = {
    'closed': 'c558047554827dfae3d69f42241fa70732d98a1596728ff4ea931d294de5486d',
    'opened': 'ba61b69c59d1e08b9836a1527954fcedb5c3cb9539ed2686797559762af6fb1a',
    'see': '80082f0fc5f70bf674c24eaf6505156433f5785c64e187a9b250b4e2bdc38161',
    'ran': '9d9f2fdeba75f2f7f38afc73951c5b23e6a9d1f1e6905422a9db99b0fd80d919',
}   # the sha256 of the screen's HTML, made with the screen as it was before the tests part, then re-made when the answer line's counts were kept whole (spans), then re-pinned for the Clipboard words (the drawn screen's tags and attributes are the same, only its text changed)


def off_outputs(screen=SCREEN):
    from test_pageserver import run_app
    from test_screen_demo import spec
    ids = ["s3", "s1", "s2", "s4"]
    clicks = [click("step-toggle", id=i) for i in ids]
    out = {}
    out["closed"] = run_app(spec(), screen)["screen"]
    out["opened"] = run_app(spec(steps=clicks), screen)["screen"]
    out["see"] = run_app(spec(steps=[click("see-toggle"), click("worked-toggle")]), screen)["screen"]
    out["ran"] = run_app(spec(steps=[click("step-toggle", id="s1"), click("ran", id="s1")]), screen)["screen"]
    return out


def test_with_no_tests_part_the_screen_is_exactly_what_it_was(tmp_path):
    out = off_outputs()
    got = {k: hashlib.sha256(v.encode("utf-8")).hexdigest() for k, v in out.items()}
    assert got == OFF_SHA
    for v in out.values():
        assert "dm-tx" not in v and "dm-tst" not in v and "No test result yet." not in v and "out-toggle" not in v


def test_a_tests_part_that_is_not_on_changes_nothing():
    base = answer()
    off = answer()
    off["demo"]["tests"] = {"on": False}
    assert run(off)["screen"] == run(base)["screen"]
