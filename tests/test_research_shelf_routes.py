"""`research.record_quote` (Talk records quotes; no route of its own), `POST /api/research/reading` (docs/research-shelf.md, "Writes") and the `shelf` key of
`GET /api/research`, against a real running `up` and a real page server in temporary folders, with the crew's stand-in
for `claude -p`. Ports are from 8800 up.
Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import actions, researchstate, research, talkrecords
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_crew import make_world
from test_crew_routes import Page, page  # noqa: F401  (the `page` fixture)
from test_crew_run import FULL, run_ok
from test_hooks import rows
from test_research_command import ready
from test_always_on import REPO
from test_research_shelf_crew import JONATHAN, a_talk_turn, links, prose_of, reports


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def stamp(seconds=0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def put(world, *steps):
    """Raw records for a case the routes cannot make (a second person's quote, an old report): `(name, request)` steps
    through the running gatekeeper as the laptop's helper."""
    research._run(talkrecords._Gate(world.laptop), list(steps), True, "test record")


def item(world, kind, fields):
    item_id = actions.new_item_id(kind, "laptop")
    put(world, ("item", {"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields}))
    return item_id


def link(world, name, a, b):
    put(world, research._link_step(name, a, b))


def one_report(world, ups):
    ready(world, ups)
    run_ok(world, FULL)
    [report] = reports(world)
    writing, sections = prose_of(world, report["id"])
    return report["id"], sections


# ---- the quote record (Talk records it inside POST /api/talk; there is no route of its own) ----------

def test_a_quote_is_recorded_by_research_record_quote_and_what_is_not_usable_is_refused(world, ups):
    report, sections = one_report(world, ups)
    turn = a_talk_turn(world)
    sec = sections[0]
    args = (world.laptop, "jonathan", sec["id"], 4, 24, sec["text"][4:24], "this feels overhyped", turn)
    quote = research.record_quote(*args)
    [q] = rows(world, "MATCH (q:Quote) RETURN q.id AS id, q.by AS by, q.text AS text, q.start AS start, q.end AS end, q.words AS words, q.at AS at")
    assert q["id"] == quote and q["by"] == "jonathan" and q["text"] == sec["text"][4:24].strip() and (q["start"], q["end"]) == ("4", "24")
    assert q["words"] == "this feels overhyped" and q["at"].endswith("Z")
    assert links(world, "QUOTES", "Quote") == [(q["id"], sec["id"])] and links(world, "QUOTED_IN", "Quote") == [(q["id"], turn)]
    # words may be left out
    research.record_quote(world.laptop, "jonathan", sec["id"], 4, 24, sec["text"][4:24], "", turn)
    before = rows(world, "MATCH (q:Quote) RETURN count(q) AS n")[0]["n"]
    good = dict(zip(("home", "person", "section_id", "start", "end", "text", "words", "turn_id"), args))
    bad = [{**good, "section_id": "reportsection-laptop-00000000"}, {**good, "section_id": 7}, {**good, "turn_id": "talkturn-laptop-00000000"},
           {**good, "turn_id": report}, {**good, "section_id": report}, {**good, "start": 24, "end": 4}, {**good, "start": 4, "end": 4},
           {**good, "start": "4"}, {**good, "start": -1}, {**good, "end": 99999}, {**good, "end": True}, {**good, "text": "not the passage"},
           {**good, "text": ""}, {**good, "text": 5}, {**good, "words": "w" * 501}, {**good, "words": 5}, {**good, "words": "a\x00b"}]
    for body in bad:
        with pytest.raises(research.ResearchError) as e:
            research.record_quote(**body)
        assert str(e.value) and "Traceback" not in str(e.value), body
    assert rows(world, "MATCH (q:Quote) RETURN count(q) AS n")[0]["n"] == before


def test_the_page_server_has_no_quote_route(world, ups, page):
    report, sections = one_report(world, ups)
    sec = sections[0]
    body = {"section": sec["id"], "start": 0, "end": 10, "text": sec["text"][:10], "words": "", "turn": a_talk_turn(world)}
    status, _ = page().call("POST", "/api/research/quote", body)
    assert status in (404, 405)
    assert rows(world, "MATCH (q:Quote) RETURN count(q) AS n")[0]["n"] == 0


# ---- the reading route -----------------------------------------------------------------------------

def test_the_reading_route_records_a_reading_at_most_every_two_seconds_and_refuses_what_is_not_usable(world, ups, page):
    report, _ = one_report(world, ups)
    p = page()
    status, answer = p.call("POST", "/api/research/reading", {"report": report, "until": stamp(60)})
    assert status == 200 and answer["ok"] is True and answer["reading"], answer
    [r] = rows(world, "MATCH (r:Reading) RETURN r.id AS id, r.by AS by, r.until AS until, r.at AS at")
    assert r["by"] == "jonathan" and r["until"].endswith("Z") and r["at"].endswith("Z") and r["id"] == answer["reading"]
    assert links(world, "READS", "Reading") == [(r["id"], report)]
    # the rate limit: a second one at once is refused and nothing is written; another report or person is not held up
    began = time.monotonic()
    status, answer = p.call("POST", "/api/research/reading", {"report": report, "until": stamp(60)})
    assert status == 429 and answer["ok"] is False and rows(world, "MATCH (r:Reading) RETURN count(r) AS n")[0]["n"] == 1
    time.sleep(max(0.0, 2.1 - (time.monotonic() - began)))
    status, _ = p.call("POST", "/api/research/reading", {"report": report, "until": stamp(60)})
    assert status == 200 and rows(world, "MATCH (r:Reading) RETURN count(r) AS n")[0]["n"] == 2
    # bad input is 400, and it does not use up the turn
    time.sleep(2.1)
    bad = [{"report": report, "until": stamp(600)}, {"report": report, "until": "tomorrow"}, {"report": report, "until": 5},
           {"report": report}, {"until": stamp(60)}, {"report": "researchreport-laptop-00000000", "until": stamp(60)},
           {"report": 5, "until": stamp(60)}, {"report": "not an id", "until": stamp(60)}, {"report": report, "until": stamp(60), "by": "emma"}]
    for body in bad:
        status, answer = p.call("POST", "/api/research/reading", body)
        assert status == 400 and answer["ok"] is False and answer["reason"], (body, status, answer)
    assert rows(world, "MATCH (r:Reading) RETURN count(r) AS n")[0]["n"] == 2
    status, _ = p.call("POST", "/api/research/reading", {"report": report, "until": stamp(30)})
    assert status == 200   # the refusals above did not hold the next good one back
    status, answer = page(person=None).call("POST", "/api/research/reading", {"report": report, "until": stamp(30)})
    assert status == 422 and "--person" in answer["reason"]


def test_a_reading_takes_the_screens_own_time_with_milliseconds_renewals_six_minutes_ahead_and_a_closing_reading(world, ups):
    report, _ = one_report(world, ups)

    def browser(seconds):   # `new Date(Date.now() + ms).toISOString()`: milliseconds and a Z
        return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    for seconds in (360, 0, -1):   # the open and renewal (6 minutes), the closing reading (now), a moment that already passed
        until = browser(seconds)
        research.record_reading(world.laptop, "jonathan", report, until)
    stored = [r["until"] for r in rows(world, "MATCH (r:Reading) RETURN r.until AS until ORDER BY r.at, r.id")]
    assert len(stored) == 3 and all(len(u) == 20 and u.endswith("Z") and "." not in u for u in stored)   # kept without milliseconds
    research.record_reading(world.laptop, "jonathan", report, stamp(7 * 60 - 5))   # the cap is 7 minutes
    for until in (stamp(7 * 60 + 30), browser(600), "2026-12-10T17:00:00.Z", "2026-12-10T17:00:00.1234567Z", "2026-12-10 17:00:00Z"):
        with pytest.raises(research.BadInput):
            research.record_reading(world.laptop, "jonathan", report, until)
    assert rows(world, "MATCH (r:Reading) RETURN count(r) AS n")[0]["n"] == 4


def test_a_quote_that_crosses_a_footnote_mark_is_kept_in_raw_offsets(world, ups):
    import re
    report, sections = one_report(world, ups)
    turn = a_talk_turn(world)
    sec = next(s for s in sections if re.search(r"\[\^[^\]\s]+\]", s["text"]))
    m = re.search(r"\[\^[^\]\s]+\]", sec["text"])
    start, end = max(0, m.start() - 6), min(len(sec["text"]), m.end() + 6)
    raw = sec["text"][start:end]
    assert "[^" in raw
    seen = re.sub(r"\[\^[^\]\s]+\]", "", raw)   # what a person saw: no mark
    quote = research.record_quote(world.laptop, "jonathan", sec["id"], start, end, seen, "", turn)
    [q] = rows(world, "MATCH (q:Quote {id: $q}) RETURN q.start AS start, q.end AS end, q.text AS text", q=quote)
    assert (q["start"], q["end"]) == (str(start), str(end)) and "[^" not in q["text"]
    with pytest.raises(research.BadInput):   # a passage that is not the slice, even with marks out
        research.record_quote(world.laptop, "jonathan", sec["id"], start, end, seen + " and more", "", turn)


def test_the_footnotes_number_across_the_short_version_then_the_sections_and_uncited_notes_are_listed(world, ups, page):
    report, _ = one_report(world, ups)
    old = item(world, "ResearchReport", {"stopped_by": "compared", "text": "Old.", "suggestions": "[]", "marks": "[]"})
    first, second = [r["id"] for r in rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id ORDER BY id")[:2]]
    loose = item(world, "ResearchNote", {"title": "A note nobody cites", "summary": "s", "address": "crew:x", "sha256": "0" * 64, "read": "2026-12-10T10:00:00Z", "at": "2026-12-10T10:00:00Z"})
    research.write_report_prose(world.laptop, old, "Title", f"Short claim[^{second}].", [{"heading": "A", "text": f"Then[^{first}] and again[^{second}]."}])
    shelf = page().research()["shelf"]
    mine = next(r for r in shelf["reports"] if r["id"] == old)
    assert [(s["n"], s["note_id"]) for s in mine["sources"]] == [(1, second), (2, first)]   # the short version's mark is number 1
    cited = {s["note_id"] for r in shelf["reports"] for s in r["sources"]}
    assert loose in shelf["notes_uncited"] and cited.isdisjoint(shelf["notes_uncited"])
    body = page().research()
    assert {n["id"] for n in body["notes"]} >= set(shelf["notes_uncited"]) | cited


# ---- the shelf read --------------------------------------------------------------------------------

def test_the_shelf_is_read_in_the_contracts_shape_for_a_report_its_follow_up_a_comparison_two_peoples_quotes_a_reading_and_an_old_report(world, ups, page):
    first, sections = one_report(world, ups)
    old = item(world, "ResearchReport", {"stopped_by": "checklists done", "text": "An old report's one text.", "suggestions": "[]", "marks": "[]"})
    turn = a_talk_turn(world, "Is the rival really close?")
    run_ok(world, FULL, "--question=Why is it close?", "--asked-in", turn, "--follows-up", first)
    second = next(r["id"] for r in reports(world) if r["id"] not in (first, old))
    turn2 = a_talk_turn(world, "Compare these.")
    third = item(world, "ResearchReport", {"stopped_by": "compared", "text": "A comparison.", "suggestions": "[]", "marks": "[]"})
    link(world, "COMPARES", third, first)
    link(world, "COMPARES", third, second)
    link(world, "ASKED_IN", third, turn2)
    p = page()
    sec = sections[0]
    research.record_quote(world.laptop, "jonathan", sec["id"], 0, 10, sec["text"][:10], "overhyped", turn)
    emma = item(world, "Quote", {"by": "emma", "text": sec["text"][12:20], "start": "12", "end": "20", "words": ""})
    link(world, "QUOTES", emma, sec["id"])
    link(world, "QUOTED_IN", emma, turn)
    status, _ = p.call("POST", "/api/research/reading", {"report": first, "until": stamp(60)})
    assert status == 200
    shelf = p.research()["shelf"]
    ids = [r["id"] for r in shelf["reports"]]
    assert set(ids) == {first, second, third, old} and len(ids) == 4
    assert ids.index(second) == ids.index(first) + 1   # a follow-up sits right after its parent
    by_id = {r["id"]: r for r in shelf["reports"]}
    a, b, c, o = by_id[first], by_id[second], by_id[third], by_id[old]
    assert set(a) == {"id", "title", "at", "asked_by", "asked_words", "follows_up", "compares", "short", "sections", "sources", "quotes", "readers"}
    assert a["title"] == "The stand-in editor's report" and a["short"].startswith("The notes mostly back the idea")
    assert a["follows_up"] is None and a["compares"] == [] and a["asked_by"] == "" and a["asked_words"] == ""
    assert [(s["heading"], s["order"]) for s in a["sections"]] == [("What we found", 1), ("What it means for the product", 2), ("What we suggest", 3)]
    assert {s["id"] for s in a["sections"]} == {s["id"] for s in sections}
    # sources: numbered in order of first footnote mark; the footnote's title and address come from the note
    assert [s["n"] for s in a["sources"]] == [1, 2, 3] and set(a["sources"][0]) == {"n", "note_id", "title", "address"}
    assert a["sources"][0]["note_id"] in a["sections"][0]["text"] and a["sources"][0]["title"]
    # quotes: both people's, with the person, offsets as numbers and the turn
    assert {(q["by"], q["start"], q["end"], q["words"]) for q in a["quotes"]} == {("jonathan", 0, 10, "overhyped"), ("emma", 12, 20, "")}
    assert all(q["section"] == sec["id"] and q["turn"] == turn and q["at"] for q in a["quotes"])
    # readers: the page's person has it open
    assert [(x["by"], x["open"]) for x in a["readers"]] == [("jonathan", True)] and a["readers"][0]["at"].endswith("Z")
    # the follow-up: where it came from, with the quote its question was asked from
    assert b["follows_up"]["id"] == first and b["follows_up"]["title"] == a["title"]
    assert b["follows_up"]["quote"] in (sec["text"][:10], sec["text"][12:20]) and b["asked_by"] == "jonathan" and b["asked_words"] == "Is the rival really close?"
    # the comparison
    assert sorted(c["compares"]) == sorted([first, second]) and c["asked_words"] == "Compare these." and c["short"] == "A comparison."
    # an old report: its text is the short version, no sections, a title made from its date
    assert o["short"] == "An old report's one text." and o["sections"] == [] and o["sources"] == [] and o["quotes"] == [] and o["follows_up"] is None
    assert o["title"] == researchstate.old_title(o["at"]) and o["title"].startswith("Research of ")
    # the people, with the colour the browser works out
    assert shelf["people"] == [{"name": n, "colour": researchstate.person_colour(n)} for n in ("emma", "jonathan")]
    # newest first among reports with no parent
    roots = [r for r in shelf["reports"] if r["follows_up"] is None]
    assert [r["at"] for r in roots] == sorted((r["at"] for r in roots), reverse=True)
    # every key the other screens read is still there
    body = p.research()
    assert {"kinds", "command", "notes", "queries", "crew", "runs", "scorecard", "shelf"} <= set(body)


def test_a_reading_that_is_past_is_not_open_and_the_colour_matches_the_browsers(world, ups, page):
    report, _ = one_report(world, ups)
    put(world, ("a", {"action": "add_item", "kind": "Reading", "item_id": actions.new_item_id("Reading", "laptop"), "fields": {"by": "emma", "until": stamp(-30)}}))
    [rid] = [r["id"] for r in rows(world, "MATCH (r:Reading) RETURN r.id AS id")]
    link(world, "READS", rid, report)
    shelf = page().research()["shelf"]
    assert [(x["by"], x["open"]) for x in shelf["reports"][0]["readers"]] == [("emma", False)]


def test_the_colour_is_worked_out_from_the_trimmed_lowercased_name_and_matches_the_browsers_when_node_is_there():
    assert researchstate.person_colour(" Emma ") == researchstate.person_colour("EMMA") == researchstate.person_colour("emma")
    assert all(0 <= researchstate.person_colour(n) < 8 for n in ("jonathan", "emma", "matthew", "", "Zoë"))
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not here")
    names = ["jonathan", "emma", "matthew", "Zoë", ""]
    out = subprocess.run([node, "-e", "const P=require(process.argv[1]);console.log(JSON.stringify(JSON.parse(process.argv[2]).map(P.personColour)))",
                          str(REPO / "src" / "gatekeeper" / "app" / "people.js"), json.dumps(names)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [researchstate.person_colour(n) for n in names]


# ---- Talk and the page server share one crew ------------------------------------------------------

def test_talk_starts_research_through_the_page_servers_own_crew(world, ups):
    from gatekeeper import pageserver
    ready(world, ups)
    server = pageserver.make_server(world.laptop, port=0, person="jonathan")
    try:
        assert server.talk.crew is server.crew and server.talk._crew() is server.crew   # one "a crew run is starting" lock for both
    finally:
        server.server_close()
