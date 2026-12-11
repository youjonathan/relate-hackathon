"""Talk turns (docs/kinds.md, "Talk turns"): the record of one turn of the team's talk with the one agent.
The fields and their caps, recording through a real running `up` as the laptop's helper, reading a turn
back on a second copy after a sync, what the hooks tell a helper (unchanged), and a copy made with the
kinds before talk turns.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import re
import time

import pytest

import test_changes
from gatekeeper import handout, handoutheard, hooks, keys, research, slips, start, taking, talkrecords
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData
from gatekeeper.schema import MAX_TEXT
from gatekeeper.sync import sync
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, REPO, TEAM_FILE, World, first
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, context, folder_of, hook,  # noqa: F401
                        rows, sign, started, start as start_up)
from test_research_notes import helper_slip_text

QUESTION_LINKS = {"ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON", "RAISES", "RAISED_ON", "ASKED_FROM"}   # the open questions' own (their line)
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-talk.toml"  # the team kinds before talk turns
V1 = "version-laptop-v1"
LINE_AGENT = "matthew-codex-1 has not heard version 2 yet."


def a_turn(**over) -> dict:
    turn = {"at": "2026-11-28T11:05:12Z", "by": JONATHAN, "asked": "Who has not heard the change?", "answered": True,
            "sentences": [{"text": LINE_AGENT, "rests": [0]},
                          {"text": "History stays in the plan.", "rests": [1, 2]}],
            "rests_on": [{"kind": "Agent", "item": "agent-laptop-0123456789abcdef", "line": LINE_AGENT},
                         {"kind": "Choice", "item": CHOICE_MATCH, "line": 'Part "History" is in the plan now.'},
                         {"kind": "Version", "item": V1, "line": "Version 1 by jonathan: copies are saved in an app."}],
            "drafted": "", "version": V1, "kind": "asked", "for": [], "mentions": []}
    return turn | over


def refused_fields(turn, *words):
    with pytest.raises(talkrecords.TalkRecordError) as e:
        talkrecords.fields_of(turn)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    for w in words:
        assert w in text, (w, text)


# ---- the fields -------------------------------------------------------------------------------

def test_the_slip_lines_are_the_design_lines_and_every_one_is_a_line_a_slip_may_hold():
    assert talkrecords.SLIP_LINES == (
        "add TalkTurn (at, by, asked, answered, answer, rests_on, drafted, version, kind)", "link Person ASKED TalkTurn",
        *(f"link TalkTurn RESTS_ON {t}" for t in
          ("Version", "Choice", "Agent", "Work", "ScoringLine", "RequiredItem", "TalkTurn")),
        *handout.SLIP_LINES,
        "add Message (at, by, words)", "link Message SENT_TO Agent", "link Message ASKED_IN TalkTurn",
        "link Heard OF Message", "link SaidBack OF Message", "link TalkTurn FOR Person",
        "link TalkTurn MENTIONS Choice",
        "link TalkTurn LED_TO Version", "link Decided DECIDED_IN TalkTurn", "link Agent ASKED_TEAM TalkTurn")
    kinds = kinds_mod.load(TEAM_FILE)
    for line in talkrecords.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert "TalkTurn" not in kinds.signed_kinds and not any("TalkTurn" in l for l in kinds.signed_links)
    from gatekeeper import alreadybuilt, demotests, giveback, notesrecords, design, partreport, pins, productdrawing, room, runchange, signins, taking   # the part reports' lines come last, the product drawing's before them, pins' before those, the work list's before those, taking's, room's, the already-built lines, the demo test lines
    own = hooks.SLIP_LINES[:-len(design.SLIP_LINES) - len(partreport.SLIP_LINES) - len(productdrawing.SLIP_LINES) - len(pins.SLIP_LINES) - len(notesrecords.SLIP_LINES) - len(giveback.SLIP_LINES) - len(signins.SLIP_LINES) - len(runchange.SLIP_LINES) - len(taking.SLIP_LINES) - len(room.SLIP_LINES) - len(alreadybuilt.SLIP_LINES) - len(demotests.SLIP_LINES)]
    assert own[-len(talkrecords.SLIP_LINES):] == talkrecords.SLIP_LINES
    assert own[:-len(talkrecords.SLIP_LINES)] == hooks._HOOK_SLIP_LINES + handoutheard.SLIP_LINES + research.SLIP_LINES
    assert hooks.SLIP_LINES[len(own):] == (demotests.SLIP_LINES + alreadybuilt.SLIP_LINES + room.SLIP_LINES + taking.SLIP_LINES + runchange.SLIP_LINES + signins.SLIP_LINES
                                           + giveback.SLIP_LINES + notesrecords.SLIP_LINES + pins.SLIP_LINES + productdrawing.SLIP_LINES + partreport.SLIP_LINES + design.SLIP_LINES)


def test_the_ids_start_as_a_team_copy_wants_and_never_repeat():
    a, b = talkrecords.turn_id("laptop"), talkrecords.turn_id("laptop")
    assert a != b and a.startswith("talkturn-laptop-") and len(a) == len("talkturn-laptop-") + 16
    assert a.rsplit("-", 1)[1].isalnum()


def test_fields_round_trip():
    turn = a_turn(drafted="Drop Background saver")
    fields = talkrecords.fields_of(turn)
    assert set(fields) == set(talkrecords.FIELDS) and all(isinstance(v, str) for v in fields.values())
    assert fields["answered"] == "yes" and fields["drafted"] == "Drop Background saver"
    assert json.loads(fields["answer"]) == [[LINE_AGENT, [0]], ["History stays in the plan.", [1, 2]]]
    assert talkrecords.parse_fields(fields) == turn
    no = a_turn(answered=False, sentences=[], rests_on=[], drafted="", version="")
    assert talkrecords.fields_of(no)["answer"] == "[]" and talkrecords.fields_of(no)["answered"] == "no"
    assert talkrecords.parse_fields(talkrecords.fields_of(no)) == no
    blank = a_turn(rests_on=[{"kind": "", "item": "", "line": "A line about nothing in the graph."}],
                   sentences=[{"text": "Yes.", "rests": [0]}])
    assert talkrecords.parse_fields(talkrecords.fields_of(blank)) == blank
    padded = talkrecords.fields_of(a_turn(asked="  who?\n  ", sentences=[{"text": " It is. ", "rests": [0]}]))
    assert padded["asked"] == "who?" and json.loads(padded["answer"]) == [["It is.", [0]]]


def test_parse_fields_gives_what_parses_and_never_raises():
    good = talkrecords.fields_of(a_turn())
    for broken in ({}, None, {"answer": "not json", "rests_on": "[1,2", "answered": "maybe"},
                   {**good, "answer": '{"a": 1}', "rests_on": '"text"'},
                   {**good, "answer": '[["ok", [0]], ["bad", "x"], 5, ["no cite", [9]]]', "rests_on": '[["Agent","a","l"],["x"]]'},
                   {**good, "at": None, "by": 3}):
        turn = talkrecords.parse_fields(broken)
        assert set(turn) == {"at", "by", "asked", "answered", "sentences", "rests_on", "drafted", "version", "kind",
                               "for", "mentions"}
    mixed = talkrecords.parse_fields({**good, "answer": '[["ok", [0]], ["bad", "x"], 5, ["no cite", [9]]]',
                                      "rests_on": '[["Agent","a","l"],["x"]]'})
    assert mixed["sentences"] == [{"text": "ok", "rests": [0]}, {"text": "no cite", "rests": []}]
    assert mixed["rests_on"] == [{"kind": "Agent", "item": "a", "line": "l"}]
    assert talkrecords.parse_fields({**good, "answer": "oops"})["sentences"] == []
    assert talkrecords.parse_fields({**good, "answered": "no"})["answered"] is False


def test_a_long_question_is_kept_by_its_first_1000_characters_cut_at_a_word():
    chat = " ".join(f"word{i}" for i in range(4000))
    kept = talkrecords.fields_of(a_turn(asked=chat))["asked"]
    assert len(kept) <= 1000 and kept.endswith("…") and len(kept) > 980
    assert chat.startswith(kept[:-1]) and chat[len(kept) - 1] == " "
    pasted = "w" * 1500   # no space to cut at: cut hard
    cut = talkrecords.fields_of(a_turn(asked=pasted))["asked"]
    assert cut == "w" * 999 + "…"
    assert talkrecords.fields_of(a_turn(asked="  " + "y" * 1000 + "  "))["asked"] == "y" * 1000   # fits: unchanged
    refused_fields(a_turn(asked="a" * 5000 + "\x00"), "character that cannot be kept")


def test_each_cap_is_refused_with_one_plain_line():
    refused_fields(a_turn(asked=""), "question is empty")
    refused_fields(a_turn(asked="   "), "question is empty")
    assert talkrecords.fields_of(a_turn(asked="x" * 1000))["asked"] == "x" * 1000
    refused_fields(a_turn(asked="a\x00b"), "character that cannot be kept")
    assert talkrecords.fields_of(a_turn(asked="two\nlines"))["asked"] == "two\nlines"
    refused_fields(a_turn(at="2026-11-28 11:05"), "YYYY-MM-DDTHH:MM:SSZ")
    refused_fields(a_turn(by=""), "name of who asked")
    refused_fields(a_turn(answered="yes"), "whether the plan answered")
    five = [{"text": f"Sentence {i}.", "rests": [0]} for i in range(5)]
    refused_fields(a_turn(sentences=five), "1 to 4 sentences", "has 5")
    refused_fields(a_turn(sentences=[]), "1 to 4 sentences")
    refused_fields(a_turn(answered=False), "no sentences")
    refused_fields(a_turn(sentences=[{"text": "s" * 301, "rests": [0]}]), "sentence is 301 characters", "300")
    assert talkrecords.fields_of(a_turn(sentences=[{"text": "s" * 300, "rests": [0]}]))
    refused_fields(a_turn(sentences=[{"text": "", "rests": [0]}]), "sentence is empty")
    refused_fields(a_turn(sentences=[{"text": "Yes.", "rests": []}]), "name one or more of the lines")
    refused_fields(a_turn(sentences=[{"text": "Yes.", "rests": [3]}]), "name one or more of the lines")
    refused_fields(a_turn(sentences=[{"text": "Yes.", "rests": [True]}]), "name one or more of the lines")
    seven = [{"kind": "", "item": "", "line": f"line {i}"} for i in range(7)]
    refused_fields(a_turn(rests_on=seven), "7 lines", "6 allowed")
    assert talkrecords.fields_of(a_turn(rests_on=seven[:6]))
    refused_fields(a_turn(rests_on=[{"kind": "Idea", "item": "", "line": "x"}] * 3), "not a kind an answer may rest on")
    refused_fields(a_turn(rests_on=[{"kind": "Agent", "item": "NOT AN ID", "line": "x"}] * 3), "not the id of an item")
    refused_fields(a_turn(rests_on=[{"kind": "Agent", "item": "agent-x-y", "line": "l" * 201}] * 3), "line the answer rests on is 201")
    refused_fields(a_turn(drafted="d" * 201), "drafted change is 201 characters", "200")
    assert talkrecords.fields_of(a_turn(drafted="d" * 200))
    refused_fields(a_turn(version="Not An Id"), "version is not the id")
    refused_fields("not a dict", "not a set of fields")


def test_a_worst_case_turn_fits_by_shortening_and_keeps_every_line_in_order():
    item = "scoringline-" + "x" * 51   # a 63 character id
    quotes = '"' * 200                  # every quote takes two characters in JSON
    rests = [{"kind": "ScoringLine", "item": item[:63 - i], "line": f"{i}" + quotes[:199]} for i in range(6)]
    sentences = [{"text": f"{i}" + '"' * 299, "rests": [0, 1, 2, 3, 4, 5]} for i in range(4)]
    turn = a_turn(sentences=sentences, rests_on=rests, asked="q" * 1000, drafted="d" * 200)
    fields = talkrecords.fields_of(turn)
    assert all(len(v) <= MAX_TEXT for v in fields.values())
    back = talkrecords.parse_fields(fields)
    assert len(back["sentences"]) == 4 and len(back["rests_on"]) == 6
    assert [s["text"][0] for s in back["sentences"]] == ["0", "1", "2", "3"]
    assert [r["line"][0] for r in back["rests_on"]] == ["0", "1", "2", "3", "4", "5"]
    assert [r["item"] for r in back["rests_on"]] == [r["item"] for r in rests]   # ids never touched
    assert all(s["rests"] == [0, 1, 2, 3, 4, 5] for s in back["sentences"])
    assert any(s["text"].endswith("…") for s in back["sentences"]) and any(r["line"].endswith("…") for r in back["rests_on"])
    assert len(fields["answer"]) > MAX_TEXT - 200 and len(fields["rests_on"]) > MAX_TEXT - 200  # no more cut than needed


def test_shortening_cuts_at_a_word_and_a_turn_that_fits_is_untouched():
    long = " ".join(["word"] * 60)   # 299 characters
    turn = a_turn(sentences=[{"text": long, "rests": [0]}] * 4, rests_on=[{"kind": "", "item": "", "line": ("é " * 100).strip()}] * 6)
    fields = talkrecords.fields_of(turn)
    assert talkrecords.parse_fields(fields)["sentences"][0]["text"] == long and len(fields["answer"]) <= MAX_TEXT
    quoted = " ".join(['"""'] * 75)[:299]   # every quote takes two characters in JSON: four of these do not fit
    heavy = a_turn(sentences=[{"text": quoted, "rests": [0]}] * 4)
    fields = talkrecords.fields_of(heavy)
    back = talkrecords.parse_fields(fields)
    assert len(fields["answer"]) <= MAX_TEXT and len(back["sentences"]) == 4
    for sentence in back["sentences"]:
        short = sentence["text"]
        assert short.endswith("…") and short != quoted
        assert set(short[:-1].split(" ")) == {'"""'}   # cut between words, never inside one


# ---- two copies, a real `up` -------------------------------------------------------------------

@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record the hooks' lines, research notes and talk turns."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, test_changes.C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def turns_of(root):
    data = PageData(root)
    try:
        return talkrecords.read_turns(data)
    finally:
        data.close()


def links(world, link):
    conn_rows = rows(world, f"MATCH (a)-[:{link}]->(b) RETURN a.id AS a, b.id AS b")
    return sorted((r["a"], r["b"]) for r in conn_rows)


def test_a_turn_recorded_on_one_copy_shows_on_the_other_after_both_sync(world, ups):
    up, _ = started(world, ups)
    agent = agent_id(world)
    turn = a_turn(rests_on=[{"kind": "Agent", "item": agent, "line": LINE_AGENT},
                            {"kind": "Choice", "item": CHOICE_MATCH, "line": 'Part "History" is in the plan now.'},
                            {"kind": "Version", "item": V1, "line": "Version 1 by jonathan: copies are saved in an app."},
                            {"kind": "Choice", "item": CHOICE_DRAG, "line": "wrong kind named"},
                            {"kind": "Work", "item": "work-laptop-nothere", "line": "an item that is not here"},
                            {"kind": "", "item": "", "line": "a line with no item"}],
                  sentences=[{"text": LINE_AGENT, "rests": [0]}, {"text": "History stays.", "rests": [1, 2, 5]}])
    # the kind says Choice but the item is a Version: not linked
    turn["rests_on"][3] = {"kind": "Agent", "item": V1, "line": "wrong kind named"}
    tid = talkrecords.turn_id("laptop")
    assert talkrecords.may_record(world.laptop) == (True, "")
    lines = talkrecords.record_turn(world.laptop, tid, turn, JONATHAN)
    assert lines[0] == f"Recorded talk turn {tid} (5 of 5 steps accepted)", lines
    # on the laptop: the item, ASKED from jonathan, RESTS_ON to the three that are in the graph with their kind
    person = hooks.named_id(world.laptop, "Person", JONATHAN)
    assert links(world, "ASKED") == [(person, tid)]
    assert links(world, "RESTS_ON") == sorted([(tid, agent), (tid, CHOICE_MATCH), (tid, V1)])
    # the same id again: the turn is there already and nothing changes
    with pytest.raises(talkrecords.TalkRecordError, match="already recorded"):
        talkrecords.record_turn(world.laptop, tid, turn, JONATHAN)
    # a second turn, from a person the graph does not know: the turn is recorded with no ASKED link
    time.sleep(1.1)   # `at` is the record's own time, to the second
    tid2 = talkrecords.turn_id("laptop")
    later = a_turn(at="2026-11-28T12:00:00Z", by="zed", asked="Is zed here?", answered=False, sentences=[], rests_on=[],
                   version="")
    assert talkrecords.record_turn(world.laptop, tid2, later, "zed")[0] == f"Recorded talk turn {tid2} (1 of 1 steps accepted)"
    assert links(world, "ASKED") == [(person, tid)] and len(links(world, "RESTS_ON")) == 3
    up.stop()
    # both copies take the records through the shared folder
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    assert cloud.snapshot()["items"] and any(i["id"] == tid for i in cloud.snapshot()["items"])
    laptop.close()
    cloud.close()
    world._open = []
    got, coverage = turns_of(world.cloud)
    assert coverage == "2 talk turns read from the graph"
    assert [t["id"] for t in got] == [tid, tid2]
    first_turn = got[0]
    assert first_turn["by"] == JONATHAN and first_turn["asked_by"] == JONATHAN and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", first_turn["at"]) and first_turn["at"] < got[1]["at"]
    assert first_turn["asked"] == turn["asked"] and first_turn["answered"] is True and first_turn["version"] == V1
    assert [s["text"] for s in first_turn["sentences"]] == [LINE_AGENT, "History stays."]
    assert [s["rests"] for s in first_turn["sentences"]] == [[0], [1, 2, 5]]
    assert first_turn["rests_on"] == turn["rests_on"]
    assert got[1]["asked_by"] == "" and got[1]["answered"] is False and got[1]["sentences"] == []
    # the links are in the other copy's graph too
    conn = PageData(world.cloud)
    try:
        asked = conn._read(lambda: conn._rows("MATCH (p:Person)-[:ASKED]->(t:TalkTurn) RETURN p.name AS p, t.id AS t"))
        rests = conn._read(lambda: conn._rows("MATCH (t:TalkTurn)-[:RESTS_ON]->(x) RETURN t.id AS t, x.id AS x"))
    finally:
        conn.close()
    assert asked == [{"p": JONATHAN, "t": tid}]
    assert sorted((r["t"], r["x"]) for r in rests) == sorted([(tid, agent), (tid, CHOICE_MATCH), (tid, V1)])
    # the newest `limit`, oldest first
    data = PageData(world.cloud)
    try:
        newest, line = talkrecords.read_turns(data, limit=1)
    finally:
        data.close()
    assert [t["id"] for t in newest] == [tid2] and line == "the newest 1 of 2 talk turns read from the graph"


def test_reading_a_copy_with_no_turns_yet_gives_none(world):
    world.open(world.laptop).close()   # the copy has been started once, so its graph exists
    assert turns_of(world.laptop) == ([], "0 talk turns read from the graph")


def test_a_recorded_turn_changes_nothing_a_helper_is_told(world, ups):
    started(world, ups)
    steps = [("UserPromptSubmit", {"prompt": "go on"}), ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}),
             ("SessionStart", {"source": "resume"})]
    before = [hook(world, event, extra=extra) for event, extra in steps]
    assert any(b[0] for b in before)
    tid = talkrecords.turn_id("laptop")
    talkrecords.record_turn(world.laptop, tid, a_turn(), JONATHAN)
    assert links(world, "ASKED")
    after = [hook(world, event, extra=extra) for event, extra in steps]
    assert after == before
    assert "talkturn" not in json.dumps(after).lower() and tid not in json.dumps(after)


def test_recording_is_refused_in_one_plain_line_when_up_is_not_running(world):
    with pytest.raises(talkrecords.TalkRecordError) as e:
        talkrecords.record_turn(world.laptop, talkrecords.turn_id("laptop"), a_turn(), JONATHAN)
    assert str(e.value) == "All-Nighter is not running, so nothing was recorded."
    assert talkrecords.may_record(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")


def test_a_turn_that_breaks_a_cap_is_refused_before_anything_is_sent(world, ups):
    start_up(world, ups)
    with pytest.raises(talkrecords.TalkRecordError, match="101 characters"):
        talkrecords.record_turn(world.laptop, talkrecords.turn_id("laptop"), a_turn(by="b" * 101), JONATHAN)
    with pytest.raises(talkrecords.TalkRecordError, match="id does not start with"):
        talkrecords.record_turn(world.laptop, "talkturn-cloud-0123456789abcdef", a_turn(), JONATHAN)
    assert rows(world, "MATCH (t:TalkTurn) RETURN t.id AS id") == []


# ---- a copy made before talk turns -------------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before talk turns, with a helper slip of the lines it then listed."""
    assert b"TalkTurn" not in OLD_FILE.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], [x for x in (hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1] + tuple(research.SLIP_LINES[:-len(research.SHELF_SLIP_LINES)])) if "Option" not in x.split()], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_the_newer_team_file_only_adds_to_the_one_before_talk_turns():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert {"TalkTurn"} <= set(new.fields) - set(old.fields) <= {"TalkTurn", "Handout", "Message", "Question", "Option", "Pick",
                                                                                "Session", "Ended", "Decided", "Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer", "Dependency", "Raised", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}   # room readings, the work list
    assert {"ASKED", "RESTS_ON"} <= set(new.links) - set(old.links) <= {"ASKED", "RESTS_ON", "HANDS", "SENT_TO", "ASKED_IN", "FOR", "MENTIONS", *QUESTION_LINKS, "REGISTERED", "ENDED", "DECIDED", "ABOUT", "ADDED", "CREATED", "DECIDED_IN", "ASKED_TEAM", "LED_TO", "LISTED_BY", "ENDED_BY", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.signed_kinds - old.signed_kinds <= {"Question", "Option", "Pick", "Rights", "RightsLine", "RightsClass", "AskAnswer"}   # the open questions' own, from their line, and the rights'
    assert {l for l in new.signed_links - old.signed_links if l[0] not in QUESTION_LINKS} == {("ANSWERS", "AskAnswer", "Ask"), ("LISTED_IN", "RightsClass", "Rights"), ("LISTED_IN", "RightsLine", "Rights"),
          ("OVERTURNS", "Overturn", "Decided"), ("RECORDED_BY", "AskAnswer", "Person"), ("RECORDED_BY", "Rights", "Person"),
          ("SUPERSEDES", "AskAnswer", "AskAnswer"), ("SUPERSEDES", "Rights", "Rights"),
          ("LISTED_BY", "Agent", "Person"), ("ENDED_BY", "Agent", "Person")}


def test_an_old_copy_refuses_to_record_then_takes_the_upgrade_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    ok, why = talkrecords.may_record(world.laptop)
    assert (ok, why) == (False, "This copy's kinds have no talk turns yet; ./start offers the upgrade.")
    with pytest.raises(talkrecords.TalkRecordError) as e:
        talkrecords.record_turn(world.laptop, talkrecords.turn_id("laptop"), a_turn(), JONATHAN)
    assert str(e.value) == "This copy's kinds have no talk turns yet; ./start offers the upgrade."
    assert turns_of(world.laptop) == ([], "this copy's kinds have no talk turns, so none were read")
    up.stop()
    # the prompt `./start` shows: the kinds upgrade (the repo's kinds file), then the newer helper slip
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    ok, why = talkrecords.may_record(world.laptop)
    assert (ok, why) == (False, "This laptop's helper slip does not allow talk turns yet; ./start offers a newer one.")
    with pytest.raises(talkrecords.TalkRecordError) as e:
        talkrecords.record_turn(world.laptop, talkrecords.turn_id("laptop"), a_turn(), JONATHAN)
    assert str(e.value) == "This laptop's helper slip does not allow talk turns yet; ./start offers a newer one."
    assert turns_of(world.laptop) == ([], "0 talk turns read from the graph")
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    current = book.current(L)
    assert not talkrecords._slip_allows(current, copy.kinds)
    text = start.helper_slip_job(copy, L, current)
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    book, _ = load_slipbook(Copy.open(world.laptop))
    assert talkrecords._slip_allows(book.current(L), copy.kinds)
    assert start.helper_slip_job(Copy.open(world.laptop), L, book.current(L)) is None   # nothing more to offer
    # after both: a turn is recorded
    started_again = start_up(world, ups)
    assert started_again.call({"op": "ping"})["ok"]
    assert talkrecords.may_record(world.laptop) == (True, "")
    sign(world, started_again, first())
    tid = talkrecords.turn_id("laptop")
    assert talkrecords.record_turn(world.laptop, tid, a_turn(), JONATHAN)[0].startswith(f"Recorded talk turn {tid}")
    got, _ = turns_of(world.laptop)
    assert [t["id"] for t in got] == [tid]
