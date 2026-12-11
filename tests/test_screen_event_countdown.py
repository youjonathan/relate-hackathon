"""The countdown on the Event screen's band (docs/event-screen.md), run in node through tests/js/app_harness.cjs. The harness
has a clock the steps set (`clock`) and runs the timeouts set for a given wait (`fire`), so the tick is tested in the app itself."""

import re
from pathlib import Path

import pytest

from test_screen_event import CLOCK, answer, run, spec
from test_pageserver import run_app

SCREEN = "screen-event.js"
TIMER = "document.getElementById('scr').querySelector('#ev-cd').textContent"


def with_seconds(seconds):
    return answer(clock=dict(CLOCK, seconds_left=seconds, passed=seconds < 0))


def timer_text(seconds):
    out = run_app(spec(with_seconds(seconds)) | {"steps": [{"eval": TIMER}]}, SCREEN)
    return out["steps"][0]["value"]


@pytest.mark.parametrize("seconds, words", [
    (108605, "30 hr 10 min 5 sec left"),
    (3605, "1 hr 0 min 5 sec left"),
    (605, "10 min 5 sec left"),
    (59, "59 sec left"),
    (5, "5 sec left"),
    (0, "0 sec left"),
    (-7385, "Deadline passed 2 hr 3 min 5 sec ago"),
    (-59, "Deadline passed 59 sec ago"),
])
def test_the_timer_says_the_time_left_or_gone_in_its_form(seconds, words):
    assert timer_text(seconds) == words


def test_the_timer_is_a_timer_that_screen_readers_do_not_announce():
    out = run(with_seconds(108605))
    assert len(re.findall(r'<div class="ev-cd" id="ev-cd" role="timer" aria-live="off"></div>', out["screen"])) == 1


@pytest.mark.parametrize("clock", [
    dict(CLOCK),   # no seconds_left at all
    dict(CLOCK, seconds_left=None, passed=None, line="Deadline soon (not a time I can read)."),
    dict(CLOCK, at=None, seconds_left=None, passed=None, line="No deadline is set."),
])
def test_with_no_deadline_there_is_no_timer(clock):
    out = run_app(spec(answer(clock=clock)) | {"steps": [{"clock": 5000}, {"fire": 1000}]}, SCREEN)
    assert "ev-cd" not in out["screen"] and "timer" not in out["screen"]
    timed = run_app(spec(with_seconds(3605)) | {"steps": [{"clock": 5000}, {"fire": 1000}]}, SCREEN)
    assert out["pending"].count(1000) < timed["pending"].count(1000)   # no tick is waiting


def test_the_text_counts_down_a_second_when_the_clock_does_and_counts_up_past_the_deadline():
    steps = [{"eval": TIMER}, {"clock": 1000}, {"fire": 1000}, {"eval": TIMER}, {"clock": 3000}, {"fire": 1000}, {"eval": TIMER}]
    out = run_app(spec(with_seconds(3605)) | {"steps": steps}, SCREEN)
    assert [s["value"] for s in out["steps"] if "value" in s] == ["1 hr 0 min 5 sec left", "1 hr 0 min 4 sec left", "1 hr 0 min 2 sec left"]
    steps = [{"clock": 1000}, {"fire": 1000}, {"eval": TIMER}, {"clock": 3000}, {"fire": 1000}, {"eval": TIMER}]
    out = run_app(spec(with_seconds(1)) | {"steps": steps}, SCREEN)
    assert [s["value"] for s in out["steps"] if "value" in s] == ["0 sec left", "Deadline passed 2 sec ago"]


def test_the_count_passes_the_deadline_by_one_second_not_zero():
    # time left rounds down, time past rounds up; each tick fires just after the moment the shown second changes
    steps = [{"eval": TIMER}, {"clock": 501}, {"fire": 500}, {"eval": TIMER}, {"clock": 1501}, {"fire": 999}, {"eval": TIMER},
             {"clock": 2501}, {"fire": 999}, {"eval": TIMER}]
    out = run_app(spec(with_seconds(1.5)) | {"steps": steps}, SCREEN)
    assert [s["value"] for s in out["steps"] if "value" in s] == [
        "1 sec left", "0 sec left", "Deadline passed 1 sec ago", "Deadline passed 2 sec ago"]


def test_a_tick_redraws_nothing_and_a_new_answer_near_the_count_does_not_make_it_jump():
    # the answers come every 3 s (fire 3000): the second says 96 s left at the moment the count is at 97
    steps = [{"clock": 3000}, {"fire": 1000}, {"eval": TIMER}, {"fire": 3000}, {"eval": TIMER}]
    out = run_app(spec([with_seconds(100), with_seconds(96)]) | {"steps": steps}, SCREEN)
    assert out["steps"][0]["screen"] == out["steps"][-1]["screen"]   # the screen's HTML never changed: only the timer's text did
    assert [s["value"] for s in out["steps"] if "value" in s] == ["1 min 37 sec left", "1 min 37 sec left"]


def test_a_new_answer_that_says_something_else_re_anchors_the_count():
    steps = [{"clock": 3000}, {"fire": 3000}, {"eval": TIMER}]
    out = run_app(spec([with_seconds(100), with_seconds(500)]) | {"steps": steps}, SCREEN)
    assert out["steps"][-1]["value"] == "8 min 20 sec left"


def test_leaving_the_screen_stops_the_timer():
    stub = "window.cleared = []; window.clearTimeout = function (h) { window.cleared.push(h); }; null"
    steps = [{"eval": stub}, {"hash": "#/graph"}, {"eval": "window.cleared.length"}, {"clock": 4000}, {"fire": 1000}]
    out = run_app(spec(with_seconds(3605)) | {"steps": steps}, SCREEN)
    assert out["steps"][2]["value"] == 1                       # the pending tick was cleared
    assert "ev-cd" not in out["steps"][-1]["screen"] and out["errors"] == []


def test_opening_the_editor_stops_the_timer_and_shows_no_timer():
    steps = [{"eval": stub} for stub in ["window.cleared = []; window.clearTimeout = function (h) { window.cleared.push(h); }; null"]]
    steps += [{"click": {"attrs": {"data-ev": "edit"}}}, {"eval": "window.cleared.length > 0"}]
    out = run_app(spec(with_seconds(3605)) | {"steps": steps}, SCREEN)
    assert out["steps"][-1]["value"] is True and "ev-cd" not in out["steps"][-1]["screen"]


def test_the_rest_of_the_read_view_is_the_same_with_or_without_the_timer():
    with_t = run(with_seconds(108605))["screen"]
    without = run(answer(clock=dict(CLOCK, seconds_left=None, passed=None)))["screen"]
    assert re.sub(r'<div class="ev-cd"[^>]*></div>', "", with_t) == without
    assert run(answer())["screen"] == without


def test_the_countdown_sits_at_the_bands_right_end_with_the_sky_on():
    css = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "screen-event.css").read_text()
    sky = re.search(r"\.sky-on \.ev-col:not\(:has\(\.ev-empty\)\)>\.ev-cd\{([^}]*)\}", css).group(1)
    assert "right:3.3%" in sky and "left:" not in sky and "left:22%" not in css
    assert re.search(r"max-width: 450px\)\{[^}]*>\.ev-cd\{right:12px\}", css)
    assert re.search(r"^\.ev-cd\{[^}]*text-align:right", css, re.M)
