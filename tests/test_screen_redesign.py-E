"""The research screens' layout (docs/app-screens.md): Product's grid on Research, New change, Notes and Event, the folds
("Evidence", "Source", "How we know") that keep proof behind a click, and the right columns. Run in node through
tests/js/app_harness.cjs on made-up answers."""

import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_event import answer as event_answer, spec as event_spec
from test_screen_change_research import BASED, page
from test_screen_judgment_cards import USE, CRE, FN, go, research
from test_screen_new import pk_app, NONE
from test_screen_research import NOTE
import test_screen_scorecard as sc

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def fold(key):
    return {"click": {"attrs": {"data-fold": key}}}


# ---- Research ----

def test_research_is_a_main_column_and_a_right_column_with_no_centred_box():
    s = go(research([USE, CRE, FN], notes=[NOTE], crew={"can_start": True, "defaults": {}, "jobs": []}))["screen"]
    assert s.index('<div class="rs-main"') < s.index('<aside class="rs-side"')
    assert "rs-col" not in s and "rs-name" not in s
    main, side = s.split('<aside class="rs-side"')
    assert "Your turn 2 questions wait for the team" in text(main) and "Research notes" in text(main)
    assert "How we would score now" in text(side) and "Research and challenge this idea" in text(side) and "Research notes" not in text(side)


def test_a_cards_evidence_folds_under_evidence_and_opens_on_a_press_and_stays_open_across_a_redraw():
    s = go(research([USE]))["screen"]
    assert '<details class="fold"><summary data-fold="evd:l-use">Evidence: For 1 · Against 1 · About 1 · Rival entries 1</summary>' in s
    out = go(research([USE]), [fold("evd:l-use"), {"tick": True}])
    assert '<details class="fold" open><summary data-fold="evd:l-use">' in out["steps"][0]["screen"]
    assert '<details class="fold" open><summary data-fold="evd:l-use">' in out["screen"]
    out = go(research([USE]), [fold("evd:l-use"), fold("evd:l-use")])
    assert '<details class="fold"><summary data-fold="evd:l-use">' in out["screen"]


def test_each_scoring_line_has_a_status_and_how_we_know_folded():
    s = sc.run(sc.ans())["screen"]
    assert '<summary data-fold="know:l-fn">How we know</summary>' in s
    fn = sc.block(s, "Functionality")
    assert "15 of 20" in text(fn.split("<details")[0]) and "Found: The demo runs end to end." in text(fn)
    assert "Your answer" in text(sc.block(s, "Usefulness").split("<details")[0])
    assert "✓ Yes" in text(sc.block(s, "Creativity").split("<details")[0])
    assert "<details" not in sc.block(s, "Usefulness").split("rs-need")[0]   # the status line holds no proof


def test_a_note_is_a_row_with_its_source_folded_and_the_proof_still_behind_show_proof():
    out = go(research([USE], notes=[NOTE]))["screen"]
    assert '<summary data-fold="src:note-1">Source</summary>' in out
    row = out.split('data-note="note-1"')[1]
    assert row.index("One thing working beat a pile of features") < row.index("Source") < row.index("Show proof") < row.index("Supports")
    assert "example.com" in row and "Added by" in row


# ---- a change citing a note ----

def test_a_cited_notes_source_and_read_on_lines_fold_under_source():
    s = page(based_on=BASED)
    note, rest = s.split('<summary data-fold="based-src:note-1">Source</summary>')
    assert "example.com, read on 2026-12-05" not in text(note) and "example.com, read on 2026-12-05" in text(rest.split("</details>")[0])
    assert "Show proof" in rest.split("</details>")[0] and "One thing working beat a pile of features" in text(note)


# ---- Event ----

def test_the_events_rule_sources_and_small_print_are_in_the_right_column():
    s = run_app(event_spec(), "screen-event.js")["screen"]
    main, side = s.split('<aside class="ev-side">')
    t_side, t_main = text(side), text(main)
    assert "Where the rules came from" in t_side and "About this event" in t_side and "Made by Jonathan" in t_side and "The page says" in t_side
    assert "Where the rules came from" not in t_main and "Made by" not in t_main and "Scoring lines" in t_main


# ---- New change ----

def test_new_change_fills_the_main_column_and_puts_the_passkey_prompt_then_based_on_in_the_right_column():
    s = pk_app([NONE])["screen"]
    assert 'class="np-r nw-r nw-main"' in s and '<aside class="nw-side">' in s
    side = s.split('<aside class="nw-side">')[1]
    assert "Make a passkey for this laptop" in text(side)
    assert "Make a passkey for this laptop" not in text(s.split('<aside class="nw-side">')[0])


def test_notes_start_49px_in_and_run_760px_wide_and_the_assistant_is_the_340px_column():
    css = (APP / "screen-notes.css").read_text(encoding="utf-8")
    assert "padding-left:49px" in css and ".nt-col{width:760px" in css and ".split>.asst{width:340px" in css


def test_the_screens_css_has_no_font_family_no_798_cap_and_no_centred_column():
    for name in ("research", "new", "notes", "event", "change"):
        css = (APP / ("screen-%s.css" % name)).read_text(encoding="utf-8")
        assert not re.search(r"font-family:(?![^;}]*monospace)", css) and not re.search(r"font:[^;}]*(Atkinson|system-ui)", css), name   # only the code wells name a (monospace) face
    assert "798px" not in (APP / "screen-new.css").read_text(encoding="utf-8")
    assert "rs-col" not in (APP / "screen-research.css").read_text(encoding="utf-8")
