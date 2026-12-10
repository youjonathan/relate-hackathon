"""The page server's event routes (docs/app-writes.md, docs/event-screen.md): the assistant's suggestion for a
pasted page, an event draft checked word for word against the pasted pages, an answers draft, and signing both
through the shared challenge and sign routes. A real `up` and a real page server run in temporary folders and sign
with a software passkey (`passkeys.SoftwarePasskey`), which gives none of the protection a real passkey gives.
The suggestion route runs against a stand-in for Anthropic on 127.0.0.1 and a made-up key; no test calls Anthropic.
"""

import importlib.util
import json
import subprocess
import time

import pytest

from test_always_on import ENV, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import Page, free_port, world, ROOT  # noqa: F401  (world is a fixture)
from test_assistant_event import StandIn
from test_changes import L, JONATHAN
from test_demo_routes import Demo

from gatekeeper import eventtext

RULES = (ROOT / "demo" / "event" / "relate-rules-2026-11-27.txt").read_text(encoding="utf-8")
OVERVIEW = (ROOT / "demo" / "event" / "relate-overview-2026-11-27.txt").read_text(encoding="utf-8")
FAKE_KEY = "sk-ant-test-0123456789-not-a-real-key"
ADDRESS = "https://relate-hackathon.devpost.com/rules"
STARTED = []  # every page server this module started (stopped by process id in each test's finally)

_spec = importlib.util.spec_from_file_location(
    "standin_anthropic", ROOT / "tools" / "screen-stills" / "standin_anthropic.py")
standin_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(standin_mod)
GOOD = standin_mod.event_suggestion(RULES)   # five section 5 lines, five items and the deadline, all spans of RULES

SMALL = ("Tiny Jam\nDeadline: soon-ish\nScoring\nIdeas (10 points): how good the idea is.\n"
         "Submit\n☐ A short video of the thing.\n")


def page_for(world, person=JONATHAN):
    page = Page(world.laptop, world.port, person=person)
    STARTED.append(page)
    return page


def good_body(paste=RULES, sources=None, name=None, words=None, scoring=None, items=None):
    return {"name": GOOD["name"] if name is None else name,
            "deadline_words": GOOD["deadline_words"] if words is None else words, "deadline": "",
            "sources": sources or [{"key": "a", "address": ADDRESS, "read": "2026-11-27", "paste": paste}],
            "lines": [{"source": "a", "name": s["name"], "points": s["points"], "words": s["sentence"]}
                      for s in (GOOD["scoring"] if scoring is None else scoring)],
            "items": [{"source": "a", "words": i["words"]} for i in (GOOD["items"] if items is None else items)]}


class EventApp(Demo):
    def event(self):
        status, answer = self.page.get("/api/event")
        assert status == 200, answer
        return answer

    def event_draft(self, body, status=201):
        got, answer = self.page.post("/api/event/drafts", body)
        assert got == status, answer
        return answer

    def sign_it(self, draft_id):
        got, answer = self.sign(draft_id)
        assert got == 200 and answer["outcome"] == "accepted", answer

    def signed_event(self, body=None):
        draft = self.event_draft(body or good_body())
        self.sign_it(draft["id"])
        wait_for(lambda: self.event()["event"], "the signed event on GET /api/event")
        return draft

    def marks(self, marks, status=201, **extra):
        got, answer = self.page.post("/api/answers/drafts", {"marks": marks, **extra})
        assert got == status, answer
        return answer

    def saved_event_files(self):
        folder = self.world.laptop / "drafts"
        return sorted(p.name for p in folder.glob("event-*")) if folder.is_dir() else []


@pytest.fixture
def app(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        yield EventApp(world, up, page)
    finally:
        page.stop()


def nothing_saved(app):
    sources = app.world.laptop / "sources"
    assert app.saved_event_files() == [] and (not sources.exists() or list(sources.iterdir()) == [])


# ---- a good event ------------------------------------------------------------------------------

def test_a_good_event_from_the_saved_page_is_saved_signed_and_shown(app):
    assert app.event()["event"] is None
    draft = app.event_draft(good_body())
    assert draft["ok"] and draft["id"].startswith("event-laptop-")
    assert draft["deadline"] == "2026-12-12T02:00:00Z" and draft["deadline_words"] == "Dec 11, 2026 @ 6:00pm PST"
    d = json.loads(draft["statement"])
    assert d["what"] == "event" and d["person"] == JONATHAN and d["replaces"] == "" and d["name"] == "Relate by Neo4j Hackathon"
    assert [l.split("|")[3] for l in d["lines"]] == [s["name"] for s in GOOD["scoring"]]
    assert [l.split("|")[2] for l in d["lines"]] == ["30", "25", "20", "15", "10"]
    assert all(l.split("|")[0].startswith("line-laptop-") for l in d["lines"])
    assert all(i.split("|")[0].startswith("item-laptop-") for i in d["items"])
    sha = eventtext.sha256_text(RULES.strip())
    assert d["sources"] == [f"a|2026-11-27|{sha}|{ADDRESS}"]
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    assert (app.world.laptop / "sources" / f"{sha}.txt").read_text(encoding="utf-8") == RULES.strip()
    assert app.event()["event"] is None  # a draft is not a team record

    app.sign_it(draft["id"])
    answer = wait_for(lambda: app.event()["event"] and app.event(), "the event on GET /api/event")
    ev = answer["event"]
    assert ev["id"] == draft["id"] and ev["name"] == "Relate by Neo4j Hackathon" and ev["signed_by"] == JONATHAN
    assert ev["sources"] == [{"key": "a", "address": ADDRESS, "read": "2026-11-27", "sha256": sha, "saved": True}]
    assert [(l["name"], l["points"]) for l in answer["lines"]] == [
        (s["name"], int(s["points"])) for s in GOOD["scoring"]]
    assert [i["words"] for i in answer["items"]] == [i["words"] for i in GOOD["items"]]
    assert "2026-12-12T02:00:00Z" in answer["clock"]["line"] and answer["clock"]["source"] == "event"


def test_a_leading_box_is_dropped_from_an_item_and_a_typed_utc_time_is_kept(app):
    body = good_body(paste=SMALL, name="Tiny Jam", words="soon-ish",
                     scoring=[{"name": "Ideas", "points": "10", "sentence": "Ideas (10 points): how good the idea is."}],
                     items=[{"words": "☐ A short video of the thing."}])
    body["deadline"] = "2026-12-20T08:00:00Z"
    draft = app.event_draft(body)
    d = json.loads(draft["statement"])
    assert d["items"][0].endswith("|A short video of the thing.") and d["deadline"] == "2026-12-20T08:00:00Z"
    assert draft["deadline"] == "2026-12-20T08:00:00Z" and draft["deadline_words"] == "soon-ish"


def test_a_stale_utc_time_is_refused_under_new_deadline_words_and_a_matching_one_is_kept(app):
    def refused(utc, words=None):
        body = good_body(words=words)
        body["deadline"] = utc
        got, answer = app.page.post("/api/event/drafts", body)
        assert got == 422 and answer["ok"] is False and "UTC time" in answer["reason"], answer
        assert "\n" not in answer["reason"] and utc in answer["reason"] and "2026-12-12T02:00:00Z" in answer["reason"]
        nothing_saved(app)

    refused("2026-12-11T02:00:00Z")                   # the words say Dec 11 6:00pm PST, which is Dec 12 02:00Z
    refused("2026-12-12T02:00:01Z")
    body = good_body()
    body["deadline"] = "2026-12-12T02:00:00Z"         # the same time: kept
    assert app.event_draft(body)["deadline"] == "2026-12-12T02:00:00Z"
    # new words and the old time left in: refused; new words and the new time: kept; new words and none: read
    body = good_body(paste=RULES.replace("Dec 11, 2026 @ 6:00pm PST", "Dec 12, 2026 @ 6:00pm PST"), words="Dec 12, 2026 @ 6:00pm PST")
    body["deadline"] = "2026-12-12T02:00:00Z"
    got, answer = app.page.post("/api/event/drafts", {**body, "lines": [], "items": []})
    assert got == 422 and "2026-12-13T02:00:00Z" in answer["reason"], answer
    body["deadline"] = "2026-12-13T02:00:00Z"
    assert app.page.post("/api/event/drafts", {**body, "lines": [], "items": []})[0] == 201
    body["deadline"] = ""
    assert app.page.post("/api/event/drafts", {**body, "lines": [], "items": []})[1]["deadline"] == "2026-12-13T02:00:00Z"


def test_a_name_with_a_control_character_is_refused(app):
    for name in ("Relate by Neo4j Hackathon\t", "Relate by Neo4j\u200b Hackathon", "\ufeffRelate by Neo4j Hackathon"):
        got, answer = app.page.post("/api/event/drafts", good_body(paste=RULES + "\n" + name, name=name))
        assert got == 422 and "the event's name is one line" in answer["reason"], (name, answer)
    nothing_saved(app)


def test_the_demo_route_always_carries_the_deadline_line_the_events_once_one_is_signed(app):
    none = {"at": None, "line": "No deadline is set.", "source": None, "words": None}
    d = app.demo()
    assert d["idea"] is None and d["demo"] is None and d["deadline"]["line"] == none["line"]
    app.signed_event()
    clock = app.event()["clock"]
    d = app.demo()                                    # no idea at all, an event: the event's deadline
    assert d["idea"] is None and d["demo"] is None and clock["source"] == "event"
    # the two requests read the real clock a moment apart: the time left may differ by a tick, nothing else
    ticking = {"seconds_left", "minutes_left", "hours_left", "span", "line"}
    assert {k: v for k, v in d["deadline"].items() if k not in ticking} == \
        {k: v for k, v in clock.items() if k not in ticking}
    assert abs(d["deadline"]["seconds_left"] - clock["seconds_left"]) <= 1
    assert abs(d["deadline"]["minutes_left"] - clock["minutes_left"]) <= 1
    assert abs(d["deadline"]["hours_left"] - clock["hours_left"]) <= 0.1 + 1e-9
    assert d["deadline"]["line"].rsplit(": ", 1)[0] == clock["line"].rsplit(": ", 1)[0]
    assert "2026-12-12T02:00:00Z" in d["deadline"]["line"]
    app.with_idea()
    d = app.demo()                                    # an idea and no demo yet
    assert d["demo"] is None and d["idea"] and d["deadline"]["source"] == "event"
    assert d["deadline"]["at"] == "2026-12-12T02:00:00Z" and d["deadline"]["words"] == "Dec 11, 2026 @ 6:00pm PST"
    assert d["deadline"]["line"].startswith("Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z)")


def test_each_source_says_whether_its_page_is_saved_on_this_laptop(app):
    app.signed_event()
    [src] = app.event()["event"]["sources"]
    assert src["saved"] is True
    page = app.world.laptop / "sources" / f"{src['sha256']}.txt"
    page.write_text("not the page", encoding="utf-8")        # a file that is not the page the hash names is not saved
    assert app.event()["event"]["sources"][0]["saved"] is False
    page.unlink()
    assert app.event()["event"]["sources"][0]["saved"] is False
    page.write_text(RULES.strip(), encoding="utf-8")
    assert app.event()["event"]["sources"][0]["saved"] is True


def test_two_ideas_need_the_idea_for_the_event_and_the_marks_take_it(app):
    v1, parts = app.with_idea()
    app.signed_event()
    idea1 = app.event()["idea"]
    status, other = app.page.post("/api/drafts", {"idea_title": "Second idea", "sentence": "something else", "reason": "",
                                                  "add": ["A thing"]})
    assert status == 201, other
    app.signed(other["id"])
    wait_for(lambda: other["id"] in app.change_ids(), "the second idea's version")
    status, refused = app.page.get("/api/event")
    assert status == 422 and "more than one idea" in refused["reason"], refused
    ideas = {c["idea_id"] for c in app.page.get("/api/changes")[1]["changes"]}
    assert len(ideas) == 2 and idea1 in ideas
    status, shown = app.page.get("/api/event?idea=" + idea1)
    assert status == 200 and shown["idea"] == idea1 and [p["id"] for p in shown["parts"]] == sorted(parts)
    line1 = shown["lines"][0]["id"]
    status, a = app.page.post("/api/answers/drafts", {"marks": [[parts[0], line1]]})
    assert status == 422 and "more than one idea" in a["reason"], a
    made = app.marks([[parts[0], line1]], idea=idea1)
    assert json.loads(made["statement"])["idea"] == idea1
    app.sign_it(made["id"])
    wait_for(lambda: app.page.get("/api/event?idea=" + idea1)[1]["answers"], "the answers on the first idea")
    assert [x["id"] for x in app.page.get("/api/event?idea=" + idea1)[1]["lines"][0]["answered_by"]] == [parts[0]]
    other_idea = (ideas - {idea1}).pop()
    assert app.page.get("/api/event?idea=" + other_idea)[1]["answers"] is None
    status, a = app.page.post("/api/answers/drafts", {"marks": [], "idea": "idea-laptop-nope"})
    assert status == 404, a
    assert app.page.post("/api/answers/drafts", {"marks": [], "idea": 5})[0] == 400


# ---- refusals: plain lines, nothing saved --------------------------------------------------------

def test_lines_not_on_the_page_are_refused_with_one_plain_line_and_nothing_is_saved(app):
    def refused(body, fragment, status=422):
        got, answer = app.page.post("/api/event/drafts", body)
        assert got == status and answer["ok"] is False and fragment in answer["reason"], answer
        assert "\n" not in answer["reason"]
        nothing_saved(app)

    scoring = [dict(s) for s in GOOD["scoring"]]
    scoring[1]["sentence"] = scoring[1]["sentence"].replace("core use case", "main use case")   # a retyped line
    refused(good_body(scoring=scoring), "scoring line 2: not in the page: Functionality")
    scoring = [dict(s) for s in GOOD["scoring"]]
    scoring[2]["name"] = "Usefulness to people"   # a name outside its words
    refused(good_body(scoring=scoring), "scoring line 3: its name is not inside its words")
    scoring = [dict(s) for s in GOOD["scoring"]]
    scoring[0]["points"] = "31"   # points not in the words
    refused(good_body(scoring=scoring), "scoring line 1: its points (31) are not a number in its words")
    refused(good_body(items=[{"words": "A video of a cat."}]), "required item 1: not in the page: A video of a cat.")
    refused(good_body(name="The Great Hackathon"), "the event's name: not in the page")
    refused(good_body(words="Dec 12, 2026 @ 6:00pm PST"), "the deadline's words: not in the page")
    unreadable = good_body(paste=SMALL, name="Tiny Jam", words="soon-ish",
                           scoring=[{"name": "Ideas", "points": "10", "sentence": "Ideas (10 points): how good the idea is."}],
                           items=[])
    refused(unreadable, "type the deadline as a UTC time")
    wrong_source = good_body()
    wrong_source["lines"][0]["source"] = "b"
    refused(wrong_source, "source 'b', which is not one of the pages given")
    saved = good_body()
    saved["sources"] = [{"key": "a", "address": "", "read": "2026-11-27", "sha256": "0" * 64}]
    refused(saved, "not saved on this laptop: paste it again")
    both = good_body()
    both["sources"][0]["sha256"] = "0" * 64
    refused(both, "either paste or sha256", status=400)
    refused({**good_body(), "colour": "red"}, "colour", status=400)
    refused({**good_body(), "person": "noor"}, "person", status=400)
    short = good_body()
    short["lines"][0]["points"] = "0"
    refused(short, "its points", 422)
    nothing_saved(app)


def test_a_draft_without_a_person_is_refused_and_nothing_is_saved(world, ups):  # noqa: F811
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world, person=None)
    try:
        for path, body in (("/api/event/drafts", good_body()), ("/api/answers/drafts", {"marks": []}),
                           ("/api/event/suggest", {"source": "a", "paste": RULES})):
            status, answer = page.post(path, body)
            assert status == 503 and "--person" in answer["reason"], answer
        assert not (world.laptop / "sources").exists()
        assert not list((world.laptop / "drafts").glob("*")) if (world.laptop / "drafts").exists() else True
    finally:
        page.stop()


def test_an_event_that_up_refuses_is_a_409_with_the_plain_reason_before_any_passkey(app):
    draft = app.signed_event()
    # a draft made now replaces the first; signing the first again is refused at the challenge
    status, answer = app.page.post(f"/api/drafts/{draft['id']}/challenge")
    assert status == 409 and "already taken" in answer["reason"] and "challenge" not in answer, answer
    # an up that is not there cannot check a draft: nothing is saved
    before = app.saved_event_files()
    assert app.up.stop() == 0
    status, answer = app.page.post("/api/event/drafts", good_body())
    assert status == 503 and "All-Nighter (up) is not running" in answer["reason"], answer
    assert app.saved_event_files() == before


# ---- a correction -------------------------------------------------------------------------------

def test_a_correction_keeps_unchanged_ids_replaces_the_event_and_takes_a_second_source_by_sha256(app):
    first = app.signed_event()
    ev = app.event()
    sha = ev["event"]["sources"][0]["sha256"]
    old_lines = {l["name"]: l["id"] for l in ev["lines"]}
    old_items = [i["id"] for i in ev["items"]]

    body = good_body()
    body["sources"] = [{"key": "a", "address": ADDRESS, "read": "2026-11-27", "sha256": sha},
                       {"key": "b", "address": "https://relate-hackathon.devpost.com/", "read": "2026-11-28",
                        "paste": OVERVIEW}]
    for row, held in zip(body["lines"], ev["lines"]):
        row["id"] = held["id"]
    for row, held in zip(body["items"], ev["items"]):
        row["id"] = held["id"]
    # a second page adds one more required item
    paste_b = OVERVIEW.strip()
    spans = [l.strip() for l in OVERVIEW.splitlines() if 20 < len(l.strip()) < 120]
    extra = spans[0]
    assert eventtext.found(paste_b, extra)
    body["items"].append({"source": "b", "words": extra})
    draft = app.event_draft(body)
    d = json.loads(draft["statement"])
    assert d["replaces"] == first["id"]
    assert [l.split("|")[0] for l in d["lines"]] == [old_lines[s["name"]] for s in GOOD["scoring"]]
    assert [i.split("|")[0] for i in d["items"][:5]] == old_items and d["items"][5].split("|")[1] == "b"
    assert len(d["sources"]) == 2
    app.sign_it(draft["id"])
    answer = wait_for(lambda: app.event()["event"]["id"] == draft["id"] and app.event(), "the corrected event")
    assert [s["key"] for s in answer["event"]["sources"]] == ["a", "b"]
    assert answer["items"][5]["source"] == "b" and answer["items"][5]["words"] == extra
    # an id the event does not have is refused
    # a line changed under its old id gets a new id; its unchanged neighbours keep theirs
    only = good_body(sources=[{"key": "a", "address": ADDRESS, "read": "2026-11-27", "sha256": sha}],
                     scoring=GOOD["scoring"][:2], items=[])
    for row, held in zip(only["lines"], answer["lines"]):
        row["id"] = held["id"]
    only["lines"][1]["words"] = "Functionality and completeness (25 points)"
    got = [l.split("|")[0] for l in json.loads(app.event_draft(only)["statement"])["lines"]]
    assert got[0] == answer["lines"][0]["id"] and got[1] != answer["lines"][1]["id"]
    bad = good_body(sources=[{"key": "a", "address": ADDRESS, "read": "2026-11-27", "sha256": sha}])
    bad["lines"][0]["id"] = "line-laptop-deadbeef"
    status, refused = app.page.post("/api/event/drafts", bad)
    assert status == 422 and "not a line of the current event" in refused["reason"], refused


# ---- answers ------------------------------------------------------------------------------------

def test_answers_need_an_event_and_an_idea_then_are_signed_replaced_and_shown(app):
    status, a = app.page.post("/api/answers/drafts", {"marks": []})
    assert status == 409 and "no idea" in a["reason"], a
    v1, parts = app.with_idea()
    status, a = app.page.post("/api/answers/drafts", {"marks": []})
    assert status == 409 and "no event has been confirmed yet" in a["reason"], a
    app.signed_event()
    ev = app.event()
    s1, s2 = app.two_steps(parts)
    line1, line2 = ev["lines"][0]["id"], ev["lines"][1]["id"]
    item1 = ev["items"][0]["id"]

    first = app.marks([[parts[0], line1], [s1, item1]])
    assert first["id"].startswith("answers-laptop-")
    d = json.loads(first["statement"])
    assert d["what"] == "answers" and d["replaces"] == "" and d["event"] == ev["event"]["id"]
    assert d["marks"] == [f"{parts[0]}|{line1}", f"{s1}|{item1}"]
    assert (app.world.laptop / "drafts" / f"{first['id']}.json").is_file()
    app.sign_it(first["id"])
    now = wait_for(lambda: app.event()["answers"] and app.event(), "the answers on GET /api/event")
    assert [x["id"] for x in now["lines"][0]["answered_by"]] == [parts[0]]
    assert [x["id"] for x in now["items"][0]["shown_by"]] == [s1]
    assert now["lines"][1]["answered_by"] == []

    second = app.marks([[parts[0], line1], [parts[1], line2]])
    assert json.loads(second["statement"])["replaces"] == first["id"]
    app.sign_it(second["id"])
    wait_for(lambda: app.event()["answers"]["id"] == second["id"], "the second answers list")
    assert app.event()["items"][0]["shown_by"] == []


def test_marks_that_do_not_fit_are_refused_with_plain_reasons(app):
    v1, parts = app.with_idea()
    app.signed_event()
    ev = app.event()
    line1 = ev["lines"][0]["id"]
    post = lambda body: app.page.post("/api/answers/drafts", body)
    status, a = post({"marks": [["choice-laptop-nope", line1]]})
    assert status == 409 and a["ok"] is False and a["reason"], a
    status, a = post({"marks": [[parts[0], line1], [parts[0], line1]]})
    assert status == 422, a
    assert post({"marks": [[parts[0]]]})[0] == 400
    assert post({"marks": "x"})[0] == 400
    assert post({})[0] == 400
    assert post({"marks": [], "idea": "x"})[0] == 404     # an idea that is not here
    assert post({"marks": [], "colour": "x"})[0] == 400
    assert not list((app.world.laptop / "drafts").glob("answers-*"))


# ---- never in New change --------------------------------------------------------------------------

def test_event_and_answers_drafts_are_never_listed_in_new_change(app):
    v1, parts = app.with_idea()
    e = app.event_draft(good_body())
    app.sign_it(e["id"])
    wait_for(lambda: app.event()["event"], "the event")
    a = app.marks([[parts[0], app.event()["lines"][0]["id"]]])
    status, listed = app.page.get("/api/drafts")
    assert status == 200 and {d["id"] for d in listed["drafts"]} == {v1}
    assert listed["coverage"] == "1 of 1 draft files read (a file that is not a change is not listed)"
    for draft in (e, a):
        assert app.page.get(f"/api/drafts/{draft['id']}")[0] == 404
        status, refused = app.page.post(f"/api/drafts/{draft['id']}/preview")
        assert status in (404, 422), refused


# ---- guards ---------------------------------------------------------------------------------------

def test_the_write_guards_cover_the_event_routes(app):
    for path in ("/api/event/suggest", "/api/event/drafts", "/api/answers/drafts"):
        assert app.page.post(path, {}, origin=None)[0] == 403
        assert app.page.post(path, {}, origin="http://evil.example")[0] == 403
        assert app.page.post(path, {}, ctype="text/plain")[0] == 415
        assert app.page.post(path, raw=b"[1]")[0] == 400
        assert app.page.get(path)[0] == 404
        assert app.page.post(path, {})[0] == 400   # an empty object is a wrong shape, not an unhandled error
    assert app.page.post("/api/event", {})[0] == 405
    assert app.page.get("/api/event/drafts", host="evil.example")[0] == 403


# ---- the suggestion route -------------------------------------------------------------------------

@pytest.fixture
def standin():
    s = StandIn()
    yield s
    s.close()


def wait_written(page, sid):
    def ready():
        status, a = page.get(f"/api/event/suggest/{sid}")
        assert status == 200, a
        return a if a["status"] != "writing" else None
    return wait_for(ready, "the suggestion to be written")


def test_the_suggestion_route_starts_the_suggestion_and_the_screen_reads_it_when_written(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ENV, "ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setitem(ENV, "RELATE_ANTHROPIC_URL", standin.url)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        status, started = page.post("/api/event/suggest", {"source": "a", "paste": "  " + RULES + "\n"})
        assert status == 202 and started["ok"] and started["source"] == "a" and started["status"] == "writing", started
        assert set(started) == {"ok", "id", "source", "status"}
        a = wait_written(page, started["id"])
        assert a["status"] == "ready" and a["id"] == started["id"]
        assert a["sha256"] == eventtext.sha256_text(RULES.strip()) and a["name"] == "Relate by Neo4j Hackathon"
        assert a["deadline"] == {"words": "Dec 11, 2026 @ 6:00pm PST", "utc": "2026-12-12T02:00:00Z"}
        assert [(l["name"], l["points"]) for l in a["lines"]][:2] == [("Relate and connected context", "30"),
                                                                       ("Functionality and completeness", "25")]
        assert len(a["lines"]) == 5 and len(a["items"]) == 5 and a["left_out"] == []
        assert FAKE_KEY not in json.dumps(a)
        assert len(list((world.laptop / "suggestions").glob("suggestion-*.json"))) == 1
        assert not (world.laptop / "drafts").exists() or not list((world.laptop / "drafts").glob("event-*"))
        # and the suggestion's lines make a draft as they are
        body = good_body(scoring=[{"name": l["name"], "points": l["points"], "sentence": l["words"]} for l in a["lines"]],
                         items=a["items"], words=a["deadline"]["words"])
        assert page.post("/api/event/drafts", body)[0] == 201
        assert page.post("/api/event/suggest", {"source": "A", "paste": RULES})[0] == 422
        assert page.post("/api/event/suggest", {"source": "a"})[0] == 400
        assert page.post("/api/event/suggest", {"source": "a", "paste": 5})[0] == 400
        assert page.post("/api/event/suggest", {"source": "a", "paste": "   "})[0] == 422
        status, a = page.post("/api/event/suggest", {"source": "a", "paste": "x" * (eventtext.PASTE_MAX + 1)})
        assert status == 413 and "longer than" in a["reason"], a
        assert len(standin.seen) == 1   # the refusals asked no one
        # the id's own address answers only for an event suggestion that is here
        assert page.get("/api/event/suggest/suggestion-20260101000000-00000000")[0] == 404
        assert page.get("/api/event/suggest/nope")[0] == 404
        assert page.get("/api/event/suggest")[0] == 404
    finally:
        page.stop()


def test_a_suggestion_being_written_holds_nothing_up_and_a_fourth_at_once_is_a_429(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ENV, "ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setitem(ENV, "RELATE_ANTHROPIC_URL", standin.url)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    standin.hold.clear()          # the stand-in holds its answer: three calls are "with the model"
    try:
        ids = []
        for n in range(3):
            began = time.monotonic()
            status, a = page.post("/api/event/suggest", {"source": "a", "paste": RULES + f"\nextra line {n}"})
            assert status == 202 and a["status"] == "writing", a
            assert time.monotonic() - began < 5, "the start of a suggestion must not wait for the model"
            ids.append(a["id"])
        wait_for(lambda: len(standin.seen) == 3, "three calls at the stand-in")
        began = time.monotonic()
        status, answer = page.get("/api/event")                  # the page server still answers at once
        assert status == 200 and answer["event"] is None and time.monotonic() - began < 2
        assert page.get("/api/assistant")[0] == 200 and page.get("/api/copies")[0] == 200
        status, busy = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 429 and busy["ok"] is False and "already being written" in busy["reason"], busy
        for sid in ids:
            status, a = page.get(f"/api/event/suggest/{sid}")
            assert status == 200 and a == {"ok": True, "id": sid, "status": "writing"}, a
        assert len(standin.seen) == 3   # the fourth asked no one
        standin.hold.set()
        for sid in ids:
            assert wait_written(page, sid)["status"] == "ready"
        status, a = page.post("/api/event/suggest", {"source": "a", "paste": RULES})   # the count went back down
        assert status == 202, a
        wait_written(page, a["id"])
    finally:
        standin.hold.set()
        page.stop()


def test_a_suggestion_that_fails_is_read_as_failed_with_its_plain_reason(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ENV, "ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setitem(ENV, "RELATE_ANTHROPIC_URL", standin.url)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    standin.answer = lambda pasted: {"name": 5}
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        status, started = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 202
        a = wait_written(page, started["id"])
        assert a["status"] == "failed" and a["reason"] and "\n" not in a["reason"] and "lines" not in a, a
    finally:
        page.stop()


def test_the_suggestion_route_with_no_key_is_a_503_line(world, ups, monkeypatch):  # noqa: F811
    monkeypatch.delitem(ENV, "ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        status, a = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 503 and "needs Claude Code on this laptop" in a["reason"], a
        assert page.get("/api/assistant")[1]["source"] == "none"
        assert not (world.laptop / "suggestions").exists() or not list((world.laptop / "suggestions").glob("*"))
    finally:
        page.stop()


# ---- nothing left running -------------------------------------------------------------------------

def test_zz_no_page_server_of_this_module_is_still_running(tmp_path_factory):
    assert [p.pid for p in STARTED if p.proc.poll() is None] == []
    base = str(tmp_path_factory.getbasetemp())
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    assert [l for l in out.splitlines() if base in l and ("gatekeeper up" in l or "gatekeeper.pageserver" in l)] == []
