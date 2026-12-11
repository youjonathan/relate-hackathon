"""The side bar's Agents entry (the overnight runner's screen): drawn only while the switch `overnight` is on, right after
AI helpers, linking to #/agents. The screen and its route come with the overnight runner. Runs in node (tests/js/app_harness.cjs)."""

import re

from test_pageserver import run_app


def sidebar(switches):
    spec = {"hash": "#/product", "answers": {"/api/switches": switches}, "steps": [{"hash": "#/notes"}, {"hash": "#/product"}]}
    return run_app(spec)["steps"][-1]["sb"]


def test_agents_is_not_in_the_side_bar_while_the_switch_is_off_or_missing():
    for switches in ({}, {"overnight": False}):
        assert "#/agents" not in sidebar(switches)


def test_agents_is_drawn_after_ai_helpers_and_links_to_its_screen_while_the_switch_is_on():
    sb = sidebar({"overnight": True})
    assert re.search(r'<div class="ni" data-go="#/agents"><svg[^>]*>.*?</svg>Agents<span class="cnt"></span></div>', sb)
    names = re.findall(r'data-go="#/(\w+)"', sb)
    assert names.index("agents") == names.index("helpers") + 1


def test_the_work_list_row_is_drawn_with_its_switch_on_and_left_out_while_orchestrator_decides_is_on():
    assert 'data-go="#/work"' in sidebar({"work_list": True})
    assert 'data-go="#/work"' in sidebar({"work_list": True, "orchestrator_decides": False})
    assert 'data-go="#/work"' not in sidebar({"work_list": True, "orchestrator_decides": True})
    assert 'data-go="#/work"' not in sidebar({"work_list": False})
