"""A person's overturn of the Decided line the talk box wrote when it answered a helper's question from the plan reaches
the helper who asked (docs/talk.md, "Talk answers"; docs/decided.md, "Overturn"): the same telling path as an overturn
of the helper's own line, read from the same place (`hooks.overturns_on`, the hooks' direct read and `up`'s answer).

Real `up`, the real `ask-team` command and hooks in subprocesses, the stand-in for Anthropic on 127.0.0.1."""

import json

import pytest

from gatekeeper import hooks
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_ask_team import QUESTION, ask, turns
from test_hooks import agent_id, claim, hook, rows, started, world, CHOICE_MATCH  # noqa: F401
from test_overturn_hooks import OTHER, SHOWN, WORDS, decide, everything, overturn, step
from test_talk_plan_answers import look, plan, pointing, standin  # noqa: F401  (the stand-in fixture)


def answered(world, ups, standin, mode="tell"):
    """`up` running, the helper asked, the talk box answered from the plan: (up, the Decided line's id, the turn)."""
    up, _ = started(world, ups, mode)
    assert ask(world).returncode == 0
    [turn] = turns(world)
    standin.reply = pointing(plan(world)[0]["id"])
    done, logged = look(world)
    assert done == [f"Looked at {turn['id']}: plan"] and logged == []
    [d] = rows(world, "MATCH (d:Decided)-[:DECIDED_IN]->(t:TalkTurn {id: $t}) RETURN d.id AS id", t=turn["id"])
    return up, d["id"], turn


def test_the_helper_who_asked_is_told_once_of_an_overturn_of_the_talk_boxs_answer(world, ups, standin):
    up, line, turn = answered(world, ups, standin)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    step(world, event_name="UserPromptSubmit")   # it hears the answer
    oid = overturn(world, up, line)
    before = everything(world)
    text = step(world, event_name="UserPromptSubmit")
    at = hooks.local_time(rows(world, "MATCH (o:Overturn {id: $o}) RETURN o.at AS at", o=oid)[0]["at"])
    assert f'Jonathan overturned the talk box\'s answer from the plan to your question {hooks.quoted(QUESTION)} at {at}.' in text
    assert hooks.quoted(QUESTION) == f'"{QUESTION[:39]}…"'   # the question is cut as the facts quote a name
    assert "What was overturned, the plan line it quoted: " in text
    assert f'Words from Jonathan, word for word: "{SHOWN}"' in text.splitlines()
    assert everything(world) == before   # nothing is written to the graph for it
    for again in (step(world, name="again.py"), step(world, event_name="UserPromptSubmit")):
        assert again is None or "overturned" not in again   # told once
    assert hook(world, "SessionStart", extra={"source": "resume"})[0] is None or "overturned" not in json.dumps(
        hook(world, "SessionStart", extra={"source": "resume"})[0])


def test_up_and_the_direct_read_agree_and_another_helper_is_not_told(world, ups, standin):
    up, line, turn = answered(world, ups, standin)
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"}, session=OTHER)
    assert code == 0, err
    oid = overturn(world, up, line)
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False, "since": None})
    assert answer["ok"] and answer["overturns"] is True
    [o] = answer["view"]["overturns"]
    assert (o["id"], o["target"], o["who"], o["words"], o["kind"], o["asked"]) == (oid, line, "jonathan", WORDS, "Decided", QUESTION)
    assert hooks.read_view(world.laptop, agent_id(world), None, False)["overturns"] == answer["view"]["overturns"]
    other = up.call({"op": "unheard", "agent": agent_id(world, OTHER), "person": None, "all": False, "since": None})
    assert other["view"]["overturns"] == []
    text = step(world, session=OTHER)
    assert text is None or ("overturned" not in text and WORDS not in text)


def test_record_mode_tells_nothing_and_a_later_mode_tells_it(world, ups, standin):
    up, line, turn = answered(world, ups, standin, "record")
    overturn(world, up, line)
    assert step(world, mode="record", event_name="UserPromptSubmit") is None
    assert SHOWN in step(world, mode="tell", name="n.py")


def test_the_helpers_own_line_overturns_work_as_before(world, ups, standin):
    up, line, turn = answered(world, ups, standin)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    mine = decide(world, chose="Used SQLite")
    overturn(world, up, mine)
    text = step(world, event_name="UserPromptSubmit")
    assert "overturned a choice you logged" in text and "What was overturned, your own line:" in text
    assert "the talk box's answer" not in text


def test_a_second_answer_to_the_same_helper_has_its_own_line_and_an_overturn_tells_only_its_own_question(world, ups, standin):
    up, first, turn = answered(world, ups, standin)
    second_question = "Should the reminders also go by email, or text only?"
    assert ask(world, words=second_question).returncode == 0
    [_, second] = turns(world) if turns(world)[0]["id"] == turn["id"] else list(reversed(turns(world)))
    standin.reply = pointing(plan(world)[0]["id"])   # the same first quote as the first answer
    done, logged = look(world)
    assert done == [f"Looked at {second['id']}: plan"] and logged == []
    lines = rows(world, "MATCH (d:Decided)-[:DECIDED_IN]->(t:TalkTurn) RETURN d.id AS id, t.id AS turn")
    assert len({r["id"] for r in lines}) == 2 and {r["turn"] for r in lines} == {turn["id"], second["id"]}
    assert {r["id"]: r["turn"] for r in lines}[first] == turn["id"]
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    overturn(world, up, first)
    text = step(world, event_name="UserPromptSubmit")
    assert hooks.quoted(QUESTION) in text and hooks.quoted(second_question) not in text
