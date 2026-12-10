"""The page for one change: its "Based on" and "Linked by helpers" sections (answers shaped like GET /api/changes/<id>)."""
import re

from test_screen_change import V2, change2, run_screen, spec, text

BASED = [{"id": "note-1", "title": "One thing working beat a pile of features", "summary": "A judge said so.",
          "address": "https://example.com/talk?x=1", "read": "2026-12-05",
          "flags": [{"kind": "part-dropped", "words": "Account sign-in was dropped."}]}]
LINKED = [{"id": "note-2", "title": "Rival entry", "added_by": "matthew-claude", "stance": "contradicts"}]


def page(**extra):
    answer = dict(change2(), **extra)
    return run_screen(spec(answer=answer, extra={"/api/switches": {"research": True}}))["screen"]


def test_based_on_lists_the_notes_with_links_host_and_flags():
    s = page(based_on=BASED)
    t = text(s)
    assert "Based on" in t and "One thing working beat a pile of features" in t and "A judge said so." in t
    assert "example.com, read on 2026-12-05" in t and "example.com/talk" not in t
    assert 'data-go="#/research/note-1"' in s
    assert 'class="ch-nf"' in s and "Account sign-in was dropped." in t


def test_linked_by_helpers_is_apart_and_shows_the_stance():
    s = page(based_on=BASED, linked_by_helpers=LINKED)
    t = text(s)
    assert t.index("Based on") < t.index("Linked by helpers")
    assert "Rival entry" in t and "matthew-claude" in t and "contradicts" in t
    assert 'data-go="#/research/note-2"' in s
    assert "Linked by helpers" in s.split('class="ch-linked"')[1][:200]


def test_no_sections_when_the_lists_are_empty_or_missing():
    for extra in ({}, {"based_on": [], "linked_by_helpers": []}, {"based_on": None, "linked_by_helpers": None}):
        s = page(**extra)
        assert "Based on" not in s and "Linked by helpers" not in s, extra


def test_a_note_title_is_escaped():
    bad = [dict(BASED[0], title="<img src=x onerror=alert(1)>", address="javascript:alert(1)")]
    s = page(based_on=bad, linked_by_helpers=[dict(LINKED[0], title="<b>x</b>")])
    assert "<img" not in s and "<b>x" not in s and "&lt;img" in s


def test_a_flag_time_is_the_local_time_of_day_and_never_the_raw_time():
    flags = [{"kind": "part-dropped", "words": "Account sign-in, which this note supports, was dropped by jonathan.",
              "at": "2026-12-05T11:02:00Z"},
             {"kind": "part-dropped", "words": "Background saver was dropped at 2026-12-05T09:30:00Z."}]
    t = text(page(based_on=[dict(BASED[0], flags=flags)]))
    assert "was dropped by jonathan at 11:02." in t and "Background saver was dropped at 09:30." in t
    assert not re.search(r"\d{4}-\d\d-\d\dT\d\d:\d\d", t)




def page_with(on, **extra):
    spec_ = spec(answer=dict(change2(), **extra), extra={"/api/switches": {"research": on}})
    return run_screen(spec_)["screen"]


def test_linked_by_helpers_shows_only_with_the_research_switch_on():
    on = page_with(True, based_on=BASED, linked_by_helpers=LINKED)
    assert "Linked by helpers" in on and "Rival entry" in on and "Based on" in on
    for off in (False, None):
        s = page_with(off, based_on=BASED, linked_by_helpers=LINKED)
        assert "Linked by helpers" not in s and "Rival entry" not in s and "ch-linked" not in s
        assert "Based on" in text(s) and "One thing working beat a pile of features" in text(s)   # a signed fact always shows
