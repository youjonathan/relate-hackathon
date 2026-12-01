"""The Graph's links: the side panel's "Open change" and "Open helper", and the top bar's not-heard pill."""
import copy
import re
from urllib.parse import quote

from test_pageserver import run_app

ODD_VER = "version-a b/7?x&y"
ODD_HELPER = "h 2/#odd"


def odd_answers():
    """The default example, with a version id and a helper id that need escaping in a hash."""
    ver = {"id": ODD_VER, "sentence": "Volunteers sign up by text", "idea": "Shift Match", "signer": "maya",
           "at": "2026-11-28T12:00:00Z", "current": True, "replaces": []}
    paths = [
        {"helper": "h1", "name": "Priya helper", "answer": "stop", "lit": True, "heard_at": "2026-11-28T12:00:07Z",
         "path": {"items": [], "links": []}},
        {"helper": ODD_HELPER, "name": "Theo helper", "answer": None, "lit": False, "heard_at": None,
         "path": {"items": [{"kind": "Version", "id": ODD_VER}, {"kind": "Agent", "id": ODD_HELPER, "name": "Theo helper"}],
                  "links": []}}]
    helpers = [{"id": "h1", "name": "Priya helper", "tool": "codex", "person": "priya", "laptop": "priya-laptop", "works": []},
               {"id": ODD_HELPER, "name": "Theo helper", "tool": "claude-code", "person": "theo", "laptop": "theo-laptop",
                "works": []}]
    return {"/api/changes": {"changes": [ver]},
            "/api/graph?version=" + quote(ODD_VER, safe=""): {"version": ODD_VER, "items": [], "links": [], "parts": {}, "paths": paths},
            "/api/graph?version=" + ODD_VER: {"version": ODD_VER, "items": [], "links": [], "parts": {}, "paths": copy.deepcopy(paths)},
            "/api/helpers": {"helpers": helpers}}


def gos(html):
    return re.findall(r'data-go="([^"]*)"', html)


def test_the_change_panel_opens_the_drawn_change():
    out = run_app({"steps": [{"canvas": {"card": True}}]})
    panel = out["els"]["props"]
    assert gos(panel) == ["#/change/version-laptop-q7x2k9ab"]
    assert re.search(r'<span class="btn sm ghost"[^>]*data-go="#/change/[^"]*">Open change', panel)
    after = run_app({"steps": [{"canvas": {"card": True}}, {"click": "#/change/version-laptop-q7x2k9ab"}]})
    assert after["hash"] == "#/change/version-laptop-q7x2k9ab"


def test_the_late_helpers_panel_opens_that_helper_and_the_copy_button_stays_inert():
    out = run_app()
    panel = out["els"]["props"]
    assert gos(panel) == ["#/helpers/h2"]
    assert re.search(r'data-go="#/helpers/h2">Open helper', panel)
    assert re.search(r'<span class="btn sm inert">[^<]*(<svg.*?</svg>)?Copy a message for theo</span>', panel, re.S)
    after = run_app({"steps": [{"click": "#/helpers/h2"}]})
    assert after["hash"] == "#/helpers/h2"


def test_the_top_bar_pill_opens_the_drawn_change_and_new_change_opens_new():
    out = run_app()
    assert gos(out["tb"]) == ["#/change/version-laptop-q7x2k9ab", "#/new"]
    assert re.search(r'data-go="#/change/[^"]*"><span class="pill[^"]*attn', out["tb"])
    assert run_app({"steps": [{"click": "#/change/version-laptop-q7x2k9ab"}]})["hash"] == "#/change/version-laptop-q7x2k9ab"
    assert run_app({"steps": [{"click": "#/new"}]})["hash"] == "#/new"


def test_no_pill_and_no_link_when_nothing_is_late():
    out = run_app({"clock": 0, "answers": {"/api/changes": {"changes": []}}})
    assert gos(out["tb"]) == ["#/new"]


def test_ids_are_escaped_in_every_link():
    ans = odd_answers()
    ev = quote(ODD_VER, safe="")
    hv = quote(ODD_HELPER, safe="")
    out = run_app({"answers": ans, "steps": [{"canvas": {"card": True}}]})
    assert gos(out["tb"]) == ["#/change/" + ev, "#/new"], out["fetched"]
    assert gos(out["els"]["props"]) == ["#/change/" + ev]
    late = run_app({"answers": ans})
    assert gos(late["els"]["props"]) == ["#/helpers/" + hv]
    for link in gos(late["els"]["props"]) + gos(out["tb"]):
        assert " " not in link and "?" not in link and "&" not in link


def test_the_other_controls_still_carry_no_link():
    out = run_app({"steps": [{"canvas": {"card": True}}]})
    assert set(gos(out["screen"] + out["els"]["props"])) == {"#/change/version-laptop-q7x2k9ab"}   # only "Open change"
    assert out["screen"].count("inert") >= 5   # the filter chips, the zoom box and the rest keep the inert look
    late = run_app()
    assert set(gos(late["screen"] + late["els"]["props"])) == {"#/helpers/h2"}   # only "Open helper"
    assert 'class="btn sm inert">' in late["els"]["props"] and "Copy a message for theo" in late["els"]["props"]
    for word in ("Show me around", "Command menu"):
        assert re.search(r'class="foot inert"><span>' + word, late["sb"])
    assert re.search(r'class="searchbox inert"', late["tb"])
