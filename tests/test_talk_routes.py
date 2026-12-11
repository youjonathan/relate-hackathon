"""The talk box's routes (src/gatekeeper/talkwrites.py, wired in pageserver.py): switched off they answer like an
unknown address; switched on they answer a question from the plan through a stand-in for Anthropic (started in
this process, a made-up key, no real call), keep the turn on this laptop, draft a change as a suggestion,
record the turn through a real `up` and show it on a second copy after both sync.

Page servers run in this process on a port the system gives (never 8770)."""

import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from gatekeeper import assistant, hooks, pageserver, talk, talkrecords, talkwrites
from gatekeeper.pagedata import PageData
from talk_standin import StandIn
from test_always_on import wait_for
from test_changes import L, JONATHAN, first
import test_changes
from test_hooks import hook, sign
from test_talk_facts import AFTER_JONATHAN_BEFORE_MATTHEW, played_until
from test_talk_records import turns_of, world  # noqa: F401  (the team copies whose helpers may record talk turns)
from test_always_on import ups  # noqa: F401  (the `ups` fixture)

FAKE_KEY = "sk-ant-test-0123456789-talk-not-a-real-key"
WHO = "Who has not heard the change?"
CLIPBOARD_CHAT = "We are building a clipboard app. You paste earlier copies from the keyboard.\n- Keyboard row\n- Copy alerts"


class Live:
    """One page server in this process, in a thread."""

    def __init__(self, copy, person=JONATHAN):
        self.copy = copy
        self.server = pageserver.make_server(copy, 0, person)   # port 0: the system hands out one, no two runs can share it
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def request(self, method, path, body=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = raw if raw is not None else (b"" if body is None else json.dumps(body).encode("utf-8"))
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        c.putheader("Origin", f"http://localhost:{self.port}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(data)))
        c.endheaders()
        c.send(data)
        r = c.getresponse()
        text = r.read().decode("utf-8")
        c.close()
        assert "Traceback" not in text
        try:
            return r.status, json.loads(text), text
        except ValueError:
            return r.status, text, text

    def get(self, path):
        return self.request("GET", path)[:2]

    def post(self, path, body):
        return self.request("POST", path, body)[:2]

    def done(self, turn_id, timeout=60):
        """The turn once it is no longer being written."""
        def check():
            status, turn = self.get(f"/api/talk/{turn_id}")
            assert status == 200, turn
            return turn if turn["status"] != "writing" else None
        return wait_for(check, "the turn to be answered", timeout)

    def ask(self, text):
        status, body = self.post("/api/talk", {"asked": text})
        assert status == 202, body
        return self.done(body["id"])

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=10)
        self.server.server_close()
        self.server.data.close()


@pytest.fixture
def standin(monkeypatch):
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    yield s
    s.close()


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    """The saved example played to 11:05:00: version 2 is current and matthew-codex-1 has not heard it."""
    return played_until(tmp_path_factory.mktemp("example"), AFTER_JONATHAN_BEFORE_MATTHEW)


@pytest.fixture
def page(example, standin):
    """A page server on the example's copy, switch on; nothing it writes stays."""
    p = Live(example)
    yield p
    p.stop()
    import shutil
    for name in ("talk", "suggestions"):
        shutil.rmtree(example / name, ignore_errors=True)


def everything_under(folder) -> str:
    return "".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()) if folder.is_dir() else ""


# ---- the switch is off ------------------------------------------------------------------------

def test_switched_off_every_talk_address_answers_like_an_unknown_address(example, monkeypatch, off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = StandIn()
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    page = Live(example)
    try:
        assert pageserver.switches().get("talk") is False
        for method, path, body in (("GET", "/api/talk", None), ("GET", "/api/talk/", None),
                                   ("GET", "/api/talk/talkturn-jonathan-0123456789abcdef", None),
                                   ("GET", "/api/talk/anything", None), ("POST", "/api/talk", {"asked": WHO}),
                                   ("POST", "/api/talk/", {"asked": WHO})):
            unknown = "/api/nothing-here" + path[len("/api/talk"):]
            got = page.request(method, path, body)
            want = page.request(method, unknown, body)
            assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert page.get("/api/talk")[0] == 404 and page.post("/api/talk", {"asked": WHO})[0] == 405
        assert s.calls == 0
        assert not (example / "talk").exists() and not (example / "suggestions").exists()
        assert page.get("/api/switches") == (200, pageserver.switches()) and page.get("/api/switches")[1]["talk"] is False
        for path in ("/api/changes", "/api/helpers", "/api/assistant", "/api/suggestions", "/api/event"):
            assert page.get(path)[0] == 200, path
    finally:
        page.stop()
        s.close()


def test_the_dock_files_are_served_under_app_and_the_old_talk_screen_files_are_not(page):
    c = http.client.HTTPConnection("127.0.0.1", page.port, timeout=30)
    for name, kind in (("talk-chat.js", "text/javascript"), ("talk-dock.js", "text/javascript")):
        c.request("GET", f"/app/{name}", headers={"Host": f"localhost:{page.port}"})
        r = c.getresponse()
        body = r.read()
        assert r.status == 200 and r.getheader("Content-Type") == f"{kind}; charset=utf-8" and len(body) > 200, name
    for name in ("screen-talk.js", "screen-talk.css"):
        c.request("GET", f"/app/{name}", headers={"Host": f"localhost:{page.port}"})
        r = c.getresponse()
        r.read()
        assert r.status == 404, name
    c.close()


# ---- the switch is on, the saved example at 11:05 ----------------------------------------------

def test_who_has_not_heard_names_matthew_codex_1_with_the_line_it_rests_on(page, standin):
    first_listing = page.get("/api/talk")[1]
    assert first_listing["person"] == JONATHAN and first_listing["source"] == "key" and first_listing["turns"] == []
    assert first_listing["can_share"] is False and first_listing["why_not_shared"] == talkrecords.NOT_UP
    turn = page.ask(WHO)
    assert turn["status"] == "ready" and turn["reason"] == "" and turn["answered"] is True
    assert turn["by"] == JONATHAN and turn["mine"] is True and turn["asked"] == WHO and turn["version"] == "version-jonathan-2"
    sentence = next(s for s in turn["sentences"] if "matthew-codex-1" in s["text"])
    rests = [turn["rests_on"][i] for i in sentence["rests"]]
    assert any(r["kind"] == "Agent" and r["item"] == "agent-matthew-codex1" and "matthew-codex-1 has not heard version 2" in r["line"]
               and r["read"] == "GET /api/changes/version-jonathan-2" for r in rests), rests
    assert turn["drafted"] == "" and turn["draft"] is None
    # nothing could record it here: kept on this laptop only, with the reason
    assert turn["shared"] is False and turn["shared_reason"] == talkrecords.NOT_UP
    listing = page.get("/api/talk")[1]
    assert [t["id"] for t in listing["turns"]] == [turn["id"]]
    assert listing["coverage"] == "0 talk turns read from the graph, 1 kept on this laptop only"
    assert (page.copy / "talk" / f"{turn['id']}.json").is_file()
    assert standin.calls == 1
    assert FAKE_KEY not in everything_under(page.copy / "talk")


def test_a_question_the_plan_cannot_answer_gets_no_sentences(page):
    turn = page.ask("What will the weather be on Sunday?")
    assert turn["status"] == "ready" and turn["answered"] is False and turn["sentences"] == [] and turn["rests_on"] == []
    assert turn["drafted"] == "" and turn["draft"] is None


def test_drop_a_part_drafts_a_change_as_a_suggestion_and_confirms_nothing(page, monkeypatch):
    sent = []
    real = talkrecords.record_turn

    def spy(copy, turn_id, turn, person, **kw):
        sent.append((turn_id, turn["asked"]))
        return real(copy, turn_id, turn, person, **kw)
    monkeypatch.setattr(talkrecords, "record_turn", spy)
    before = page.get("/api/changes")
    turn = page.ask("Drop Laptop link")
    assert turn["status"] == "ready" and turn["answered"] is True
    assert turn["drafted"] == "Drop Laptop link." and turn["draft"]["status"] == "ready"
    status, sug = page.get(f"/api/suggestions/{turn['draft']['id']}")
    assert status == 200 and sug["kind"] == "talk" and sug["status"] == "ready" and sug["turn"] == turn["id"]
    assert sug["version"] == "version-jonathan-2" and sug["pasted"] == "Drop Laptop link" and sug["person"] == JONATHAN
    laptoplink = next(p["id"] for p in sug["state"]["parts"] if p["name"] == "Laptop link")
    assert sug["suggestion"]["sentence"] == "Drop Laptop link." and sug["suggestion"]["fits"] is True
    assert [p["keep"] for p in sug["suggestion"]["parts"] if p["part"] == laptoplink] == [False]
    assert all(p["keep"] for p in sug["suggestion"]["parts"] if p["part"] != laptoplink)
    assert page.get("/api/changes") == before
    assert sent == [(turn["id"], "Drop Laptop link")]
    assert any(s["id"] == turn["draft"]["id"] for s in page.get("/api/suggestions")[1]["suggestions"])


# ---- the refusals ------------------------------------------------------------------------------

def test_the_refusals(example, standin, monkeypatch, decides):
    nobody = Live(example, person=None)
    page = Live(example)
    try:
        status, body = nobody.post("/api/talk", {"asked": WHO})
        assert status == 503 and "without --person" in body["reason"]
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)   # make_server already holds the key out of the environment
        monkeypatch.setattr(assistant, "_HELD_KEY", "")
        status, body = page.post("/api/talk", {"asked": WHO})
        assert status == 503 and body["reason"] == talkwrites.NO_KEY
        listing = page.get("/api/talk")[1]
        assert listing["source"] == "none" and listing["turns"] == []
        monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
        assert page.post("/api/talk", {"asked": ""})[0] == 422
        assert page.post("/api/talk", {"asked": "  \n "})[0] == 422
        assert page.post("/api/talk", {"asked": "x" * 20001})[0] == 422
        assert page.post("/api/talk", {"asked": "a\x00b"})[0] == 422
        assert page.post("/api/talk", {"asked": "half an emoji \ud83d"})[0] == 422
        for bad in ({"asked": 5}, {}, {"asked": WHO, "more": 1}, {"ask": WHO}):
            assert page.post("/api/talk", bad)[0] == 400, bad
        assert page.request("POST", "/api/talk", raw=b"[1]")[0] == 400
        assert page.request("POST", "/api/talk", raw=b"not json")[0] == 400
        assert page.get("/api/talk/talkturn-jonathan-0123456789abcdef")[0] == 404
        assert page.get("/api/talk/..%2Fsecret")[0] == 404 and page.get("/api/talk/NOPE")[0] == 404
        assert standin.calls == 0 and not (example / "talk").exists()
    finally:
        nobody.stop()
        page.stop()


def test_a_question_of_1000_characters_is_answered(page, decides):
    turn = page.ask("w" * 1000)
    assert turn["status"] == "ready" and turn["answered"] is False


def test_the_fourth_question_at_once_is_refused_and_the_three_are_answered(page, standin, decides):
    gate = threading.Event()
    answer = standin.answer
    standin.answer = lambda path, body: (gate.wait(60), answer(path, body))[1]
    try:
        ids = []
        for n in range(3):
            status, body = page.post("/api/talk", {"asked": f"{WHO} {n}"})
            assert status == 202, body
            ids.append(body["id"])
        wait_for(lambda: standin.calls == 3, "three calls to reach the stand-in")
        assert all(page.get(f"/api/talk/{i}")[1]["status"] == "writing" for i in ids)
        status, body = page.post("/api/talk", {"asked": "one too many"})
        assert status == 429 and "already being answered" in body["reason"]
        assert len(page.get("/api/talk")[1]["turns"]) == 3
    finally:
        gate.set()
    for i in ids:
        assert page.done(i)["status"] == "ready"
    status, body = page.post("/api/talk", {"asked": WHO})   # room again
    assert status == 202, body
    page.done(body["id"])   # answered before the test ends: a turn still being written would land in the next test's talk folder


@pytest.mark.parametrize("mode, line", [("401", "Anthropic did not accept the key this page server has."),
                                        ("429", "Anthropic is busy or the key has used its limit. Try again in a minute."),
                                        ("500", "Anthropic could not answer (code 500). Try again in a minute."),
                                        ("refusal", talk.REFUSED), ("max_tokens", talk.TOO_LONG),
                                        ("garbage", "Anthropic's answer could not be read.")])
def test_a_failed_model_call_is_one_plain_line_and_holds_no_key(page, standin, capsys, mode, line):
    standin.mode = mode
    turn = page.ask(WHO)
    assert turn["status"] == "failed" and turn["reason"] == line and turn["sentences"] == [] and turn["draft"] is None
    assert "suggestion" not in turn["reason"] and "shorter text" not in turn["reason"]
    listing = page.request("GET", "/api/talk")[2]
    assert FAKE_KEY not in listing and FAKE_KEY not in json.dumps(turn)
    assert FAKE_KEY not in everything_under(page.copy / "talk") and FAKE_KEY not in everything_under(page.copy / "suggestions")
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out and FAKE_KEY not in out.err
    assert page.get("/api/talk")[1]["coverage"] == "0 talk turns read from the graph"   # a failed turn is not "kept"


def test_a_turn_still_writing_that_no_thread_owns_is_reported_failed(page):
    stray = page.copy / "talk" / "talkturn-jonathan-aaaaaaaaaaaaaaaa.json"
    stray.parent.mkdir(exist_ok=True)
    stray.write_text(json.dumps({"id": "talkturn-jonathan-aaaaaaaaaaaaaaaa", "at": "2026-11-28T11:00:00Z", "by": JONATHAN,
                                 "asked": WHO, "status": "writing"}), encoding="utf-8")
    status, turn = page.get("/api/talk/talkturn-jonathan-aaaaaaaaaaaaaaaa")
    assert status == 200 and turn["status"] == "failed" and turn["reason"] == "The page server stopped before the answer came."
    assert page.get("/api/talk")[1]["turns"][0]["status"] == "failed"


# ---- two copies, a real `up` on each -------------------------------------------------------------

def graph_rows(root, statement):
    data = PageData(root)
    try:
        return data._read(lambda: data._rows(statement))
    finally:
        data.close()


def test_a_question_on_one_copy_shows_on_the_other_with_no_draft(world, ups, standin):  # noqa: F811
    up_a = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up_a, first())
    hook(world, "SessionStart", "tell", extra={"source": "startup"})
    ups(world.cloud, world.shared, test_changes.C, every="0.3").ready()
    wait_for(lambda: graph_rows(world.cloud, "MATCH (v:Version) RETURN v.id AS id"), "version 1 on the cloud copy", 60)
    a, b = Live(world.laptop, "jonathan"), Live(world.cloud, "emma")
    try:
        assert a.get("/api/talk")[1]["can_share"] is True and a.get("/api/talk")[1]["why_not_shared"] == ""
        turn = a.ask("What will the weather be on Sunday?")
        assert turn["status"] == "ready" and turn["answered"] is False, turn
        assert turn["shared"] is True and turn["shared_reason"] == "", turn["shared_reason"]
        # this copy's plan has no line that names the part, so the stand-in is told what to answer
        data = PageData(world.laptop)
        try:
            state = talk.state_for(data)
        finally:
            data.close()
        gone = next(p for p in state["parts"] if p["name"] == "History")
        standin.reply = {"answered": True, "sentences": [{"text": "History would be dropped.", "facts": ["f1"]}],
                         "wants_change": True,
                         "change": {"fits": True, "why_not": "", "sentence": "Drop History.", "reason": "A person asked.",
                                    "product": state["product"] or "A product.", "new_parts": [],
                                    "parts": [{"part": p["id"], "keep": p["id"] != gone["id"],
                                               "drop_reason": "" if p["id"] != gone["id"] else "A person asked.", "quote": ""}
                                              for p in state["parts"] if p["under"] is None]}}
        dropped = a.ask("Drop History")
        assert dropped["status"] == "ready" and dropped["answered"] is True, dropped
        assert dropped["draft"]["status"] == "ready" and dropped["shared"] is True, dropped["shared_reason"]
        assert a.get(f"/api/suggestions/{dropped['draft']['id']}")[1]["kind"] == "talk"
        # the drafted change is not a change: only turns were added to the graph
        assert [r["id"] for r in graph_rows(world.laptop, "MATCH (v:Version) RETURN v.id AS id")] == ["version-laptop-v1"]
        mine = a.get("/api/talk")[1]
        assert [t["id"] for t in mine["turns"]] == [turn["id"], dropped["id"]] and all(t["shared"] for t in mine["turns"])
        assert mine["coverage"] == "2 talk turns read from the graph"
        def arrived():
            got = b.get("/api/talk")[1]
            return got if len(got["turns"]) == 2 else None
        theirs = wait_for(arrived, "both turns on the other copy", 60)
        assert theirs["person"] == "emma" and theirs["source"] == "key"
        seen = {t["id"]: t for t in theirs["turns"]}
        d = seen[dropped["id"]]
        assert d["by"] == "jonathan" and d["mine"] is False and d["status"] == "ready" and d["asked"] == "Drop History"
        assert d["answered"] is True and d["shared"] is True and d["draft"] is None
        assert d["drafted"] == "Drop History." and d["sentences"] and d["rests_on"]
        assert [s["text"] for s in d["sentences"]] == [s["text"] for s in dropped["sentences"]]
        assert [r["line"] for r in d["rests_on"]] == [r["line"] for r in dropped["rests_on"]] and all("read" not in r for r in d["rests_on"])
        assert seen[turn["id"]]["answered"] is False and seen[turn["id"]]["sentences"] == []
        assert b.get(f"/api/talk/{dropped['id']}")[1]["by"] == "jonathan"
        assert not (world.cloud / "talk").exists()   # nothing of it is a file on the other laptop
    finally:
        a.stop()
        b.stop()


# ---- a first plan, when there is none -----------------------------------------------------------

def test_a_question_of_20000_characters_is_taken_and_one_of_20001_is_refused(page, decides):
    status, body = page.post("/api/talk", {"asked": "w" * 20001})
    assert status == 422 and "20000" in body["reason"]
    turn = page.ask("w" * 20000)
    assert turn["status"] == "ready" and turn["asked"] == "w" * 20000 and turn["answered"] is False


def test_no_version_a_first_plan_is_drafted_as_a_suggestion_and_nothing_is_confirmed(world, standin):  # noqa: F811
    world.open(world.laptop)   # makes the graph, which holds no version
    world.close_all()
    page = Live(world.laptop)
    try:
        assert page.get("/api/talk")[1]["has_plan"] is False
        before = page.get("/api/changes")
        assert before[0] == 200 and before[1]["changes"] == []
        turn = page.ask(CLIPBOARD_CHAT)
        assert turn["status"] == "ready" and turn["answered"] is True and turn["version"] == ""
        assert turn["drafted"] == "We are building a clipboard app."
        assert turn["draft"]["status"] == "ready" and turn["draft"]["first"] is True
        assert [r["line"] for r in turn["rests_on"]] == [talk.NO_PLAN]
        status, sug = page.get(f"/api/suggestions/{turn['draft']['id']}")
        assert status == 200 and sug["kind"] == "talk" and sug["first"] is True and sug["version"] == ""
        assert sug["status"] == "ready" and sug["turn"] == turn["id"] and sug["pasted"] == CLIPBOARD_CHAT
        assert sug["person"] == JONATHAN and sug["state"] is None
        plan = sug["suggestion"]
        assert plan["idea"] == "a clipboard app" and plan["reason"] == ""
        assert plan["sentence"] == "We are building a clipboard app."
        assert plan["product"] == "We are building a clipboard app. You paste earlier copies from the keyboard."
        assert [(p["title"], p["description"], p["quote"]) for p in plan["parts"]] == [
            ("Keyboard row", "", ""), ("Copy alerts", "", "")]
        assert page.get("/api/changes") == before   # nothing confirmed
        listing = page.get("/api/talk")[1]
        assert listing["has_plan"] is False and [t["id"] for t in listing["turns"]] == [turn["id"]]
        assert listing["turns"][0]["draft"] == {"id": sug["id"], "status": "ready", "first": True}
        assert any(s["id"] == sug["id"] for s in page.get("/api/suggestions")[1]["suggestions"])
        assert standin.calls == 1 and "plan" in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
        assert FAKE_KEY not in everything_under(world.laptop / "talk") + everything_under(world.laptop / "suggestions")
    finally:
        page.stop()


def test_a_copy_with_a_version_drafts_no_first_plan_from_the_same_words(page, standin):
    assert page.get("/api/talk")[1]["has_plan"] is True
    before = page.get("/api/changes")
    turn = page.ask(CLIPBOARD_CHAT)
    assert turn["status"] == "ready" and turn["answered"] is False and turn["draft"] is None
    assert turn["drafted"] == "" and turn["version"] == "version-jonathan-2"
    assert "wants_plan" not in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
    assert page.get("/api/changes") == before
    assert page.get("/api/suggestions")[1]["suggestions"] == []


def test_a_pasted_chat_is_kept_whole_here_and_recorded_by_its_first_1000_characters(world, ups, standin):  # noqa: F811
    ups(world.laptop, world.shared, L, every="0.3").ready()
    page = Live(world.laptop)
    try:
        chat = CLIPBOARD_CHAT + "\n" + " ".join(f"chatter{i}" for i in range(1500))
        assert 1000 < len(chat) <= 20000
        turn = page.ask(chat)
        assert turn["status"] == "ready" and turn["shared"] is True, turn["shared_reason"]
        assert turn["asked"] == chat and turn["draft"]["first"] is True
        assert json.loads((world.laptop / "talk" / f"{turn['id']}.json").read_text(encoding="utf-8"))["asked"] == chat
        assert page.get(f"/api/suggestions/{turn['draft']['id']}")[1]["pasted"] == chat
        recorded = next(t for t in turns_of(world.laptop)[0] if t["id"] == turn["id"])
        assert len(recorded["asked"]) <= 1000 and recorded["asked"].endswith("…") and len(recorded["asked"]) > 980
        assert chat.startswith(recorded["asked"][:-1]) and chat[len(recorded["asked"]) - 1] in " \n"
        assert recorded["drafted"] == "We are building a clipboard app."
        assert [r["id"] for r in graph_rows(world.laptop, "MATCH (v:Version) RETURN v.id AS id")] == []
    finally:
        page.stop()


# ---- handing a part to a laptop -----------------------------------------------------------------

MATCH = "choice-laptop-history"
HAND = "Hand History to laptop's laptop"
LINE_HAND = "Hand “History” to laptop's laptop."
LINE_BACK = "Take “History” back from every laptop."
BRIEF = "History is a part of the plan. Done when it works."


def handouts_in_graph(root):
    return graph_rows(root, "MATCH (h:Handout)-[:HANDS]->(c:Choice) RETURN h.id AS id, h.laptop AS laptop, h.by AS by, "
                            "h.why AS why, h.brief AS brief, c.id AS part ORDER BY h.at, h.id")


def replaces_in_graph(root):
    return [(r["a"], r["b"]) for r in graph_rows(root, "MATCH (a:Handout)-[:REPLACES]->(b:Handout) RETURN a.id AS a, b.id AS b")]


def last_user_message(standin) -> str:
    return standin.seen[-1][2]["messages"][0]["content"]


def test_a_handout_is_offered_then_recorded_on_a_click_and_replaced_by_a_take_back(world, ups, standin):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    page = Live(world.laptop)
    try:
        assert page.get("/api/talk")[1]["handouts"] == []
        turn = page.ask(HAND)
        assert turn["status"] == "ready" and turn["answered"] is True
        assert turn["offer"] == {"part": MATCH, "laptop": "laptop", "line": LINE_HAND, "brief": BRIEF} and turn["handout"] is None
        assert "handout" in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
        assert handouts_in_graph(world.laptop) == []   # the model recorded nothing
        status, got = page.post(f"/api/talk/{turn['id']}/handout", {})
        assert status == 200 and got["ok"] is True and got["handout"].startswith("handout-laptop-"), got
        (row,) = handouts_in_graph(world.laptop)
        assert (row["id"], row["laptop"], row["by"], row["part"]) == (got["handout"], "laptop", JONATHAN, MATCH)
        assert row["why"] == f"Asked for in Talk: “{HAND}”"
        shown = page.get(f"/api/talk/{turn['id']}")[1]
        assert shown["offer"] is None and shown["handout"] == {"id": got["handout"], "part": MATCH, "laptop": "laptop", "brief": BRIEF}
        assert page.get("/api/talk")[1]["turns"][0]["handout"]["id"] == got["handout"]
        listing = page.get("/api/talk")[1]["handouts"]
        assert [{k: v for k, v in h.items() if k != "at"} for h in listing] == [
            {"part": MATCH, "name": "History", "laptop": "laptop", "by": JONATHAN, "why": row["why"]}]
        assert listing[0]["at"].endswith("Z")
        # used once
        status, again = page.post(f"/api/talk/{turn['id']}/handout", {})
        assert status == 409 and again["ok"] is False and len(handouts_in_graph(world.laptop)) == 1
        # the next question's facts carry the handout
        page.ask("What will the weather be on Sunday?")
        assert f"“History” is handed to laptop's laptop: Asked for in Talk: “{HAND}” (Jonathan asked for it)" in last_user_message(standin)
        # a take back replaces the one in force
        back = page.ask("take History back")
        assert back["offer"] == {"part": MATCH, "laptop": "", "line": LINE_BACK, "brief": ""}
        status, got2 = page.post(f"/api/talk/{back['id']}/handout", {})
        assert status == 200
        assert [r["id"] for r in handouts_in_graph(world.laptop)] == [got["handout"], got2["handout"]] or len(handouts_in_graph(world.laptop)) == 2
        assert replaces_in_graph(world.laptop) == [(got2["handout"], got["handout"])]
        (now,) = page.get("/api/talk")[1]["handouts"]
        assert now["laptop"] == "" and now["by"] == JONATHAN and now["part"] == MATCH
        page.ask("What will the weather be on Sunday?")
        assert "“History” was taken back from every laptop (Jonathan asked for it)." in last_user_message(standin)
        assert FAKE_KEY not in everything_under(world.laptop / "talk")
        assert page.get("/api/changes")[1]["changes"][0]["id"] == "version-laptop-v1"   # nothing of the plan moved
    finally:
        page.stop()


def test_the_click_records_the_offers_brief_or_the_persons_edit_and_an_over_long_one_is_422(world, ups, standin):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    page = Live(world.laptop)
    try:
        plain = page.ask(HAND)
        assert page.post(f"/api/talk/{plain['id']}/handout", {})[0] == 200   # no brief in the body: the offer's
        edited = page.ask(HAND)
        status, body = page.post(f"/api/talk/{edited['id']}/handout", {"brief": "x" * 2001})
        assert status == 422 and body["ok"] is False and "2001 characters" in body["reason"] and "\n" not in body["reason"]
        assert page.post(f"/api/talk/{edited['id']}/handout", {"brief": 4})[0] == 422
        assert page.post(f"/api/talk/{edited['id']}/handout", {"words": "x"})[0] == 400
        assert len(handouts_in_graph(world.laptop)) == 1   # nothing recorded by the refused ones
        status, got = page.post(f"/api/talk/{edited['id']}/handout", {"brief": "  My own brief.\nSecond line.  "})
        assert status == 200, got
        assert sorted(r["brief"] for r in handouts_in_graph(world.laptop)) == sorted([BRIEF, "My own brief.\nSecond line."])
        assert page.get(f"/api/talk/{edited['id']}")[1]["handout"]["brief"] == "My own brief.\nSecond line."
        back = page.ask("take History back")
        back_id = page.post(f"/api/talk/{back['id']}/handout", {"brief": "ignored"})[1]["handout"]
        assert [r["brief"] for r in handouts_in_graph(world.laptop) if r["id"] == back_id] == [""]
    finally:
        page.stop()


def test_a_handout_turn_on_the_laptop_that_did_not_ask_shows_no_offer_and_no_button(world, ups, standin):  # noqa: F811
    up_a = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up_a, first())
    hook(world, "SessionStart", "tell", extra={"source": "startup"})
    ups(world.cloud, world.shared, test_changes.C, every="0.3").ready()
    wait_for(lambda: graph_rows(world.cloud, "MATCH (v:Version) RETURN v.id AS id"), "version 1 on the cloud copy", 60)
    a, b = Live(world.laptop, "jonathan"), Live(world.cloud, "emma")
    try:
        turn = a.ask(HAND)
        assert turn["offer"]["line"] == LINE_HAND and turn["shared"] is True
        status, got = a.post(f"/api/talk/{turn['id']}/handout", {})
        assert status == 200, got
        seen = wait_for(lambda: next((t for t in b.get("/api/talk")[1]["turns"] if t["id"] == turn["id"]), None),
                        "the turn on the other copy", 60)
        assert seen["offer"] is None and seen["handout"] is None
        theirs = wait_for(lambda: b.get("/api/talk")[1]["handouts"] or None, "the handout on the other copy", 60)
        assert [(h["part"], h["name"], h["laptop"], h["by"]) for h in theirs] == [(MATCH, "History", "laptop", "jonathan")]
        assert b.post(f"/api/talk/{turn['id']}/handout", {})[0] == 404   # the turn file is on the asking laptop only
    finally:
        a.stop()
        b.stop()


def test_the_handout_refusals_with_no_up_no_person_no_offer_and_an_unknown_turn(example, standin):
    page, nobody = Live(example), Live(example, person=None)
    try:
        turn = page.ask("Hand Laptop link to jonathan's laptop")
        assert turn["offer"]["line"] == "Hand “Laptop link” to jonathan's laptop."
        status, body = page.post(f"/api/talk/{turn['id']}/handout", {})
        assert status == 503 and body["ok"] is False and "All-Nighter is not running" in body["reason"]
        assert page.get(f"/api/talk/{turn['id']}")[1]["offer"] is not None   # still open
        plain = page.ask(WHO)
        assert plain["offer"] is None and plain["handout"] is None
        assert page.post(f"/api/talk/{plain['id']}/handout", {})[0] == 409
        assert page.post("/api/talk/talkturn-jonathan-0123456789abcdef/handout", {})[0] == 404
        assert page.post("/api/talk/NOPE/handout", {})[0] == 404
        assert nobody.post(f"/api/talk/{turn['id']}/handout", {})[0] == 503
        assert page.post(f"/api/talk/{turn['id']}/handout", {"laptop": "cloud"})[0] == 400
        assert page.request("POST", f"/api/talk/{turn['id']}/handout", raw=b"not json")[0] == 400
        assert page.get(f"/api/talk/{turn['id']}/handout")[0] == 404
    finally:
        page.stop()
        nobody.stop()
        import shutil
        for name in ("talk", "suggestions"):
            shutil.rmtree(example / name, ignore_errors=True)


def test_the_listing_has_handouts_and_it_is_empty_when_there_are_none(page):
    got = page.get("/api/talk")[1]
    assert got["handouts"] == [] and got["has_plan"] is True


def test_a_bad_offer_from_the_model_is_dropped_and_the_answer_stands(page, standin):
    standin.reply = {"answered": True, "sentences": [{"text": "Laptop link go to matthew's laptop.", "facts": ["f1"]}],
                     "wants_change": False, "change": talk_empty_change(),
                     "handout": {"wants": True, "part": "choice-jonathan-laptoplink", "laptop": "nobody-at-all", "brief": ""}}
    turn = page.ask("Hand Laptop link to nobody-at-all")
    assert turn["status"] == "ready" and turn["answered"] is True and turn["offer"] is None and turn["handout"] is None
    assert page.post(f"/api/talk/{turn['id']}/handout", {})[0] == 409


def talk_empty_change():
    from talk_standin import EMPTY_CHANGE
    return dict(EMPTY_CHANGE)


def test_switched_off_the_handout_address_answers_like_an_unknown_address(example, monkeypatch, off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = StandIn()
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    page = Live(example)
    try:
        for path in ("/api/talk/talkturn-jonathan-0123456789abcdef/handout", "/api/talk/anything/handout", "/api/talk/x/handout/"):
            unknown = "/api/nothing-here" + path[len("/api/talk"):]
            for method, body in (("POST", {}), ("GET", None)):
                got, want = page.request(method, path, body), page.request(method, unknown, body)
                assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert page.post("/api/talk/x/handout", {})[0] == 405
        unchanged = page.request("GET", "/api/talk"), page.request("GET", "/api/nothing-here")
        assert unchanged[0][0] == 404 and unchanged[0][2] == unchanged[1][2]
        assert s.calls == 0 and not (example / "talk").exists()
    finally:
        page.stop()
        s.close()


# ---- a copy whose kinds have no handouts yet ------------------------------------------------------

OLD_FILE = Path(__file__).resolve().parent / "fixtures" / "team-before-talk.toml"


@pytest.fixture
def old_world(tmp_path, monkeypatch):
    from gatekeeper import hooks, keys, research
    from gatekeeper.copy import Copy, install_slip
    from test_research_notes import helper_slip_text
    assert b"Handout" not in OLD_FILE.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = test_changes.World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], [x for x in (hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1] + tuple(research.SLIP_LINES[:-len(research.SHELF_SLIP_LINES)])) if "Option" not in x.split()], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_a_copy_without_handouts_in_its_kinds_still_answers_with_no_offer_and_no_handouts(old_world, ups, standin):
    sign(old_world, ups(old_world.laptop, old_world.shared, L, every="30").ready(), first())
    page = Live(old_world.laptop)
    try:
        assert page.get("/api/talk")[1]["handouts"] == []
        turn = page.ask(HAND)
        assert turn["status"] == "ready" and turn["offer"] is None and turn["handout"] is None
        assert "handout" not in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
        assert page.ask("What will the weather be on Sunday?")["answered"] is False
        assert page.post(f"/api/talk/{turn['id']}/handout", {})[0] == 409
    finally:
        page.stop()


# ---- who a turn is for, and the parts it mentions ---------------------------------------------------

def turn_rows(root, statement):
    return graph_rows(root, statement)


FOR_ROWS = "MATCH (t:TalkTurn)-[:FOR]->(p:Person) RETURN t.id AS turn, p.name AS name ORDER BY t.id, p.name"
MENTION_ROWS = "MATCH (t:TalkTurn)-[:MENTIONS]->(c:Choice) RETURN t.id AS turn, c.id AS part ORDER BY t.id, c.id"


def test_an_answer_is_for_the_asker_and_ask_everyone_records_no_for_link(world, ups, standin):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    page = Live(world.laptop)
    try:
        mine = page.ask(WHO)
        assert mine["shared"] is True, mine["shared_reason"]
        assert mine["for"] == [JONATHAN] and mine["kind"] == "asked"
        everyone = page.post("/api/talk", {"asked": WHO + " (everyone)", "everyone": True})
        assert everyone[0] == 202
        wide = page.done(everyone[1]["id"])
        assert wide["shared"] is True and wide["for"] == [] and wide["kind"] == "asked"
        assert [(r["turn"], r["name"]) for r in turn_rows(world.laptop, FOR_ROWS)] == [(mine["id"], JONATHAN)]
        by_id = {t["id"]: t for t in page.get("/api/talk")[1]["turns"]}
        assert by_id[mine["id"]]["for"] == [JONATHAN] and by_id[wide["id"]]["for"] == []
        assert all(t["kind"] == "asked" for t in by_id.values())
        assert page.get(f"/api/talk/{wide['id']}")[1]["for"] == []
        for bad in ({"asked": WHO, "everyone": "yes"}, {"asked": WHO, "everyone": 1}, {"asked": WHO, "everyone": None}):
            assert page.post("/api/talk", bad)[0] == 400, bad
        assert page.post("/api/talk", {"asked": WHO, "everyone": False})[0] == 202
    finally:
        page.stop()


def test_a_drafted_change_is_for_everyone_a_handout_offer_for_the_asker_and_that_laptops_people(world, ups, standin):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    page = Live(world.laptop)
    try:
        assert page.server.talk._people_of("laptop") == [JONATHAN] and page.server.talk._people_of("cloud") == []
        data = PageData(world.laptop)   # this copy's plan has no line that names the part, so the stand-in is told what to answer
        try:
            state = talk.state_for(data)
        finally:
            data.close()
        gone = next(p for p in state["parts"] if p["name"] == "History")
        standin.reply = {"answered": True, "sentences": [{"text": "History would be dropped.", "facts": ["f1"]}],
                         "wants_change": True,
                         "change": {"fits": True, "why_not": "", "sentence": "Drop History.", "reason": "A person asked.",
                                    "product": state["product"] or "A product.", "new_parts": [],
                                    "parts": [{"part": p["id"], "keep": p["id"] != gone["id"],
                                               "drop_reason": "" if p["id"] != gone["id"] else "A person asked.", "quote": ""}
                                              for p in state["parts"] if p["under"] is None]}}
        drop = page.ask("Drop History")
        standin.reply = None
        assert drop["draft"] is not None, drop
        assert drop["shared"] is True and drop["for"] == [], drop["shared_reason"]
        hand = page.ask(HAND)
        assert hand["offer"]["laptop"] == "laptop" and hand["shared"] is True and hand["for"] == [JONATHAN]
        rows = [(r["turn"], r["name"]) for r in turn_rows(world.laptop, FOR_ROWS)]
        assert rows == [(hand["id"], JONATHAN)]
        back = page.ask("take History back")   # a take back has no laptop: for the asker alone
        assert back["offer"]["laptop"] == "" and back["for"] == [JONATHAN]
    finally:
        page.stop()


def test_the_people_who_are_not_a_person_in_the_plan_are_left_out_and_never_stop_the_turn(world, ups, standin, monkeypatch):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    page = Live(world.laptop)
    try:
        monkeypatch.setattr(page.server.talk, "_people_of", lambda laptop: ["emma", JONATHAN, "zed"])
        hand = page.ask(HAND)
        assert hand["shared"] is True, hand["shared_reason"]
        assert hand["for"] == [JONATHAN]
        assert [r["name"] for r in turn_rows(world.laptop, FOR_ROWS)] == [JONATHAN]
    finally:
        page.stop()


def test_a_turn_mentions_each_live_part_whose_title_is_in_the_question_or_the_answer(world, ups, standin):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    page = Live(world.laptop)
    try:
        said = page.ask("Why is HISTORY in the plan? Who has not heard it?")
        assert said["shared"] is True, said["shared_reason"]
        other = page.ask("What will the weather be on Sunday?")
        assert [(r["turn"], r["part"]) for r in turn_rows(world.laptop, MENTION_ROWS)] == [(said["id"], MATCH)]
        assert other["shared"] is True
        # an answer that names a part counts too
        standin.reply = {"answered": True, "sentences": [{"text": "History is in the plan.", "facts": ["f1"]}],
                         "wants_change": False, "change": talk_empty_change(),
                         "handout": {"wants": False, "part": "", "laptop": "", "brief": ""},
                         "message": {"wants": False, "agent": "", "words": ""}}
        named = page.ask("Anything about the weather?")
        assert (named["id"], MATCH) in [(r["turn"], r["part"]) for r in turn_rows(world.laptop, MENTION_ROWS)]
    finally:
        page.stop()


def test_an_older_turn_with_no_kind_reads_as_asked_and_an_older_file_reads_as_for_everyone(example, standin):
    folder = example / "talk"
    folder.mkdir(exist_ok=True)
    old = folder / "talkturn-jonathan-bbbbbbbbbbbbbbbb.json"
    old.write_text(json.dumps({"id": "talkturn-jonathan-bbbbbbbbbbbbbbbb", "at": "2026-11-28T11:00:00Z", "by": JONATHAN, "asked": WHO,
                               "status": "ready", "answered": False, "sentences": [], "rests_on": []}), encoding="utf-8")
    page = Live(example)
    try:
        (t,) = page.get("/api/talk")[1]["turns"]
        assert t["kind"] == "asked" and t["for"] == [] and t["message"] is None and t["message_offer"] is None
    finally:
        page.stop()
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


# ---- a message to one named agent ---------------------------------------------------------------

AGENT = "agent-laptop-1"
TELL = "Tell agent-laptop-1 to check the alert text"
WORDS = "Please check the alert text."
MESSAGE_ROWS = ("MATCH (m:Message)-[:SENT_TO]->(a:Agent) OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
                "RETURN m.id AS id, m.by AS by, m.words AS words, a.id AS agent, t.id AS turn ORDER BY m.id")


def with_agent(world, ups, up=None):  # noqa: F811
    """Version 1 signed and one AI helper, working for jonathan, known to the copy."""
    up = up or ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": AGENT,
                      "fields": {"name": "laptop helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    assert up.submit({"action": "add_link", "link": "WORKS_FOR", "from_id": AGENT,
                      "to_id": hooks.named_id(world.laptop, "Person", JONATHAN)})["outcome"]["outcome"] == "accepted"
    return up


def hear_and_say_back(up, message, line):
    hid = hooks.heard_item_id("laptop", AGENT, message)
    for step in ({"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}},
                 {"action": "add_link", "link": "HEARD", "from_id": AGENT, "to_id": hid},
                 {"action": "add_link", "link": "OF", "from_id": hid, "to_id": message}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step
    sid = hooks.said_item_id("laptop", AGENT, message)
    for step in ({"action": "add_item", "kind": "SaidBack", "item_id": sid, "fields": {"line": line}},
                 {"action": "add_link", "link": "SAID", "from_id": AGENT, "to_id": sid},
                 {"action": "add_link", "link": "OF", "from_id": sid, "to_id": message}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step


def test_a_message_is_offered_then_recorded_on_a_click_and_shows_where_it_stands(world, ups, standin):  # noqa: F811
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        turn = page.ask(TELL)
        assert turn["status"] == "ready" and turn["answered"] is True and turn["shared"] is True, turn["shared_reason"]
        assert turn["message_offer"] == {"agent": AGENT, "name": "laptop helper", "words": "Check the alert text"}
        assert turn["message"] is None and turn["offer"] is None
        assert "message" in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
        assert graph_rows(world.laptop, MESSAGE_ROWS) == []   # the model recorded nothing
        assert turn["for"] == [JONATHAN]   # the agent's person is jonathan, who asked
        status, got = page.post(f"/api/talk/{turn['id']}/message", {"words": f"  {WORDS}  "})
        assert status == 200 and got["ok"] is True and got["message"].startswith("message-laptop-"), got
        (row,) = graph_rows(world.laptop, MESSAGE_ROWS)
        assert (row["id"], row["by"], row["words"], row["agent"], row["turn"]) == (got["message"], JONATHAN, WORDS, AGENT, turn["id"])
        sent = {"id": got["message"], "agent": AGENT, "name": "laptop helper", "words": WORDS, "by": JONATHAN,
                "heard_at": None, "said_back": None}
        shown = page.get(f"/api/talk/{turn['id']}")[1]
        assert shown["message"] == sent and shown["message_offer"] is None
        assert page.get("/api/talk")[1]["turns"][0]["message"] == sent
        again = page.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})
        assert again[0] == 409 and again[1]["ok"] is False and len(graph_rows(world.laptop, MESSAGE_ROWS)) == 1
        # the agent hears it and says back one line: the turn shows both, and the next question's facts say so
        hear_and_say_back(up, got["message"], "Done: the alert text now says 7 pm.")
        done = wait_for(lambda: (m if (m := page.get(f"/api/talk/{turn['id']}")[1]["message"])["said_back"] else None),
                        "the message to show it was heard and said back", 60)
        assert done["heard_at"].endswith("Z") and done["said_back"]["line"] == "Done: the alert text now says 7 pm."
        page.ask("What will the weather be on Sunday?")
        said = last_user_message(standin)
        assert f"Jonathan sent laptop helper a message at " in said and f"“{WORDS}”. It heard it at " in said
        assert "It said back: “Done: the alert text now says 7 pm.”" in said
        assert FAKE_KEY not in everything_under(world.laptop / "talk")
        assert page.get("/api/changes")[1]["changes"][0]["id"] == "version-laptop-v1"   # nothing of the plan moved
    finally:
        page.stop()


def test_the_message_on_the_laptop_that_did_not_ask_shows_no_offer_and_no_button(world, ups, standin):  # noqa: F811
    up_a = ups(world.laptop, world.shared, L, every="0.3").ready()
    with_agent(world, ups, up_a)
    hook(world, "SessionStart", "tell", extra={"source": "startup"})
    ups(world.cloud, world.shared, test_changes.C, every="0.3").ready()
    wait_for(lambda: graph_rows(world.cloud, "MATCH (v:Version) RETURN v.id AS id"), "version 1 on the cloud copy", 60)
    a, b = Live(world.laptop, "jonathan"), Live(world.cloud, "emma")
    try:
        turn = a.ask(TELL)
        assert turn["shared"] is True and turn["message_offer"]["agent"] == AGENT
        status, got = a.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})
        assert status == 200, got
        seen = wait_for(lambda: next((t for t in b.get("/api/talk")[1]["turns"]
                                      if t["id"] == turn["id"] and t["message"]), None), "the message on the other copy", 60)
        assert seen["message_offer"] is None and seen["offer"] is None and seen["mine"] is False
        assert seen["message"] == {"id": got["message"], "agent": AGENT, "name": "laptop helper", "words": WORDS,
                                   "by": "jonathan", "heard_at": None, "said_back": None}
        assert seen["for"] == ["jonathan"] and seen["kind"] == "asked"
        assert b.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})[0] == 404   # the turn file is on the asking laptop only
        assert not (world.cloud / "talk").exists()
    finally:
        a.stop()
        b.stop()


def test_the_message_refusals(world, ups, standin):  # noqa: F811
    with_agent(world, ups)
    page, nobody = Live(world.laptop), Live(world.laptop, person=None)
    try:
        turn = page.ask(TELL)
        plain = page.ask(WHO)
        assert plain["message_offer"] is None
        assert page.post(f"/api/talk/{plain['id']}/message", {"words": WORDS})[0] == 409
        for words in ("", "  \n ", "w" * 501, "a\x00b", "a\x07b"):
            status, body = page.post(f"/api/talk/{turn['id']}/message", {"words": words})
            assert status == 422 and body["ok"] is False and "500 characters" in body["reason"], (words, status)
        assert page.post(f"/api/talk/{turn['id']}/message", {"words": "w" * 500})[0] == 200
        fresh = page.ask(TELL)
        for bad in ({}, {"words": 5}, {"words": None}, {"words": WORDS, "agent": "x"}, {"word": WORDS}):
            assert page.post(f"/api/talk/{fresh['id']}/message", bad)[0] == 400, bad
        assert page.request("POST", f"/api/talk/{fresh['id']}/message", raw=b"not json")[0] == 400
        assert page.post("/api/talk/talkturn-jonathan-0123456789abcdef/message", {"words": WORDS})[0] == 404
        assert page.post("/api/talk/NOPE/message", {"words": WORDS})[0] == 404
        assert page.get(f"/api/talk/{fresh['id']}/message")[0] == 404
        assert nobody.post(f"/api/talk/{fresh['id']}/message", {"words": WORDS})[0] == 503
        assert page.get(f"/api/talk/{fresh['id']}")[1]["message_offer"] is not None   # still open
        assert len(graph_rows(world.laptop, MESSAGE_ROWS)) == 1
    finally:
        page.stop()
        nobody.stop()


def test_a_message_with_no_gatekeeper_running_is_a_503_and_the_offer_stays_open(example, standin):
    page = Live(example)
    try:
        turn = page.ask("Tell matthew-codex-1 to check the alert text")
        assert turn["message_offer"] == {"agent": "agent-matthew-codex1", "name": "matthew-codex-1", "words": "Check the alert text"}
        assert turn["for"] in ([JONATHAN], [])
        status, body = page.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})
        assert status == 503 and body["ok"] is False and talkrecords.NOT_UP in body["reason"]
        assert page.get(f"/api/talk/{turn['id']}")[1]["message_offer"] is not None
    finally:
        page.stop()
        import shutil
        for name in ("talk", "suggestions"):
            shutil.rmtree(example / name, ignore_errors=True)


def test_a_bad_message_offer_from_the_model_is_dropped_and_the_answer_stands(page, standin):
    standin.reply = {"answered": True, "sentences": [{"text": "It is drafted.", "facts": ["f1"]}], "wants_change": False,
                     "change": talk_empty_change(), "handout": {"wants": False, "part": "", "laptop": "", "brief": ""},
                     "message": {"wants": True, "agent": "agent-nobody", "words": WORDS}}
    turn = page.ask("Tell agent-nobody to hurry")
    assert turn["status"] == "ready" and turn["answered"] is True and turn["message_offer"] is None
    assert page.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})[0] == 409


def test_the_talk_boxs_own_agent_is_never_offered_as_a_helper(example, standin):
    page = Live(example)
    try:
        page.ask(WHO)
        enum = standin.seen[-1][2]["output_config"]["format"]["schema"]["properties"]["message"]["properties"]["agent"]["enum"]
        assert enum == [*sorted(a["id"] for a in page.get("/api/helpers")[1]["helpers"]), ""]
    finally:
        page.stop()
        import shutil
        shutil.rmtree(example / "talk", ignore_errors=True)


def test_switched_off_the_message_address_answers_like_an_unknown_address_and_the_listing_is_unchanged(example, monkeypatch, off):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = StandIn()
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    page = Live(example)
    try:
        for path in ("/api/talk/talkturn-jonathan-0123456789abcdef/message", "/api/talk/anything/message", "/api/talk/x/message/"):
            unknown = "/api/nothing-here" + path[len("/api/talk"):]
            for method, body in (("POST", {"words": WORDS}), ("GET", None)):
                got, want = page.request(method, path, body), page.request(method, unknown, body)
                assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert page.post("/api/talk/x/message", {"words": WORDS})[0] == 405
        listing = page.request("GET", "/api/talk"), page.request("GET", "/api/nothing-here")
        assert listing[0][0] == 404 and listing[0][2] == listing[1][2]
        assert s.calls == 0 and not (example / "talk").exists()
    finally:
        page.stop()
        s.close()


def test_a_copy_without_messages_in_its_kinds_still_answers_with_no_message_offer(old_world, ups, standin):
    sign(old_world, ups(old_world.laptop, old_world.shared, L, every="30").ready(), first())
    page = Live(old_world.laptop)
    try:
        turn = page.ask(TELL)
        assert turn["status"] == "ready" and turn["message_offer"] is None and turn["message"] is None
        assert "message" not in standin.seen[0][2]["output_config"]["format"]["schema"]["properties"]
        assert page.ask("What will the weather be on Sunday?")["answered"] is False
        assert page.post(f"/api/talk/{turn['id']}/message", {"words": WORDS})[0] == 409
        listing = page.get("/api/talk")[1]
        assert all(t["message"] is None and t["kind"] == "asked" for t in listing["turns"])
    finally:
        page.stop()


# ---- the program, never the model, picks who an offer is for -------------------------------------------------------

CTX = {"parts": {"choice-a": "History", "choice-b": "Laptop link"},
       "agents": {"agent-laptop-1": {"name": "laptop helper", "person": JONATHAN}, "agent-cloud-1": {"name": "cloud helper", "person": JONATHAN}},
       "laptops": ["jonathan-laptop", "jonathan-laptop-2"]}


def checked_with(offer=None, message=None):
    return {"answered": True, "sentences": [{"text": "Fine.", "facts": ["f1"]}], "change": None, "plan": None,
            "offer": offer, "message": message, "offers_held_back": False}


def kept(asked, ctx=CTX, **fields):
    got = talk.offers_asked_for(checked_with(**fields), asked, ctx)
    assert got["sentences"] == [{"text": "Fine.", "facts": ["f1"]}] and got["answered"] is True   # the sentences stay
    return got


def test_a_message_offer_is_kept_only_when_the_question_names_that_helper():
    msg = {"agent": "agent-laptop-1", "words": "Check it."}
    assert kept("Tell Laptop Helper to check it", message=msg)["message"] == msg   # its name as shown, case-blind
    assert kept("tell agent-laptop-1 to check it", message=msg)["message"] == msg   # or its id
    assert kept("Tell the helper to check it", message=msg)["message"] is None
    assert kept("Tell cloud helper to check it", message=msg)["message"] is None   # the model chose another helper
    assert kept("Tell laptop helpers to check it", message=msg)["message"] is None   # whole words only
    nested = {"parts": {}, "agents": {"agent-main-1": {"name": "relate abcd1234", "person": JONATHAN},
                                      "agent-sub-1": {"name": "relate abcd1234 (Explore)", "person": JONATHAN},
                                      "agent-p-1": {"name": "emma-claude", "person": JONATHAN},
                                      "agent-p-2": {"name": "emma-claude-2", "person": JONATHAN}}}
    main = {"agent": "agent-main-1", "words": "Stop."}
    assert kept("Tell relate abcd1234 to stop", nested, message=main)["message"] == main
    assert kept("Tell relate abcd1234 (Explore) to stop", nested, message=main)["message"] is None   # a longer name
    pc = {"agent": "agent-p-1", "words": "Stop."}
    assert kept("Tell Emma-Claude to stop", nested, message=pc)["message"] == pc
    assert kept("Tell emma-claude-2 to stop", nested, message=pc)["message"] is None
    assert kept("Tell agent-p-1 to stop", nested, message=pc)["message"] == pc


def test_a_hand_off_offer_is_kept_only_when_the_question_names_the_part_and_the_laptop():
    hand = {"part": "choice-a", "laptop": "jonathan-laptop", "brief": "B"}
    assert kept("Hand history to Jonathan-Laptop", offer=hand)["offer"] == hand
    assert kept("Hand history over", offer=hand)["offer"] is None   # no laptop named
    assert kept("Hand history to emma-laptop", offer=hand)["offer"] is None   # another laptop than the model chose
    assert kept("Hand laptop link to jonathan-laptop", offer=hand)["offer"] is None   # another part than the model chose
    back = {"part": "choice-a", "laptop": "", "brief": ""}
    assert kept("Take History back", offer=back)["offer"] == back   # a take back needs only the part
    assert kept("Take it back", offer=back)["offer"] is None
    assert kept("Take laptop link back", offer=back)["offer"] is None
    long_parts = {"parts": {"choice-a": "Laptop link", "choice-b": "Laptop link email"}, "agents": {}, "laptops": CTX["laptops"]}
    rem = {"part": "choice-a", "laptop": "jonathan-laptop", "brief": "B"}
    assert kept("Hand Laptop link to jonathan-laptop", long_parts, offer=rem)["offer"] == rem
    assert kept("Hand Laptop link email to jonathan-laptop", long_parts, offer=rem)["offer"] is None   # the longer title
    assert kept("Hand Laptop link to jonathan-laptop-2", CTX | {"parts": long_parts["parts"]}, offer=rem)["offer"] is None   # the longer laptop
    assert kept("Hand Laptop link to Jonathan-Laptop", CTX | {"parts": long_parts["parts"]}, offer=rem)["offer"] == rem


def test_a_question_that_does_not_name_the_helper_gets_its_sentences_and_no_message_button(world, ups, standin):  # noqa: F811
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        turn = page.ask("Tell agentlaptop1 to check the alert text")   # the stand-in picks the helper; the question does not name it
        assert turn["status"] == "ready" and turn["answered"] is True and turn["sentences"]
        assert turn["message_offer"] is None and turn["offer"] is None
        assert page.ask(TELL)["message_offer"]["agent"] == AGENT
    finally:
        page.stop()


@pytest.fixture(params=["off", "on"])
def decides(request):
    """The switch `orchestrator_decides` for a test that asks for both: off, as the test's module has it, and on, as shipped."""
    return request.param


@pytest.fixture(autouse=True)
def _the_who_takes_question_as_it_was(request):
    """These tests check Talk's question "Who takes <part>?" and its buttons, which the switch `orchestrator_decides` (on in the
    shipped file) takes away: each starts with it off. `tests/test_handout_auto.py` and `tests/test_talk_run.py` hold the on case.
    A test that takes the `decides` fixture runs once with it off and once with it on (every message then goes through
    `talkrun.turn` first)."""
    if "decides" in request.fixturenames and request.getfixturevalue("decides") == "on":
        return
    request.getfixturevalue("orchestrator_decides_off")

