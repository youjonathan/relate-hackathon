"""The page server's event routes (docs/app-writes.md, docs/event-screen.md): the assistant's suggestion for a
pasted page, an event draft checked word for word against the pasted pages, an answers draft, and signing both
through the shared challenge and sign routes. A real `up` and a real page server run in temporary folders and sign
with a software passkey (`passkeys.SoftwarePasskey`), which gives none of the protection a real passkey gives.
The suggestion route runs against a stand-in for Anthropic on 127.0.0.1 and a made-up key; no test calls Anthropic.
"""

import importlib.util
import json
import subprocess

import pytest

from test_always_on import ENV, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import Page, free_port, world, ROOT  # noqa: F401  (world is a fixture)
from test_assistant_event import StandIn
from test_changes import L, MAYA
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


def page_for(world, person=MAYA):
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

    def marks(self, marks, status=201):
        got, answer = self.page.post("/api/answers/drafts", {"marks": marks})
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
    assert d["what"] == "event" and d["person"] == MAYA and d["replaces"] == "" and d["name"] == "Relate by Neo4j Hackathon"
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
    assert ev["id"] == draft["id"] and ev["name"] == "Relate by Neo4j Hackathon" and ev["signed_by"] == MAYA
    assert ev["sources"] == [{"key": "a", "address": ADDRESS, "read": "2026-11-27", "sha256": sha}]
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
    assert status == 503 and "no gatekeeper" in answer["reason"], answer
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
    assert status == 409 and "no event is signed" in a["reason"], a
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
    assert post({"marks": [], "idea": "x"})[0] == 400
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


def test_the_suggestion_route_returns_the_suggestion_from_the_stand_in(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ENV, "ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setitem(ENV, "RELATE_ANTHROPIC_URL", standin.url)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        status, a = page.post("/api/event/suggest", {"source": "a", "paste": "  " + RULES + "\n"})
        assert status == 200 and a["ok"] and a["source"] == "a", a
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
    finally:
        page.stop()


def test_the_suggestion_route_with_no_key_is_a_503_line(world, ups, monkeypatch):  # noqa: F811
    monkeypatch.delitem(ENV, "ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delitem(ENV, "RELATE_RELAY_URL", raising=False)
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        status, a = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 503 and "needs your own ANTHROPIC_API_KEY" in a["reason"], a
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
