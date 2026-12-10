"""A team's answer to an ask (docs/talk.md "The ask item", docs/app-writes.md `POST /api/asks/drafts`, docs/page-data.md
`GET /api/queue`): behind the `carry_over` switch each Ask nobody has answered is a queue item and a Talk item with the
rights doc's three answers; a tap makes an unsigned `ask answer` draft, which the person confirms with the passkey
(`/api/drafts/<id>/challenge` and `/sign`) and which writes the `AskAnswer`. With the switch off none of it is there.

A real `up` takes the writes and a page server subprocess answers, as in test_decided_read.py; the Ask is written the way
the hook writes it (an `Ask`, `Agent ASKED Ask`)."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import appwrites, hooks, keys, queuestate
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, items_of, ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, world  # noqa: F401  (world is a fixture)
from test_changes import L, JONATHAN
from test_research_notes import helper_slip_text

AGENT = "agent-laptop-89abcdef01234567"
ASK = "ask-laptop-3f9a1c0be7d24a55"
LATER = "ask-laptop-0123456789abcdef"
WHAT = "npm publish --tag next"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "carry_over")


def build(world, ups, person=JONATHAN):
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], hooks.SLIP_LINES, 2)
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = ups(world.laptop, world.shared, L, every="30").ready()
    return up, Page(world.laptop, world.port, person=person)


@pytest.fixture
def app(world, ups, on):  # noqa: F811
    up, page = build(world, ups)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


@pytest.fixture
def off_app(world, ups):  # noqa: F811
    up, page = build(world, ups)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


def submit(app, request):
    out = app.up.submit(request)
    assert out["outcome"]["outcome"] == "accepted", out


def write_ask(app, ask=ASK, what=WHAT, at_after=0):
    """An Ask the way the hook writes it: the item and `Agent ASKED Ask` (the agent once)."""
    if ask == ASK:
        submit(app, {"action": "add_item", "kind": "Agent", "item_id": AGENT, "fields": {"name": "emma-claude-1", "tool": "claude-code"}})
    submit(app, {"action": "add_item", "kind": "Ask", "item_id": ask,
                 "fields": {"action": "publish", "match": "npm-publish", "what": what}})
    submit(app, {"action": "add_link", "link": "ASKED", "from_id": AGENT, "to_id": ask})
    if app.page.get("/api/switches")[1].get("carry_over"):   # the page's read-only copy of the graph catches up
        wait_for(lambda: any(f"ask:{ask}" == i["id"] and "emma-claude-1" in i["title"]
                             for i in app.page.get("/api/queue")[1]["items"]), "the ask in the queue")


def queue_ids(app):
    status, got = app.page.get("/api/queue")
    assert status == 200, got
    return [i["id"] for i in got["items"]], got


def next_item(app):
    status, got = app.page.get("/api/talk/next")
    assert status == 200, got
    return got["item"]


def chat_item(app):
    status, feed = app.page.get("/api/talk/chat")
    assert status == 200, feed
    return next((m for m in feed["team"]["messages"] if m["id"].startswith("next:")), None)


def tap(app, message, button):
    return app.page.post("/api/talk/reply", {"message": message, "button": button})


# ---- the switch off -----------------------------------------------------------------------------

def test_with_the_switch_off_there_is_no_item_and_no_route(off_app):
    write_ask(off_app)
    ids, _ = queue_ids(off_app)
    assert ids == []
    assert chat_item(off_app) is None
    status, got = off_app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "once"})
    assert (status, got) == off_app.page.post("/api/nothing/drafts", {"ask": ASK, "answer": "once"})   # as an address it does not know
    assert status == 405


# ---- the item -----------------------------------------------------------------------------------

def test_an_ask_the_hook_wrote_is_an_item_with_class_pattern_and_command(app):
    write_ask(app)
    ids, got = queue_ids(app)
    assert ids == [f"ask:{ASK}"]
    [item] = got["items"]
    assert item["kind"] == "ask" and item["helper_waiting"] is True and got["waiting"] is True
    assert "emma-claude-1" in item["title"] and "publish something" in item["title"]
    assert "publish" in item["title"] and "npm-publish" in item["title"] and WHAT in item["title"]
    assert item["ask"] == {"action": "publish", "match": "npm-publish", "what": WHAT}
    assert "Always for this team" in item["why"] and "npm-publish" in item["why"]


def test_the_chat_shows_it_first_with_the_rights_docs_three_answers(app):
    write_ask(app)
    m = chat_item(app)
    assert m is not None and m["text"].startswith("The team’s call: emma-claude-1 wants to publish something")
    assert "npm-publish" in m["text"] and WHAT in m["text"]
    assert [(b["id"], b["label"]) for b in m["buttons"]] == [
        ("opt:once", "Allow once"), ("opt:always", "Always for this team"), ("opt:no", "No"), ("notyet", "Not yet")]


def test_it_comes_before_a_question_a_judgment_or_a_kept_note():
    from gatekeeper import talknext
    assert talknext.KIND_ORDER["ask"] < min(v for k, v in talknext.KIND_ORDER.items() if k != "ask")
    assert max(talknext.KIND_ORDER.values()) < talknext.NO_OPTIONS_LAST


# ---- the route ----------------------------------------------------------------------------------

DRAFT_FIELDS = {"what", "person", "copy", "askanswer", "ask", "answer", "words", "replaces"}


@pytest.mark.parametrize("answer", ["once", "always", "no"])
def test_each_answer_makes_an_unsigned_ask_answer_draft(app, answer):
    write_ask(app)
    status, draft = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": answer, "words": "fine"})
    assert status == 201 and draft["ok"] and draft["id"].startswith("askanswer-laptop-"), draft
    assert json.loads(draft["statement"]) == {"what": "ask answer", "person": JONATHAN, "copy": "laptop", "askanswer": draft["id"],
                                              "ask": ASK, "answer": answer, "words": "fine", "replaces": ""}
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    # the page reads come first: its read-only reader follows the store's log, and stopping the gatekeeper and
    # reopening the store to count items checkpoints it under the reader
    status, listed = app.page.get("/api/drafts")
    assert draft["id"] not in {x["id"] for x in listed["drafts"]}
    status, card = app.page.get(f"/api/drafts/{draft['id']}")   # what the confirm card reads
    assert status == 200 and card["statement"] == draft["statement"] and card["reason"] == "fine"
    assert (WHAT in card["sentence"]) == (answer != "always") and ("npm-publish" in card["sentence"]) == (answer == "always")
    app.up.stop()
    assert items_of(app.world.laptop, "AskAnswer") == []   # nothing is recorded until it is confirmed


def test_signing_the_draft_writes_the_answer_and_the_item_goes_away(app):
    write_ask(app)
    status, draft = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "always"})
    assert status == 201, draft
    assert queue_ids(app)[0] == [f"ask:{ASK}"]   # a draft alone does not answer
    shown = app.confirm(draft["id"])
    assert shown["statement"] == draft["statement"] and shown["person"] == JONATHAN
    status, out = app.sign(draft["id"])
    assert status == 200 and out["outcome"] == "accepted", out
    wait_for(lambda: queue_ids(app)[0] == [], "the answered ask to leave the queue")
    assert next_item(app) is None
    status, again = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "no"})   # a page read: before the store is closed under its reader
    assert status == 404 and again["ok"] is False and "not waiting" in again["reason"]
    assert app.up.stop() == 0
    assert items_of(app.world.laptop, "AskAnswer") == [draft["id"]]


def _writes_whose_read_fails(monkeypatch):
    """An `AppWrites` whose page read answers `PageDataError` (the read-only reader could not answer), and an ask answer draft."""
    from gatekeeper.pagedata import PageDataError
    writes = object.__new__(appwrites.AppWrites)

    class Data:
        conn = None

        def _read(self, build):
            raise PageDataError("the read-only server refused a query")
    writes.data = Data()
    st = appwrites.rights.AskAnswerStatement(JONATHAN, "laptop", "askanswer-laptop-1", ASK, "once", "", "")
    monkeypatch.setattr(writes, "_demo_draft", lambda draft_id: type("D", (), {"statement": st})())
    return writes, st


def test_a_read_the_page_cannot_make_answers_503_for_the_ask_draft(monkeypatch):
    writes, _ = _writes_whose_read_fails(monkeypatch)
    with pytest.raises(appwrites.WriteError) as e:
        writes._get_ask_draft("askanswer-laptop-1")
    assert e.value.status == 503 and "could not answer" in e.value.reason


def test_a_read_the_page_cannot_make_answers_503_when_checking_the_ask_still_waits(monkeypatch):
    writes, st = _writes_whose_read_fails(monkeypatch)
    with pytest.raises(appwrites.WriteError) as e:
        writes._check_ask_waiting(type("D", (), {"statement": st})())
    assert e.value.status == 503 and "could not answer" in e.value.reason


def test_a_read_the_page_cannot_make_answers_503_when_making_an_ask_draft(monkeypatch):
    writes, _ = _writes_whose_read_fails(monkeypatch)
    writes.data.root = None
    writes.data.kinds = type("K", (), {"fields": {"Ask": 1, "AskAnswer": 1}})()
    monkeypatch.setattr(appwrites.switches,
                        "on", lambda name, root=None: True)
    monkeypatch.setattr(writes, "_need_person", lambda: JONATHAN)
    with pytest.raises(appwrites.WriteError) as e:
        writes.make_ask_draft({"ask": ASK, "answer": "once"})
    assert e.value.status == 503 and "could not answer" in e.value.reason


def test_a_draft_that_does_not_fit_is_refused(app):
    write_ask(app)
    for body, status, why in (
            ({"ask": ASK}, 400, "give ask"),
            ({"answer": "once"}, 400, "give ask"),
            ({"ask": ASK, "answer": "once", "extra": 1}, 400, "give ask"),
            ({"ask": 5, "answer": "once"}, 400, "ask must be text"),
            ({"ask": ASK, "answer": "sometimes"}, 422, "once, always or no"),
            ({"ask": ASK, "answer": "no", "words": "w" * 201}, 422, "too long"),
            ({"ask": "ask-laptop-none", "answer": "once"}, 404, "not waiting")):
        got, answer = app.page.post("/api/asks/drafts", body)
        assert (got, answer["ok"]) == (status, False) and why in answer["reason"], (body, answer)
    folder = app.world.laptop / "drafts"
    assert not folder.exists() or not [p for p in folder.iterdir() if p.name.startswith("askanswer-")]


def test_the_route_needs_a_person(world, ups, on):  # noqa: F811
    up, page = build(world, ups, person=None)
    try:
        status, answer = page.post("/api/asks/drafts", {"ask": ASK, "answer": "once"})
        assert status in (400, 403, 409, 503) and answer["ok"] is False
    finally:
        page.stop()
        up.stop()


# ---- the tap in Talk ----------------------------------------------------------------------------

@pytest.mark.parametrize("button,answer", [("opt:once", "once"), ("opt:always", "always"), ("opt:no", "no")])
def test_a_tap_in_talk_makes_the_draft_and_leaves_one_step_to_confirm(app, button, answer):
    write_ask(app)
    m = chat_item(app)
    status, got = tap(app, m["id"], button)
    assert status == 200, got
    said = next(x for x in got["team"]["messages"] if x["id"].startswith("said:askanswer-"))
    draft = said["id"].removeprefix("said:")
    assert [(b["label"], b["href"]) for b in said["buttons"]] == [("Open in New change", f"#/new/question/{draft}")]
    statement = json.loads(app.page.get(f"/api/drafts/{draft}")[1]["statement"])
    assert statement["ask"] == ASK and statement["answer"] == answer
    if answer == "always":
        assert "npm-publish" in said["text"]
    assert next_item(app) is None   # the person has answered it here; the signed answer is the one step left
    app.up.stop()



def test_not_yet_leaves_the_ask_in_the_queue(app):
    write_ask(app)
    m = chat_item(app)
    status, got = tap(app, m["id"], "notyet")
    assert status == 200 and next_item(app) is None
    assert queue_ids(app)[0] == [f"ask:{ASK}"]


# ---- a later ask --------------------------------------------------------------------------------

def test_a_later_ask_after_a_used_once_shows_again(app):
    write_ask(app)
    status, draft = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "once"})
    assert app.sign(draft["id"])[0] == 200
    wait_for(lambda: queue_ids(app)[0] == [], "the answered ask to leave the queue")
    write_ask(app, ask=LATER)   # the hook's next generation of the same command, written when the once was used
    ids, got = queue_ids(app)
    assert ids == [f"ask:{LATER}"] and got["items"][0]["ask"]["what"] == WHAT
    assert chat_item(app)["text"].startswith("The team’s call: emma-claude-1 wants to publish something")
    status, again = app.page.post("/api/asks/drafts", {"ask": LATER, "answer": "no"})
    assert status == 201, again


def test_the_item_words_are_picked_not_stand_ins():
    src = open(queuestate.__file__, encoding="utf-8").read()
    for name in ("TITLE_ASK", "WHY_ASK"):
        line = next(l for l in src.splitlines() if l.startswith(name + " ") or l.startswith(name + "="))
        block = src[src.index(line):].split("\n\n")[0]
        assert "# stand-in" not in block


# ---- a stale draft, "for now", a covered ask ------------------------------------------------------

def test_a_stale_draft_is_not_confirmed_after_the_ask_was_answered(app):
    write_ask(app)
    s1, always = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "always"})
    s2, no = app.page.post("/api/asks/drafts", {"ask": ASK, "answer": "no"})
    assert s1 == 201 and s2 == 201
    assert app.sign(no["id"])[0] == 200
    wait_for(lambda: queue_ids(app)[0] == [], "the answered ask to leave the queue")
    stale_sign = app.page.post(f"/api/drafts/{always['id']}/sign", {"statement": always["statement"], "assertion": {}})
    for status, got in (app.page.post(f"/api/drafts/{always['id']}/challenge"), stale_sign):
        assert status == 404 and got["reason"] == appwrites.ASK_GONE, got
    app.up.stop()
    assert items_of(app.world.laptop, "AskAnswer") == [no["id"]]


def set_dismissed_at(app, key, minutes_ago):
    path = app.world.laptop / "talk" / "next" / f"{JONATHAN}.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    then = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    state["dismissed"][key] = then.strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text(json.dumps(state), encoding="utf-8")


@pytest.mark.parametrize("button", ["notyet", "opt:once"])
def test_not_yet_or_a_tap_hides_the_ask_for_thirty_minutes_not_for_good(app, button):
    write_ask(app)
    tap(app, chat_item(app)["id"], button)
    assert next_item(app) is None
    set_dismissed_at(app, f"ask:{ASK}", 29)
    assert next_item(app) is None   # still hidden
    set_dismissed_at(app, f"ask:{ASK}", 31)
    assert next_item(app)["id"] == f"ask:{ASK}"   # the helper is still blocked, so it comes back
    app.up.stop()


def test_a_question_dismissal_still_lasts(tmp_path):
    from gatekeeper import talknext
    old = {"dismissed": {"k": "2020-01-01T00:00:00Z"}}
    assert talknext._hidden({"kind": "question"}, "k", old) and not talknext._hidden({"kind": "ask"}, "k", old)
    assert not talknext._hidden({"kind": "question"}, "other", old)


def fake_read(monkeypatch, waiting, answers, turned):
    from gatekeeper import sorting
    monkeypatch.setattr(sorting, "run", lambda conn, query, params=None: {
        queuestate.WAITING_ASKS: waiting, queuestate.COVERING_ANSWERS: answers, hooks.CARRY_TURNED: turned}[query])

    class Data:
        root = None
        conn = None
        kinds = type("K", (), {"fields": {"Ask": 1, "AskAnswer": 1}})()
        _read = staticmethod(lambda f: f())
    return Data()


def test_an_ask_a_later_team_always_covers_is_not_waiting_unless_that_answer_was_overturned(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "carry_over")
    old = {"id": ASK, "action": "publish", "match": "npm-publish", "what": WHAT, "at": "2026-12-08T10:00:00Z", "agent": AGENT, "agent_name": "p"}
    other = {**old, "id": "ask-laptop-5", "match": "other-pattern"}
    always = {"ask": LATER, "id": "askanswer-laptop-a1", "answer": "always", "at": "2026-12-08T10:05:00Z", "action": "publish", "match": "npm-publish"}
    assert queuestate.waiting_asks(fake_read(monkeypatch, [old, other], [always], [])) == [other]
    assert queuestate.waiting_asks(fake_read(monkeypatch, [old], [{**always, "at": "2026-12-08T09:00:00Z"}], [])) == [old]   # an earlier answer does not cover it
    newer_no = {**always, "id": "askanswer-laptop-b1", "answer": "no", "at": "2026-12-08T10:06:00Z"}   # a later no on the same Ask, replacing nothing
    assert queuestate.waiting_asks(fake_read(monkeypatch, [old], [always, newer_no], [])) == [old]   # the hook no longer counts the always
    assert queuestate.waiting_asks(fake_read(monkeypatch, [old], [newer_no, {**always, "id": "askanswer-laptop-c1", "at": "2026-12-08T10:07:00Z"}], [])) == []
    line = {"agent": AGENT, "id": "decided-x-" + hooks.sha16(AGENT, "choice", "c", "askanswer-laptop-a1", "o"), "type": "choice", "chose": "c", "over": "o"}
    assert queuestate.waiting_asks(fake_read(monkeypatch, [old], [always], [line])) == [old]   # a line resting on it was overturned


def test_an_ask_a_later_always_covers_leaves_the_queue(app):
    write_ask(app)
    write_ask(app, ask=LATER)
    status, draft = app.page.post("/api/asks/drafts", {"ask": LATER, "answer": "always"})
    assert app.sign(draft["id"])[0] == 200
    wait_for(lambda: queue_ids(app)[0] == [], "both asks to leave the queue")
    assert next_item(app) is None
    app.up.stop()
