"""Product's layout that leads with the scoring lines (docs/app-screens.md, "The Product layout switch"), behind the
`product_lead` switch. Run in node through tests/js/app_harness.cjs with made-up answers shaped like the real ones."""

import copy
import json
import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_product import SCREEN, text
from test_screen_product import answers_after as _after, answers_first as _first
from test_screen_product_event import EVENT_PATH, event_answer, line



def clean(a):
    """test_screen_product's `names sort naturally` test leaves two "extra" parts in a list it shares by reference; leave them out here."""
    for k, v in a.items():
        if k.startswith("/api/graph"):
            v["parts"] = {i: x for i, x in v["parts"].items() if "extra" not in i}
            v["items"] = [i for i in v["items"] if "extra" not in i["id"]]
    return a


def answers_after(**kw):
    return clean(copy.deepcopy(_after(**kw)))


def answers_first():
    return clean(copy.deepcopy(_first()))


DEMO_SCREEN = "screen-demo.js"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "product_off_1e74243a.json"
DEMO_PATH = "/api/demo?idea=idea-jonathan-clipboardapp"   # Product asks for the idea of the version it shows
CLOCK = {"line": "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 8 hours left.", "source": "event", "passed": False,
         "seconds_left": 28800, "span": "8 hours", "words": "Dec 11, 2026 @ 6:00pm PST", "hours_left": 8.0, "minutes_left": 480}
# part ids as the example's helpers serve them: Laptop link, Pins and History have a helper; Keyboard row and Groundwork have none
LINES = [line("l1", "Relate and connected context", 30, answered=[("choice-jonathan-history", "History")]),
         line("l2", "Functionality and completeness", 25, answered=[("choice-jonathan-pins", "Pins"), ("choice-jonathan-keyboardrow", "Keyboard row")]),
         line("l3", "Usefulness", 20, answered=[("choice-jonathan-keyboardrow", "Keyboard row")]),
         line("l4", "Documentation and reproducibility", 15, answered=[("choice-jonathan-groundwork", "Groundwork")]),
         line("l5", "Creativity", 10, answered=[("choice-jonathan-laptoplink", "Laptop link")]),
         line("l6", "Nobody's", 5)]
ITEMS = [{"id": "i%d" % n, "name": "Item %d" % n, "shown_by": ["s"] if n < 3 else []} for n in range(11)]
STEPS = [{"number": 2, "id": "s2", "text": "Someone pins an address and finds it at the top of the list.", "state": "run it again"},
         {"number": 1, "id": "s1", "text": "Someone copies a link and pastes it from the row above the keyboard.", "state": "worked"},
         {"number": 3, "id": "s3", "text": "Something copied on the laptop shows up on the phone.", "state": "broken by a cut"},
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
    return run_app(spec, SCREEN, DEMO_SCREEN)   # the Demo screen too: Product reads its state labels from it


def lead(event=None, demo=None, **kw):
    a = answers_after()
    a[EVENT_PATH] = event if event is not None else event_with()
    a[DEMO_PATH] = demo if demo is not None else demo_answer()
    return draw(a, **kw)


def top_of(html):
    """The part above the lists that moved down (the head, the scoring lines, In it now and Demo)."""
    return html.split('<div class="pl-below">')[0]


# ---- the switch off: exactly what 1e74243a drew ----
def test_with_the_switch_off_product_draws_exactly_what_1e74243a_drew():
    fixture = json.loads(FIXTURE.read_text())
    assert set(fixture) == {"after", "first", "none"}
    for name, was in fixture.items():
        out = draw(scenario(name), on=False)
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


# ---- the switch on: the layout ----
def test_the_top_reads_in_the_designs_order_and_leaves_out_the_old_top():
    out = lead()
    s = out["screen"]
    t = text(top_of(s))
    order = ["Clipboard", "Jonathan made this at 11:02", "v2", "How it got here", "8 hours left.", "Deadline Dec 11, 2026 @ 6:00pm PST",
             "3 of 6 scoring lines wait on a part no one is building.", "See the event", "Scoring lines out of 105 points",
             "In it now 5", "Demo 4 steps", "Open the demo", "Required submission items: 3 of 11 shown."]
    at = [t.index(w) for w in order]
    assert at == sorted(at), order
    for gone in ("Your turn", "Every AI helper has heard", "laptops", "As of"):
        assert gone not in t, gone
    assert 'class="pr-side"' not in s and "pr-evb" not in s and "pr-lists" in s
    below = s.split('<div class="pl-below">')[1]
    b = text(below)
    assert b.index("Dropped") < b.index("Right now") < b.index("How it got here")
    assert '<div class="pl-how" id="pl-how"><div class="hd"' in s
    assert "sign" not in t.lower() and "—" not in t
    assert out["errors"] == []


def test_the_head_links_open_the_change_the_event_and_the_demo():
    s = lead()["screen"]
    assert '<span class="tag pr-tag" data-go="#/change/version-jonathan-2">v2</span>' in s
    assert '<span class="lk" data-pl-scroll="pl-how">How it got here</span>' in s
    assert s.count('data-go="#/event">See the event</span>') == 2 and '<span class="lk s12 pl-shr" data-go="#/demo">Open the demo</span>' in s


def test_the_scoring_lines_are_one_row_each_in_the_events_order_with_what_answers_them():
    s = lead()["screen"]
    rows = re.findall(r'<div class="pl-pts">(\d+)<span class="pl-unit">pts</span></div><div class="pl-lb"><div class="pl-ln">([^<]*)</div><div class="s12 t2">([^<]*)</div>', s)
    assert rows == [("30", "Relate and connected context", "History answers it."),
                    ("25", "Functionality and completeness", "Pins and Keyboard row answer it."),
                    ("20", "Usefulness", "Keyboard row answers it."), ("15", "Documentation and reproducibility", "Groundwork answers it."),
                    ("10", "Creativity", "Laptop link answers it."), ("5", "Nobody&#39;s", "Nothing in the plan answers it yet.")]
    three = [line("a", "A", 7, answered=[("x", "One"), ("y", "Two"), ("z", "Three")])]
    assert "One, Two and Three answer it." in lead(event=event_with(lines=three))["screen"]
    assert "out of 7 points" in lead(event=event_with(lines=three))["screen"]
    assert "out of 1 point</span>" in lead(event=event_with(lines=[line("a", "A", 1)]))["screen"]
    assert "button" not in text(s) and "<input" not in s


def test_the_points_total_is_worked_out_from_the_lines():
    more = LINES + [line("l7", "Extra", 12)]
    assert "out of 117 points" in lead(event=event_with(lines=more))["screen"]
    assert "out of 105 points" in lead()["screen"]


# ---- the count line ----
def count_text(out):
    m = re.search(r'<div class="pl-sum[^>]*>(.*?)</div>', out["screen"])
    return text(m.group(1))


def test_the_count_is_worked_out_from_which_parts_have_no_builder():
    assert count_text(lead()) == "3 of 6 scoring lines wait on a part no one is building. See the event"
    built = [LINES[0], LINES[4]]   # History and Laptop link both have a helper
    assert count_text(lead(event=event_with(lines=built))) == "See the event"
    assert 'wait' not in lead(event=event_with(lines=built))["screen"].split("Scoring lines")[0]


def test_one_line_that_waits_says_waits_and_a_single_line_says_line():
    two = [LINES[0], LINES[3]]
    assert count_text(lead(event=event_with(lines=two))) == "1 of 2 scoring lines waits on a part no one is building. See the event"
    one = [LINES[3]]
    assert count_text(lead(event=event_with(lines=one))) == "1 of 1 scoring line waits on a part no one is building. See the event"


def test_no_count_line_at_zero_or_with_no_lines():
    for lines in ([], [LINES[0]], [LINES[5]]):   # a line nothing answers is not waiting on a part
        out = lead(event=event_with(lines=lines))
        assert "wait" not in out["screen"].split('<div class="pl-below">')[0], lines
        assert count_text(out) == "See the event"


def test_a_part_with_a_builder_under_it_counts_as_built_by_the_same_rule_as_in_it_now():
    a = answers_after()
    a["/api/graph?version=version-jonathan-2"]["links"] = a["/api/graph?version=version-jonathan-2"]["links"] + [
        {"from": "choice-jonathan-laptoplink", "to": "choice-jonathan-keyboardrow", "link": "PART_OF"}]
    a[EVENT_PATH] = event_with(lines=[LINES[2], LINES[3]])   # Keyboard row (Laptop link is under it, built) and Groundwork
    a[DEMO_PATH] = demo_answer()
    out = draw(a)
    assert count_text(out) == "1 of 2 scoring lines waits on a part no one is building. See the event"
    inow = text(out["screen"].split("In it now")[1].split("Demo")[0])
    assert "Keyboard row Laptop link jonathan-opencode on jonathan" in inow and "Groundwork No one is building this yet" in inow


def test_a_part_only_another_current_version_has_counts_as_built_when_a_helper_serves_it():
    a = answers_after()
    older = a["/api/graph?version=version-jonathan-1"]
    older["parts"] = dict(older["parts"], **{"choice-jonathan-old": "decided"})   # only version 1 has it
    a["/api/helpers"]["helpers"][0]["works"].append(
        {"id": "work-jonathan-old", "title": "Old", "at": "2026-11-28T11:00:10Z", "choices": [{"id": "choice-jonathan-old", "title": "Old"}]})
    one = line("l9", "Old part line", 10, answered=[("choice-jonathan-old", "Old")])
    a[EVENT_PATH] = event_with(lines=[one])
    a[DEMO_PATH] = demo_answer()
    assert count_text(draw(a)) == "See the event"   # served: not waiting
    a["/api/helpers"]["helpers"][0]["works"].pop()
    assert count_text(draw(a)) == "1 of 1 scoring line waits on a part no one is building. See the event"


# ---- the hours left ----
def clock_text(clock):
    out = lead(event=event_with(clock=dict(CLOCK, **clock)))
    return out["screen"].split('<div class="pl-clock">')[1].split('<div class="pl-sum')[0]


def test_the_hours_left_number_and_unit_come_from_the_span():
    h = clock_text({"span": "8 hours"})
    assert '<div class="pl-count"><span class="pl-num">8</span><span class="pl-unit">hours left.</span></div>' in h
    assert '<span class="pl-num">4</span><span class="pl-unit">days left.</span>' in clock_text({"span": "4 days"})
    assert '<span class="pl-num">2.5</span><span class="pl-unit">hours left.</span>' in clock_text({"span": "2.5 hours"})
    assert '<span class="pl-num">1</span><span class="pl-unit">minute left.</span>' in clock_text({"span": "1 minute"})
    assert '<span class="pl-words">less than a minute left.</span>' in clock_text({"span": "less than a minute"})
    assert "Deadline Dec 11, 2026 @ 6:00pm PST" in h


def test_a_passed_deadline_says_passed_ago_in_place_of_the_number():
    h = clock_text({"span": "3 hours", "passed": True, "seconds_left": -10800})
    assert '<span class="pl-words pl-past">passed 3 hours ago.</span>' in h and "pl-num" not in h and "left." not in h
    assert "Deadline Dec 11, 2026 @ 6:00pm PST" in h


def test_with_no_deadline_it_says_what_the_server_says_and_has_no_deadline_line():
    h = clock_text({"span": None, "words": None, "passed": None, "seconds_left": None, "line": "No deadline is set."})
    assert '<span class="pl-words pl-none">No deadline is set.</span>' in h and "Deadline " not in h and "pl-num" not in h


def test_no_event_and_an_unreadable_event_say_what_the_built_screen_says():
    none = lead(event=event_answer(event=None, clock={"line": "No deadline is set.", "source": None}))["screen"]
    assert '<div class="pl-ev s12 t3">No event yet. <span class="lk" data-go="#/event">Set the event</span></div>' in none
    assert "Scoring lines" not in none and "pl-num" not in none and "Required submission" not in none and "In it now" in none
    a = answers_after()
    a[EVENT_PATH] = {"$status": 500, "$body": {"ok": False}}
    a[DEMO_PATH] = demo_answer()
    bad = draw(a)["screen"]
    assert "The event could not be read just now." in bad and "Scoring lines" not in bad and "In it now" in bad


# ---- In it now and Demo ----
def test_in_it_now_lists_each_part_with_its_builders_or_that_no_one_builds_it():
    s = lead()["screen"]
    rows = re.findall(r'<div class="pl-p[^"]*" data-go="([^"]*)"><div class="pl-pn">([^<]*)</div>(?:<div class="pl-who s12 t2">([^<]*)</div>)?', s)
    assert rows == [("#/product/choice-jonathan-keyboardrow", "Keyboard row", "No one is building this yet"),
                    ("#/product/choice-jonathan-laptoplink", "Laptop link", "jonathan-opencode on jonathan"),
                    ("#/product/choice-jonathan-history", "History", "matthew-codex-2 on matthew"),
                    ("#/product/choice-jonathan-pins", "Pins", "emma-claude-2 on emma"),
                    ("#/product/choice-jonathan-groundwork", "Groundwork", "No one is building this yet")]


def test_several_builders_are_joined_with_a_comma_and_a_pressed_part_is_lit_and_goes_back():
    a = answers_after()
    a["/api/helpers"]["helpers"][4]["works"].append({"id": "w2", "title": "Laptop link too", "at": "2026-11-28T11:05:00Z",
                                                      "choices": [{"id": "choice-jonathan-laptoplink", "title": "Laptop link"}]})
    a[EVENT_PATH] = event_with()
    a[DEMO_PATH] = demo_answer()
    s = draw(a, hash="#/product/choice-jonathan-laptoplink")["screen"]
    assert '<div class="pl-p sel" data-go="#/product"><div class="pl-pn">Laptop link</div><div class="pl-who s12 t2">jonathan-opencode on jonathan, matthew-codex-2 on matthew</div>' in s


def test_the_demo_rows_have_the_number_the_words_and_the_state_word_with_a_dot():
    s = lead()["screen"]
    rows = re.findall(r'<div class="pl-ds"><span class="pl-dn">(\d)</span><span class="pl-dt">([^<]*)</span>'
                      r'<span class="pl-dst s12 t2"><span class="dot( go)?"></span>([^<]*)</span>', s)
    assert rows == [("1", "Someone copies a link and pastes it from the row above the keyboard.", " go", "Worked"), ("2", "Someone pins an address and finds it at the top of the list.", "", "Run it again"),
                    ("3", "Something copied on the laptop shows up on the phone.", "", "Broken by a cut"), ("4", "Start the app on a fresh laptop.", "", "Never run")]
    assert "4 steps" in s and "3 of 11 shown" in s
    assert "1 step<" in lead(demo=demo_answer(STEPS[:1]))["screen"] and "1 steps" not in lead(demo=demo_answer(STEPS[:1]))["screen"]


def test_before_the_demo_answers_the_head_shows_without_a_count_or_rows():
    a = answers_after()
    a[EVENT_PATH] = event_with()
    s = draw(a)["screen"]   # /api/demo is not answered by the test: 404
    assert "Open the demo" in s and "steps" not in s and "pl-ds" not in s and "No demo steps yet" not in s


def test_no_demo_yet_says_so_under_the_heading_without_a_step_count():
    for none in ({"ok": True, "demo": None, "deadline": CLOCK, "parts": []}, demo_answer(steps=[])):
        s = lead(demo=none)["screen"]
        col = text(s.split("Open the demo")[1].split('<div class="pl-below">')[0])
        assert col.startswith("No demo steps yet Required submission items: 3 of 11 shown."), col
        assert "pl-ds" not in s and 'class="pl-nod' in s and "0 steps" not in text(s) and " step" not in text(top_of(s)).replace("No demo steps", "")
    assert "No demo steps yet" not in lead()["screen"]


# ---- the watch ----
def test_the_demo_is_read_only_with_the_switch_on_and_stops_on_unmount():
    # the harness's page has no clearTimeout (Product's unmount calls it for the event's timer), so the test gives it one
    on = lead(steps=[{"eval": "window.clearTimeout = function () {}; 1"}, {"fire": 5000}, {"hash": "#/graph"}, {"fire": 5000}, {"fire": 5000}])
    demo = [i for i, p in enumerate(on["fetched"]) if p == DEMO_PATH]
    assert len(demo) >= 2
    after_fire = on["steps"][1]["fetched"]
    gone = on["steps"][2]["fetched"]   # a count after leaving the screen
    assert sum(1 for p in on["fetched"][gone:] if p == DEMO_PATH) == 0
    assert sum(1 for p in on["fetched"][:after_fire] if p == DEMO_PATH) >= 2
    off = lead(on=False, steps=[{"fire": 5000}])
    assert not any(p.startswith("/api/demo") for p in off["fetched"])


def test_the_screen_stops_its_own_demo_watch_when_the_switch_goes_off_in_view():
    a = answers_after()
    a[EVENT_PATH], a[DEMO_PATH] = event_with(), demo_answer()
    a["/api/switches"] = [{"product_lead": True}, {"product_lead": False}]   # the second reading of the switches turns it off
    out = run_app({"defaults": False, "hash": "#/product", "answers": a,
                   "steps": [{"fire": 2000}, {"fire": 5000}, {"fire": 5000}, {"fire": 5000}]}, SCREEN)
    reads = [i for i, p in enumerate(out["fetched"]) if p == DEMO_PATH]
    assert reads, "the demo was read while the switch was on"
    assert [p for p in out["fetched"] if p == "/api/switches"][1:], "the switches were read again"
    assert not any(i >= out["steps"][1]["fetched"] for i in reads)   # no demo read after the switch went off
    assert "pl-" not in out["screen"] and "pr-side" in out["screen"]   # the built Product is back


# ---- the link down the page ----
def test_how_it_got_here_scrolls_to_its_section():
    out = lead(steps=[
        {"eval": "document.getElementById('pl-how').scrollIntoView = function (o) { window.scrolled = o; }; 1"},
        {"click": {"attrs": {"data-pl-scroll": "pl-how"}}},
        {"eval": "window.scrolled || null"}])
    assert out["values"][-1] == {"behavior": "smooth", "block": "start"}


# ---- what moved below ----
def test_the_questions_and_the_decided_feed_come_first_below_with_their_switches_on():
    from test_screen_decided import feed
    from test_screen_questions_plan import ANSWERS, PATH
    a = answers_after()
    a["/api/switches"] = {"product_lead": True, "questions": True, "decided": True}
    a[EVENT_PATH], a[DEMO_PATH], a[PATH], a["/api/decided"] = event_with(), demo_answer(), ANSWERS, feed()
    out = run_app({"defaults": False, "hash": "#/product", "answers": a}, SCREEN)
    below = text(out["screen"].split('<div class="pl-below">')[1])
    assert below.index("Questions") < below.index("AI decided") < below.index("Dropped") < below.index("Right now") < below.index("How it got here")
    assert re.search(r'<div class="pl-p[ "][^>]*>(?:(?!<div class="pl-p[ "]).)*?1 open question', out["screen"].split("In it now")[1].split('<div class="pl-below">')[0])
    plain = lead()["screen"]
    assert "Questions" not in plain and "AI decided" not in plain


def test_every_ai_helper_has_heard_stays_in_right_now_below_and_not_at_the_top():
    a = answers_after(heard_matthew1=True)
    for rec in a["/api/helpers"]["helpers"]:
        rec["heard"] = [{"version": "version-jonathan-2", "heard": True, "at": "2026-11-28T11:02:07Z"}]
    a["/api/changes/version-jonathan-2"]["helpers"] = [dict(h, heard=True) for h in a["/api/changes/version-jonathan-2"]["helpers"]]
    a[EVENT_PATH], a[DEMO_PATH] = event_with(), demo_answer()
    s = draw(a)["screen"]
    assert "Every AI helper has heard" not in top_of(s)
    assert "Every AI helper has heard" in text(s.split('<div class="pl-below">')[1])


def test_the_first_version_has_no_dropped_list_and_a_part_row_for_each_part():
    a = answers_first()
    a[EVENT_PATH], a[DEMO_PATH] = event_with(), demo_answer()
    s = draw(a)["screen"]
    assert "Dropped" not in s and "In it now 7" in text(s) and "Jonathan made this at 11:00" in text(s)


def test_every_scoring_row_has_pts_beside_its_number_and_the_heading_says_out_of_100_points():
    s = lead()["screen"]
    assert re.findall(r'<div class="pl-pts">(\d+)<span class="pl-unit">pts</span></div>', s) == ["30", "25", "20", "15", "10", "5"]
    assert "out of 100 points" in lead(event=event_with(lines=LINES[:5]))["screen"]   # the first five lines add up to 100


def test_product_shows_the_demo_screens_own_label_for_each_state_and_an_unknown_state_as_it_is():
    states = [st["state"] for st in STEPS] + ["half done"]
    asked = run_app({"defaults": False, "answers": {}, "steps": [{"eval": "App.demoStateLabel(%s)" % json.dumps(s)} for s in states]}, DEMO_SCREEN)
    labels = asked["values"]   # the Demo screen's own code answers, so the words are not typed here
    assert labels[:4] != states[:4] and labels[4] == "half done"
    steps = STEPS + [{"number": 5, "id": "s5", "text": "Something new.", "state": "half done"}]
    s = lead(demo=demo_answer(steps))["screen"]
    shown = dict(re.findall(r'<span class="pl-dn">(\d)</span><span class="pl-dt">[^<]*</span><span class="pl-dst s12 t2"><span class="dot[ go]*"></span>([^<]*)</span>', s))
    for st, label in zip(STEPS, labels):
        assert shown[str(st["number"])] == label, (st["state"], shown)
    assert shown["5"] == "half done"
