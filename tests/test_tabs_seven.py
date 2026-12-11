"""The switch `tabs_seven` in the app frame (app.js): the seven side bar rows, the gear, the addresses that moved and the route's
section. Runs in node (tests/js/app_harness.cjs) with stand-in screens that note which one was shown."""

import json
import re
from pathlib import Path

import pytest

from test_pageserver import run_app

STUBS = """
['product', 'event', 'helpers', 'pins', 'research', 'settings', 'rights', 'notes', 'demo', 'agents', 'work', 'talk'].forEach(function (n) {
  var nav = {pins: 'pins', settings: 'settings', rights: 'rights', agents: 'agents', work: 'work'}[n] || n;
  App.screen(n, { built: true, nav: nav, topbar: function () { return ''; }, mount: function () {},
    draw: function (el, ctx) { window.shown = { name: n, section: ctx.section, params: ctx.params }; } });
});
"""
ON = {"talk": True, "pins": True, "research": True, "overnight": True, "work_list": True, "team_calls": True, "tabs_seven": True}
OFF = dict(ON, tabs_seven=False)


@pytest.fixture
def stubs(tmp_path):
    f = tmp_path / "stubs.js"
    f.write_text(STUBS, encoding="utf-8")
    return f


def shown(stubs, switches, hash_, person=None):
    spec = {"hash": "#/graph", "person": person, "answers": {"/api/switches": switches},
            "steps": [{"hash": hash_}, {"eval": "JSON.stringify({shown: window.shown, section: App.routeSection()})"}]}
    out = run_app(spec, stubs)
    return json.loads(out["values"][-1]), out["steps"][-1]["sb"]


def rows(sb):
    return re.findall(r'<div class="ni(?: act)?" data-go="#/(\w+)">', sb)


def test_switch_on_draws_seven_rows_and_the_gear(stubs):
    _, sb = shown(stubs, ON, "#/product", person="jonathan")
    assert rows(sb) == ["talk", "event", "product", "design", "research", "agents", "graph"]
    assert "Sky behind" not in sb and 'class="sky' not in sb
    me = re.search(r'<div class="me">.*?</div>', sb).group(0)
    assert 'data-go="#/settings"' in me and 'aria-label="Settings"' in me and me.index("you") < me.index("gear")
    assert "Design" in sb and "Comments" not in sb and "Pins" not in sb and "Agents" in sb and "AI helpers" not in sb


def test_gear_alone_without_a_person_and_active_on_settings(stubs):
    _, sb = shown(stubs, ON, "#/settings")
    assert re.search(r'<div class="me"><button type="button" class="gear act" data-go="#/settings"', sb)


def test_design_and_agents_rows_are_active_on_their_screens(stubs):
    for hash_ in ("#/design", "#/comments", "#/pins"):
        _, sb = shown(stubs, ON, hash_)
        assert re.search(r'class="ni act" data-go="#/design"', sb)
    _, sb = shown(stubs, ON, "#/agents")
    assert re.search(r'class="ni act" data-go="#/agents"', sb)


def test_switch_on_rows_follow_the_other_switches(stubs):
    _, sb = shown(stubs, dict(ON, talk=False, pins=False, research=False), "#/product")
    assert rows(sb) == ["event", "product", "agents", "graph"]


def test_switch_off_side_bar_is_the_old_one(stubs):
    _, sb = shown(stubs, OFF, "#/product", person="jonathan")
    assert rows(sb) == ["talk", "event", "product", "demo", "pins", "notes", "research", "helpers", "agents", "work", "rights", "graph"]
    assert "gear" not in sb and 'aria-label="Settings"' not in sb
    assert "Pins" in sb and "AI helpers" in sb


@pytest.mark.parametrize("hash_,name,section", [
    ("#/design", "pins", None), ("#/comments", "pins", None), ("#/pins", "pins", None), ("#/demo", "event", "demo"), ("#/notes", "product", None),
    ("#/rights", "settings", "rights"), ("#/settings", "settings", None), ("#/agents", "helpers", None),
    ("#/agents/", "helpers", None), ("#/agents/run1", "helpers", None), ("#/work", "helpers", None), ("#/helpers", "helpers", None),
    ("#/agents/run1/x", "agents", None), ("#/event", "event", None),
])
def test_addresses_with_the_switch_on(stubs, hash_, name, section):
    got, _ = shown(stubs, ON, hash_)
    assert got["shown"]["name"] == name and got["shown"]["section"] == section and got["section"] == section


def test_addresses_with_the_switch_on_ignore_the_other_switches_for_agents_and_work(stubs):
    got, _ = shown(stubs, dict(ON, overnight=False, work_list=False), "#/work")
    assert got["shown"]["name"] == "helpers"
    got, _ = shown(stubs, dict(ON, overnight=False), "#/agents")
    assert got["shown"]["name"] == "helpers"


def test_design_needs_the_pins_switch_and_settings_needs_its_screen(stubs, tmp_path):
    for hash_ in ("#/design", "#/comments"):
        got, _ = shown(stubs, dict(ON, pins=False), hash_)
        assert got["shown"]["name"] == "product"   # the default route
    only = tmp_path / "only.js"
    only.write_text("App.screen('product', {built: true, nav: 'product', draw: function (el, ctx) { window.shown = {name: 'product', section: ctx.section}; }});", encoding="utf-8")
    spec = {"hash": "#/settings", "answers": {"/api/switches": ON}, "steps": [{"eval": "JSON.stringify(window.shown)"}]}
    assert '"product"' in run_app(spec, only)["values"][-1]


@pytest.mark.parametrize("hash_,name,section", [
    ("#/design", "product", None), ("#/comments", "product", None), ("#/settings", "product", None), ("#/demo", "demo", None), ("#/notes", "notes", None),
    ("#/rights", "rights", None), ("#/agents", "agents", None), ("#/work", "work", None), ("#/pins", "pins", None),
    ("#/helpers", "helpers", None),
])
def test_addresses_with_the_switch_off_are_as_before(stubs, hash_, name, section):
    got, _ = shown(stubs, OFF, hash_)
    assert got["shown"]["name"] == name and got["section"] is None


def test_switch_off_side_bar_is_byte_for_byte_main_apps(stubs):
    """The fixture is the side bar main's app.js (f5c16e7d) draws for this same spec with the same stand-in screens."""
    _, sb = shown(stubs, OFF, "#/product", person="jonathan")
    fixture = Path(__file__).parent / "fixtures" / "side_bar_main_switch_off.html"
    assert sb == fixture.read_text(encoding="utf-8")


def test_switch_off_side_bar_with_orchestrator_decides_on_is_main_apps(stubs):
    """Main's app.js (f5c16e7d) with `orchestrator_decides` on has no Agents and Work list rows; so does ours with `tabs_seven` off."""
    _, sb = shown(stubs, dict(OFF, orchestrator_decides=True), "#/product", person="jonathan")
    assert rows(sb) == ["talk", "event", "product", "demo", "pins", "notes", "research", "helpers", "rights", "graph"]
    assert sb == (Path(__file__).parent / "fixtures" / "side_bar_main_switch_off_orchestrator_decides.html").read_text(encoding="utf-8")


def test_addresses_with_the_switch_on_and_orchestrator_decides_on_or_off(stubs):
    for od in (True, False):
        for hash_, name in (("#/agents", "helpers"), ("#/work", "helpers"), ("#/agents/run1", "helpers"), ("#/agents/run1/2", "agents")):
            got, sb = shown(stubs, dict(ON, orchestrator_decides=od), hash_)
            assert got["shown"]["name"] == name and got["section"] is None and got["shown"]["section"] is None
        assert rows(sb) == ["talk", "event", "product", "design", "research", "agents", "graph"]


def test_the_off_fixture_turns_only_tabs_seven_off_and_the_app_draws_main(stubs, tabs_seven_off):
    from gatekeeper import pageserver
    sw = pageserver.switches()
    assert sw["tabs_seven"] is False
    assert all(v is True for k, v in sw.items() if k in ON and k != "tabs_seven")   # every other switch the side bar reads is as shipped
    _, sb = shown(stubs, {k: sw[k] for k in OFF}, "#/product", person="jonathan")
    assert sb == (Path(__file__).parent / "fixtures" / "side_bar_main_switch_off.html").read_text(encoding="utf-8")
    for hash_, name in (("#/settings", "product"), ("#/design", "product"), ("#/comments", "product")):
        got, _ = shown(stubs, sw, hash_)
        assert got["shown"]["name"] == name and got["section"] is None   # unknown: the default route


def test_design_opens_its_own_screen_when_pins_and_pins_options_are_on(stubs, tmp_path):
    withdesign = tmp_path / "withdesign.js"
    withdesign.write_text(STUBS + "\nApp.screen('design', { built: true, nav: 'design', topbar: function () { return ''; }, mount: function () {},"
                          " draw: function (el, ctx) { window.shown = { name: 'design', section: ctx.section, params: ctx.params }; } });\n", encoding="utf-8")
    both = dict(ON, pins_options=True)
    got, sb = shown(withdesign, both, "#/design")
    assert got["shown"]["name"] == "design"   # the Design screen, not Pins
    assert re.search(r'class="ni act" data-go="#/design"', sb)
    got, sb = shown(withdesign, both, "#/comments")
    assert got["shown"]["name"] == "pins"   # Comments stay on Pins
    got, _ = shown(withdesign, dict(ON, pins_options=False), "#/design")
    assert got["shown"]["name"] == "pins"
    got, _ = shown(withdesign, dict(OFF, pins_options=True), "#/design")   # tabs_seven off: the address still opens the Design screen
    assert got["shown"]["name"] == "design"
