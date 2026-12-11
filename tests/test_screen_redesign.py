"""The research screens' layout (docs/app-screens.md): Product's grid on New change, Notes and Event, the folds
("Source" on a change's "Based on") that keep proof behind a click, and the right columns. Run in node through
tests/js/app_harness.cjs on made-up answers. The Research screen's own tests are test_screen_research_shelf.py."""

import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_event import answer as event_answer, spec as event_spec
from test_screen_change_research import BASED, page
from test_screen_new import pk_app, NONE

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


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
