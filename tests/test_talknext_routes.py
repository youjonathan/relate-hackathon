"""The "one thing at a time" routes (src/gatekeeper/talknextwrites.py, wired in pageserver.py): `GET /api/talk/next` and
`POST /api/talk/next/dismiss`. Switched off they answer like an unknown address; switched on they answer from an open
question made the way the open questions tests make one (through the gatekeeper, then read by a real page server in
this process on ports from 8790 up, never 8770), with the suggestion from a stand-in for Anthropic and a made-up key.

The routes only read the graph and write the person's own file under `DIR/talk/next/`; nothing here needs `up`."""

import json
import time

import pytest

from gatekeeper import pageserver
from talknext_standin import TalkNextStandIn
from test_question_reads import A2, NOTE2, NOTE3, T, asked, clock, note, put, world  # noqa: F401  (fixtures)
from test_question_statements import O1, O2, Q1
from test_research_notes import NOTE1
from test_talk_routes import FAKE_KEY, Live

ITEM = f"question:{Q1}:"


@pytest.fixture
def standin(monkeypatch):
    s = TalkNextStandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    yield s
    s.close()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,questions")


def open_question(world, clock):
    """The laptop with the question asked at 10:30, a note for option 1 and a note against it; read-only afterwards."""
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    note(gk, NOTE2, O2, "CONTRADICTS", agent=A2, title="Email is slow", summary="two of five said so")
    world.close_all()


def settled(page, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, answer = page.get("/api/talk/next")
        assert status == 200, answer
        if answer["suggestion"]["state"] != "working":
            return answer
        time.sleep(0.05)
    raise AssertionError("the suggestion never settled")


@pytest.fixture
def page(world, clock, standin, on):
    open_question(world, clock)
    p = Live(world.laptop)
    yield p
    p.stop()


# ---- the switch is off --------------------------------------------------------------------------

def test_switched_off_both_addresses_answer_like_an_unknown_address_and_nothing_is_read_written_or_called(world, clock, standin, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    open_question(world, clock)
    page = Live(world.laptop)
    try:
        assert pageserver.switches().get("talk") is False
        for method, path, body in (("GET", "/api/talk/next", None), ("GET", "/api/talk/next/", None),
                                   ("POST", "/api/talk/next/dismiss", {"item": ITEM}), ("POST", "/api/talk/next", {})):
            unknown = "/api/nothing-here" + path[len("/api/talk"):]
            got, want = page.request(method, path, body), page.request(method, unknown, body)
            assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert page.get("/api/talk/next")[0] == 404
        assert standin.calls == 0 and not (world.laptop / "talk").exists()
        assert page.get("/api/queue")[0] == 200   # the queue itself is as it was
    finally:
        page.stop()


# ---- the switch is on ---------------------------------------------------------------------------

def test_the_first_thing_is_the_open_question_with_what_happened_the_notes_and_a_suggestion(page, standin):
    answer = settled(page)
    assert set(answer) == {"ok", "item", "more", "happened", "for", "suggestion"} and answer["ok"] is True
    item = answer["item"]
    assert item["kind"] == "question" and item["key"] == Q1 and item["opens"] == f"#/question/{Q1}"
    assert answer["more"] == 0 and answer["for"] == []
    assert answer["happened"] == "Maya asked the team at 2026-12-06T10:30:00Z: “Which sign-up flow?”"
    first, second = item["question"]["options"]
    assert [n["note"] for n in first["for"]] == [NOTE1] and first["against"] == []
    assert [n["note"] for n in second["against"]] == [NOTE2] and second["for"] == []
    s = answer["suggestion"]
    assert s["state"] == "ready" and s["option"] == O1 and s["option_title"] == "Text message sign-up"
    assert s["because"][0]["text"] == "The notes favour Text message sign-up." and len(s["because"][0]["lines"]) == 1
    assert standin.calls == 1


def test_polling_makes_one_call_and_the_answer_is_kept_for_the_same_notes(page, standin):
    first = settled(page)
    for _ in range(3):
        assert settled(page)["suggestion"] == first["suggestion"]
    assert standin.calls == 1
    assert (page.copy / "talk" / "next" / "suggestions").is_dir()


def test_a_new_note_asks_again_and_the_question_stays_where_it_is(page, standin, world, clock):
    settled(page)
    page.stop()
    gk = world.open(world.laptop)
    clock.t = T["late note"]
    note(gk, NOTE3, O2, "SUPPORTS", title="Email works well")
    world.close_all()
    again = Live(world.laptop)
    try:
        answer = settled(again)
        assert answer["item"]["id"] == f"question:{Q1}:{NOTE3}" and answer["item"]["key"] == Q1
        assert standin.calls == 2
    finally:
        again.stop()


def test_not_now_dismisses_for_this_person_keeps_it_dismissed_when_a_note_lands_and_answers_the_next_state(page, standin, world, clock):
    first = settled(page)
    status, body = page.post("/api/talk/next/dismiss", {"item": first["item"]["id"]})
    assert status == 200 and body["item"] is None and body["more"] == 0 and body["suggestion"] == {"state": "none"}
    assert body["happened"].startswith("Maya asked the team")   # what happened stays, there is only nothing to decide
    state = json.loads((page.copy / "talk" / "next" / "maya.json").read_text(encoding="utf-8"))
    assert Q1 in state["dismissed"] and Q1 in state["shown"]
    assert not (page.copy / "queue").exists()   # the queue's own file is never written
    page.stop()
    gk = world.open(world.laptop)
    clock.t = T["late note"]
    note(gk, NOTE3, O2, "SUPPORTS", title="Email works well")
    world.close_all()
    again = Live(world.laptop)
    try:
        assert again.get("/api/talk/next")[1]["item"] is None
    finally:
        again.stop()


def test_a_dismissal_needs_a_waiting_item_and_a_plain_body(page):
    assert page.post("/api/talk/next/dismiss", {"item": "question:nope:"})[0] == 404
    assert page.post("/api/talk/next/dismiss", {})[0] == 400
    assert page.post("/api/talk/next/dismiss", {"item": 3})[0] == 400
    assert page.post("/api/talk/next/dismiss", {"item": ITEM, "extra": 1})[0] == 400
    assert page.post("/api/talk/next/dismiss", {"item": "x" * 301})[0] == 400
    assert not (page.copy / "talk" / "next" / "maya.json").exists() or \
        json.loads((page.copy / "talk" / "next" / "maya.json").read_text(encoding="utf-8"))["dismissed"] == {}


def test_a_failed_suggestion_shows_one_plain_reason_and_the_item_still_comes(page, standin):
    standin.mode = "429"
    answer = settled(page)
    assert answer["item"]["key"] == Q1
    assert answer["suggestion"] == {"state": "failed", "reason": "Anthropic is busy or the key has used its limit. Try again in a minute."}


def test_no_key_means_no_suggestion_and_no_call(world, clock, standin, on, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    open_question(world, clock)
    page = Live(world.laptop)
    try:
        answer = page.get("/api/talk/next")[1]
        assert answer["item"]["key"] == Q1 and answer["suggestion"] == {"state": "none"} and standin.calls == 0
    finally:
        page.stop()


def test_with_the_questions_switch_off_there_is_no_question_item_and_the_rest_still_answers(world, clock, standin, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    open_question(world, clock)
    page = Live(world.laptop)
    try:
        status, answer = page.get("/api/talk/next")
        assert status == 200 and answer["item"] is None and answer["more"] == 0
        assert answer["happened"].startswith("Maya made a change at ") and answer["suggestion"] == {"state": "none"}
        assert standin.calls == 0
    finally:
        page.stop()


def test_a_page_server_with_no_person_shows_the_thing_and_cannot_dismiss(world, clock, standin, on):
    open_question(world, clock)
    page = Live(world.laptop, person=None)
    try:
        assert page.get("/api/talk/next")[1]["item"]["key"] == Q1
        assert page.post("/api/talk/next/dismiss", {"item": ITEM})[0] == 503
        assert not (world.laptop / "talk" / "next" / "None.json").exists()
    finally:
        page.stop()


def test_the_key_is_in_no_file_and_no_answer(page):
    answer = page.request("GET", "/api/talk/next")[2]
    settled(page)
    kept = "".join(p.read_text(encoding="utf-8") for p in sorted((page.copy / "talk").rglob("*")) if p.is_file())
    assert FAKE_KEY not in kept and FAKE_KEY not in answer and FAKE_KEY not in page.request("GET", "/api/talk/next")[2]


def test_the_talk_box_own_routes_are_unchanged_by_the_new_ones(page):
    assert page.get("/api/talk")[0] == 200 and page.get("/api/talk/talkturn-maya-0123456789abcdef")[0] == 404
    assert page.get("/api/talk/next")[0] == 200


def test_the_blocks_files_are_served_under_app_and_listed(page):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", page.port, timeout=30)
    for name, kind in (("talk-next.js", "text/javascript"), ("talk-next.css", "text/css")):
        c.request("GET", f"/app/{name}", headers={"Host": f"localhost:{page.port}"})
        r = c.getresponse()
        body = r.read()
        assert r.status == 200 and r.getheader("Content-Type") == f"{kind}; charset=utf-8" and len(body) > 200, name
    c.close()
    assert "/api/talk/next" in pageserver.ADDRESSES and "/api/talk/next/dismiss" in pageserver.WRITE_ADDRESSES
