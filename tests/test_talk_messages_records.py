"""Messages and the turn's new links (docs/kinds.md, "Messages"): a person's message to one named agent (`Message`,
`SENT_TO`, `ASKED_IN`), who a turn is for (`FOR`), which parts it mentions (`MENTIONS`) and the three kinds of turn
(`asked`, `says`, `reply`). Recording through a real running `up` as the laptop's helper, reading back on a second
copy after a sync, an agent's `Heard` and `SaidBack` of a message, and a copy made with the kinds before them.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import re
import subprocess
import sys

import pytest

import test_changes
from gatekeeper import handout, hooks, keys, research, slips, start, talkrecords
from gatekeeper import kinds as kinds_mod
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN, REPO, TEAM_FILE, World, first
from test_handout_records import OLD_FILE, sync_all, two_copies
from test_hooks import CHOICE_DRAG, CHOICE_MATCH, rows, sign, start as start_up
from test_research_notes import helper_slip_text
from test_talk_records import V1, a_turn

LAPTOP_AGENT, CLOUD_AGENT = "agent-laptop-1", "agent-cloud-1"
TID = talkrecords.turn_id


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record everything the hooks list, talk turns and messages
    included."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def with_agents(world, ups):
    """The two copies running, version 1 signed, each copy's agent known to both."""
    up_a, up_b = two_copies(world, ups)
    assert up_a.submit({"action": "add_item", "kind": "Agent", "item_id": LAPTOP_AGENT,
                        "fields": {"name": "laptop helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    sync_all(world, up_a, up_b)
    return (ups(world.laptop, world.shared, L, every="30").ready(),
            ups(world.cloud, world.shared, C, every="30").ready())


def query(root, statement, **params):
    conn = ReadOnlyConnection(root / "graph")
    try:
        from gatekeeper import sorting
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


def turns_of(root):
    data = PageData(root)
    try:
        return talkrecords.read_turns(data)[0]
    finally:
        data.close()


def sent_of(root):
    data = PageData(root)
    try:
        return talkrecords.messages_sent(data)
    finally:
        data.close()


def unheard(root, agent):
    conn = ReadOnlyConnection(root / "graph")
    try:
        return talkrecords.messages_for(conn, agent)
    finally:
        conn.close()


def refused(fn, *args, **kw):
    with pytest.raises(talkrecords.TalkRecordError) as e:
        fn(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def hear(up, copy_name, agent, message):
    """What the listeners' hook will write when an agent hears a message: a Heard item, HEARD from the agent, OF
    the message."""
    hid = hooks.heard_item_id(copy_name, agent, message)
    for step in ({"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}},
                 {"action": "add_link", "link": "HEARD", "from_id": agent, "to_id": hid},
                 {"action": "add_link", "link": "OF", "from_id": hid, "to_id": message}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step
    return hid


def say_back(up, copy_name, agent, message, line):
    sid = hooks.said_item_id(copy_name, agent, message)
    for step in ({"action": "add_item", "kind": "SaidBack", "item_id": sid, "fields": {"line": line}},
                 {"action": "add_link", "link": "SAID", "from_id": agent, "to_id": sid},
                 {"action": "add_link", "link": "OF", "from_id": sid, "to_id": message}):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step


# ---- the kinds, the slip lines and the ids -------------------------------------------------------

def test_the_message_kind_and_links_are_in_the_team_file_and_signed_by_no_person():
    kinds = kinds_mod.load(TEAM_FILE)
    assert kinds.fields["Message"] == {"at", "by", "words"} and "kind" in kinds.fields["TalkTurn"]
    assert kinds.links["SENT_TO"] == {("Message", "Agent"), ("Pin", "Agent")} and kinds.links["ASKED_IN"] == {("Message", "TalkTurn"), ("ResearchReport", "TalkTurn"), ("ResearchRun", "TalkTurn")}
    assert kinds.links["FOR"] == {("TalkTurn", "Person")} and kinds.links["MENTIONS"] == {("TalkTurn", "Choice")}
    assert {("Heard", "Message"), ("SaidBack", "Message")} <= kinds.links["OF"]
    assert "Message" not in kinds.signed_kinds
    assert not any("Message" in l or l[0] in ("SENT_TO", "ASKED_IN", "FOR", "MENTIONS") for l in kinds.signed_links)


def test_the_slip_lines_end_with_the_message_lines_for_and_mentions():
    assert talkrecords.SLIP_LINES[0] == "add TalkTurn (at, by, asked, answered, answer, rests_on, drafted, version, kind)"
    n = len(handout.SLIP_LINES)
    assert talkrecords.SLIP_LINES[-(10 + n):-10] == handout.SLIP_LINES
    assert talkrecords.SLIP_LINES[-10:-3] == (
        "add Message (at, by, words)", "link Message SENT_TO Agent", "link Message ASKED_IN TalkTurn",
        "link Heard OF Message", "link SaidBack OF Message", "link TalkTurn FOR Person",
        "link TalkTurn MENTIONS Choice")
    assert talkrecords.MESSAGE_LINES == talkrecords.SLIP_LINES[-10:-5]
    kinds = kinds_mod.load(TEAM_FILE)
    for line in talkrecords.SLIP_LINES:
        slips.parse_grant(line, kinds)
    from gatekeeper import alreadybuilt, demotests, giveback, notesrecords, design, partreport, pins, productdrawing, room, runchange, signins, taking   # (pins' and the product drawing's lines last) the talk lines, then the demo tests' lines, then the already-built lines, then room's lines, then taking's, then the work list's
    tail = (len(demotests.SLIP_LINES) + len(alreadybuilt.SLIP_LINES) + len(room.SLIP_LINES) + len(taking.SLIP_LINES) + len(runchange.SLIP_LINES) + len(signins.SLIP_LINES)
            + len(giveback.SLIP_LINES) + len(notesrecords.SLIP_LINES) + len(pins.SLIP_LINES) + len(productdrawing.SLIP_LINES) + len(partreport.SLIP_LINES) + len(design.SLIP_LINES))
    assert hooks.SLIP_LINES[-tail:] == (demotests.SLIP_LINES + alreadybuilt.SLIP_LINES + room.SLIP_LINES + taking.SLIP_LINES + runchange.SLIP_LINES + signins.SLIP_LINES
                                        + giveback.SLIP_LINES + notesrecords.SLIP_LINES + pins.SLIP_LINES + productdrawing.SLIP_LINES + partreport.SLIP_LINES + design.SLIP_LINES)
    assert hooks.SLIP_LINES[:-tail][-len(talkrecords.SLIP_LINES):] == talkrecords.SLIP_LINES


def test_message_ids_start_as_a_team_copy_wants_and_never_repeat():
    a, b = talkrecords.message_id("laptop"), talkrecords.message_id("laptop")
    assert a != b and re.fullmatch(r"message-laptop-[0-9a-f]{16}", a)


def test_the_module_imports_nothing_heavy_and_messages_for_runs_without_loading_it():
    code = ("import sys; import gatekeeper.talkrecords as t\n"
            "class Conn:\n"
            "    def execute(self, q, p):\n"
            "        class R:\n"
            "            def fetchall(self): return []\n"
            "        return R()\n"
            "print(t.messages_for(Conn(), 'agent-x'), t.messages_for(lambda q, p: [], 'agent-x'))\n"
            "print([m for m in ('gatekeeper.pagedata', 'gatekeeper.research', 'gatekeeper.sorting', 'mcp', "
            "'gatekeeper.always_on') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": "src", "PATH": ""}, cwd=REPO).stdout.splitlines()
    assert out == ["[] []", "[]"]


# ---- the turn's kind --------------------------------------------------------------------------

def test_a_says_turn_may_be_empty_and_a_reply_carries_no_answer_and_each_kind_is_kept():
    says = a_turn(by="", asked="")
    assert talkrecords.fields_of(says, "says")["kind"] == "says"
    assert talkrecords.fields_of(a_turn(), "asked")["kind"] == "asked"
    assert talkrecords.fields_of({k: v for k, v in a_turn().items() if k != "kind"})["kind"] == "asked"
    reply = a_turn(answered=False, sentences=[], asked="Option B")
    assert talkrecords.fields_of(reply, "reply")["kind"] == "reply"
    assert "is empty" in refused(talkrecords.fields_of, says, "asked")
    assert "is empty" in refused(talkrecords.fields_of, a_turn(asked=""), "reply")
    assert "is empty" in refused(talkrecords.fields_of, a_turn(by=""), "asked")
    assert "carries no answer" in refused(talkrecords.fields_of, a_turn(asked="Option B"), "reply")
    assert "not a kind of turn" in refused(talkrecords.fields_of, a_turn(), "shouts")
    assert talkrecords.parse_fields({"kind": "says"})["kind"] == "says"
    assert talkrecords.parse_fields({"kind": "shouts"})["kind"] == "asked"
    assert talkrecords.parse_fields({})["kind"] == "asked" and talkrecords.parse_fields(None)["for"] == []


def test_each_kind_of_turn_for_people_and_mentions_are_recorded_and_read_back_on_both_copies(world, ups):
    up_a, up_b = with_agents(world, ups)
    asked = TID("laptop")
    lines = talkrecords.record_turn(world.laptop, asked, a_turn(), JONATHAN, for_people=[JONATHAN, JONATHAN],
                                    mentions=[CHOICE_MATCH, CHOICE_DRAG, CHOICE_MATCH, "choice-laptop-nothere", V1])
    assert lines[0] == f"Recorded talk turn {asked} (7 of 7 steps accepted)", lines   # the item, ASKED, FOR, two parts, two RESTS_ON
    assert any(l.startswith("  for jonathan") for l in lines) and f"  mentions {CHOICE_MATCH}" in lines
    assert f"  mentions {V1}" not in lines and "  mentions choice-laptop-nothere" not in lines
    # the talk box speaks first: no asker, no words, for one person
    says = TID("laptop")
    talkrecords.record_turn(world.laptop, says, a_turn(by="", asked="", at="2026-11-28T11:06:00Z"), "", kind="says",
                            for_people=[JONATHAN])
    # a reply to the turn it answers, as a RESTS_ON TalkTurn
    reply = TID("laptop")
    talkrecords.record_turn(world.laptop, reply, a_turn(asked="Option B", answered=False, sentences=[], at="2026-11-28T11:07:00Z",
                                                          rests_on=[{"kind": "TalkTurn", "item": says, "line": "Which one?"}]),
                            JONATHAN, kind="reply")
    assert query(world.laptop, "MATCH (t:TalkTurn)-[:RESTS_ON]->(u:TalkTurn) RETURN t.id AS a, u.id AS b") == [
        {"a": reply, "b": says}]
    assert query(world.laptop, "MATCH (p:Person)-[:ASKED]->(t:TalkTurn) RETURN t.id AS t ORDER BY t") == sorted(
        [{"t": asked}, {"t": reply}], key=lambda r: r["t"])   # the says turn has no asker
    sync_all(world, up_a, up_b)
    for root in (world.laptop, world.cloud):
        got = {t["id"]: t for t in turns_of(root)}
        assert set(got) == {asked, says, reply}
        assert (got[asked]["kind"], got[says]["kind"], got[reply]["kind"]) == ("asked", "says", "reply")
        assert got[asked]["for"] == [JONATHAN] and got[asked]["mentions"] == sorted([CHOICE_DRAG, CHOICE_MATCH])
        assert got[says]["for"] == [JONATHAN] and got[says]["by"] == "" and got[says]["asked"] == ""
        assert got[says]["asked_by"] == "" and got[reply]["for"] == [] and got[reply]["mentions"] == []
        assert got[reply]["answered"] is False and got[reply]["sentences"] == []


def test_a_name_that_is_not_a_person_is_refused_plainly_and_a_bad_kind_or_list_records_nothing(world, ups):
    up_a, up_b = with_agents(world, ups)
    tid = TID("laptop")
    text = refused(talkrecords.record_turn, world.laptop, tid, a_turn(), JONATHAN, for_people=[JONATHAN, "zed"])
    assert text == "zed is not a person in the plan, so the turn was not recorded"
    assert "not a kind of turn" in refused(talkrecords.record_turn, world.laptop, tid, a_turn(), JONATHAN, kind="x")
    assert "must be lists of text" in refused(talkrecords.record_turn, world.laptop, tid, a_turn(), JONATHAN, for_people="jonathan")
    assert "must be lists of text" in refused(talkrecords.record_turn, world.laptop, tid, a_turn(), JONATHAN, mentions=[3])
    assert "carries no answer" in refused(talkrecords.record_turn, world.laptop, tid, a_turn(), JONATHAN, kind="reply")
    assert "name of who asked is empty" in refused(talkrecords.record_turn, world.laptop, tid, a_turn(), "")
    assert turns_of(world.laptop) == []


# ---- messages ---------------------------------------------------------------------------------

def test_a_message_is_refused_in_one_plain_line_when_it_cannot_be_recorded(world, ups):
    assert refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "hi", JONATHAN) == (
        "All-Nighter is not running, so nothing was recorded.")
    assert talkrecords.may_send(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")
    up_a, up_b = with_agents(world, ups)
    assert talkrecords.may_send(world.laptop) == (True, "")
    assert "is not an AI helper in the plan" in refused(talkrecords.record_message, world.laptop, "agent-laptop-nobody", "hi", JONATHAN)
    assert "is not an AI helper in the plan" in refused(talkrecords.record_message, world.laptop, V1, "hi", JONATHAN)
    assert "not a valid id" in refused(talkrecords.record_message, world.laptop, "not an id", "hi", JONATHAN)
    assert "not a valid id" in refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "hi", JONATHAN, turn_id="no good")
    assert "words is empty" in refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "  ", JONATHAN)
    assert "words is 501 characters, longer than the 500 allowed" in refused(
        talkrecords.record_message, world.laptop, CLOUD_AGENT, "w" * 501, JONATHAN)
    assert "character that cannot be kept" in refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "a\x00b", JONATHAN)
    assert "name of who sent it is empty" in refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "hi", "")
    assert "is not a copy folder" in refused(talkrecords.record_message, world.laptop / "graph", CLOUD_AGENT, "hi", JONATHAN)
    assert "message was not recorded" in refused(talkrecords.record_message, world.laptop, CLOUD_AGENT, "", JONATHAN)
    assert sent_of(world.laptop) == []


def test_a_message_to_an_agent_on_the_other_laptop_syncs_and_stays_unheard_until_it_hears(world, ups):
    up_a, up_b = with_agents(world, ups)
    asked = TID("laptop")
    talkrecords.record_turn(world.laptop, asked, a_turn(), JONATHAN)
    m1 = talkrecords.record_message(world.laptop, CLOUD_AGENT, "  Please take History next.\nThanks.  ", JONATHAN, turn_id=asked)
    m2 = talkrecords.record_message(world.laptop, CLOUD_AGENT, "And add a test.", JONATHAN, turn_id="talkturn-laptop-notinthegraph")
    m3 = talkrecords.record_message(world.laptop, LAPTOP_AGENT, "Stay on the saver.", JONATHAN)
    assert m1.startswith("message-laptop-") and len({m1, m2, m3}) == 3
    assert query(world.laptop, "MATCH (m:Message)-[:SENT_TO]->(a:Agent) RETURN m.id AS m, a.id AS a ORDER BY m") == sorted(
        [{"m": m1, "a": CLOUD_AGENT}, {"m": m2, "a": CLOUD_AGENT}, {"m": m3, "a": LAPTOP_AGENT}], key=lambda r: r["m"])
    assert query(world.laptop, "MATCH (m:Message)-[:ASKED_IN]->(t:TalkTurn) RETURN m.id AS m, t.id AS t") == [
        {"m": m1, "t": asked}]   # ASKED_IN only to a turn that is in the graph
    [row] = query(world.laptop, "MATCH (m:Message {id: $m}) RETURN m.by AS by, m.words AS words, m.at AS at", m=m1)
    assert row["by"] == JONATHAN and row["words"] == "Please take History next.\nThanks." and row["at"].endswith("Z")
    # the laptop's own agent reads its message; the cloud's agent is not heard by the laptop
    assert [m["id"] for m in unheard(world.laptop, LAPTOP_AGENT)] == [m3]
    # oldest first by the second it was written; two written in the same second tie and come back by id, so only
    # the set and the order of the seconds are checked (a person's clicks are never in the same second)
    first_two = unheard(world.laptop, CLOUD_AGENT)
    assert {m["id"] for m in first_two} == {m1, m2} and [m["at"] for m in first_two] == sorted(m["at"] for m in first_two)
    assert unheard(world.laptop, "agent-laptop-nobody") == [] and unheard(world.laptop, "") == []
    sync_all(world, up_a, up_b)
    up_a, up_b = (ups(world.laptop, world.shared, L, every="30").ready(),
                  ups(world.cloud, world.shared, C, every="30").ready())
    # on the other laptop: the same two, oldest first, each with its words and its turn
    got = unheard(world.cloud, CLOUD_AGENT)
    assert {m["id"] for m in got} == {m1, m2} and got[0]["at"] <= got[1]["at"]
    got = sorted(got, key=lambda m: m["id"] != m1)   # a same-second tie comes back by id: put m1 first to read both
    assert got[0] == {"id": m1, "at": got[0]["at"], "by": JONATHAN, "words": "Please take History next.\nThanks.",
                      "turn": asked}
    assert got[1]["turn"] == "" and set(got[0]) == {"id", "at", "by", "words", "turn"}
    # the agent hears the first: the way the listeners' hook writes it
    hear(up_b, "cloud", CLOUD_AGENT, m1)
    assert [m["id"] for m in unheard(world.cloud, CLOUD_AGENT)] == [m2]
    # a Heard of another agent, or of another message, hears nothing else
    assert [m["id"] for m in unheard(world.cloud, LAPTOP_AGENT)] == [m3]
    sent = {m["id"]: m for m in sent_of(world.cloud)}
    assert set(sent) == {m1, m2, m3}
    assert sent[m1]["heard_at"] and sent[m1]["heard_at"].endswith("Z") and sent[m1]["said_back"] is None
    assert sent[m2]["heard_at"] is None and sent[m3]["heard_at"] is None
    assert sent[m1]["agent"] == CLOUD_AGENT and sent[m1]["agent_name"] == "cloud helper" and sent[m1]["turn"] == asked
    assert sent[m1]["by"] == JONATHAN and sent[m1]["words"].startswith("Please take") and sent[m3]["agent_name"] == "laptop helper"
    # it says one line back about the message
    say_back(up_b, "cloud", CLOUD_AGENT, m1, "On it: History next.")
    again = {m["id"]: m for m in sent_of(world.cloud)}
    assert again[m1]["said_back"] == {"line": "On it: History next.", "at": again[m1]["said_back"]["at"]}
    assert again[m1]["said_back"]["at"].endswith("Z") and again[m2]["said_back"] is None
    sync_all(world, up_a, up_b)
    assert [m["id"] for m in unheard(world.laptop, CLOUD_AGENT)] == [m2]   # the Heard travelled back
    assert {m["id"]: (m["heard_at"], m["said_back"]) for m in sent_of(world.laptop)} == {
        k: (v["heard_at"], v["said_back"]) for k, v in {m["id"]: m for m in sent_of(world.cloud)}.items()}


def test_a_say_back_of_a_version_is_not_a_say_back_of_a_message(world, ups):
    up_a, up_b = with_agents(world, ups)
    mid = talkrecords.record_message(world.laptop, LAPTOP_AGENT, "Hello.", JONATHAN)
    hear(up_a, "laptop", LAPTOP_AGENT, V1)   # it heard the version, not the message
    say_back(up_a, "laptop", LAPTOP_AGENT, V1, "Heard version 1.")
    assert [m["id"] for m in unheard(world.laptop, LAPTOP_AGENT)] == [mid]
    [m] = sent_of(world.laptop)
    assert m["heard_at"] is None and m["said_back"] is None


def test_messages_for_works_on_the_read_only_connection_and_on_a_function(world, ups):
    up_a, up_b = with_agents(world, ups)
    mid = talkrecords.record_message(world.laptop, CLOUD_AGENT, "Hello.", JONATHAN)
    data = PageData(world.laptop)
    try:
        assert [m["id"] for m in talkrecords.messages_for(data._rows, CLOUD_AGENT)] == [mid]
        assert [m["id"] for m in data._read(lambda: talkrecords.messages_for(data._rows, CLOUD_AGENT))] == [mid]
    finally:
        data.close()


# ---- a copy that lacks the kinds or the slip lines ----------------------------------------------

def slip_of(world, helper=L):
    book, _ = load_slipbook(Copy.open(world.laptop))
    return book.current(helper)


def test_the_slip_check_refuses_instead_of_raising_when_the_kinds_lack_a_kind_or_link(world):
    full = slip_of(world)
    kinds = Copy.open(world.laptop).kinds
    assert talkrecords._slip_allows(full, kinds) and talkrecords._slip_allows(full, kinds, talkrecords.MESSAGE_LINES)
    text = TEAM_FILE.read_text(encoding="utf-8")
    cut = {"Handout": ('HANDS         = [["Handout", "Choice"]]\n', ""),
           "FOR": ('FOR           = [["TalkTurn", "Person"]]\n', ""),
           "MENTIONS": ('MENTIONS      = [["TalkTurn", "Choice"]]\n', ""),
           "Message": ('SENT_TO       = [["Message", "Agent"], ["Pin", "Agent"]]\n', "")}
    for name, (line, to) in cut.items():
        assert line in text, name
        less = kinds_mod.loads(text.replace(line, to).encode())
        assert talkrecords._slip_allows(full, less) is False, name
    assert talkrecords._slip_allows(None, kinds) is False
    # a kinds file with no Handout, Message, FOR or MENTIONS at all
    old = kinds_mod.loads(OLD_FILE.read_bytes())
    assert talkrecords._slip_allows(full, old) is False and talkrecords._slip_allows(full, old, ("add Message (at, by, words)",)) is False
    assert talkrecords._kinds_allow(old) is False and talkrecords._message_kinds_allow(old) is False


@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before talk turns and messages, with the helper slip of the lines it
    then listed."""
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1],
                            [x for x in hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1] if "Option" not in x.split()] + [x for x in research.SLIP_LINES[:-len(research.SHELF_SLIP_LINES)] if "Option" not in x.split()], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_reads_no_messages_refuses_plainly_then_takes_the_whole_file_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    sign(world, up, first())
    no_kinds = "This copy's kinds have no messages yet; ./start offers the upgrade."
    assert talkrecords.may_send(world.laptop) == (False, no_kinds)
    assert refused(talkrecords.record_message, world.laptop, "agent-laptop-1", "hi", JONATHAN) == no_kinds
    assert unheard(world.laptop, "agent-laptop-1") == []
    data = PageData(world.laptop)
    try:
        assert talkrecords.messages_sent(data) == [] and talkrecords.read_turns(data)[0] == []
    finally:
        data.close()
    assert talkrecords._slip_allows(slip_of(world), Copy.open(world.laptop).kinds) is False
    up.stop()
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    no_slip = "This laptop's helper slip does not allow messages yet; ./start offers a newer one."
    assert talkrecords.may_send(world.laptop) == (False, no_slip)
    assert refused(talkrecords.record_message, world.laptop, "agent-laptop-1", "hi", JONATHAN) == no_slip
    assert unheard(world.laptop, "agent-laptop-1") == []   # the kinds have Message now, and nothing was sent
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    text = start.helper_slip_job(copy, L, book.current(L))
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    book, _ = load_slipbook(Copy.open(world.laptop))
    assert talkrecords._slip_allows(book.current(L), copy.kinds)
    up = start_up(world, ups)
    assert talkrecords.may_send(world.laptop) == (True, "") and talkrecords.may_record(world.laptop) == (True, "")
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-1",
                      "fields": {"name": "helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    mid = talkrecords.record_message(world.laptop, "agent-laptop-1", "hi", JONATHAN)
    assert [m["id"] for m in unheard(world.laptop, "agent-laptop-1")] == [mid]
