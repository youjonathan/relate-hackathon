"""The Graph's links: the side panel's "Open change" and "Open helper", and the top bar's not-heard pill."""
import copy
import re
from urllib.parse import quote

from test_pageserver import run_app

ODD_VER = "version-a b/7?x&y"
ODD_HELPER = "h 2/#odd"


def odd_answers():
    """The default example, with a version id and a helper id that need escaping in a hash."""
    ver = {"id": ODD_VER, "sentence": "You paste copies from the keyboard", "idea": "Clipboard", "signer": "jonathan",
           "at": "2026-11-28T12:00:00Z", "current": True, "replaces": []}
    paths = [
        {"helper": "h1", "name": "Emma helper", "answer": "stop", "lit": True, "heard_at": "2026-11-28T12:00:07Z",
         "path": {"items": [], "links": []}},
        {"helper": ODD_HELPER, "name": "Matthew helper", "answer": None, "lit": False, "heard_at": None,
         "path": {"items": [{"kind": "Version", "id": ODD_VER}, {"kind": "Agent", "id": ODD_HELPER, "name": "Matthew helper"}],
                  "links": []}}]
    helpers = [{"id": "h1", "name": "Emma helper", "tool": "codex", "person": "emma", "laptop": "emma-laptop", "works": []},
               {"id": ODD_HELPER, "name": "Matthew helper", "tool": "claude-code", "person": "matthew", "laptop": "matthew-laptop",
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


LINE = "Jonathan made a change at 11:02: \u201cYou paste earlier copies from the keyboard, not from an app.\u201d"
SORTING = {"/api/changes/version-laptop-q7x2k9ab": {"found": True, "opening": {"h2": LINE, "h1": None}}}


def test_the_late_helpers_panel_opens_that_helper_and_has_no_key_label():
    out = run_app()
    panel = out["els"]["props"]
    assert gos(panel) == ["#/helpers/h2"]
    assert re.search(r'data-go="#/helpers/h2">Open helper</span>', panel)
    assert "<kbd" not in panel and "\u21b5" not in panel
    after = run_app({"steps": [{"click": "#/helpers/h2"}]})
    assert after["hash"] == "#/helpers/h2"
    ch = run_app({"steps": [{"canvas": {"card": True}}]})["els"]["props"]
    assert "<kbd" not in ch and re.search(r'data-go="#/change/[^"]*">Open change</span>', ch)


def test_the_copy_button_copies_the_line_the_helper_will_hear():
    out = run_app({"answers": SORTING})
    panel = out["els"]["props"]
    m = re.search(r'<button type="button" class="btn sm" data-copy="([^"]*)">(<svg.*?</svg>)?<span class="cp-l" data-label="([^"]*)">', panel, re.S)
    assert m, panel
    assert m.group(1) == LINE
    assert m.group(3) == "Copy a message for matthew"
    assert "inert" not in panel
    # the press itself (copy, then Copied for 2 s) is the frame's, tested in tests/js/frame_copy.test.cjs


def test_without_the_line_there_is_no_copy_button_that_would_do_nothing():
    panel = run_app()["els"]["props"]   # the sorting is not answered: the line is not known
    assert "data-copy" not in panel and "Copy a message" not in panel and "inert" not in panel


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


def test_the_graph_draws_no_control_that_does_nothing():
    out = run_app({"steps": [{"canvas": {"card": True}}]})
    assert set(gos(out["screen"] + out["els"]["props"])) == {"#/change/version-laptop-q7x2k9ab"}   # only "Open change"
    for word in ("gtools", "gzoom", "chip", "Finished tasks", "Fit", "100%", "inert"):
        assert word not in out["screen"] + out["els"]["props"], word
    assert "glegend" in out["screen"]   # the legend stays: it is a key, not a control
    late = run_app()
    assert set(gos(late["screen"] + late["els"]["props"])) == {"#/helpers/h2"}   # only "Open helper"
    for word in ("Show me around", "Command menu"):
        assert word not in late["sb"]   # the frame draws no control that does nothing
    assert "searchbox" not in late["tb"]


def test_the_panels_buttons_are_the_apps_buttons():
    panel = run_app({"answers": SORTING})["els"]["props"]
    for tag in re.findall(r'<(?:span|button)[^>]*class="(btn[^"]*)"', panel):
        assert tag.startswith("btn sm"), tag   # one height, from look.css
