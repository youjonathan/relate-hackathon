"""Notes edits (src/gatekeeper/notesrecords.py, docs/kinds.md, "Notes edits"): the fields and their caps, the slip lines, and
recording through a real running `up` as the laptop's helper with the talk box's Agent, reading edits back, and a copy
whose kinds or helper slip lack them.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import time
from pathlib import Path

import pytest

from gatekeeper import hooks, keys, notesrecords, slips, talkrecords
from gatekeeper import kinds as kinds_mod
from gatekeeper.copy import Copy, install_slip
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, TEAM_FILE, World, first
import test_changes
from test_hooks import sign
from test_research_notes import helper_slip_text
from test_talk_records import a_turn, world  # noqa: F401  (the team copies whose helpers may record notes edits)

WHO = ["People who copy several things on a phone and paste them later."]
UNDECIDED = ["How long a copy is kept.", "Whether images are saved."]


def an_edit(**over) -> dict:
    return {"by": JONATHAN, "who": WHO, "undecided": UNDECIDED, "said": "Wrote who it is for and two open questions.",
            "from": "a pasted chat, 9 lines", "seq": 1} | over


def refused(edit, *words):
    with pytest.raises(notesrecords.NotesRecordError) as e:
        notesrecords.fields_of(edit)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text and "not recorded" in text
    for w in words:
        assert w in text, (w, text)


def edits_of(root):
    data = PageData(root)
    try:
        return notesrecords.read_edits(data)
    finally:
        data.close()


# ---- the fields -------------------------------------------------------------------------------------

def test_the_slip_lines_are_the_design_lines_and_every_one_is_a_line_a_slip_may_hold():
    assert notesrecords.SLIP_LINES == (
        "add NotesEdit (at, by, who, undecided, said, from, seq)", "link Agent WROTE_NOTES NotesEdit",
        "link NotesEdit NOTES_FROM TalkTurn")
    kinds = kinds_mod.load(TEAM_FILE)
    for line in notesrecords.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert "NotesEdit" not in kinds.signed_kinds and not any("NotesEdit" in l for l in kinds.signed_links)
    from gatekeeper import design, partreport, pins, productdrawing
    after = len(pins.SLIP_LINES) + len(productdrawing.SLIP_LINES) + len(partreport.SLIP_LINES) + len(design.SLIP_LINES)   # pins', the product drawing's and the part reports' lines come last
    assert hooks.SLIP_LINES[-after - len(notesrecords.SLIP_LINES):-after] == notesrecords.SLIP_LINES


def test_an_edit_id_starts_as_a_team_copy_wants_and_never_repeats():
    a, b = notesrecords.edit_id("laptop"), notesrecords.edit_id("laptop")
    assert a != b and a.startswith("notesedit-laptop-") and len(a) == len("notesedit-laptop-") + 16


def test_fields_round_trip_and_the_lists_are_the_whole_section():
    fields = notesrecords.fields_of(an_edit())
    assert set(fields) == set(notesrecords.FIELDS) - {"at"} and fields["seq"] == 1
    assert all(isinstance(v, str) for k, v in fields.items() if k != "seq")
    assert notesrecords.parse_lines(fields["who"]) == WHO and notesrecords.parse_lines(fields["undecided"]) == UNDECIDED
    assert fields["by"] == JONATHAN and fields["from"] == "a pasted chat, 9 lines"
    empty = notesrecords.fields_of(an_edit(who=[], undecided=[], by=""))
    assert empty["who"] == "[]" and empty["undecided"] == "[]" and empty["by"] == ""
    padded = notesrecords.fields_of(an_edit(who=["  one   line  "], said="  Said it.  "))
    assert notesrecords.parse_lines(padded["who"]) == ["one line"] and padded["said"] == "Said it."


def test_the_caps_eight_lines_two_hundred_characters_three_hundred_in_said():
    assert len(notesrecords.parse_lines(notesrecords.fields_of(an_edit(who=[f"line {i}" for i in range(8)]))["who"])) == 8
    refused(an_edit(who=[f"line {i}" for i in range(9)]), "9 lines", "8 allowed")
    notesrecords.fields_of(an_edit(who=["y" * 200]))
    refused(an_edit(undecided=["y" * 201]), "201 characters", "200 allowed")
    notesrecords.fields_of(an_edit(said="s" * 300))
    refused(an_edit(said="s" * 301), "301 characters", "300 allowed")
    refused(an_edit(who=[" "]), "empty")
    refused(an_edit(said=""), "empty")
    refused(an_edit(who=["same", "same"]), "repeats")
    refused(an_edit(who="not a list"), "not a list")
    refused(an_edit(who=[3]), "not text")
    refused(an_edit(who=["bell\x07"]), "cannot be kept")
    refused(an_edit(who=["two\nlines"]), "cannot be kept")
    refused(an_edit(from_=""), ) if False else None
    refused(an_edit(**{"from": ""}), "empty")
    refused(an_edit(by="b" * 101), "101 characters")
    refused("not a dict", "not a set of fields")


def test_a_section_that_would_not_fit_the_store_is_refused_not_cut():
    quotes = ['"' * 140 + str(i) for i in range(8)]   # each quote is escaped in the JSON text
    refused(an_edit(who=quotes), "too long to keep")


def test_the_from_words_are_built_by_code():
    assert notesrecords.from_words("Who has not heard the change?") == "Who has not heard the change?"
    assert notesrecords.from_words("one\ntwo\n\nthree") == "a pasted chat, 3 lines"
    assert notesrecords.from_words("x" * 141) == "a pasted chat, 1 line"
    cut = notesrecords.from_words("y" * 140)
    assert cut == "y" * 140
    assert notesrecords.from_words("  spaced   out  words ") == "spaced out words"


# ---- recording, through a real `up` ---------------------------------------------------------------------

def test_an_edit_is_recorded_by_the_talk_boxs_agent_and_read_back(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    assert notesrecords.may_record(world.laptop) == (True, "")
    tid = talkrecords.turn_id("laptop")
    talkrecords.record_turn(world.laptop, tid, a_turn(rests_on=[], sentences=[], answered=False, version=""), JONATHAN)
    eid = notesrecords.record_edit(world.laptop, an_edit(), turn_id=tid)
    (edit,) = edits_of(world.laptop)
    assert edit["id"] == eid and eid.startswith("notesedit-laptop-")
    assert (edit["by"], edit["who"], edit["undecided"], edit["said"], edit["from"], edit["turn"]) == (
        JONATHAN, WHO, UNDECIDED, "Wrote who it is for and two open questions.", "a pasted chat, 9 lines", tid)
    assert edit["at"].endswith("Z")   # set by the gatekeeper
    data = PageData(world.laptop)
    try:
        rows = data._read(lambda: data._rows("MATCH (a:Agent)-[:WROTE_NOTES]->(e:NotesEdit) RETURN a.id AS agent, a.name AS name, a.tool AS tool"))
    finally:
        data.close()
    assert rows == [{"agent": "agent-laptop-talkbox", "name": "talk box", "tool": "talk box"}]


def test_an_edit_with_no_turn_is_allowed_and_a_turn_not_in_the_graph_is_left_unlinked(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    notesrecords.record_edit(world.laptop, an_edit(who=["First."], seq=None))
    notesrecords.record_edit(world.laptop, an_edit(who=["Second."], seq=None), person=JONATHAN, turn_id="talkturn-laptop-0123456789abcdef")
    first_, second = edits_of(world.laptop)
    assert first_["turn"] == "" and second["turn"] == "" and [e["who"] for e in (first_, second)] == [["First."], ["Second."]]


def test_the_person_given_is_the_by_unless_the_edit_has_one(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    notesrecords.record_edit(world.laptop, an_edit(by=""), person="matthew")
    (edit,) = edits_of(world.laptop)
    assert edit["by"] == "matthew"


def test_edits_recorded_in_one_second_are_ordered_by_seq_one_higher_each_time(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    ids = [notesrecords.record_edit(world.laptop, an_edit(who=[f"Edit {i}."], seq=None)) for i in range(3)]
    got = edits_of(world.laptop)
    assert [e["id"] for e in got] == ids and [e["seq"] for e in got] == [1, 2, 3]
    assert [e["at"] for e in got] == sorted(e["at"] for e in got)


def test_the_highest_seq_is_newest_whatever_the_second_or_the_id(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    # saved with a high seq first, then with a lower one: each is as its writer numbered it, so the first stays newest
    high = notesrecords.record_edit(world.laptop, an_edit(who=["High."], seq=5))
    low = notesrecords.record_edit(world.laptop, an_edit(who=["Low."], seq=4))
    assert [e["id"] for e in edits_of(world.laptop)] == [low, high]


def test_the_order_is_seq_then_at_then_id_and_a_missing_seq_is_zero():
    key = notesrecords.order_key
    old = {"id": "b", "at": "2026-01-01T00:00:09Z"}
    same_second = [{"id": "z", "at": "2026-01-01T00:00:10Z", "seq": 2}, {"id": "a", "at": "2026-01-01T00:00:10Z", "seq": 3},
                   {"id": "m", "at": "2026-01-01T00:00:10Z", "seq": 1}]
    assert [e["id"] for e in sorted([*same_second, old], key=key)] == ["b", "m", "z", "a"]
    tied = [{"id": "q", "at": "2026-01-01T00:00:11Z", "seq": 2}, {"id": "p", "at": "2026-01-01T00:00:10Z", "seq": 2}]
    assert [e["id"] for e in sorted(tied, key=key)] == ["p", "q"]   # equal seq: the later `at`, then the id, decide
    assert notesrecords.next_seq([]) == 1 and notesrecords.next_seq([old, *same_second]) == 4
    for bad in (None, True, -1, "3", 1.5):
        assert notesrecords.order_key({"id": "x", "at": "", "seq": bad})[0] == 0


def test_a_bad_edit_records_nothing(world, ups):  # noqa: F811
    sign(world, ups(world.laptop, world.shared, L, every="0.3").ready(), first())
    for bad in (an_edit(who=["x" * 201]), an_edit(said=""), an_edit(who="x"), an_edit(seq=0), an_edit(seq="1"), an_edit(seq=True)):
        with pytest.raises(notesrecords.NotesRecordError):
            notesrecords.record_edit(world.laptop, bad)
    with pytest.raises(notesrecords.NotesRecordError) as e:
        notesrecords.record_edit(world.laptop, an_edit(), turn_id="Not An Id")
    assert "not a valid id" in str(e.value)
    assert edits_of(world.laptop) == []


def test_with_no_gatekeeper_running_nothing_is_recorded(world):  # noqa: F811
    with pytest.raises(notesrecords.NotesRecordError) as e:
        notesrecords.record_edit(world.laptop, an_edit())
    assert str(e.value) == notesrecords.NOT_UP
    assert notesrecords.NOT_UP == f"All-Nighter is not running, so nothing was recorded."


# ---- a copy or a laptop that cannot hold an edit -----------------------------------------------------

@pytest.fixture
def no_kinds_world(tmp_path, monkeypatch):
    old = Path(__file__).resolve().parent / "fixtures" / "team-before-taking.toml"
    assert b"NotesEdit" not in old.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", old)
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1],
                            hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1], 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_a_copy_without_the_kinds_cannot_record_and_reads_no_edits(no_kinds_world, ups):  # noqa: F811
    sign(no_kinds_world, ups(no_kinds_world.laptop, no_kinds_world.shared, L, every="30").ready(), first())
    assert notesrecords.may_record(no_kinds_world.laptop) == (False, notesrecords.NO_KINDS)
    with pytest.raises(notesrecords.NotesRecordError) as e:
        notesrecords.record_edit(no_kinds_world.laptop, an_edit())
    assert str(e.value) == notesrecords.NO_KINDS
    assert edits_of(no_kinds_world.laptop) == []


@pytest.fixture
def old_slip_world(tmp_path):
    """A laptop whose helper slip holds every line but the Notes ones."""
    w = World(tmp_path)
    from gatekeeper import partreport
    lines = [l for l in hooks.SLIP_LINES if l not in notesrecords.SLIP_LINES and l not in partreport.SLIP_LINES]
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_a_helper_slip_without_the_lines_cannot_record(old_slip_world, ups):  # noqa: F811
    sign(old_slip_world, ups(old_slip_world.laptop, old_slip_world.shared, L, every="0.3").ready(), first())
    assert notesrecords.may_record(old_slip_world.laptop) == (False, notesrecords.NO_SLIP)
    with pytest.raises(notesrecords.NotesRecordError) as e:
        notesrecords.record_edit(old_slip_world.laptop, an_edit())
    assert str(e.value) == notesrecords.NO_SLIP and edits_of(old_slip_world.laptop) == []


def test_an_edit_recorded_on_one_copy_shows_on_the_other_after_both_sync(world, ups):  # noqa: F811
    from gatekeeper.sync import sync
    import test_changes as tc
    up_a = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up_a, first())
    ups(world.cloud, world.shared, tc.C, every="0.3").ready()
    eid = notesrecords.record_edit(world.laptop, an_edit())
    from test_always_on import wait_for
    got = wait_for(lambda: edits_of(world.cloud) or None, "the edit to reach the other copy")
    assert [e["id"] for e in got] == [eid] and got[0]["who"] == WHO
