"""Pulling an all-nighter from Talk (docs/talk.md "Pulling an all-nighter from Talk"): the standing message from
All-Nighter at the end of Team, its tap, a refusal that keeps the button, the research crew's word commands through Talk.
The page server runs in this process; `agentroutes` is monkeypatched (no kit, no run, no model). Words are stand-ins."""

import shutil

import pytest

from gatekeeper import agentroutes, crewchoice, handout, runchange, talkchat, talkchatwrites, talkrun
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_talk_chat import feed, reply
from test_talk_facts import played_until
from test_talk_records import world  # noqa: F401  (the team copies whose helpers may record everything)
from test_talk_routes import Live, standin, with_agent  # noqa: F401

STARTED = ["All-Nighter will stop at 6:00 AM, spend up to 20 dollars, run 3 helpers at once.", "Parts: Groundwork."]
ON = "talk,orchestrator_decides"


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    return played_until(tmp_path_factory.mktemp("pull"), None)


@pytest.fixture
def page(full, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)
    p = Live(full)
    p.server.talk_chat.project = "/a/project"
    state = {"running": None, "calls": 0, "answer": (200, {"ok": True, "run": "run-1", "lines": STARTED})}
    monkeypatch.setattr(agentroutes, "_kit_of", lambda server: "kit")
    monkeypatch.setattr(agentroutes, "_running", lambda kit: state["running"])

    def start(server, parts=None):
        if state.get("start"):
            return state["start"](server, parts)
        state["calls"] += 1
        if state["answer"][0] == 200:
            state["running"] = ("run", {})
        return state["answer"]
    monkeypatch.setattr(agentroutes, "decided_start", start, raising=False)
    p.state = state
    yield p
    p.stop()
    for name in ("talk", "suggestions"):
        shutil.rmtree(full / name, ignore_errors=True)


def standing(f):
    return [m for m in f["team"]["messages"] if m["id"] == "pull:q"]


def test_the_standing_message_ends_team_with_one_button_and_is_no_item(page):
    f = feed(page)
    msg = standing(f)
    assert len(msg) == 1 and f["team"]["messages"][-1] is msg[0] or f["team"]["messages"][-1] == msg[0]
    assert msg[0]["from"] == "agent" and msg[0]["text"] == talkchat.PULL_LINE + " Reply with pull an all-nighter."
    assert [(b["id"], b["label"]) for b in msg[0]["buttons"]] == [("pull", "Pull an all-nighter")]   # no "Not yet"
    assert msg[0]["status"] == "ready" and not any(m["id"].startswith("take:") for m in f["team"]["messages"])


def test_a_run_going_on_this_laptop_means_no_standing_message(page):
    page.state["running"] = ("run", {})
    assert standing(feed(page)) == []


def test_no_project_or_no_kit_means_no_standing_message(page, monkeypatch):
    def no_kit(server):
        raise RuntimeError("no kit")
    monkeypatch.setattr(agentroutes, "_kit_of", no_kit)
    assert standing(feed(page)) == []
    monkeypatch.setattr(agentroutes, "_kit_of", lambda server: "kit")
    page.server.talk_chat.project = None
    assert standing(feed(page)) == []


def test_the_switch_off_leaves_talk_as_it_is(page, monkeypatch, orchestrator_decides_off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    f = feed(page)
    assert standing(f) == [] and not any(m["id"].startswith("pull") for conv in ("team", "you") for m in f[conv]["messages"])
    status, body = reply(page, "pull:q", "pull")
    assert status == 409 and page.state["calls"] == 0


def test_the_tap_starts_the_run_shows_the_first_line_and_takes_the_message_away(page):
    status, body = reply(page, "pull:q", "pull")
    assert status == 200, body
    team = body["team"]["messages"]
    mine = [m["text"] for m in team if m["from"] == "me"]   # the saved example holds the research turns Jonathan asked, which stay in Team before the tap
    assert mine[-1] == "Pull an all-nighter" and mine.count("Pull an all-nighter") == 1
    assert STARTED[0] in [m["text"] for m in team] and STARTED[1] not in [m["text"] for m in team]
    assert standing(body) == [] and page.state["calls"] == 1


def test_the_first_line_goes_once_the_runs_own_line_says_it():
    state = talkchat.empty_state()
    line = STARTED[0]
    state["said"] = [{"id": "said:pull-1", "conv": "team", "at": "2026-12-10T10:00:00Z", "text": line, "note": "", "buttons": []}]

    def team(extra):
        state["said"] = state["said"][:1] + extra
        inp = talkchat.Inputs(person="jonathan", turns=[], state=state, found=None, news=None, take=None, handed=[],
                              people=["jonathan"], decided={"count": 0}, auto=True)
        return [m["text"] for m in talkchat.build(inp)["team"]["messages"]]
    assert team([]) == [line]   # until it is read, the answer's first line is the reply
    own = {"id": "said:own", "conv": "team", "at": "2026-12-10T10:00:01Z", "text": line + " Parts: Groundwork.", "note": "", "buttons": []}
    assert team([own]) == [own["text"]]   # the run's own line carries the same words: shown once


@pytest.mark.parametrize("code, body, reason", [
    (409, {"ok": False, "reason": "An all-nighter is going on this laptop."}, "An all-nighter is going on this laptop."),
    (400, {"ok": False, "reason": "No part in the plan is ready."}, "No part in the plan is ready."),
])
def test_a_refusal_is_its_reason_and_the_button_stays(page, code, body, reason):
    page.state["answer"] = (code, body)
    status, got = reply(page, "pull:q", "pull")
    assert status == code and got["ok"] is False and got["reason"] == reason
    assert len(standing(feed(page))) == 1 and page.state["calls"] == 1


def test_a_missing_decided_start_is_one_plain_line(page, monkeypatch):
    monkeypatch.delattr(agentroutes, "decided_start")
    status, got = reply(page, "pull:q", "pull")
    assert status == 503 and got["reason"] and "\n" not in got["reason"] and len(standing(feed(page))) == 1


# ---- the same start by typing the words ----------------------------------------------------------------------

def typed(page, text):
    status, body = page.post("/api/talk", {"asked": text})
    assert status == 202, body
    return page.done(body["id"])


def said(turn):
    return " ".join(s["text"] for s in turn["sentences"])


@pytest.mark.parametrize("text", ["pull an all-nighter", "Pull an all-nighter.", "please pull an all-nighter!", "start tonight's run, please",
                                  "Start the all-nighter", "start tonight’s run", "start tonight's all-nighter", "start the night", "pull an all nighter tonight"])
def test_the_words_start_a_night_with_the_taps_function_and_answer_with_its_first_line(page, standin, text):
    turn = typed(page, text)
    assert said(turn) == STARTED[0] and turn["for"] == [] and turn["asked"] == text
    assert page.state["calls"] == 1 and standin.calls == 0


def test_the_tap_and_the_words_reach_the_one_start_function_with_the_same_result(page, monkeypatch):
    calls = []
    real = page.server.talk_chat.start_night
    monkeypatch.setattr(page.server.talk_chat, "start_night", lambda: calls.append(1) or real())
    page.server.talk.start_night = page.server.talk_chat.start_night   # the hook the chat writes set up, re-pointed at the spy
    status, body = reply(page, "pull:q", "pull")
    assert status == 200 and STARTED[0] in [m["text"] for m in body["team"]["messages"]]
    page.state["running"] = None
    assert said(typed(page, "pull an all-nighter")) == STARTED[0]
    assert len(calls) == 2 and page.state["calls"] == 2


@pytest.mark.parametrize("text", ["should we pull an all-nighter?", "pull an all-nighter?", "pull an all-nighter tonight or tomorrow",
                                  "let's pull an all-nighter", "pull an all-nighter\nand stop at 6", "start tonight's run with emma"])
def test_a_question_or_a_longer_message_starts_nothing(page, standin, text):
    typed(page, text)
    assert page.state["calls"] == 0 and standin.calls == 1   # it goes to the model as any message does


def test_the_switch_off_the_words_start_nothing(page, standin, monkeypatch, orchestrator_decides_off):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    typed(page, "pull an all-nighter")
    assert page.state["calls"] == 0 and standin.calls == 1


@pytest.mark.parametrize("code, body, reason", [
    (409, {"ok": False, "reason": "A run is already going: stop it or wait for it to end first."}, "A run is already going: stop it or wait for it to end first."),
    (400, {"ok": False, "reason": "No part in the plan is ready."}, "No part in the plan is ready."),
])
def test_a_refused_start_by_words_is_the_taps_reason(page, code, body, reason):
    page.state["answer"] = (code, body)
    assert said(typed(page, "start the all-nighter")) == reason and page.state["calls"] == 1


def test_a_start_with_no_line_and_a_missing_start_are_one_plain_line(page, monkeypatch):
    page.state["answer"] = (200, {"ok": True, "run": "run-1", "lines": []})
    assert said(typed(page, "pull an all-nighter")) == talkrun.STARTED_NO_LINE
    page.state["running"] = None
    monkeypatch.delattr(agentroutes, "decided_start")
    assert said(typed(page, "pull an all-nighter")) == talkchatwrites.PULL_UNAVAILABLE


@pytest.mark.parametrize("text", ["Start tonight.", "start tonight", "start the run", "start a run", "start our run", "begin the run",
                                  "begin the night", "kick off the run", "start the all-nighter run", "begin tonight's run"])
def test_the_too_wide_phrases_start_nothing(page, standin, text):
    assert talkrun.grammar(text) is None   # not a command at all: the model answers
    typed(page, text)
    assert page.state["calls"] == 0 and standin.calls == 1


def test_a_message_that_will_be_refused_starts_nothing(page, standin):
    for text in ("pull an\tall-nighter", "pull an all-nighter\x00", "pull an\x85all-nighter", "pull an all-nighter\x9f!"):
        status, body = page.post("/api/talk", {"asked": text})
        assert status == 422, body
    assert page.state["calls"] == 0 and standin.calls == 0


@pytest.mark.parametrize("text", ["stop at\t6", "test with `make\ttest`", "give Groundwork to\tmatthew-codex-1", "research for 60\tminutes",
                                  "stop at\x856", "test with `make\x85test`", "give Groundwork to\x80matthew-codex-1", "research for 60\x9fminutes",
                                  "pull an\x85all-nighter", "keep half of\x85emma's week", "don't use\x85Codex tonight"])
def test_a_refused_message_changes_nothing(page, standin, monkeypatch, text):
    def acted(*a, **k):
        raise AssertionError("a command acted on a message that is refused")
    monkeypatch.setattr(runchange, "record", acted)
    monkeypatch.setattr(handout, "record", acted)
    monkeypatch.setattr(crewchoice, "words", acted)
    status, body = page.post("/api/talk", {"asked": text})
    assert status == 422, body
    assert standin.calls == 0


def test_the_words_have_the_buttons_gate(page, standin):
    """No project, or no kit of this copy: the words answer with one plain line that names no screen, and start nothing."""
    page.server.talk_chat.project = None
    line = said(typed(page, "pull an all-nighter"))
    assert line == talkchatwrites.PULL_UNAVAILABLE and page.state["calls"] == 0
    for word in ("Agents", "screen", "form", "Start"):
        assert word not in line


def test_the_words_with_no_kit_of_this_copy_are_one_plain_line(page, monkeypatch):
    def other_copy(server):
        raise agentroutes.WriteError(409, "the project's kit belongs to another copy than the one this page server shows, so the Agents screen leaves it alone")
    monkeypatch.setattr(agentroutes, "_kit_of", other_copy)
    line = said(typed(page, "start the night"))
    assert line == talkchatwrites.PULL_UNAVAILABLE and "Agents" not in line and page.state["calls"] == 0


def test_the_typed_start_shows_what_it_chose_once_after_the_persons_words(page):
    def start(server, parts=None):   # as the runner does: its own line is recorded before the start answers
        page.state["calls"] += 1
        page.state["running"] = ("run", {})
        page.server.talk._save({"id": "talkturn-jonathan-said1", "at": talkchatwrites._now(), "by": "", "asked": "", "status": "ready",
                                "reason": "", "answered": True, "sentences": [{"text": STARTED[0], "rests": [0]}],
                                "rests_on": [], "kind": "says", "for": [], "shared": True})
        return 200, {"ok": True, "run": "run-1", "lines": STARTED}
    page.state["start"] = start
    typed(page, "pull an all-nighter")
    texts = [(m["from"], m["text"]) for m in feed(page)["team"]["messages"]]
    assert texts.count(("agent", STARTED[0])) == 1 and sum(1 for t in texts if STARTED[0] in t[1]) == 1
    assert texts.index(("me", "pull an all-nighter")) < texts.index(("agent", STARTED[0]))


def test_a_typed_start_whose_turn_was_not_shared_answers_in_you_not_in_team(page):
    typed(page, "pull an all-nighter")   # no gatekeeper is running in the test, so the turn is kept on this laptop only
    f = feed(page)
    assert [m["text"] for m in f["team"]["messages"]].count(STARTED[0]) == 0
    assert talkchat.ANSWERED_IN_YOU in [m["text"] for m in f["team"]["messages"]]
    assert [m["text"] for m in f["you"]["messages"]].count(STARTED[0]) == 1


# ---- the research crew's words through Talk ---------------------------------------------------------------

def test_a_research_command_reaches_the_crew_choice(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)
    assert talkrun.run(tmp_path, "jonathan", "research for 60 minutes", {"root": tmp_path}) == "Done: research runs for 60 minutes at most."
    kept = crewchoice._kept(tmp_path)
    assert kept["minutes"]["value"] == 60 and kept["minutes"]["by"] == "jonathan"
    assert talkrun.run(tmp_path, "jonathan", "research for 100000 minutes", {"root": tmp_path}) != ""   # one plain line, nothing kept
    assert crewchoice._kept(tmp_path)["minutes"]["value"] == 60
    assert talkrun.run(tmp_path, "jonathan", "something else", {"root": tmp_path}) is None


def test_a_research_command_finds_the_copy_in_the_context_talk_gives_it(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)
    assert talkrun.run(tmp_path, "jonathan", "research for 30 minutes", {}) == "Done: research runs for 30 minutes at most."   # `run` puts `copy_dir` in the context
    assert crewchoice._kept(tmp_path)["minutes"]["value"] == 30


def test_a_research_command_is_answered_by_the_page(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)
    up = with_agent(world, ups)
    p = Live(world.laptop)
    try:
        status, body = p.post("/api/talk", {"asked": "research for 45 minutes"})
        assert status == 202, body
        turn = p.done(body["id"])
        assert "research runs for 45 minutes" in turn["sentences"][0]["text"] and standin.calls == 0
        assert crewchoice._kept(world.laptop)["minutes"]["value"] == 45   # kept in the copy the page serves
    finally:
        p.stop()
        up.stop()
