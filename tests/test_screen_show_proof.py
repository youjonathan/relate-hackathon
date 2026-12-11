"""Proof details sit behind a "Show proof" button on a change's "Based on" (docs/app-screens.md, "Show proof"). The screen runs
in node through tests/js/app_harness.cjs on made-up answers. The Research screen's own tests are test_screen_research_shelf.py."""

import re

from test_screen_change import V2, change2, run_screen, spec


def text(html):
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r" ([,.])", r"\1", t)


def test_a_change_page_shows_based_on_with_a_short_source_and_a_proof_button_that_does_not_open_the_note():
    based = [{"id": "note-1", "title": "One thing working beat a pile of features", "summary": "A judge said so.",
              "address": "https://example.com/talk?x=1", "read": "2026-12-05", "flags": []}]
    answer = dict(change2(), based_on=based)
    key = "based:note-1"
    sp = spec(answer=answer, extra={"/api/switches": {"research": True}})
    s = run_screen(sp)["screen"]
    sp["steps"] = [{"click": {"attrs": {"data-pf": key}, "tag": "BUTTON"}}]
    out = run_screen(sp)
    opened = out["screen"]
    assert "example.com, read on 2026-12-05" in text(s) and "Show proof" in s
    assert "https://example.com/talk?x=1" not in s and "note-1</span>" not in s
    assert "https://example.com/talk?x=1" in opened and "note-1" in text(opened)
    assert out["steps"][0]["hash"] == "#/change/" + V2
