"""The Event screen with the switch `demo_tests` on: a step's test result in the row of the item it shows, in one line
(`test.line`, text-escaped, never the output), and the state `broken (test failed)` with its own word and mark. With the
switch off (no `test` keys, no `tests` part) the screen is what it was before: the pinned hashes were made from the
screen's code before this change."""

import copy
import hashlib

from test_screen_event import ITEMS, answer, run, text

# re-pinned for the Clipboard words, then for the product-words wording of the Event screen ("Nothing in the plan answers it yet.", "no longer counts"): plain and many changed (the "Nothing in the plan answers it yet." and "no longer counts" lines), no event did not; the screen code is unchanged, only its text changed
SCREEN_HASHES = {"plain": "02876789d434627a", "many": "b79e5e6107de303c", "no event": "cc960e88889cfcab"}
MANY = [{"id": "s1", "title": "Paste from the keyboard row", "state": "worked"}, {"id": "s2", "title": "See the history", "state": "broken by a cut"},
        {"id": "s3", "title": "Pay", "state": "never run"}, {"id": "s4", "title": "Sync", "state": "run it again"}]


def result_of(result, line, **kw):
    return dict({"id": "testrun-1", "result": result, "at": "2026-11-28T11:20:00Z", "laptop": "kiri", "commit": "a" * 40, "short": "aaaaaaa",
                 "dirty": False, "seconds": 3.2, "exit_code": 0 if result == "passed" else 1, "output": "SECRET OUTPUT TEXT", "line": line}, **kw)


def with_steps(*steps):
    items = copy.deepcopy(ITEMS)
    items[0]["shown_by"] = list(steps)
    return answer(items=items, tests={"on": True, "line": "1 of 2 steps have a test result"})


def shown(*steps):
    return run(with_steps(*steps))["screen"]


def digest(html):
    return hashlib.sha256(html.encode()).hexdigest()[:16]


def test_with_the_switch_off_the_screen_is_what_it_was():
    assert digest(run(answer())["screen"]) == SCREEN_HASHES["plain"]
    items = copy.deepcopy(ITEMS)
    items[0]["shown_by"] = MANY
    assert digest(run(answer(items=items))["screen"]) == SCREEN_HASHES["many"]
    assert digest(run(answer(event_=None))["screen"]) == SCREEN_HASHES["no event"]


def test_a_passed_test_shows_its_line_and_never_its_output():
    html = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "worked", "test": result_of("passed", "Passed on kiri at 11:20, 3.2 seconds.")})
    assert "Passed on kiri at 11:20, 3.2 seconds." in text(html)
    assert "SECRET OUTPUT" not in html and "worked" in text(html)


def test_a_failed_test_has_its_own_word_and_a_square_mark_apart_from_a_cut():
    failed = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "broken (test failed)", "test": result_of("failed", "Failed on kiri at 11:20 (exit 1).")})
    t = text(failed)
    assert "A demo step, test failed" in t and "broken (test failed)" in t and "Failed on kiri at 11:20 (exit 1)." in t
    assert 'class="dot stop ev-sq"' in failed
    cut = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "broken by a cut"})
    assert "A demo step, broken by a cut" in text(cut) and "ev-sq" not in cut and "test failed" not in text(cut)


def test_a_timed_out_test_and_a_step_with_no_result():
    timed = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "broken (test failed)", "test": result_of("timed out", "Timed out on kiri at 11:20 after 60 seconds.", exit_code=None)})
    assert "Timed out on kiri at 11:20 after 60 seconds." in text(timed) and "test failed" in text(timed)
    none = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "never run", "test": None})
    assert text(none).count("Shown by") == 1 and "Paste from the keyboard row”, never run." in text(none)


def test_a_cut_step_that_also_has_a_failed_test_shows_the_cut_and_the_line():
    html = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "broken by a cut", "test": result_of("failed", "Failed on kiri at 11:20 (exit 1).")})
    t = text(html)
    assert "A demo step, broken by a cut" in t and "Failed on kiri at 11:20 (exit 1)." in t and "ev-sq" not in html


def test_the_line_is_text_not_markup():
    bad = '<img src=x onerror=alert(1)>'
    html = shown({"id": "s1", "title": "Paste from the keyboard row", "state": "broken (test failed)", "test": result_of("failed", bad + "\nsecond line")})
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "\n" not in html.split("Shown by")[1].split("</div>")[0]
