"""The live frame on the Product screen (src/gatekeeper/app/product-live.js, docs/product-live-screen.md), behind the `product_live` switch.
It is tested in node against a made-up page, a made-up xterm Terminal and a made-up WebSocket (tests/js/product_live.test.cjs): the
iframe's attributes and scaling, the terminal's prompt and keys, each state's line and buttons, the part overlay, the heartbeat and
leaving the screen. With the switch off the Product screen is the one slice 1 draws and no live address is asked."""

import json
import pathlib
import shutil
import subprocess

import pytest

from test_pageserver import run_app
from test_screen_product import SCREEN
from test_screen_product_lead import scenario

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "product_live.test.cjs"
DRAWN = "screen-product-drawn.js"
LIVE = "product-live.js"


def draw(switches):
    a = dict(scenario("after"))
    a["/api/switches"] = switches
    return run_app({"defaults": False, "answers": a, "hash": "#/product"}, SCREEN, "product-kit.js", DRAWN, LIVE)


def test_with_the_switch_off_the_live_script_asks_for_nothing():
    for switches in ({"product_drawn": True}, {"product_drawn": True, "product_live": False}, {"product_drawn": False, "product_live": True}):
        out = draw(switches)
        assert not any(p.startswith("/api/product/live") for p in out["fetched"]), switches
        assert "pl-" not in out["screen"]


def test_with_both_switches_on_the_screen_asks_for_the_live_answer_of_its_version():
    out = draw({"product_drawn": True, "product_live": True})
    asked = [p for p in out["fetched"] if p.startswith("/api/product/live")]
    assert asked and asked[0].startswith("/api/product/live?version="), out["fetched"]


def test_product_live_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the product live screen tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
