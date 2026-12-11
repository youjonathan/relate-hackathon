"""The count of open pins on each part's label in the Graph (src/gatekeeper/app/screen-graph.js, bloom.js, the switch `pins`): the
screen hands Bloom the `counts` of `GET /api/pins` only while the switch is on and asks the server for them nowhere else
(the judges' page never has the switch); Bloom's own label tag is tested in node (tests/js/bloom_pins.test.cjs, run here)."""
import shutil
import subprocess

import pytest

from test_pageserver import ROOT, run_app

TEST = ROOT / "tests" / "js" / "bloom_pins.test.cjs"
PINS = {"switched_on": True, "can_record": True, "why": "", "pictures": [], "pins": [], "counts": {"choice-laptop-history": 2},
        "parts": [], "helpers": [], "people": []}


def graph(on=True, pins=PINS, switches=True, steps=()):
    answers = {"/api/pins": pins}
    if switches:
        answers["/api/switches"] = {"pins": on}
    return run_app({"answers": answers, "steps": list(steps)})


def test_with_the_switch_off_bloom_is_given_what_it_was_given_and_nothing_is_asked():
    off, plain = graph(on=False), graph(switches=False)
    assert off["renders"] == plain["renders"] and off["fetched"] == plain["fetched"]
    assert "/api/pins" not in off["fetched"]
    assert all("pins" not in (r or {}) for r in off["renders"])


def test_with_the_switch_on_bloom_is_given_the_counts_and_nothing_else_changes():
    on, plain = graph(), graph(switches=False)
    assert "/api/pins" in on["fetched"]
    last = on["renders"][-1]
    assert last["pins"] == {"choice-laptop-history": 2}
    assert {k: v for k, v in last.items() if k != "pins"} == plain["renders"][-1]
    assert on["els"]["props"] == plain["els"]["props"]


def test_the_pins_are_read_again_every_ten_seconds_and_only_then():
    out = graph(steps=[{"fire": 10000}, {"fire": 10000}])
    assert out["fetched"].count("/api/pins") >= 2


def test_a_read_that_fails_or_has_no_counts_gives_bloom_none():
    assert all("pins" not in (r or {}) for r in graph(pins={"$fail": True})["renders"])
    assert all("pins" not in (r or {}) for r in graph(pins={"switched_on": True})["renders"])


def test_an_empty_count_is_still_handed_over_so_the_tags_clear():
    out = graph(pins={**PINS, "counts": {}})
    assert out["renders"][-1]["pins"] == {}


def test_bloom_draws_the_count_tag_without_making_the_labels_overlap_worse():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom layout tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=900)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
