"""The "Is this the same thing?" card in the queue (docs/page-data.md `GET /api/queue`, docs/app-screens.md "The queue"):
one item for each pair of helpers' work that added or created different things of one kind, only with the `built` switch
on, read from a real store of a team copy whose records went through the gatekeeper (the store of tests/test_built_reads.py).
A software passkey signs the person's change: the tests show the reads work, not that a real passkey protects anyone."""

import hashlib

import pytest

from gatekeeper import builtstate, queuestate
from gatekeeper.pagedata import PageData
from test_always_on import ENV
from test_app_writes import Page, free_port
from test_built_reads import (A, B, C, D, JONATHAN, P1, P2, WA, WB, Team, dep_id, team, world)  # noqa: F401

WC = "work-laptop-c"


@pytest.fixture(autouse=True)
def switches_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)


def story(team):
    """A's session added sqlalchemy and created src/db.py (Laptop link); B added peewee (History)."""
    team.created(WA, "src/db.py")
    team.added(WB, "pypi:peewee")


def same_things(answer):
    return [i for i in answer["items"] if i["kind"] == "same-thing"]


def ask(world, person="jonathan"):
    with PageData(world.laptop) as data:
        return data.queue(person)


def key_id(key):
    return "same-thing:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def test_with_the_switch_off_there_is_no_card_and_the_answer_is_the_old_one(team, monkeypatch):
    story(team)

    def never(conn):
        raise AssertionError("builtstate was read with the switch off")
    monkeypatch.setattr(builtstate, "same_kind", never)
    with PageData(team.world.laptop) as data:
        answer = data.queue("jonathan")
        research = data.research("jonathan")
        old = queuestate.build(research, lambda idea: None, queuestate.read_state(data.root, "jonathan"), "jonathan")
    assert same_things(answer) == []
    assert {k: v for k, v in answer.items() if k != "marks"} == {k: v for k, v in old.items() if k != "marks"}


def test_with_the_switch_on_one_card_has_the_designs_words(team, monkeypatch):
    team.agent("agent-laptop-e", "shop-3a4b5c6d")   # makes no difference to the story
    story(team)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    [card] = same_things(ask(team.world))
    [pair] = team.pairs()
    assert pair["a"]["work"] == WA
    assert card == {
        "id": key_id(pair["key"]), "kind": "same-thing",
        "title": f'Is this the same thing? {JONATHAN.capitalize()}\'s helper added "sqlalchemy" and created "src/db.py" for Laptop link, '
                 f'and A helper added "peewee" for History. Both are about the database.',
        "why": "Whether two helpers' work is the same thing is the team's call", "at": pair["at"], "opens": "#/talk/change",
        "parts": sorted([P1, P2]), "helper_waiting": False}


def test_a_person_for_each_side_and_libraries_only_end_in_database_libraries(world, monkeypatch):
    t = Team(world)
    t.agent(A, "shop-1a2b3c4d")
    t.agent(B, "shop-5e6f7a8b")
    t.work(WA, P1, A)
    t.work(WB, P2, B)
    t.added(WA, "pypi:sqlalchemy")
    t.added(WB, "pypi:peewee")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    [card] = same_things(ask(world))
    assert card["title"] == (f'Is this the same thing? {JONATHAN.capitalize()}\'s helper added "sqlalchemy" for Laptop link, and '
                             f'{JONATHAN.capitalize()}\'s helper added "peewee" for History. Both are database libraries.')


def test_names_are_cut_and_at_most_two_a_side_then_more(world, monkeypatch):
    t = Team(world)
    t.agent(A, "shop-1a2b3c4d", person=False)
    t.agent(B, "shop-5e6f7a8b", person=False)
    t.work(WA, P1, A)
    t.work(WB, P2, B)
    t.added(WA, "pypi:sqlalchemy")
    t.created(WA, "src/db.py")
    t.created(WA, "src/database.py")
    t.created(WB, "src/" + "x" * 80 + "/db.py")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    [card] = same_things(ask(world))
    title = card["title"]
    assert 'A helper added "sqlalchemy" and created "src/db.py" and 1 more for Laptop link' in title
    assert '"src/' + "x" * 35 + '…"' in title and "x" * 40 not in title
    assert title.endswith("Both are about the database.") and "\n" not in title


def test_two_agents_adding_the_same_library_is_no_card(team, monkeypatch):
    team.added(WB, "pypi:sqlalchemy")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    assert same_things(ask(team.world)) == []


def test_three_helpers_giving_two_pairs_of_work_are_two_cards(team, monkeypatch):
    team.agent("agent-laptop-e", "shop-3a4b5c6d", person=False)
    team.work(WC, P2, "agent-laptop-e")
    team.added(WB, "pypi:peewee")
    team.added(WC, "pypi:sqlalchemy")   # the same library as A's: that pair is no card
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    cards = same_things(ask(team.world))
    assert len(cards) == 2 and len({c["id"] for c in cards}) == 2


def test_leaving_a_card_keeps_it_away_for_that_person_only_and_a_new_pair_is_a_new_card(team, monkeypatch):
    story(team)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    [card] = same_things(ask(team.world))
    with PageData(team.world.laptop) as data:
        code, a = queuestate.QueueWrites(team.world.laptop, "jonathan", data.queue).seen({"dismiss": card["id"]})
    assert code == 200 and same_things(a) == [] and a["counts"]["dismissed"] == 1
    assert same_things(ask(team.world)) == [] and a["counts"]["dismissed"] == ask(team.world)["counts"]["dismissed"]
    assert len(same_things(ask(team.world, "matthew"))) == 1
    team.agent("agent-laptop-e", "shop-3a4b5c6d", person=False)
    team.work(WC, P2, "agent-laptop-e")
    team.added(WC, "pypi:pony")
    again = same_things(ask(team.world))
    assert len(again) >= 1 and card["id"] not in [c["id"] for c in again]


def test_a_store_with_nothing_added_reads_as_no_card(world, monkeypatch):
    Team(world)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    assert same_things(ask(world)) == []


def test_over_http_the_card_comes_with_the_switch_and_dismiss_removes_it(team, monkeypatch):
    story(team)
    team.world.close_all()
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "built")
    page = Page(team.world.laptop, free_port(), person="jonathan")
    try:
        code, a = page.get("/api/queue")
        [card] = same_things(a)
        assert code == 200 and card["opens"] == "#/talk/change" and a["count"] == 1
        code, b = page.post("/api/queue/seen", {"dismiss": card["id"]})
        assert code == 200 and same_things(b) == [] and b["counts"]["dismissed"] == 1
        assert page.post("/api/queue/seen", {"dismiss": card["id"]})[0] == 404
    finally:
        page.stop()


def test_a_card_the_person_was_never_asked_is_new_since_their_last_look_whatever_its_time(team, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    story(team)
    with PageData(team.world.laptop) as data:
        assert ask(team.world)["since"] == []   # no look yet: nothing is new
        queuestate.QueueWrites(team.world.laptop, "jonathan", data.queue).seen({"seen": True})
        [card] = same_things(ask(team.world))
        assert ask(team.world)["since"] == []   # asked at that look
        state = queuestate.read_state(team.world.laptop, "jonathan")
        state["asked"] = [i for i in state["asked"] if i != card["id"]]
        state["seen_at"] = "2999-01-01T00:00:00Z"   # a look later than the card's own time
        queuestate.write_state(team.world.laptop, "jonathan", state)
        assert ask(team.world)["since"] == [card["id"]]
        for other in ("judgment:x",):
            assert other not in ask(team.world)["since"]


def test_opening_a_card_takes_it_out_of_the_queue(team, monkeypatch):
    story(team)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    [card] = same_things(ask(team.world))
    with PageData(team.world.laptop) as data:
        code, a = queuestate.QueueWrites(team.world.laptop, "jonathan", data.queue).seen({"opened": card["id"]})
    assert code == 200 and same_things(a) == [] and same_things(ask(team.world)) == []
    assert queuestate.read_state(team.world.laptop, "jonathan")["settled"][card["id"]] == "opened"
