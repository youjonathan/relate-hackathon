"""Product's layout that leads with the scoring lines (docs/app-screens.md, "The Product layout switch"), behind the
`product_lead` switch. Run in node through tests/js/app_harness.cjs with made-up answers shaped like the real ones."""

import json
import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_product import SCREEN, answers_after, answers_first, text
from test_screen_product_event import EVENT_PATH, event_answer, line

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "product_off_c267e66.json"
DEMO_PATH = "/api/demo?idea=idea-maya-shiftapp"   # Product asks for the idea of the version it shows
CLOCK = {"line": "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 8 hours left.", "source": "event", "passed": False,
         "seconds_left": 28800, "span": "8 hours", "words": "Dec 11, 2026 @ 6:00pm PST", "hours_left": 8.0, "minutes_left": 480}
# part ids as the example's helpers serve them: Reminders, Dashboard and Shift tables have a helper; Texts and Groundwork have none
LINES = [line("l1", "Relate and connected context", 30, answered=[("choice-maya-shiftmatching", "Shift tables")]),
         line("l2", "Functionality and completeness", 25, answered=[("choice-maya-dashboard", "Dashboard"), ("choice-maya-texts", "Texts")]),
         line("l3", "Usefulness", 20, answered=[("choice-maya-texts", "Texts")]),
         line("l4", "Documentation and reproducibility", 15, answered=[("choice-maya-groundwork", "Groundwork")]),
         line("l5", "Creativity", 10, answered=[("choice-maya-reminders", "Reminders")]),
         line("l6", "Nobody's", 5)]
ITEMS = [{"id": "i%d" % n, "name": "Item %d" % n, "shown_by": ["s"] if n < 3 else []} for n in range(11)]
STEPS = [{"number": 2, "id": "s2", "text": "The coordinator opens the dashboard.", "state": "run it again"},
         {"number": 1, "id": "s1", "text": "A volunteer replies YES to a text.", "state": "worked"},
         {"number": 3, "id": "s3", "text": "A reminder goes out the day before.", "state": "broken by a cut"},
         {"number": 4, "id": "s4", "text": "Start the app on a fresh laptop.", "state": "never run"}]


def event_with(lines=LINES, clock=None, items=ITEMS):
    a = event_answer(lines=lines, clock=clock or CLOCK)
    a["items"] = items
    return a


def demo_answer(steps=STEPS):
    return {"ok": True, "demo": {"steps": steps, "deadline": CLOCK}, "deadline": CLOCK, "parts": []}


def scenario(name):
    """The three inputs the off fixtures hold: after a change, a first version, and no version yet."""
    if name == "after":
        a = answers_after()
        a[EVENT_PATH] = event_answer()
        return a
    if name == "first":
        a = answers_first()
        a[EVENT_PATH] = event_answer()
        return a
    a = {"/api/changes": {"changes": []}, "/api/helpers": {"helpers": []}, "/api/event": event_answer(),
         "/api/copies": answers_after()["/api/copies"]}
    return a


def draw(answers, on=True, steps=None, hash="#/product"):
    a = dict(answers)
    a["/api/switches"] = {"product_lead": on}
    spec = {"defaults": False, "answers": a, "hash": hash}
    if steps:
        spec["steps"] = steps
    return run_app(spec, SCREEN)


def lead(event=None, demo=None, **kw):
    a = answers_after()
    a[EVENT_PATH] = event if event is not None else event_with()
    a[DEMO_PATH] = demo if demo is not None else demo_answer()
    return draw(a, **kw)


def top_of(html):
    """The part above the lists that moved down (the head, the scoring lines, In it now and Demo)."""
    return html.split('<div class="pl-below">')[0]


# ---- the switch off: exactly what c267e66 drew ----
def test_with_the_switch_off_product_draws_exactly_what_c267e66_drew():
    fixture = json.loads(FIXTURE.read_text())
    assert set(fixture) == {"after", "first", "none"}
    for name, was in fixture.items():
        for answers in (scenario(name), dict(scenario(name))):
            out = draw(answers, on=False)
            assert out["screen"] == was["screen"], name
            assert [p for p in out["fetched"] if p != "/api/switches"] == [p for p in was["fetched"] if p != "/api/switches"], name
            assert not any(p.startswith("/api/demo") for p in out["fetched"])
            assert "pl-" not in out["screen"]


def test_with_no_switch_answer_it_draws_what_it_drew_and_never_asks_for_the_demo():
    out = run_app({"defaults": False, "hash": "#/product", "answers": scenario("after")}, SCREEN)
    assert out["screen"] == json.loads(FIXTURE.read_text())["after"]["screen"]
    assert not any(p.startswith("/api/demo") for p in out["fetched"])


def test_no_version_yet_is_the_built_empty_state_with_the_switch_on():
    on, off = draw(scenario("none")), draw(scenario("none"), on=False)
    assert on["screen"] == off["screen"] == json.loads(FIXTURE.read_text())["none"]["screen"]
    assert "No changes yet" in on["screen"]
