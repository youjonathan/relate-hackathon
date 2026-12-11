"""The Research screen no longer has a crew panel: it reads only `shelf` and posts only its reading. The helpers `run` and
`text` stay because the crew's server tests (test_crew_routes.py) import them."""

import json

from test_screen_research import SCREEN, SHELF, run as _run, text  # noqa: F401  (text is imported from here)


def run(a=None, steps=(), extra=None):
    answers = {"/api/research": a if a is not None else {"shelf": SHELF}, "/api/switches": {"research": True}}
    answers.update(extra or {})
    from test_pageserver import run_app
    return run_app({"hash": "#/research", "answers": answers, "steps": list(steps)}, SCREEN)


def test_a_crew_and_runs_in_the_answer_draw_no_panel_and_start_nothing():
    crew = {"can_start": True, "why_not": None, "defaults": {"minutes": 30}, "jobs": ["rules"]}
    out = run({"shelf": SHELF, "crew": crew, "runs": [{"id": "run-1", "running": True, "here": True, "jobs": [], "notes": 1}]},
              steps=[{"click": {"attrs": {"data-rs": "crew-ask"}}}, {"click": {"attrs": {"data-rs": "crew-go"}}}])
    t = text(out["screen"])
    assert "The crew is researching" not in t and "Start the crew" not in t and "Stop the run" not in t
    assert all(json.loads(p["body"]).get("report") for p in out["posted"]) and not [p for p in out["posted"] if "crew" in p["path"]]
