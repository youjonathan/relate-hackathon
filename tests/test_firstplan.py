"""The first plan after setup (src/gatekeeper/firstplan.py, `GET /api/first-plan`, docs/first-plan.md): the route is
unknown with the switch `app_setup` off, reads `<home>/setup.json`, carries the event's lines, and the words Talk is asked
with draft the first plan through Talk's own path (a stand-in for Anthropic on 127.0.0.1, a made-up key, no real call).

Page servers run in this process on a port the system gives (never 8770)."""

import json

import pytest

from gatekeeper import firstplan, pagedata, productsketch
from talk_standin import StandIn
from test_changes import JONATHAN
from test_talk_records import world  # noqa: F401  (a team copy whose home is `world.tmp`)
from test_talk_routes import FAKE_KEY, Live

SETUP = {"v": 1, "name": "Pocket Planner", "sentence": "Pocket Planner lets a family plan the week together.",
         "kind": "website", "team": [{"github": "emma-example", "person": "Emma"}, {"github": "matthew-example", "person": "Matthew"}],
         "made_at": "2026-12-10T20:00:00Z"}
EVENT = {"ok": True, "idea": None, "event": {"id": "event-1", "name": "A hackathon"}, "clock": {},
         "lines": [{"id": "line-1", "name": "Usefulness", "points": 20, "words": "Usefulness (20 points): How useful it is.", "answered_by": []},
                   {"id": "line-2", "name": "Creativity", "points": 10, "words": "Creativity (10 points): How fresh it is.", "answered_by": []}],
         "items": [{"id": "item-1", "words": "A short video.", "shown_by": []}]}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,app_setup")


@pytest.fixture
def standin(monkeypatch, on):
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    yield s
    s.close()


def write_setup(world, value=SETUP, raw=None):  # noqa: F811
    (world.tmp / "setup.json").write_text(raw if raw is not None else json.dumps(value), encoding="utf-8")


def served(world):  # noqa: F811
    world.open(world.laptop)   # makes the graph, which holds no version
    world.close_all()
    return Live(world.laptop)


# ---- the route --------------------------------------------------------------------------------

def test_switched_off_the_route_answers_like_an_unknown_address(world, monkeypatch):  # noqa: F811
    from gatekeeper import switches
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    off = world.tmp / "switches-off.json"   # the file itself has app_setup on, so this test brings its own switch file with it off
    off.write_text(json.dumps({"app_setup": False}), encoding="utf-8")
    monkeypatch.setattr(switches, "FILE", off)
    write_setup(world)
    page = served(world)
    try:
        for suffix in ("", "/"):
            got = page.request("GET", "/api/first-plan" + suffix)
            want = page.request("GET", "/api/nothing-here" + suffix)
            assert got[0] == want[0] == 404 and got[2] == want[2]
    finally:
        page.stop()


def test_switched_on_with_no_setup_file_it_is_not_found(world, on):  # noqa: F811
    page = served(world)
    try:
        got = page.request("GET", "/api/first-plan")
        assert got[0] == 404 and got[2] == page.request("GET", "/api/nothing-here")[2]
    finally:
        page.stop()


@pytest.mark.parametrize("name,raw", [
    ("not json", "{"), ("a list", "[]"), ("version 2", json.dumps({**SETUP, "v": 2})),
    ("a kind that is not one of three", json.dumps({**SETUP, "kind": "desktop"})),
    ("no name", json.dumps({**SETUP, "name": "  "})), ("no sentence", json.dumps({**SETUP, "sentence": ""}))])
def test_a_setup_file_that_is_not_whole_is_not_found(world, on, name, raw):  # noqa: F811
    write_setup(world, raw=raw)
    page = served(world)
    try:
        assert page.request("GET", "/api/first-plan")[0] == 404, name
    finally:
        page.stop()


def test_a_team_persons_name_is_shown_as_the_walk_accepted_it(tmp_path):
    from gatekeeper import firstplan
    long = "x" * 80
    names = ["Zoë", "Matthew O'Neil", "Li\x00 \x07Wei\n", long, "\x01\x02"]
    (tmp_path / firstplan.SETUP_FILE).write_text(json.dumps({"v": 1, "name": "P", "sentence": "S", "kind": "cli",
        "team": [{"github": f"user{i}", "person": n} for i, n in enumerate(names)]}))
    got = firstplan.read_setup(tmp_path)
    assert [t["person"] for t in got["team"]] == ["Zoë", "Matthew O'Neil", "Li Wei", "x" * 60]   # a name of only control characters is left out


def test_the_answer_reads_the_setup_file_and_holds_nothing_secret(world, on, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    write_setup(world, {**SETUP, "team": [*SETUP["team"], {"github": "bad name", "person": "X"}, "x", {"github": "ok", "person": ""}]})
    page = served(world)
    try:
        status, got, text = page.request("GET", "/api/first-plan")
        assert status == 200 and got["ok"] is True
        assert (got["name"], got["sentence"], got["kind"]) == (SETUP["name"], SETUP["sentence"], "website")
        assert got["team"] == SETUP["team"]   # entries that are not whole are left out
        assert got["event_lines"] == [] and got["assistant"] is False
        assert set(got) == {"ok", "name", "sentence", "kind", "team", "event_lines", "asked", "assistant"}
        assert got["asked"].startswith("We are building Pocket Planner. Pocket Planner lets a family")
        assert FAKE_KEY not in text and "made_at" not in text
    finally:
        page.stop()


def test_with_a_key_an_assistant_is_connected(world, standin):  # noqa: F811
    write_setup(world)
    page = served(world)
    try:
        assert page.request("GET", "/api/first-plan")[1]["assistant"] is True
    finally:
        page.stop()


def test_the_events_lines_are_read_the_way_the_event_screen_reads_them(world, on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pagedata.PageData, "event", lambda self, idea=None, person=None, project=None: EVENT)
    write_setup(world)
    page = served(world)
    try:
        got = page.request("GET", "/api/first-plan")[1]
        assert [(l["kind"], l["name"], l["points"]) for l in got["event_lines"]] == [
            ("line", "Usefulness", 20), ("line", "Creativity", 10), ("item", "", None)]
        assert "1. Usefulness: Usefulness (20 points): How useful it is." in got["asked"]
        assert "R1. A short video." in got["asked"]
        assert not any(l.startswith("- ") for l in got["asked"].splitlines())   # no line is read as a part of the plan
    finally:
        page.stop()


def test_no_event_signed_means_no_lines():
    assert firstplan.event_lines(None) == [] and firstplan.event_lines({"event": None, "lines": [{"words": "x"}]}) == []


# ---- the words Talk is asked with --------------------------------------------------------------

@pytest.mark.parametrize("kind,frame", [("website", "browser"), ("cli", "terminal"), ("phone", "phone")])
def test_each_kinds_words_pick_that_products_frame(kind, frame):
    # the drafted statement begins with these words; the program's own frame picker reads them
    assert productsketch.pick_frame(firstplan.KIND_PHRASES[kind] + " that helps a family plan.", []) == frame
    setup = {"name": "N", "sentence": "S.", "kind": kind}
    assert firstplan.KIND_PHRASES[kind] in firstplan.asked_text(setup, [])


def test_without_an_event_the_words_ask_nothing_about_lines():
    text = firstplan.asked_text({"name": "N", "sentence": "S.", "kind": "cli"}, [])
    assert "Answers" not in text and "Scoring lines" not in text


def test_long_event_lines_are_cut_and_there_are_at_most_thirty():
    many = {"event": {"id": "e"}, "lines": [{"id": str(i), "name": "n", "points": 1, "words": "w" * 900} for i in range(50)], "items": []}
    out = firstplan.event_lines(many)
    assert len(out) == firstplan.LINES_MAX and all(len(l["words"]) == firstplan.LINE_WORDS_MAX for l in out)


# ---- drafting, through Talk's own path ----------------------------------------------------------

def plan_reply(parts):
    return {"answered": True, "sentences": [{"text": "A first plan is drafted from your words. Nothing changes until a person confirms it.", "facts": ["f1"]}],
            "wants_plan": True,
            "plan": {"idea": "Pocket Planner", "sentence": "Pocket Planner lets a family plan the week together.", "reason": "",
                     "product": "Pocket Planner is a website (a web app) for planning the week.", "parts": parts}}


def test_the_words_draft_a_first_plan_through_talk_with_the_event_lines_heard(world, standin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pagedata.PageData, "event", lambda self, idea=None, person=None, project=None: EVENT)
    write_setup(world)
    standin.reply = plan_reply([{"title": "Week board", "description": "The week at a glance. Answers: Usefulness", "quote": ""},
                                {"title": "Shared list", "description": "One list for all. Answers: none", "quote": ""}])
    page = served(world)
    try:
        asked = page.request("GET", "/api/first-plan")[1]["asked"]
        status, body, _ = page.request("POST", "/api/talk", {"asked": asked})
        assert status == 202
        turn = page.done(body["id"])
        assert turn["status"] == "ready" and turn["draft"]["first"] is True and turn["version"] == ""
        # what the model heard: the kind, the instruction to say it, the event's lines and the answers instruction
        message = standin.seen[0][2]["messages"][0]["content"]
        for words in ("We are building Pocket Planner.", firstplan.KIND_PHRASES["website"], "Usefulness (20 points)",
                      "A short video.", "Answers: "):
            assert words in message
        status, sug = page.request("GET", f"/api/suggestions/{turn['draft']['id']}")[:2]
        assert status == 200 and sug["kind"] == "talk" and sug["first"] is True and sug["status"] == "ready"
        plan = sug["suggestion"]
        assert [p["title"] for p in plan["parts"]] == ["Week board", "Shared list"]
        assert plan["parts"][0]["description"].endswith("Answers: Usefulness")
        # the Product frame follows the kind: the statement and parts give the frame the program picks
        assert productsketch.pick_frame(plan["product"], plan["parts"]) == "browser"
        assert page.request("GET", "/api/changes")[1]["changes"] == []   # nothing is confirmed
    finally:
        page.stop()


def test_with_no_assistant_nothing_can_be_drafted_and_the_answer_says_so(world, on, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    write_setup(world)
    page = served(world)
    try:
        got = page.request("GET", "/api/first-plan")[1]
        assert got["assistant"] is False
        assert page.request("POST", "/api/talk", {"asked": got["asked"]})[0] == 503
        assert page.request("GET", "/api/suggestions")[1]["suggestions"] == []
    finally:
        page.stop()
