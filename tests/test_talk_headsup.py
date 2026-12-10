"""The talk box's heads-up when two parts touch (src/gatekeeper/talkheadsup.py): the program finds, from the record,
two works on different parts, taken by different agents, that changed the same file, and records fixed words to each
agent that is this laptop's and one line in the team's conversation. Real running `up` copies, two laptops, the
page server's background check in this process on a port the system gives (never 8770); nothing here calls a model.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import time

import pytest

from gatekeeper import hooks, pageserver, talkheadsup, talkrecords
from gatekeeper.pagedata import PageData
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN
from test_hooks import CHOICE_DRAG, CHOICE_MATCH
from test_talk_messages_records import (CLOUD_AGENT, LAPTOP_AGENT, hear, query, sent_of, turns_of,  # noqa: F401
                                        unheard, with_agents, world)
from test_handout_records import sync_all

PATH = "src/clipboard/account.py"
SAYS = "“History” (laptop helper) and “Copy alerts” (cloud helper) both change " + PATH + "."
TO_LAPTOP = ("Heads-up from the talk box: your part “History” and cloud helper's part "
             "“Copy alerts” both change " + PATH + ". Nothing is asked of you.")
TO_CLOUD = ("Heads-up from the talk box: your part “Copy alerts” and laptop helper's part "
            "“History” both change " + PATH + ". Nothing is asked of you.")


def take(up, root, agent, work, part, path=PATH):
    """What a claim and a file hook record: a Work serving a part, taken by the agent, that changed a file."""
    steps = [{"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": f"task {work}"}},
             {"action": "add_link", "link": "SERVES", "from_id": work, "to_id": part},
             {"action": "add_link", "link": "TOOK", "from_id": agent, "to_id": work},
             {"action": "add_if_absent", "kind": "File", "fields": {"path": path}},
             {"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": hooks.named_id(root, "File", path)}]
    for step in steps:
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step


def restart(world, ups, up_a, up_b):
    """Carry the records both ways (a sync takes the copy lock) and start an `up` on each copy again."""
    sync_all(world, up_a, up_b)
    return (ups(world.laptop, world.shared, L, every="30").ready(),
            ups(world.cloud, world.shared, C, every="30").ready())


def found(root):
    data = PageData(root)
    try:
        return talkheadsup.find(data)
    finally:
        data.close()


def run(root):
    data = PageData(root)
    try:
        return talkheadsup.run_once(root, data)
    finally:
        data.close()


def counts(root):
    return (query(root, "MATCH (m:Message) RETURN count(m) AS n")[0]["n"],
            query(root, "MATCH (t:TalkTurn) RETURN count(t) AS n")[0]["n"])


def two_touching(world, ups):
    """Two laptops, the laptop's agent on "Background saver" first and the cloud's agent on a second part later, both
    changing one file; both copies hold both works."""
    up_a, up_b = with_agents(world, ups)
    take(up_a, world.laptop, LAPTOP_AGENT, "work-laptop-backgroundsaver", CHOICE_MATCH)
    time.sleep(1.1)   # a work's time is kept to the second: the laptop's is plainly the earlier
    take(up_b, world.cloud, CLOUD_AGENT, "work-cloud-keyboard", CHOICE_DRAG)
    return restart(world, ups, up_a, up_b)


# ---- finding the pairs ------------------------------------------------------------------------

def test_a_pair_of_works_on_different_parts_by_different_agents_on_one_file_is_found_on_both_laptops(world, ups):
    up_a, up_b = two_touching(world, ups)
    for root in (world.laptop, world.cloud):
        [pair] = found(root)
        assert pair["file"] == PATH
        assert pair["works"] == ["work-laptop-backgroundsaver", "work-cloud-keyboard"]   # the earlier first
        assert [p["id"] for p in pair["parts"]] == [CHOICE_MATCH, CHOICE_DRAG]
        assert [a["id"] for a in pair["agents"]] == [LAPTOP_AGENT, CLOUD_AGENT]
        assert [a["name"] for a in pair["agents"]] == ["laptop helper", "cloud helper"]
        assert all(p["title"] for p in pair["parts"])


def test_the_same_part_or_the_same_agent_gives_no_heads_up(world, ups):
    up_a, up_b = with_agents(world, ups)
    take(up_a, world.laptop, LAPTOP_AGENT, "work-laptop-one", CHOICE_MATCH)
    take(up_a, world.laptop, LAPTOP_AGENT, "work-laptop-two", CHOICE_DRAG)   # the same agent, a different part
    assert found(world.laptop) == []
    take(up_a, world.laptop, CLOUD_AGENT, "work-laptop-three", CHOICE_MATCH)   # another agent, the first one's part
    [pair] = found(world.laptop)   # only the second work and the third differ in both part and agent
    assert sorted(pair["works"]) == ["work-laptop-three", "work-laptop-two"]   # the same second: ordered by id
    assert sorted(p["id"] for p in pair["parts"]) == [CHOICE_DRAG, CHOICE_MATCH]
    # a different file is no pair
    take(up_a, world.laptop, CLOUD_AGENT, "work-laptop-four", CHOICE_MATCH, path="src/other.py")
    assert [sorted(p["works"]) for p in found(world.laptop)] == [["work-laptop-three", "work-laptop-two"]]
    assert len(run(world.laptop)) == 3 and counts(world.laptop) == (2, 1)   # one pair: a turn and a message to each agent (both claims came from this laptop)


def test_an_agent_whose_tool_is_talk_box_is_never_in_a_pair(world, ups):
    up_a, up_b = with_agents(world, ups)
    box = "agent-laptop-talkbox"
    assert up_a.submit({"action": "add_item", "kind": "Agent", "item_id": box,
                        "fields": {"name": "All-Nighter", "tool": "talk box"}})["outcome"]["outcome"] == "accepted"
    take(up_a, world.laptop, LAPTOP_AGENT, "work-laptop-one", CHOICE_MATCH)
    take(up_a, world.laptop, box, "work-laptop-box", CHOICE_DRAG)
    assert found(world.laptop) == []
    assert run(world.laptop) == [] and counts(world.laptop) == (0, 0)


def test_a_copy_with_no_work_or_an_old_kinds_file_has_no_pairs(world, ups):
    with_agents(world, ups)
    assert found(world.laptop) == [] and run(world.laptop) == []


# ---- recording --------------------------------------------------------------------------------

def test_each_laptop_messages_only_its_own_agent_and_one_turn_exists_after_a_sync(world, ups):
    up_a, up_b = two_touching(world, ups)
    # the laptop holds the earlier work: it writes its agent's message and the one turn
    lines = run(world.laptop)
    assert len(lines) == 2, lines
    [turn] = turns_of(world.laptop)
    assert turn["kind"] == "says" and turn["by"] == "" and turn["asked"] == "" and turn["for"] == []
    assert turn["answered"] is True and [s["text"] for s in turn["sentences"]] == [SAYS]
    assert [(r["kind"], r["item"]) for r in turn["rests_on"]] == [("Work", "work-laptop-backgroundsaver"),
                                                                  ("Work", "work-cloud-keyboard")]
    assert query(world.laptop, "MATCH (m:Message)-[:SENT_TO]->(a:Agent) RETURN a.id AS a") == [{"a": LAPTOP_AGENT}]
    [m] = sent_of(world.laptop)
    assert m["by"] == "" and m["words"] == TO_LAPTOP and m["agent"] == LAPTOP_AGENT and m["turn"] == turn["id"]
    assert turn["id"] == talkheadsup.turn_id("laptop", found(world.laptop)[0])
    assert m["id"] == talkheadsup.message_id("laptop", found(world.laptop)[0], LAPTOP_AGENT)
    # the cloud holds the later work: it writes its agent's message only, with no turn of its own
    lines = run(world.cloud)
    assert len(lines) == 1 and turns_of(world.cloud) == []
    [cm] = sent_of(world.cloud)
    assert cm["by"] == "" and cm["words"] == TO_CLOUD and cm["agent"] == CLOUD_AGENT and cm["turn"] == ""
    assert query(world.cloud, "MATCH (m:Message)-[:SENT_TO]->(a:Agent) RETURN a.id AS a") == [{"a": CLOUD_AGENT}]
    # after a sync the cloud sees the turn and links its message to it, once; nothing more is written
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert counts(world.cloud) == (2, 1)
    assert len(run(world.cloud)) == 1   # the missing link
    assert {m["agent"]: m["turn"] for m in sent_of(world.cloud)} == {LAPTOP_AGENT: turn["id"], CLOUD_AGENT: turn["id"]}
    assert run(world.cloud) == [] and run(world.laptop) == []
    up_a, up_b = restart(world, ups, up_a, up_b)
    assert counts(world.laptop) == counts(world.cloud) == (2, 1)
    assert {m["agent"]: m["turn"] for m in sent_of(world.laptop)} == {LAPTOP_AGENT: turn["id"], CLOUD_AGENT: turn["id"]}
    assert len(turns_of(world.laptop)) == len(turns_of(world.cloud)) == 1


def test_a_second_run_adds_nothing(world, ups):
    up_a, up_b = two_touching(world, ups)
    assert run(world.laptop) != []
    before = counts(world.laptop), query(world.laptop, "MATCH (n) RETURN count(n) AS n")
    assert run(world.laptop) == [] and run(world.laptop) == []
    assert (counts(world.laptop), query(world.laptop, "MATCH (n) RETURN count(n) AS n")) == before
    assert query(world.laptop, "MATCH ()-[r]->() RETURN count(r) AS n") == query(world.laptop, "MATCH ()-[r]->() RETURN count(r) AS n")


def test_the_heads_up_is_heard_until_the_agent_has_heard_it(world, ups):
    up_a, up_b = two_touching(world, ups)
    run(world.laptop)
    [got] = unheard(world.laptop, LAPTOP_AGENT)
    assert got["by"] == "" and got["words"] == TO_LAPTOP and got["id"].startswith("message-laptop-")
    assert got["turn"].startswith("talkturn-laptop-")
    assert unheard(world.laptop, CLOUD_AGENT) == []   # the cloud's agent's message is the cloud's to write
    hear(up_a, "laptop", LAPTOP_AGENT, got["id"])
    assert unheard(world.laptop, LAPTOP_AGENT) == []
    assert run(world.laptop) == []   # hearing it does not write it again


def test_the_words_are_fixed_and_a_long_title_is_cut_to_fit(world):
    pair = {"file": PATH, "works": ["work-laptop-a", "work-cloud-b"],
            "parts": [{"id": "choice-a", "title": "Background saver"}, {"id": "choice-b", "title": "Keyboard row"}],
            "agents": [{"id": "agent-a", "name": "emma-claude-2"}, {"id": "agent-b", "name": "matthew-codex-1"}]}
    assert talkheadsup.words(pair) == {
        "says": "“Background saver” (emma-claude-2) and “Keyboard row” (matthew-codex-1) both change "
                "src/clipboard/account.py.",
        "messages": ["Heads-up from the talk box: your part “Background saver” and matthew-codex-1's part "
                     "“Keyboard row” both change src/clipboard/account.py. Nothing is asked of you.",
                     "Heads-up from the talk box: your part “Keyboard row” and emma-claude-2's part "
                     "“Background saver” both change src/clipboard/account.py. Nothing is asked of you."]}
    long = {**pair, "file": "src/" + "deep/" * 60 + "file.py",
            "parts": [{"id": "x", "title": "T" * 80}, {"id": "y", "title": "U\n" * 40}],
            "agents": [{"id": "a", "name": "N" * 100}, {"id": "b", "name": "M" * 100}]}
    out = talkheadsup.words(long)
    assert len(out["says"]) <= talkrecords.SENTENCE_MAX and max(map(len, out["messages"])) <= talkrecords.WORDS_MAX
    assert "\n" not in out["says"] and out["messages"][0].endswith("Nothing is asked of you.")
    # whatever it says, it asks nothing
    for text in (*out["messages"], *talkheadsup.words(pair)["messages"]):
        assert text.startswith("Heads-up from the talk box:") and text.endswith("Nothing is asked of you.")


def test_whose_agent_it_is_is_decided_by_ids_and_by_the_person_slips(world):
    people = talkheadsup._people_of(world.laptop, "laptop")
    assert people == {JONATHAN} and talkheadsup._people_of(world.cloud, "cloud") == set()
    ours = talkheadsup._is_ours
    assert ours("laptop", "agent-laptop-1", "work-cloud-x", {}, set())          # its own claims made the agent
    assert ours("laptop", "agent-cloud-1", "work-laptop-x", {}, set())          # its claims made the work
    assert not ours("laptop", "agent-cloud-1", "work-cloud-x", {}, people)
    assert ours("laptop", "agent-cloud-1", "work-cloud-x", {"agent-cloud-1": {JONATHAN}}, people)   # works for Jonathan
    assert not ours("laptop", "agent-cloud-1", "work-cloud-x", {"agent-cloud-1": {"matthew"}}, people)


# ---- the page server's background check ------------------------------------------------------

class Served:
    """A page server in this process on a port the system gives it, with its heads-up check every 0.2 seconds."""

    def __init__(self, copy, monkeypatch, person=JONATHAN):
        monkeypatch.setattr(talkheadsup, "INTERVAL", 0.2)
        self.server = pageserver.make_server(copy, 0, person)   # port 0: the system hands out one

    def stop(self):
        self.server.server_close()
        self.server.data.close()


def test_the_page_server_checks_in_the_background_only_while_the_switch_is_on(world, ups, monkeypatch, off):
    up_a, up_b = two_touching(world, ups)
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert pageserver.talk_on() is False
    served = Served(world.laptop, monkeypatch)
    try:
        time.sleep(1.5)   # several checks, none of which does anything
        assert counts(world.laptop) == (0, 0)
        monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")   # read at each check, as at each request
        wait_for(lambda: counts(world.laptop) == (1, 1) or None, "the heads-up to be recorded", 60)
        assert [m["words"] for m in sent_of(world.laptop)] == [TO_LAPTOP]
        time.sleep(1.0)
        assert counts(world.laptop) == (1, 1)   # later checks add nothing
    finally:
        served.stop()


def test_closing_the_page_server_stops_the_check_and_no_person_starts_none(world, ups, monkeypatch):
    up_a, up_b = two_touching(world, ups)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    served = Served(world.laptop, monkeypatch)
    thread = served.server.headsup._thread
    assert thread is not None and thread.is_alive()
    served.stop()
    assert not thread.is_alive()
    nobody = Served(world.laptop, monkeypatch, person=None)
    try:
        assert nobody.server.headsup._thread is None
        time.sleep(0.8)
        assert counts(world.laptop) == (0, 0)
    finally:
        nobody.stop()


def test_a_failed_check_is_logged_in_one_plain_line_once_and_the_check_carries_on(world, ups, monkeypatch):
    logged = []
    background = talkheadsup.Background(world.laptop, JONATHAN, lambda: True, logged.append)
    up_a, up_b = two_touching(world, ups)
    try:
        calls = []

        def broken(copy, data):
            calls.append(1)
            raise talkrecords.TalkRecordError("This laptop's helper slip does not allow messages yet.")

        monkeypatch.setattr(talkheadsup, "run_once", broken)
        assert background.check() == [] and background.check() == []
        assert logged == ["talk box heads-up: This laptop's helper slip does not allow messages yet."] and len(calls) == 2

        def odd(copy, data):
            raise ValueError("secret detail")

        monkeypatch.setattr(talkheadsup, "run_once", odd)
        assert background.check() == []
        assert logged[-1] == "talk box heads-up: the heads-up check could not run (ValueError)" and len(logged) == 2
        monkeypatch.undo()
        assert background.check() != []   # the next check is a fresh one, and it works
    finally:
        background.stop()


def test_nothing_runs_without_a_person_or_a_switch_or_an_up(world, ups, monkeypatch):
    logged = []
    called = []
    monkeypatch.setattr(talkheadsup, "run_once", lambda *a: called.append(1) or [])
    assert talkheadsup.Background(world.laptop, JONATHAN, lambda: False, logged.append).check() == []
    assert talkheadsup.Background(world.laptop, None, lambda: True, logged.append).check() == []
    assert talkheadsup.Background(world.laptop, JONATHAN, lambda: True, logged.append).check() == []   # no `up` yet
    assert called == [] and logged == []


def test_a_copy_does_not_take_another_copys_agent_or_work_whose_name_starts_with_its_own():
    """`matthew-codex` and `matthew-codex-2`: the first's prefix `agent-matthew-codex-` also starts the second's ids."""
    ours = talkheadsup._is_ours
    assert ours("matthew-codex", "agent-matthew-codex-1", "work-emma-claude-x", {}, set())
    assert ours("matthew-codex-2", "agent-matthew-codex-2-1", "work-emma-claude-x", {}, set())
    assert not ours("matthew-codex", "agent-matthew-codex-2-1", "work-emma-claude-x", {}, set())
    assert not ours("matthew-codex", "agent-emma-claude-1", "work-matthew-codex-2-x", {}, set())
    assert ours("matthew-codex", "agent-emma-claude-1", "work-matthew-codex-x", {}, set())


def test_a_waiting_turn_of_another_copy_whose_name_starts_with_this_copys_is_not_linked_by_it(tmp_path, monkeypatch):
    """The turn files in `talk/` are matched by the copy's prefix: `talkturn-matthew-codex-*` must not take a file of
    `talkturn-matthew-codex-2-…`. Only that other copy's file is there, so nothing waits and no link is looked into."""
    folder = tmp_path / "talk"
    folder.mkdir()
    other = "talkturn-matthew-codex-2-0123"
    (folder / f"{other}.json").write_text(json.dumps({"id": other, "became": ["version-x"]}), encoding="utf-8")
    monkeypatch.setattr(talkheadsup.client, "copy_name", lambda copy: "matthew-codex")
    looked = []
    monkeypatch.setattr(talkheadsup.talkrecords, "may_link", lambda copy: looked.append(copy) or (False, ""))
    assert talkheadsup.link_became(tmp_path, object()) == [] and looked == []
