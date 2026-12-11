"""The product drawn screen (src/gatekeeper/app/screen-product-drawn.js, docs/product-drawing.md), behind the `product_drawn` switch.
With the switch off Product draws exactly what it drew; with it on, both halves are tested in node against a made-up page
(tests/js/product_drawn.test.cjs): the text and the drawing from a fed answer, the amber "No one yet" row, a row and its region lighting
each other, the plan change, a picture with its boxes, no scoring points, and a hostile title staying text."""

import json
import pathlib
import shutil
import subprocess

import pytest

from test_pageserver import run_app
from test_screen_product import SCREEN
from test_screen_product_lead import FIXTURE, scenario

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "product_drawn.test.cjs"
DRAWN = "screen-product-drawn.js"


def draw(name, switches):
    a = dict(scenario(name))
    if switches is not None:
        a["/api/switches"] = switches
    return run_app({"defaults": False, "answers": a, "hash": "#/product"}, SCREEN, DRAWN)


def test_with_the_switch_off_product_is_unchanged_and_never_asks_for_a_drawing():
    fixture = json.loads(FIXTURE.read_text())
    for name, was in fixture.items():
        for switches in (None, {"product_drawn": False}):
            out = draw(name, switches)
            assert out["screen"] == was["screen"], (name, switches)
            assert not any(p.startswith("/api/product/drawing") for p in out["fetched"]), name
            assert "pd-" not in out["screen"]


def test_with_the_switch_off_the_requirements_address_is_the_ordinary_product_with_no_part_selected():
    for name in ("after", "first"):
        a = dict(scenario(name))
        a["/api/switches"] = {"product_drawn": False}
        plain = run_app({"defaults": False, "answers": a, "hash": "#/product"}, SCREEN, DRAWN)
        req = run_app({"defaults": False, "answers": a, "hash": "#/product/requirements"}, SCREEN, DRAWN)
        assert req["screen"] == plain["screen"], name
        assert "pd-" not in req["screen"]


def test_the_screen_registers_and_answers_false_when_it_cannot_draw():
    out = run_app({"defaults": False, "answers": {"/api/switches": {"product_drawn": True}, **scenario("none")}, "hash": "#/product",
                   "steps": [{"eval": "App.productDrawn.draw({}, {ver: null, params: []})"}]}, SCREEN, DRAWN)
    assert out["values"] == [False]
    assert "No changes yet" in out["screen"], "no version yet: Product draws its empty state"


def test_product_drawn_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the product drawn screen tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_handed_to_is_found_inside_an_actions_group_of_the_folded_feed():
    from gatekeeper import talkacts, talkchat
    said = talkchat.handed_messages([{"part": "choice-jonathan-keyboardrow", "title": "Keyboard row", "laptop": "emma", "helper": "emma-claude",
                                      "at": "2026-11-28T12:00:00Z", "by": "jonathan", "brief": "", "handout": "h1"}])[0]
    public = {k: v for k, v in said.items() if not k.startswith("_")}   # what /api/talk sends
    folded = talkacts.fold([{**public, "act": talkacts.make("handout", public["text"])}])
    assert folded[0]["kind"] == "acts"
    dock = "App.talkDock={state:function(){return {feed:" + json.dumps({"team": {"messages": folded}}) + "};}};"
    a = dict(scenario("after"))
    a["/api/switches"] = {"product_drawn": True}
    out = run_app({"defaults": False, "answers": a, "hash": "#/product", "steps": [{"eval": dock}, {"hash": "#/product/choice-jonathan-keyboardrow"}]},
                  SCREEN, DRAWN)
    assert "Handed to emma-claude" in out["steps"][1]["screen"]
