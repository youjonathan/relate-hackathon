"""The Event screen's scorecard (docs/event-screen.md): the points large at the left of each scoring line with what answers
it in plain words, the contest's own words behind a fold, each required item one line with a short status, the small print
in the right column, and the greyed Confirm button marked as switched off. Run in node on made-up answers."""

import re

from pathlib import Path

from test_pageserver import run_app
from test_screen_event import ITEMS, LINES, answer, run, spec, text

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"
FOLD = {"click": {"attrs": {"data-fold": "evw:line-1"}}}


def test_each_scoring_line_has_its_points_large_at_the_left_and_what_answers_it_in_words():
    s = run()["screen"]
    assert s.count('class="ev-big"') == 2 and ">20</span>" in s and ">10</span>" in s
    t = text(s)
    assert "Scoring lines out of 30 points" in t and "Background saver answers it." in t and "Nothing in the plan answers it yet." in t
    assert 'class="tag ev-pts"' not in s


def test_two_answering_parts_are_named_in_one_plain_sentence():
    lines = [dict(LINES[0], answered_by=[{"id": "a", "title": "Pins"}, {"id": "b", "title": "Keyboard row"}])]
    assert "Pins and Keyboard row answer it." in text(run(answer(lines=lines))["screen"])


def test_the_contests_words_open_with_the_shared_fold_and_stay_open_after_a_redraw():
    out = run(steps=[FOLD])
    first, after = out["screen"], out["steps"][0]["screen"]
    assert first.count('<details class="fold">') >= 2 and 'data-fold="evw:line-1"' in first
    assert re.search(r'<details class="fold" open><summary data-fold="evw:line-1">', after)
    assert "The contest’s words" in text(first)


def test_each_required_item_is_one_line_with_a_short_status():
    s = run()["screen"]
    t = text(s)
    assert "A short video. A demo step, worked" in t and "A link to the repository. Not shown yet" in t
    assert 'class="ev-st ev-none"' in s and "Nothing in the record shows it yet." not in t


def test_the_sources_the_small_print_and_what_this_cannot_see_are_in_the_right_column():
    s = run()["screen"]
    main, side = s.split('<aside class="ev-side">')
    assert "What this cannot see" in text(side) and "What this cannot see" not in text(main)
    assert "2026-12-12T02:00:00Z): 326.5" not in text(main) and "326.5 hours left" in text(main)


def test_with_the_research_switch_off_nothing_points_to_research():
    s = run(extra={"/api/switches": {"research": False}})["screen"]
    assert "Research" not in text(s) and "ev-ptr" not in s and "Before the write-up" not in s


def test_a_greyed_button_says_it_is_switched_off_to_screen_readers():
    js = (APP / "app.js").read_text(encoding="utf-8")
    assert js.count("aria-disabled=\"true\"' : ''") >= 2
    ev = (APP / "screen-event.js").read_text(encoding="utf-8")
    assert "aria-disabled" in ev
    out = run_app(spec(steps=[{"click": {"attrs": {"data-ev": "start-edit"}}}, {"click": {"attrs": {"data-ev": "ln-add"}}}]), "screen-event.js")
    edit = out["steps"][1]["screen"]   # a first line has nothing above it: its "Move up" is greyed
    greyed = re.findall(r'<span class="btn[^>]*\boff\b[^>]*>', edit)
    assert len(greyed) == 2 and all('aria-disabled="true"' in g for g in greyed)
