"""The "one thing at a time" routes (src/gatekeeper/talknextwrites.py, wired in pageserver.py): `GET /api/talk/next` and
`POST /api/talk/next/dismiss`. Switched off they answer like an unknown address; switched on they answer from an open
question made the way the open questions tests make one (through the gatekeeper, then read by a real page server in
this process on a port the system gives (never 8770)), with the suggestion from a stand-in for Anthropic and a made-up key.

The routes only read the graph and write the person's own file under `DIR/talk/next/`; nothing here needs `up`."""

import json
import time
from pathlib import Path

import pytest

from gatekeeper import assistant, pageserver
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

def test_switched_off_both_addresses_answer_like_an_unknown_address_and_nothing_is_read_written_or_called(world, clock, standin, monkeypatch, off):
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
    assert set(answer) == {"ok", "item", "more", "happened", "for", "suggestion", "news"} and answer["ok"] is True
    item = answer["item"]
    assert item["kind"] == "question" and item["key"] == Q1 and item["opens"] == f"#/question/{Q1}"
    assert answer["more"] == 0 and answer["for"] == []
    assert answer["happened"] == "Jonathan asked the team at 2026-12-06T10:30:00Z: “Which paste flow?”"
    first, second = item["question"]["options"]
    assert [n["note"] for n in first["for"]] == [NOTE1] and first["against"] == []
    assert [n["note"] for n in second["against"]] == [NOTE2] and second["for"] == []
    s = answer["suggestion"]
    assert s["state"] == "ready" and s["option"] == O1 and s["option_title"] == "Keyboard row paste"
    assert s["because"][0]["text"] == "The notes favour Keyboard row paste." and len(s["because"][0]["lines"]) == 1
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
    assert body["happened"].startswith("Jonathan asked the team")   # what happened stays, there is only nothing to decide
    state = json.loads((page.copy / "talk" / "next" / "jonathan.json").read_text(encoding="utf-8"))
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
    assert not (page.copy / "talk" / "next" / "jonathan.json").exists() or \
        json.loads((page.copy / "talk" / "next" / "jonathan.json").read_text(encoding="utf-8"))["dismissed"] == {}


def test_a_failed_suggestion_shows_one_plain_reason_and_the_item_still_comes(page, standin):
    standin.mode = "429"
    answer = settled(page)
    assert answer["item"]["key"] == Q1
    assert answer["suggestion"] == {"state": "failed", "reason": "Anthropic is busy or the key has used its limit. Try again in a minute."}


def test_no_key_means_no_suggestion_and_no_call(world, clock, standin, on, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(assistant, "_HELD_KEY", "")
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
        assert answer["happened"].startswith("Jonathan made a change at ") and answer["suggestion"] == {"state": "none"}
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
    assert page.get("/api/talk")[0] == 200 and page.get("/api/talk/talkturn-jonathan-0123456789abcdef")[0] == 404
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


# ---- since you last looked ----------------------------------------------------------------------

import test_demo_state as dstate  # noqa: E402
from gatekeeper.pagedata import PageData  # noqa: E402
from gatekeeper import talknext  # noqa: E402
from test_changes import L  # noqa: E402

STAMP = "2026-11-28T11:%02d:00Z"
NEWS_FILE = Path("talk") / "next" / "jonathan.json"


def news_world(world, clock):
    """The demo test's laptop: version 1 at 11:00, Emma's first work under Background saver (11:00), a demo whose four steps
    were all run at 11:20; then at 11:30 a second work under History (so its step must run again), at 11:32 a work
    under Account sign-in (no step shows it), at 11:35 a hand-off of Background saver, at 11:36 a message to Emma and at
    11:37 her said-back line about version 1."""
    gk = dstate.scene(world, clock)
    for minute, fn in ((30, lambda: dstate.take(gk, 2, dstate.MATCHING)), (32, lambda: dstate.take(gk, 3, dstate.SIGNIN)),
                       (35, lambda: handed(gk)), (36, lambda: messaged(gk)), (37, lambda: said_back(gk))):
        clock.t = STAMP % minute
        fn()
    world.close_all()


def handed(gk):
    put(gk, action="add_item", kind="Handout", item_id="handout-laptop-h1", fields={"laptop": "cloud", "by": "jonathan", "why": "Emma is free"})
    put(gk, action="add_link", link="HANDS", from_id="handout-laptop-h1", to_id=dstate.CAL)


def messaged(gk):
    put(gk, action="add_item", kind="Message", item_id="message-laptop-m1", fields={"by": "jonathan", "words": "Do the calendar next"})
    put(gk, action="add_link", link="SENT_TO", from_id="message-laptop-m1", to_id="agent-laptop-a1")


def said_back(gk):
    put(gk, action="add_item", kind="SaidBack", item_id="saidback-laptop-s1", fields={"line": "Calendar first."})
    put(gk, action="add_link", link="SAID", from_id="agent-laptop-a1", to_id="saidback-laptop-s1")
    put(gk, action="add_link", link="OF", from_id="saidback-laptop-s1", to_id=dstate.V1)


def put(gk, **request):
    return dstate.put(gk, L, **request)


@pytest.fixture
def newsy(world, clock, standin, on):
    news_world(world, clock)
    p = Live(world.laptop)
    yield p
    p.stop()


def news_settled(page, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, answer = page.get("/api/talk/next")
        assert status == 200, answer
        if (answer["news"]["summary"] or {"state": "ready"})["state"] != "working":
            return answer["news"]
        time.sleep(0.05)
    raise AssertionError("the summary never settled")


def looked(page, at):
    folder = page.copy / "talk" / "next"
    folder.mkdir(parents=True, exist_ok=True)
    (page.copy / NEWS_FILE).write_text(json.dumps({"shown": {}, "dismissed": {}, "looked_at": at}), encoding="utf-8")


def test_the_news_lines_come_in_fixed_words_with_the_demo_check_of_the_part_they_are_about(newsy, standin, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(assistant, "_HELD_KEY", "")   # no key: the newest four lines show, with the count of the rest
    answer = newsy.get("/api/talk/next")[1]
    n = answer["news"]
    assert set(n) == {"lines", "summary", "more", "looked_at"} and n["looked_at"] == ""
    assert n["more"] == 3 and n["summary"] == {"state": "none"} and standin.calls == 0
    assert [set(l) for l in n["lines"]] == [{"id", "line", "at", "check"}] * 4
    by_id = {l["id"]: l for l in n["lines"]}
    assert list(by_id) == ["claim:work-laptop-w3", "handout:handout-laptop-h1", "message:message-laptop-m1", f"said:saidback-laptop-s1"]
    ran = dstate.RUN_AT
    assert by_id["claim:work-laptop-w3"] == {"id": "claim:work-laptop-w3", "line": "Emma started “task 3” at 2026-11-28T11:32:00Z",
                                           "at": STAMP % 32, "check": "No demo step shows it yet."}
    assert by_id["handout:handout-laptop-h1"]["line"] == "“Background saver” was handed to cloud's laptop at 2026-11-28T11:35:00Z (Jonathan asked for it)"
    assert by_id["handout:handout-laptop-h1"]["check"] == f"Its demo step worked at {ran}."
    assert by_id["message:message-laptop-m1"]["line"] == "Jonathan sent Emma a message at 2026-11-28T11:36:00Z: “Do the calendar next”. It has not heard it yet."
    assert by_id["message:message-laptop-m1"]["check"] == ""   # a message is about no part
    said = by_id["said:saidback-laptop-s1"]
    assert said["line"] == "Emma said back at 2026-11-28T11:37:00Z: “Calendar first.”"
    assert said["check"].startswith(f"“Background saver”: Its demo step worked at {ran}. ") and "“task 3”" not in said["check"]
    assert "“History”: Its demo step has not been run since its last change." in said["check"]
    assert "“Account sign-in”: No demo step shows it yet." in said["check"]


def test_the_three_demo_states_on_a_copy_with_a_demo_whose_steps_show_parts(newsy):
    with PageData(newsy.copy) as data:
        by_part = talknext.demo_steps_by_part(data)
        assert [s["state"] for s in by_part[dstate.CAL]] == ["worked"] and [s["state"] for s in by_part[dstate.MATCHING]] == ["run it again"]
        assert dstate.SIGNIN not in by_part
        assert talknext.check_text([(dstate.CAL, "Background saver")], by_part) == f"Its demo step worked at {dstate.RUN_AT}."
        assert talknext.check_text([(dstate.MATCHING, "History")], by_part) == "Its demo step has not been run since its last change."
        assert talknext.check_text([(dstate.SIGNIN, "Account sign-in")], by_part) == "No demo step shows it yet."
        assert talknext.check_text([], by_part) == ""
        lines = {l["id"]: l["check"] for l in talknext.news(data, "jonathan", "")["lines"]}
        assert lines["claim:work-laptop-w1"] == f"Its demo step worked at {dstate.RUN_AT}."
        assert lines["claim:work-laptop-w2"] == "Its demo step has not been run since its last change."
        assert lines["claim:work-laptop-w3"] == "No demo step shows it yet."
        assert lines[f"change:{dstate.V1}"] == ""


def test_a_copy_with_no_demo_says_no_demo_step_shows_the_part_and_a_line_about_no_part_says_nothing(world, clock, standin, on):
    gk = world.open(world.laptop)
    clock.t = "2026-11-28T11:00:00Z"
    assert world.submit(gk, dstate.v1_text()).outcome == "accepted"
    put(gk, action="add_item", kind="Agent", item_id="agent-laptop-a1", fields={"name": "Emma", "tool": "claude-code"})
    clock.t = STAMP % 5
    dstate.take(gk, 1, dstate.CAL)
    world.close_all()
    with PageData(world.laptop) as data:
        lines = {l["id"]: l["check"] for l in talknext.news(data, "jonathan", "")["lines"]}
    assert lines == {f"change:{dstate.V1}": "", "claim:work-laptop-w1": "No demo step shows it yet."}


def test_few_lines_show_as_they_are_with_no_summary_and_no_call(newsy, standin):
    looked(newsy, STAMP % 31)
    n = newsy.get("/api/talk/next")[1]["news"]
    assert [l["id"] for l in n["lines"]] == ["claim:work-laptop-w3", "handout:handout-laptop-h1", "message:message-laptop-m1", "said:saidback-laptop-s1"]
    assert n["more"] == 0 and n["summary"] is None and n["looked_at"] == STAMP % 31 and standin.calls == 0
    looked(newsy, STAMP % 35)   # a line at the very time looked is not new
    assert [l["id"] for l in newsy.get("/api/talk/next")[1]["news"]["lines"]] == ["message:message-laptop-m1", "said:saidback-laptop-s1"]


def test_seen_sets_looked_at_to_now_keeps_it_per_person_and_the_news_starts_again_from_there(newsy):
    assert newsy.get("/api/talk/next")[1]["news"]["lines"]
    status, body = newsy.post("/api/talk/next/seen", {})
    assert status == 200 and body["news"]["lines"] == [] and body["news"]["more"] == 0 and body["news"]["summary"] is None
    kept = json.loads((newsy.copy / NEWS_FILE).read_text(encoding="utf-8"))
    assert kept["looked_at"] == body["news"]["looked_at"] and kept["looked_at"] > "2026-12-01"
    assert newsy.get("/api/talk/next")[1]["news"]["lines"] == []
    assert not (newsy.copy / "talk" / "next" / "matthew.json").exists()
    assert newsy.post("/api/talk/next/seen", {"extra": 1})[0] == 400


def test_more_than_four_lines_are_summed_up_once_in_the_background_and_the_summary_is_kept_for_the_same_lines(newsy, standin):
    first = news_settled(newsy)
    s = first["summary"]
    assert s["state"] == "ready" and first["more"] == 3 and len(first["lines"]) == 4
    assert [x["rests"] for x in s["sentences"]] == [["said:saidback-laptop-s1"], ["message:message-laptop-m1"], ["handout:handout-laptop-h1"], ["claim:work-laptop-w3"]]
    assert s["sentences"][0]["lines"][0]["check"].startswith("“Background saver”: Its demo step worked at")
    assert standin.calls == 1
    for _ in range(3):
        assert news_settled(newsy)["summary"] == s
    assert standin.calls == 1 and len(list((newsy.copy / "talk" / "next" / "news").glob("*.json"))) == 1
    content = standin.seen[0][2]["messages"][0]["content"]
    assert "n7: Emma said back at 2026-11-28T11:37:00Z" in content and "Check: “Background saver”: Its demo step worked" in content
    looked(newsy, STAMP % 29)   # another set of lines (six) is another call
    assert news_settled(newsy)["summary"]["state"] == "ready" and standin.calls == 2


def test_a_summary_is_kept_for_each_person(world, clock, standin, on):
    news_world(world, clock)
    a, b = Live(world.laptop), Live(world.laptop, person="matthew")
    try:
        news_settled(a)
        assert news_settled(b)["summary"]["state"] == "ready" and standin.calls == 2
    finally:
        a.stop()
        b.stop()


def test_a_summary_that_cites_a_line_that_does_not_exist_is_refused_with_one_plain_reason_and_the_lines_still_show(newsy, standin):
    standin.news_reply = {"sentences": [{"text": "Things happened.", "rests": ["n99"]}]}
    n = news_settled(newsy)
    assert n["summary"] == {"state": "failed", "reason": "The assistant's answer could not be used: sentence 1 cites a line that does not exist."}
    assert len(n["lines"]) == 4 and n["more"] == 3
    assert list((newsy.copy / "talk" / "next").glob("news/*.json")) == []


def test_a_summary_that_states_a_demo_result_without_citing_a_demo_line_is_refused(newsy, standin):
    standin.news_reply = {"sentences": [{"text": "The demo step for Background saver worked.", "rests": ["n6"]}]}   # n6 is the message: no check
    n = news_settled(newsy)
    assert n["summary"]["state"] == "failed" and n["summary"]["reason"].endswith("sentence 1 states a demo result that no line it cites says.")
    standin.news_reply = {"sentences": [{"text": "The demo step for Background saver worked.", "rests": ["n5"]}]}   # n5 is the said-back line, whose check says worked
    looked(newsy, STAMP % 29)   # five lines now: another set, so the refusal is not remembered for it
    assert news_settled(newsy)["summary"]["state"] == "ready"


def test_a_failed_call_is_one_plain_reason_and_the_key_is_in_no_file_and_no_answer(newsy, standin):
    standin.mode = "429"
    n = news_settled(newsy)
    assert n["summary"] == {"state": "failed", "reason": "Anthropic is busy or the key has used its limit. Try again in a minute."}
    standin.mode = "ok"
    news_settled(newsy)
    kept = "".join(p.read_text(encoding="utf-8") for p in sorted((newsy.copy / "talk").rglob("*")) if p.is_file())
    assert FAKE_KEY not in kept and FAKE_KEY not in newsy.request("GET", "/api/talk/next")[2]


def test_no_key_means_no_summary_and_no_call(newsy, standin, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(assistant, "_HELD_KEY", "")
    n = newsy.get("/api/talk/next")[1]["news"]
    assert n["summary"] == {"state": "none"} and n["more"] == 3 and len(n["lines"]) == 4 and standin.calls == 0


def test_a_page_server_with_no_person_has_no_news_and_cannot_mark_it_seen(world, clock, standin, on):
    news_world(world, clock)
    page = Live(world.laptop, person=None)
    try:
        assert page.get("/api/talk/next")[1]["news"] == {"lines": [], "summary": None, "more": 0, "looked_at": ""}
        assert page.post("/api/talk/next/seen", {})[0] == 503
        assert standin.calls == 0
    finally:
        page.stop()


def test_switched_off_the_seen_address_answers_like_an_unknown_address_and_the_news_is_not_read(world, clock, standin, monkeypatch, off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    news_world(world, clock)
    page = Live(world.laptop)
    try:
        for method, path in (("POST", "/api/talk/next/seen"), ("GET", "/api/talk/next/seen"), ("GET", "/api/talk/next")):
            unknown = "/api/nothing-here" + path[len("/api/talk"):]
            got, want = page.request(method, path, {}), page.request(method, unknown, {})
            assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert standin.calls == 0 and not (world.laptop / "talk").exists()
    finally:
        page.stop()


def test_the_seen_address_is_listed(page):
    assert "/api/talk/next/seen" in pageserver.WRITE_ADDRESSES
