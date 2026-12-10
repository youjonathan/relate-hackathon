"""Whose a question is (src/gatekeeper/talk.py `team_calls`, `validate_answer`; talkwrites.py): the team's list in the
contract, the two fields of an answer, the program's limits on each, and the whole path on a real `up` against the
stand-in for Anthropic (a made-up key, no real call; page servers on a port the system gives (never 8770))."""

import copy
import json

import pytest

from gatekeeper import assistant, decided, rights, talk
from talk_standin import EMPTY_CHANGE
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, first
from test_hooks import sign
from test_talk_answer import FACTS, STATE
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, graph_rows, standin  # noqa: F401  (the `standin` fixture)

IDS = ["idea", "judgment", "plan", "voice", "taste", "demo", "time", "money", "public", "people", "signin", "smaller",
       "meant", "confirm", "class:publish", "class:send", "class:spend", "class:delete"]   # the starter's Rights record: 14 lines, 4 classes
OPTIONS = ["A text", "An email"]
ASK = {"wants": True, "title": "How should copies reach the laptop?", "options": OPTIONS, "under": "laptop-link"}
NO_ASK = {"wants": False, "title": "", "options": [], "under": ""}
OFFERS = {"questions": True, "idea": "idea-laptop-x"}


def team(cls="taste", ask=None):
    return {"is": True, "class": cls, "ask": ask or dict(NO_ASK)}


def decide(chose="Answer in the box", why="The question is one line", rests=("f1",)):
    return {"wants": True, "chose": chose, "why": why, "rests": list(rests)}


def raw(call=None, dec=None, **over):
    out = {"answered": True, "sentences": [{"text": "A sentence.", "facts": ["f1"]}], "wants_change": False,
           "change": copy.deepcopy(EMPTY_CHANGE),
           "team_call": call or {"is": False, "class": "", "ask": dict(NO_ASK)},
           "decided": dec or {"wants": False, "chose": "", "why": "", "rests": []}}
    out.update(over)
    return out


def check(answer, offers=OFFERS, looked=(), state=STATE):
    return talk.validate_answer(answer, FACTS, state, "A question?", offers=offers, looked=looked)


# ---- the contract and the schema -------------------------------------------------------------

def test_the_contract_holds_no_team_calls_and_the_relay_copy_is_identical():
    assert "team_calls" not in assistant.CONTRACT["talk"]
    root = assistant.CONTRACT_PATH.parent.parent.parent
    assert (root / "relay" / "src" / "contract.json").read_bytes() == assistant.CONTRACT_PATH.read_bytes()


def test_the_list_is_the_starters_14_lines_and_4_classes_and_labels_come_from_the_words():
    calls = talk.calls_from(None)
    assert [c["id"] for c in calls] == IDS
    assert calls[4]["words"] == rights.starter_in_force()["lines"]["taste"]["words"]
    assert [talk.team_call_label(i, calls) for i in ("taste", "idea", "money", "class:publish")] == [
        "Taste, shown on the real thing, and never as a verdict",
        "The idea and what the project is, and the contest's own facts (the event, its scoring lines, the marks)",
        "New money and new accounts", "Publishing"]
    assert talk.team_call_label("nothing", calls) == ""


def test_the_prompt_has_the_list_filled_in_a_whose_section_before_the_look_back_one_and_no_em_dash():
    system = talk.system_text()
    assert "{{" not in system and "—" not in system
    for c in talk.calls_from(None):
        assert f"\n- {c['id']}: {c['words']}\n" in system
    assert system.index("\nWhose question it is\n") < system.index("\nWhen the plan does not answer\n")
    assert "decided.wants" in system and "never decide from a TalkTurn fact" in system
    assert talk.body("Q?", FACTS, STATE, offers=OFFERS)["system"] == system


def test_the_schema_has_both_fields_required_for_a_plan_and_neither_for_a_first_plan():
    props = talk.schema_for(FACTS, STATE)
    assert {"team_call", "decided"} <= set(props["required"])
    call = props["properties"]["team_call"]["properties"]
    assert call["class"]["enum"] == [*IDS, ""]
    assert call["ask"]["properties"]["under"]["enum"] == [*[p["id"] for p in STATE["parts"]], ""]
    dec = props["properties"]["decided"]
    assert dec["required"] == ["wants", "chose", "why", "rests"]
    assert dec["properties"]["rests"]["items"]["enum"] == [f["id"] for f in FACTS]
    first_plan = talk.schema_for(FACTS, None)
    assert "team_call" not in first_plan["properties"] and "decided" not in first_plan["properties"]


# ---- team_call -----------------------------------------------------------------------------------

def test_a_team_call_is_kept_with_its_label_when_it_is_true_and_the_class_is_on_the_list():
    got = check(raw(call=team("taste")))
    assert got["team_call"] == {"class": "taste", "label": "Taste, shown on the real thing, and never as a verdict", "ask": None}
    assert check(raw())["team_call"] is None


@pytest.mark.parametrize("call", [
    {"is": True, "class": "", "ask": NO_ASK}, {"is": True, "class": "weather", "ask": NO_ASK},
    {"is": False, "class": "taste", "ask": NO_ASK}, {"is": True, "class": "taste"}, "taste"])
def test_a_team_call_is_dropped_for_a_class_off_the_list_or_a_false_is_and_the_answer_stands(call):
    got = check(raw(call=call))
    assert got["team_call"] is None and got["answered"] is True and got["sentences"]


def test_an_ask_is_kept_with_the_idea_only_when_every_rule_holds():
    got = check(raw(call=team("idea", ASK)))
    assert got["team_call"]["ask"] == {"title": "How should copies reach the laptop?", "options": OPTIONS,
                                       "under": "laptop-link", "idea": "idea-laptop-x"}
    assert check(raw(call=team("idea", {**ASK, "under": ""})))["team_call"]["ask"]["under"] == ""


@pytest.mark.parametrize("bad", [
    {**ASK, "wants": False},
    {**ASK, "title": ""}, {**ASK, "title": "x" * 121},
    {**ASK, "options": ["only one"]}, {**ASK, "options": [f"option {i}" for i in range(7)]},
    {**ASK, "options": ["Text", "text"]},
    {**ASK, "options": ["Text", ""]}, {**ASK, "options": ["Text", "x" * 81]},
    {**ASK, "options": ["Text", "Em\x00ail"]}, {**ASK, "title": "Bad\x07title"},
    {**ASK, "under": "no-such-part"}, {**ASK, "options": "Text, Email"}])
def test_an_ask_is_dropped_for_a_bad_title_options_or_part_and_the_team_call_stands_without_it(bad):
    got = check(raw(call=team("idea", bad)))
    assert got["team_call"] == {"class": "idea", "label": "The idea and what the project is, and the contest's own facts (the event, its scoring lines, the marks)", "ask": None}


def test_an_ask_is_dropped_when_asking_the_team_is_not_possible_and_two_to_six_options_pass():
    for offers in (None, {}, {"questions": False, "idea": "i"}):
        assert check(raw(call=team("money", ASK)), offers=offers)["team_call"]["ask"] is None
    for n in (2, 6):
        ask = {**ASK, "options": [f"option {i}" for i in range(n)]}
        assert len(check(raw(call=team("money", ask)))["team_call"]["ask"]["options"]) == n


# ---- decided -------------------------------------------------------------------------------------

def test_a_decided_line_is_kept_cleaned_and_a_team_call_may_stand_beside_it():
    got = check(raw(dec=decide("  Answer   in the box ", "The question is one line"), call=team("taste")))
    assert got["decided"] == {"chose": "Answer in the box", "why": "The question is one line"}
    assert got["team_call"]["class"] == "taste"
    assert check(raw(dec=decide(rests=())))["decided"] is not None   # rests may be empty
    assert check(raw())["decided"] is None


def test_a_decided_line_is_kept_on_an_answer_that_says_the_plan_does_not_answer():
    got = check(raw(dec=decide(), answered=False, sentences=[]))
    assert got["answered"] is False and got["decided"] == {"chose": "Answer in the box",
                                                          "why": "The question is one line"}


@pytest.mark.parametrize("dec", [
    {**decide(), "wants": False}, decide(chose=""), decide(why=""), decide(chose="x" * 121), decide(why="y" * 121),
    decide(rests=["f99"]), decide(rests=[3]), {**decide(), "rests": "f1"}, {"wants": True, "chose": "a", "why": "b"}])
def test_a_decided_line_is_dropped_for_empty_or_long_text_or_an_unknown_fact_and_the_answer_stands(dec):
    got = check(raw(dec=dec))
    assert got["decided"] is None and got["answered"] is True and got["sentences"]


def test_a_decided_line_is_dropped_when_it_rests_on_a_talk_turn_fact():
    facts = [*FACTS, {"id": "f9", "kind": "TalkTurn", "item": "talkturn-x", "line": "Emma said at 22:04: “x”",
                      "read": "GET /api/talk"}]
    answer = raw(dec=decide(rests=["f1", "f9"]))
    answer["sentences"] = [{"text": "A sentence.", "facts": ["f1"]}]
    assert talk.validate_answer(answer, facts, STATE, "Q?", offers=OFFERS)["decided"] is None
    assert talk.validate_answer(raw(dec=decide(rests=["f1"])), facts, STATE, "Q?", offers=OFFERS)["decided"] is not None


def test_a_decided_line_is_dropped_after_a_look_up_in_the_same_answer():
    assert check(raw(dec=decide()), looked={"talkturn-1"})["decided"] is None
    assert check(raw(dec=decide()), looked=())["decided"] is not None


def test_a_decided_line_is_dropped_when_the_answer_drafts_a_change_a_first_plan_a_handout_or_a_message():
    parts = {"parts": ["laptop-link"], "laptops": ["laptop"], "agents": ["agent-laptop-1"], "questions": True}
    drafting = copy.deepcopy(raw(dec=decide()))
    drafting["wants_change"] = True
    drafting["change"] = copy.deepcopy(__import__("test_talk_answer").VALID_CHANGE)
    got = talk.validate_answer(drafting, FACTS, STATE, "drop it", offers=parts)
    assert got["change"] is not None and got["decided"] is None
    hand = raw(dec=decide(), handout={"wants": True, "part": "laptop-link", "laptop": "laptop", "brief": ""},
               message={"wants": False, "agent": "", "words": ""})
    got = talk.validate_answer(hand, FACTS, STATE, "Q?", offers=parts)
    assert got["offer"] is not None and got["decided"] is None
    msg = raw(dec=decide(), handout={"wants": False, "part": "", "laptop": "", "brief": ""},
              message={"wants": True, "agent": "agent-laptop-1", "words": "Please stop."})
    got = talk.validate_answer(msg, FACTS, STATE, "Q?", offers=parts)
    assert got["message"] is not None and got["decided"] is None
    plan = {"answered": True, "sentences": [{"text": "A first plan.", "facts": ["f1"]}], "wants_plan": True,
            "plan": __import__("test_talk_answer").VALID_PLAN}
    got = talk.validate_answer(plan, FACTS, None, "We are building a clipboard app.\n- Keyboard row")
    assert got["decided"] is None and got["team_call"] is None and got["plan"] is not None


def test_both_fields_are_required_in_a_plan_answer_and_a_first_plan_may_not_hold_them():
    short = raw()
    del short["decided"]
    with pytest.raises(talk.TalkError):
        check(short)
    plan = {"answered": False, "sentences": [], "wants_plan": False,
            "plan": {"idea": "", "sentence": "", "reason": "", "product": "", "parts": []}}
    assert talk.validate_answer(plan, FACTS, None, "hello")["decided"] is None
    with pytest.raises(talk.TalkError):
        talk.validate_answer({**plan, "team_call": None, "decided": None}, FACTS, None, "hello")


# ---- the whole path on a real `up` -------------------------------------------------------------

def reply_with(call=None, dec=None, answered=True):
    def reply(request):
        props = request["output_config"]["format"]["schema"]["properties"]
        out = {"answered": answered, "sentences": [{"text": "It is so.", "facts": ["f1"]}] if answered else [],
               "wants_change": False, "change": copy.deepcopy(EMPTY_CHANGE),
               "team_call": call or {"is": False, "class": "", "ask": dict(NO_ASK)},
               "decided": dec or {"wants": False, "chose": "", "why": "", "rests": []}}
        if "handout" in props:
            out["handout"] = {"wants": False, "part": "", "laptop": "", "brief": ""}
        if "message" in props:
            out["message"] = {"wants": False, "agent": "", "words": ""}
        return out
    return reply


def started(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    return up


def decided_rows(world):
    return graph_rows(world.laptop, "MATCH (a:Agent)-[:DECIDED]->(d:Decided) RETURN a.id AS agent, d.id AS id, "
                                    "d.chose AS chose, d.why AS why")


def test_a_question_that_is_ours_writes_one_line_as_the_talk_boxs_agent_and_asking_twice_writes_no_second(world, ups, standin):  # noqa: F811
    started(world, ups)
    standin.reply = reply_with(dec=decide("Answer in the box", "The question is one line", ["f1"]))
    page = Live(world.laptop)
    try:
        got = page.ask("What colour is the paste button?")
        assert got["status"] == "ready" and got["decided_problem"] == "", got
        assert got["decided"]["chose"] == "Answer in the box" and got["decided"]["why"] == "The question is one line"
        assert got["decided"]["line"].startswith("Recorded the choice"), got["decided"]
        assert got["team_call"] is None
        rows = decided_rows(world)
        assert [(r["agent"], r["chose"], r["why"]) for r in rows] == [
            ("agent-laptop-talkbox", "Answer in the box", "The question is one line")]
        again = page.ask("And what about the size?")
        assert again["decided"]["line"] != "" and again["decided_problem"] == ""
        assert "already recorded" in again["decided"]["line"], again["decided"]
        assert [r["id"] for r in decided_rows(world)] == [rows[0]["id"]]
        assert page.get("/api/talk")[1]["turns"][-1]["decided"]["chose"] == "Answer in the box"
    finally:
        page.stop()


def test_with_up_stopped_the_turn_shows_a_decided_problem_and_the_answer_still_stands(world, ups, standin):  # noqa: F811
    up = started(world, ups)
    standin.reply = reply_with(dec=decide())
    page = Live(world.laptop)
    try:
        up.stop()
        got = page.ask("What colour is the paste button?")
        assert got["status"] == "ready" and got["answered"] is True and got["sentences"]
        assert got["decided"] is None and "All-Nighter is not running" in got["decided_problem"], got
    finally:
        page.stop()


def test_any_other_failure_writing_the_line_gives_the_fixed_words_and_no_traceback(world, ups, standin, monkeypatch, capsys):  # noqa: F811
    started(world, ups)
    standin.reply = reply_with(dec=decide())

    def boom(*a, **k):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(decided, "record", boom)
    page = Live(world.laptop)
    try:
        got = page.ask("What colour is the paste button?")
        assert got["answered"] is True and got["decided"] is None
        assert got["decided_problem"] == "All-Nighter's choice could not be written down."
        assert "secret detail" not in json.dumps(got) and "Traceback" not in capsys.readouterr().out
    finally:
        page.stop()


def test_a_team_answer_carries_the_ask_with_the_idea_when_questions_are_on_and_without_it_when_off(world, ups, standin, monkeypatch):  # noqa: F811
    started(world, ups)
    state = graph_rows(world.laptop, "MATCH (i:Idea) RETURN i.id AS id")
    ask = {"wants": True, "title": "How should copies reach the laptop?", "options": OPTIONS, "under": ""}
    standin.reply = reply_with(call=team("taste", ask))
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,questions")
    page = Live(world.laptop)
    try:
        got = page.ask("Should the alerts look friendlier?")
        assert got["status"] == "ready" and got["decided"] is None and got["decided_problem"] == ""
        assert got["team_call"] == {"class": "taste", "label": "Taste, shown on the real thing, and never as a verdict", "ask": {
            "title": "How should copies reach the laptop?", "options": OPTIONS, "under": "", "idea": state[0]["id"]}}, got
        assert decided_rows(world) == []
    finally:
        page.stop()
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    page = Live(world.laptop)
    try:
        got = page.ask("Should the alerts look friendlier?")
        assert got["team_call"] == {"class": "taste", "label": "Taste, shown on the real thing, and never as a verdict", "ask": None}
    finally:
        page.stop()


def test_a_failed_turn_and_a_plain_answer_carry_the_three_keys(world, ups, standin):  # noqa: F811
    started(world, ups)
    page = Live(world.laptop)
    try:
        standin.reply = reply_with()
        plain = page.ask("Who has not heard the change?")
        assert (plain["team_call"], plain["decided"], plain["decided_problem"]) == (None, None, "")
        standin.mode = "500"
        failed = page.ask("Who has not heard the change?")
        assert failed["status"] == "failed"
        assert (failed["team_call"], failed["decided"], failed["decided_problem"]) == (None, None, "")
        listed = page.get("/api/talk")[1]["turns"]
        assert all({"team_call", "decided", "decided_problem"} <= set(t) for t in listed)
    finally:
        page.stop()
