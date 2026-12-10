"""The reads behind the home screen (docs/event-check.md): the one deadline, which scoring lines
something answers, which required items a demo step shows, the `event` command and
`GET /api/event`.

Copies are built with the core's signed statements and software passkeys, as
`test_event_statements.py` and `test_demo_state.py` do (the gatekeeper's clock is replaced so every
record has a time the test chose). These tests show the reads, not that a real passkey protects
anyone."""

import json
from datetime import datetime, timezone

import pytest

from gatekeeper import cli, demostate, eventstate, sorting
from test_always_on import wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, ROOT, free_port  # noqa: F401
from test_changes import L, JONATHAN, World  # noqa: F401
from test_demo_state import (AUTH, CAL, DEMO2, DRAG, IDEA, MATCHING, REPORTS, RUN_AT, S1, S2, S3, S4,  # noqa: F401
                             SIGNIN, SLOT, STEPS, V1, WIDGET, clock, run_text, scene, steps_text, take,
                             sync_both, v2_text, world)  # noqa: F401  (clock and world are fixtures)
from test_demo_statements import Noor, sign
from test_event_statements import (ANS1, ANS2, DEADLINE, EV1, EV2, I1, I2, IT1, IT2, L1, L2, LN1, LN2,
                                   answers_text, event_text, page_world, put_draft)  # noqa: F401

NOW = "2026-11-28T11:30:00Z"   # 326.5 hours before the example deadline (2026-12-12T02:00:00Z)


def read(gk, idea=None, now=NOW, **kw):
    """`event_state` through the gatekeeper's own connection, on its writer thread."""
    return gk._call(lambda: eventstate.event_state(gk._store._conn, gk.copy.changes_path, idea,
                                                   now=now, **kw))


def signed(world, gk, clock, text, when):
    clock.t = when
    out = sign(world, gk, text)
    assert out.outcome == "accepted", out


def with_event(world, clock, marks=None, runs=(S1, S2, S3, S4), items=None, **kw):
    """The demo-state scene (four steps, parts nested under the background saver and the reports), then an
    event with two lines and two items, and an answers list."""
    laptop = scene(world, clock, runs=runs, **kw)
    signed(world, laptop, clock, event_text(items_=[I1, I2] if items is None else items),
           "2026-11-28T11:45:00Z")
    marks = [(CAL, LN1), (S1, IT1)] if marks is None else marks
    signed(world, laptop, clock, answers_text(marks=marks), "2026-11-28T11:50:00Z")
    return laptop


def line(a, line_id):
    return next(x for x in a["lines"] if x["id"] == line_id)


def item(a, item_id):
    return next(x for x in a["items"] if x["id"] == item_id)


# ---- the one deadline ---------------------------------------------------------------------------

def test_the_deadline_is_the_events_in_the_pages_own_words(world, clock):
    laptop = with_event(world, clock)   # the demo's own deadline (2026-12-05) is ignored
    a = read(laptop)
    assert a["clock"] == {
        "at": "2026-12-12T02:00:00Z", "hours_left": 326.5, "minutes_left": 19590, "seconds_left": 1175400,
        "passed": False, "span": "326.5 hours", "source": "event", "words": "Dec 11, 2026 @ 6:00pm PST",
        "line": "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."}
    d = laptop._call(lambda: demostate.demo_state(laptop._store._conn, laptop.copy.changes_path, now=NOW))
    assert d["deadline"] == a["clock"]   # the demo check shows the same line


def test_the_demos_own_deadline_is_used_only_when_no_event_is_signed(world, clock):
    laptop = scene(world, clock)
    a = read(laptop, now="2026-12-05T05:00:00Z")
    assert a["event"] is None and a["lines"] == [] and a["items"] == []
    assert a["clock"]["source"] == "demo" and a["clock"]["words"] is None
    assert a["clock"]["line"] == "Deadline 2026-12-05T17:00:00Z: 12 hours left."
    signed(world, laptop, clock, event_text(), "2026-11-28T11:45:00Z")
    assert read(laptop, now="2026-12-05T05:00:00Z")["clock"]["source"] == "event"


def test_with_no_event_and_no_demo_deadline_the_line_says_none_is_set(world, clock):
    laptop = scene(world, clock, deadline="")
    c = read(laptop)["clock"]
    assert c["line"] == "No deadline is set." and c["source"] is None and c["words"] is None
    assert c["at"] is None and c["passed"] is None


def test_an_event_with_no_deadline_says_none_is_set_even_when_the_demo_has_one(world, clock):
    laptop = scene(world, clock)
    signed(world, laptop, clock, event_text(deadline=None), "2026-11-28T11:45:00Z")
    c = read(laptop)["clock"]
    assert c["line"] == "No deadline is set." and c["source"] is None   # the event is the deadline


def test_deadline_line_without_an_event_keeps_the_demos_words_and_keys():
    d = demostate.deadline_line("2026-12-05T17:00:00Z", "2026-12-05T17:02:00Z")
    assert set(d) == {"at", "hours_left", "minutes_left", "seconds_left", "passed", "span", "line",
                      "source", "words"}
    assert d["line"] == "Deadline 2026-12-05T17:00:00Z: passed 2 minutes ago." and d["source"] == "demo"
    e = demostate.deadline_line("", "2026-12-05T17:02:00Z",
                                {"deadline": "2026-12-05T17:00:00Z", "words": "Dec 5 @ 9am PST"})
    assert e["line"] == "Deadline Dec 5 @ 9am PST (2026-12-05T17:00:00Z): passed 2 minutes ago."
    assert e["words"] == "Dec 5 @ 9am PST"


# ---- scoring lines ------------------------------------------------------------------------------

def test_a_line_with_a_live_part_is_answered_and_one_with_none_says_nothing_answers_it(world, clock):
    laptop = with_event(world, clock)
    a = read(laptop)
    assert a["idea"] == IDEA
    assert [ln["id"] for ln in a["lines"]] == [LN1, LN2]   # in the order the event lists them
    one = line(a, LN1)
    assert one["answered_by"] == [{"id": CAL, "title": "Background saver"}] and one["not_counting"] == []
    assert (one["name"], one["points"], one["source"]) == ("Creativity", 25, "devpost")
    assert one["words"] == L1[4]
    assert line(a, LN2)["answered_by"] == [] and line(a, LN2)["not_counting"] == []
    e = a["event"]
    assert (e["id"], e["name"], e["signed_by"]) == (EV1, "Relate Hackathon", JONATHAN)
    assert (e["deadline"], e["deadline_words"]) == DEADLINE
    assert e["sources"][0]["key"] == "devpost" and e["sources"][0]["address"] == "https://example.org/rules"
    assert a["answers"]["id"] == ANS1 and a["answers"]["marks"] == sorted([[CAL, LN1], [S1, IT1]])


def test_a_part_cut_after_it_was_marked_is_shown_as_not_counting_with_who_cut_it(world, clock):
    laptop = with_event(world, clock, marks=[(CAL, LN1), (SLOT, LN1), (REPORTS, LN2)])
    assert [p["id"] for p in line(read(laptop), LN1)["answered_by"]] == [CAL, SLOT]
    clock.t = "2026-11-28T12:00:00Z"
    assert world.submit(laptop, v2_text((CAL,))).outcome == "accepted"   # the slot goes with the background saver
    a = read(laptop)
    one = line(a, LN1)
    assert one["answered_by"] == []   # only cut parts: nothing answers it
    why = {n["id"]: n["why"] for n in one["not_counting"]}
    assert sorted(why) == [CAL, SLOT]
    assert why[CAL] == f"{JONATHAN.capitalize()} cut it at 2026-11-28T12:00:00Z"
    assert why[SLOT] == (f"{JONATHAN.capitalize()} cut Background saver at 2026-11-28T12:00:00Z, "
                         "the part it is nested under")
    assert [p["id"] for p in line(a, LN2)["answered_by"]] == [REPORTS]
    assert {p["id"] for p in a["parts"]}.isdisjoint({CAL, SLOT, DRAG})


def test_a_newer_answers_list_replaces_the_older_one(world, clock):
    laptop = with_event(world, clock, marks=[(CAL, LN1)])
    signed(world, laptop, clock, answers_text(ANS2, marks=[(MATCHING, LN2)], replaces=ANS1),
           "2026-11-28T11:55:00Z")
    a = read(laptop)
    assert a["answers"]["id"] == ANS2
    assert line(a, LN1)["answered_by"] == []
    assert line(a, LN2)["answered_by"] == [{"id": MATCHING, "title": "History"}]


def test_with_no_answers_list_every_line_and_item_is_unanswered(world, clock):
    laptop = scene(world, clock)
    signed(world, laptop, clock, event_text(), "2026-11-28T11:45:00Z")
    a = read(laptop)
    assert a["answers"] is None and [ln["answered_by"] for ln in a["lines"]] == [[], []]
    assert [i["shown_by"] for i in a["items"]] == [[]]


# ---- required items -----------------------------------------------------------------------------

def test_an_item_is_shown_by_a_current_step_with_its_state_and_by_nothing_otherwise(world, clock):
    laptop = with_event(world, clock, marks=[(S1, IT1), (S3, IT1)], runs=(S1,))
    a = read(laptop)
    assert item(a, IT1)["shown_by"] == [
        {"id": S1, "title": "Open the background saver", "state": demostate.WORKED},
        {"id": S3, "title": "Open the reports", "state": demostate.NEVER_RUN}]
    assert item(a, IT2)["shown_by"] == []
    assert [s["id"] for s in a["steps"]] == [S1, S2, S3, S4]
    assert a["steps"][0] == {"id": S1, "title": "Open the background saver"}


def test_a_step_shows_run_it_again_or_broken_by_a_cut_as_the_demo_check_says(world, clock):
    laptop = with_event(world, clock, marks=[(S1, IT1), (S3, IT2), (S2, IT2)])
    clock.t = "2026-11-28T11:55:00Z"
    take(laptop, 2, CAL)   # new work under the background saver: step 1 is "run it again"
    clock.t = "2026-11-28T12:00:00Z"
    assert world.submit(laptop, v2_text((REPORTS,))).outcome == "accepted"   # step 3 is broken
    a = read(laptop)
    states = {s["id"]: s["state"] for it in a["items"] for s in it["shown_by"]}
    assert states == {S1: demostate.RUN_AGAIN, S2: demostate.WORKED, S3: demostate.BROKEN}
    assert [s["id"] for s in item(a, IT2)["shown_by"]] == [S2, S3]


def test_a_step_of_an_older_demo_does_not_count_and_is_said_so(world, clock):
    laptop = scene(world, clock)
    signed(world, laptop, clock, event_text(items_=[I1, I2]), "2026-11-28T11:45:00Z")
    signed(world, laptop, clock, answers_text(marks=[(S1, IT1), (S4, IT1)]), "2026-11-28T11:50:00Z")
    # a newer demo keeps S1 (reused) and drops S4
    signed(world, laptop, clock, steps_text(DEMO2, steps=STEPS[:1], replaces="demo-laptop-d1"),
           "2026-11-28T11:55:00Z")
    a = read(laptop)
    one = item(a, IT1)
    assert [s["id"] for s in one["shown_by"]] == [S1]
    assert [n["id"] for n in one["not_counting"]] == [S4]
    assert one["not_counting"][0]["why"] == "it is a step of an older demo, not the current one"
    assert [s["id"] for s in a["steps"]] == [S1]
    # and an item only an older demo's step shows has nothing showing it
    signed(world, laptop, clock, answers_text(ANS2, marks=[(S4, IT2)], replaces=ANS1), "2026-11-28T12:00:00Z")
    b = read(laptop)
    assert item(b, IT2)["shown_by"] == [] and [n["id"] for n in item(b, IT2)["not_counting"]] == [S4]


def test_with_no_demo_the_items_have_nothing_showing_them(world, clock):
    laptop = world.open(world.laptop)
    clock.t = "2026-11-28T11:00:00Z"
    from test_demo_state import v1_text
    assert world.submit(laptop, v1_text()).outcome == "accepted"
    signed(world, laptop, clock, event_text(), "2026-11-28T11:45:00Z")
    a = read(laptop)
    assert a["steps"] == [] and a["items"][0]["shown_by"] == [] and a["lines"][0]["answered_by"] == []
    assert a["clock"]["source"] == "event"


# ---- the walk and the sorting's meaning of live --------------------------------------------------

def live_by_sorting(gk, idea=IDEA):
    def ask():
        conn = gk._store._conn
        versions = [r["id"] for r in demostate.Reader(conn)(demostate.IDEA_VERSIONS, {"i": idea})]
        return {c for v in versions for c in sorting.live_under(conn, v)[0]}, versions
    return gk._call(ask)


ALL_PARTS = [CAL, SIGNIN, DRAG, SLOT, MATCHING, AUTH, REPORTS, WIDGET]


def test_the_walks_live_parts_equal_the_sortings_on_nested_cut_parts(world, clock):
    laptop = with_event(world, clock, marks=[(c, LN1) for c in ALL_PARTS])
    clock.t = "2026-11-28T12:00:00Z"
    assert world.submit(laptop, v2_text((CAL, REPORTS))).outcome == "accepted"
    a = read(laptop)
    live, versions = live_by_sorting(laptop)
    assert versions == ["version-laptop-v2"]
    assert live == {SIGNIN, MATCHING, AUTH}   # the nested parts went with the background saver and the reports
    assert {p["id"] for p in line(a, LN1)["answered_by"]} == live
    assert {p["id"] for p in a["parts"]} == live
    assert {n["id"] for n in line(a, LN1)["not_counting"]} == set(ALL_PARTS) - live


def test_the_walks_live_parts_equal_the_sortings_on_a_fork_of_versions(world, clock):
    noor = Noor(world)
    laptop = with_event(world, clock, marks=[(c, LN1) for c in ALL_PARTS])
    cloud = world.open(world.cloud)
    sync_both(world, laptop, cloud)
    clock.t = "2026-11-28T12:00:00Z"
    assert world.submit(laptop, v2_text((CAL,))).outcome == "accepted"
    tops = (CAL, SIGNIN, MATCHING, AUTH, REPORTS)
    from gatekeeper.changes import build_statement
    text = build_statement(NOOR_NAME, "cloud", "version-cloud-v2", IDEA, "another plan", "r", V1,
                           [t for t in tops if t != REPORTS], [REPORTS], [])
    clock.t = "2026-11-28T12:05:00Z"
    out = world.submit(cloud, text, person=NOOR_NAME, assertion=world.sign(text, noor.passkey),
                       credential=world.credential(noor.passkey))
    assert out.outcome == "accepted", out
    sync_both(world, laptop, cloud)
    for gk in (laptop, cloud):
        a = read(gk)
        live, versions = live_by_sorting(gk)
        assert sorted(versions) == ["version-cloud-v2", "version-laptop-v2"]
        # live under either current version: a part dropped by one and kept by the other still counts
        assert live == set(ALL_PARTS)
        assert {p["id"] for p in line(a, LN1)["answered_by"]} == live
        assert {p["id"] for p in a["parts"]} == live
        assert line(a, LN1)["not_counting"] == []


NOOR_NAME = "noor"


# ---- every walk starts with MATCH ----------------------------------------------------------------

def test_every_query_starts_with_match_and_is_named(world, clock):
    laptop = with_event(world, clock)
    a = read(laptop)
    assert a["queries"] and a["reads"] >= len(a["queries"])
    for q in a["queries"]:
        assert q["cypher"].lstrip().startswith("MATCH"), q
        assert q["what"] and q["times"] >= 1
    whats = {q["what"] for q in a["queries"]}
    assert "the walk: which parts answer which scoring line" in whats
    assert "the walk: which demo steps show which required item" in whats
    for name, (_what, text) in eventstate.WALKS.items():
        assert text.startswith("MATCH"), name
    assert demostate.EVENT_DEADLINE.startswith("MATCH")


# ---- the command ----------------------------------------------------------------------------------

@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(demostate, "utcnow", lambda: datetime(2026, 11, 28, 11, 30, tzinfo=timezone.utc))


def run_event(capsys, *argv):
    code = cli.main(["event", *map(str, argv)])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_the_command_prints_the_event_the_deadline_the_lines_and_the_items(world, clock, today, capsys):
    laptop = with_event(world, clock, marks=[(CAL, LN1), (SLOT, LN2), (S1, IT1)], runs=(S1,))
    clock.t = "2026-11-28T12:00:00Z"
    assert world.submit(laptop, v2_text((CAL,))).outcome == "accepted"
    world.close_all()
    code, out, err = run_event(capsys, world.laptop)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert lines[0] == f"Relate Hackathon ({EV1}, signed by {JONATHAN} at 2026-11-28T11:45:00Z)"
    assert lines[1] == "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left."
    assert "Scoring lines (2):" in lines
    assert "  25 points, Creativity: nothing answers it" in lines
    assert "  10 points, Polish: nothing answers it" in lines
    assert any(l.startswith(f"    does not count: Background saver ({CAL}): {JONATHAN.capitalize()} cut it at 2026-11-28T12:00:00Z")
               for l in lines)
    assert any(l.startswith(f"    does not count: Slot ({SLOT}): {JONATHAN.capitalize()} cut Background saver")
               for l in lines)
    assert "Required items (2):" in lines
    assert f"  {I1[2]}: step 'Open the background saver' ({S1}) [{demostate.BROKEN}]" in lines
    assert f"  {I2[2]}: nothing in the record shows it yet" in lines
    assert "Cypher" not in out


def test_the_command_shows_each_query_and_the_other_sources_with_show_query(world, clock, today, capsys):
    with_event(world, clock)
    world.close_all()
    code, out, _ = run_event(capsys, world.laptop, "--show-query")
    assert code == 0
    assert "-- the walk: which parts answer which scoring line (ran 1 time)" in out
    assert eventstate.LINE_WALK in out and eventstate.ITEM_WALK in out
    assert "Graph reads run in all:" in out and "Other sources, not read from the graph:" in out


def test_the_command_with_no_event_says_so_in_one_line_and_exits_zero(world, clock, today, capsys):
    scene(world, clock)
    world.close_all()
    code, out, err = run_event(capsys, world.laptop)
    assert (code, out, err) == (0, "No event is signed.\n", "")


def test_the_command_needs_an_idea_when_there_are_several_and_names_it_in_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "event" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["event", "--help"])
    assert "--show-query" in capsys.readouterr().out


# ---- GET /api/event -------------------------------------------------------------------------------

def test_get_api_event_answers_through_the_real_page_server(page_world, ups):
    w = page_world
    up = ups(w.laptop, w.shared, L, every="30").ready()
    page = Page(w.laptop, w.port)
    try:
        app = App(w, up, page)
        status, empty = page.get("/api/event")
        assert status == 200 and empty["idea"] is None and empty["event"] is None
        assert empty["lines"] == [] and empty["items"] == [] and empty["answers"] is None
        assert empty["clock"]["line"] == "No deadline is set." and empty["person"] == JONATHAN
        v1, parts = app.first_signed()
        calendar = parts[0]
        draft = page.post("/api/demo/drafts", {"steps": [{"text": "Open the background saver",
                                                         "parts": [calendar]}]})[1]
        app.signed(draft["id"])
        step = json.loads(draft["statement"])["steps"][0].split("|")[0]
        idea_id = page.get("/api/demo")[1]["idea"]
        wait_for(lambda: page.get("/api/event")[1]["steps"], "the signed demo on GET /api/event")
        status, none = page.get("/api/event")
        assert status == 200 and none["event"] is None and none["idea"] == idea_id
        assert [p["id"] for p in none["parts"]] == sorted(parts) and none["steps"][0]["id"] == step
        ev = event_text("event-laptop-d1", lines=[("line-laptop-d1", "devpost", "25", "Creativity", L1[4]),
                                                  ("line-laptop-d2", "devpost", "10", "Polish", L2[4])],
                        items_=[(IT1, "devpost", I1[2]), (IT2, "devpost", I2[2])])
        put_draft(w, ev, "event-laptop-d1")
        assert app.sign("event-laptop-d1")[1]["outcome"] == "accepted"
        ans = answers_text("answers-laptop-d1", marks=[(calendar, "line-laptop-d1"), (step, IT1)],
                           idea=idea_id, event_id="event-laptop-d1")
        put_draft(w, ans, "answers-laptop-d1")
        assert app.sign("answers-laptop-d1")[1]["outcome"] == "accepted"
        wait_for(lambda: page.get("/api/event")[1]["answers"], "the signed answers on GET /api/event")
        status, a = page.get("/api/event?idea=" + idea_id)
        assert status == 200 and a["ok"] is True and a["idea"] == idea_id and a["person"] == JONATHAN
        assert set(a) >= {"ok", "idea", "person", "event", "clock", "lines", "items", "answers", "parts",
                          "steps", "queries"}
        assert set(a["event"]) == {"id", "name", "deadline", "deadline_words", "at", "signed_by", "sources"}
        assert a["event"]["id"] == "event-laptop-d1" and a["event"]["signed_by"] == JONATHAN
        assert a["event"]["sources"] == [{"key": "devpost", "address": "https://example.org/rules",
                                          "read": "2026-12-03", "sha256": a["event"]["sources"][0]["sha256"],
                                          "saved": False}]   # put_draft saves no page in sources/
        assert a["clock"]["source"] == "event" and a["clock"]["words"] == "Dec 11, 2026 @ 6:00pm PST"
        first, second = a["lines"]
        assert first["answered_by"] == [{"id": calendar, "title": "Background saver"}] and first["points"] == 25
        assert second["answered_by"] == [] and second["not_counting"] == []
        assert a["items"][0]["shown_by"] == [{"id": step, "title": "Open the background saver",
                                              "state": demostate.NEVER_RUN}]
        assert a["items"][1]["shown_by"] == []
        assert a["answers"]["id"] == "answers-laptop-d1"
        assert sorted(a["answers"]["marks"]) == sorted([[calendar, "line-laptop-d1"], [step, IT1]])
        assert all(q["cypher"].startswith("MATCH") and q["what"] for q in a["queries"])
        # the same state as GET /api/demo, and the same deadline line; the two requests read the real
        # clock a moment apart, so the time left may differ by a tick (the seconds, and the minutes,
        # hours and words made from them), and nothing else
        d = page.get("/api/demo")[1]["demo"]
        ticking = {"seconds_left", "minutes_left", "hours_left", "span", "line"}
        assert {k: v for k, v in d["deadline"].items() if k not in ticking} == \
            {k: v for k, v in a["clock"].items() if k not in ticking}
        assert abs(d["deadline"]["seconds_left"] - a["clock"]["seconds_left"]) <= 1
        assert abs(d["deadline"]["minutes_left"] - a["clock"]["minutes_left"]) <= 1
        assert abs(d["deadline"]["hours_left"] - a["clock"]["hours_left"]) <= 0.1 + 1e-9
        assert d["deadline"]["line"].rsplit(": ", 1)[0] == a["clock"]["line"].rsplit(": ", 1)[0]
        assert [s["state"] for s in d["steps"]] == [demostate.NEVER_RUN]
        # an idea that is not here is 404; nothing can be posted to the route
        assert page.get("/api/event?idea=idea-nope")[0] == 404
        assert page.post("/api/event", {})[0] == 405
    finally:
        page.stop()
    assert up.stop() == 0


def test_the_played_example_says_its_pages_are_not_saved_on_this_laptop(tmp_path):
    """`sources/` is never synced: a copy made by playing the saved example holds none of the example's pages."""
    from gatekeeper.pagedata import PageData
    from gatekeeper.session import play
    root = tmp_path / "root"
    play(ROOT / "demo" / "sessions" / "example", root, out=lambda line: None)
    with PageData(root / "jonathan") as data:
        sources = data.event()["event"]["sources"]
    assert sources and all(s["saved"] is False for s in sources)
    assert not (root / "jonathan" / "sources").exists()
    # the same copy with a page saved under its hash says so for that source only
    sha = sources[0]["sha256"]
    (root / "jonathan" / "sources").mkdir()
    (root / "jonathan" / "sources" / f"{sha}.txt").write_text("not the page", encoding="utf-8")
    with PageData(root / "jonathan") as data:
        assert [s["saved"] for s in data.event()["event"]["sources"]] == [False] * len(sources)
