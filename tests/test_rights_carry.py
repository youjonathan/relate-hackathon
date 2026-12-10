"""A team's answer carries over (switch `carry_over`, docs/rights.md): with the switch on, a call that passes on a team
`always` writes one Decided line naming the answer, and an overturn of that line makes the next matching call ask again.

The set-up is `test_rights_hooks.py`'s: a real running `up` takes the writes, the real `rights` operation gives the hook the
answers, a person's AskAnswer and Overturn are signed statements put through `up`."""

import re

import pytest

from gatekeeper import hooks, rights
import test_changes
from test_always_on import ups  # noqa: F401
from test_decided import DECIDED_LINES, install_slip_without
from test_overturn_hooks import overturn
from test_rights_hooks import (OTHER, asks, cmd, decided, denied, home_outside_the_temp_folders,  # noqa: F401
                               one_ask, person_answer, with_task)
from test_hooks import rows, started, world, SESSION, agent_id  # noqa: F401

PUBLISH = "npm publish --tag next"


@pytest.fixture(autouse=True)
def every_call_reads(monkeypatch):
    monkeypatch.setattr(hooks, "RIGHTS_KEEP", 0)  # the rights and the carry-over reads are made at every call here
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "carry_over")


def lines(world):
    return rows(world, "MATCH (a:Agent)-[:DECIDED]->(d:Decided) RETURN d.id AS id, a.id AS agent, d.chose AS chose, "
                       "d.why AS why, d.over AS over, d.type AS type ORDER BY chose")


def team_always(world, up):
    """Helper 1 asks to publish; a person answers Always for this team. Returns the Ask's id."""
    denied(cmd(world, "npm publish"))
    ask = one_ask(world)
    person_answer(world, up, ask, "always", "fine")
    return ask


def answer_id(world, ask):
    [r] = rows(world, "MATCH (x:AskAnswer)-[:ANSWERS]->(:Ask {id: $k}) RETURN x.id AS id", k=ask)
    return r["id"]


def test_with_the_switch_off_a_carried_answer_writes_no_line(world, ups):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    assert lines(world) == [] and decided(world) == []


def test_with_the_switch_on_the_answer_passes_the_other_helper_and_one_line_names_it(world, ups, on):
    up = with_task(world, ups)
    ask = team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    [line] = lines(world)
    assert line["chose"] == f"went ahead with a publish action: {PUBLISH}"
    assert line["over"] == "asking the team again" and line["type"] == "choice"
    assert line["agent"] == agent_id(world, OTHER)
    assert line["why"].startswith("the team chose “Always for this team” on 20") and line["why"].endswith("UTC (Jonathan)")
    assert len(line["why"]) <= 120
    assert line["id"].endswith(hooks.sha16(line["agent"], "choice", line["chose"], answer_id(world, ask), line["over"]))
    assert len(asks(world)) == 1  # nothing was asked


def test_the_same_call_again_writes_no_second_line_but_another_command_does(world, ups, on):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None and cmd(world, PUBLISH, session=OTHER) is None
    assert len(lines(world)) == 1
    assert cmd(world, "npm publish --tag x", session=OTHER) is None
    assert len(lines(world)) == 2


def test_an_overturn_of_the_line_makes_the_next_matching_call_ask_again(world, ups, on):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    [line] = lines(world)
    overturn(world, up, line["id"], words="ask me first")
    assert "publish something" in denied(cmd(world, PUBLISH, session=OTHER))  # the Ask is written, the call refused
    assert len(asks(world)) == 2 and len(lines(world)) == 1
    assert "publish something" in denied(cmd(world, "npm publish --tag y"))  # helper 1's own Ask rests on the same answer
    assert len(asks(world)) == 3
    assert "send something" in denied(cmd(world, "mail x@y.z", session=OTHER))  # other classes are as before


def test_an_overturn_of_a_line_under_an_older_answer_does_not_end_a_newer_always(world, ups, on):
    up = with_task(world, ups)
    ask = team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    [line] = lines(world)
    overturn(world, up, line["id"])
    denied(cmd(world, PUBLISH, session=OTHER))
    second = [a["id"] for a in asks(world) if a["agent"] == agent_id(world, OTHER)][0]
    person_answer(world, up, second, "always", "yes again", n=3)  # a new answer, a new id
    assert cmd(world, PUBLISH, session=OTHER) is None
    assert len(lines(world)) == 2 and ask != second


@pytest.mark.parametrize("answer", ["no", "once"])
def test_a_later_no_or_once_ends_the_always_as_it_does_today_and_writes_no_line(world, ups, on, answer):
    up = with_task(world, ups)
    ask = team_always(world, up)
    person_answer(world, up, ask, answer, "changed my mind", n=2)
    assert "publish something" in denied(cmd(world, PUBLISH, session=OTHER))
    assert lines(world) == []


def test_a_slip_without_the_decided_lines_passes_the_call_and_writes_nothing(world, ups, on):
    install_slip_without(world, DECIDED_LINES)
    up, _ = started(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    assert lines(world) == []


def test_after_an_overturn_the_helper_whose_own_ask_holds_the_always_asks_again_for_the_same_command(world, ups, on):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, "npm publish") is None  # a carried line under helper 1's own Ask
    [line] = lines(world)
    overturn(world, up, line["id"], words="ask me first")
    assert "publish something" in denied(cmd(world, "npm publish"))  # the very same command: the next Ask, no silent pass
    assert len(asks(world)) == 2 and len(lines(world)) == 1
    assert "Still waiting" in denied(cmd(world, "npm publish"))  # and it waits for the answer to that one


def test_an_overturn_from_another_helper_also_stops_the_own_asker_at_the_first_try(world, ups, on):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    [line] = lines(world)
    overturn(world, up, line["id"], words="ask me first")
    assert "publish something" in denied(cmd(world, "npm publish"))
    assert len(asks(world)) == 2


def test_the_line_rests_on_the_answers_own_id_even_when_the_second_read_fails(world, ups, on, monkeypatch):
    up = with_task(world, ups)
    ask = team_always(world, up)
    real = hooks.carry_facts
    monkeypatch.setattr(hooks, "carry_facts", lambda run, ag: {"at": 0, "answers": [], "turned": []})  # the second read fails once
    assert cmd(world, PUBLISH, session=OTHER) is None
    monkeypatch.setattr(hooks, "carry_facts", real)
    [line] = lines(world)
    assert line["id"].endswith(hooks.sha16(line["agent"], line["type"], line["chose"], answer_id(world, ask), line["over"]))
    assert "the team chose “Always for this team”" in line["why"] and "(" not in line["why"]  # no name when the read failed
    overturn(world, up, line["id"], words="ask me first")
    assert "publish something" in denied(cmd(world, PUBLISH, session=OTHER))  # the overturn is still found


def test_the_rights_answer_carries_each_answers_id(world, ups, on):
    up = with_task(world, ups)
    ask = team_always(world, up)
    got = up.call({"op": "rights", "agent": agent_id(world, SESSION)})
    assert [(a["ask"], a["id"]) for a in got["answers"]] == [(ask, answer_id(world, ask))]


def test_the_carried_lines_words_are_the_docs_words(world, ups, on):
    up = with_task(world, ups)
    team_always(world, up)
    assert cmd(world, PUBLISH, session=OTHER) is None
    [line] = lines(world)
    assert line["over"] == "asking the team again"
    assert re.fullmatch(r"the team chose “Always for this team” on \d{4}-\d\d-\d\d \d\d:\d\d UTC \(Jonathan\)", line["why"]), line["why"]
    src = open(hooks.__file__, encoding="utf-8").read()
    for name in ("CARRY_WHY", "CARRY_WHO", "CARRY_WHEN_UNKNOWN", "CARRY_OVER"):
        assert any(l.startswith(name + " =") and "# stand-in" not in l for l in src.splitlines()), name
