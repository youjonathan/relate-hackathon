"""The Research screen's frame (#/research): the side bar row, the switch, the route and the top bar, run in node through
tests/js/app_harness.cjs. What the screen shows is in test_screen_research_shelf.py."""

import json
import re
from pathlib import Path

from test_pageserver import run_app

SCREEN = "screen-research.js"
SHELF = json.loads((Path(__file__).parent / "fixtures" / "research-shelf.json").read_text(encoding="utf-8"))
ANS = {"shelf": SHELF}


def run(ans=ANS, hash_="#/research", steps=()):
    return run_app({"hash": hash_, "answers": {"/api/research": ans, "/api/switches": {"research": True}}, "steps": list(steps)}, SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def test_side_bar_order_and_lit_row():
    out = run()
    sb = out["sb"]
    assert re.findall(r'data-go="#/(\w+)"', sb) == ["event", "product", "demo", "notes", "research", "helpers", "graph"]
    assert 'class="ni act" data-go="#/research"' in sb
    assert "/api/research" in out["fetched"]


def test_switched_off_there_is_no_row_but_the_address_still_opens_the_screen():
    for switches in ({"research": False}, {}, {"$fail": True}):   # off, not named, and a failed request
        out = run_app({"hash": "#/research", "answers": {"/api/research": ANS, "/api/switches": switches}}, SCREEN)
        assert 'data-go="#/research"' not in out["sb"]
        assert re.findall(r'data-go="#/(\w+)"', out["sb"]) == ["event", "product", "demo", "notes", "helpers", "graph"]
        assert "Clipboard: what the research found" in out["screen"], switches


def test_the_top_bar_is_the_crumb_research():
    assert "<span>Research</span>" in run()["tb"]
