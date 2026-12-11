"""The raised clash's seam: the `Raised` kind and its links in the team's kinds file, the id of a
raise, the helper slip lines, and the fixture of what `GET /api/questions` answers with a raise."""

import json
from pathlib import Path

import pytest

from gatekeeper import hooks, questions, slips
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.kinds import load as load_kinds

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-raised.toml"  # the team kinds before the raised clash
RAISE_LINES = ("add Raised (options, at)", "link Raised RAISES SaidBack", "link Raised RAISED_ON Work")


def lines_for_old_kinds(lines):
    """The slip lines the team kinds before the raised clash can read (the later kinds' lines have no kind there)."""
    from gatekeeper import slips
    old = kinds_mod.loads(OLD_FILE.read_bytes())
    keep = []
    for line in lines:
        try:
            slips.parse_grant(line, old)
        except slips.SlipError:
            continue
        keep.append(line)
    return tuple(keep)


def test_the_newer_team_file_only_adds_the_raise_to_the_one_before():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert set(new.fields) - set(old.fields) == {"Raised", "TalkTurn", "Handout", "Message", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}   # room readings, the work list; the talk box's kinds come from their own lines
    assert set(new.links) - set(old.links) == {"RAISES", "RAISED_ON", "ASKED_FROM", "ASKED_IN", "ASKED_TEAM", "DECIDED_IN", "FOR", "HANDS",
                                               "LED_TO", "MENTIONS", "RESTS_ON", "SENT_TO", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.fields["Raised"] == {"options", "at"}
    assert new.links["RAISES"] == {("Raised", "SaidBack")} and new.links["RAISED_ON"] == {("Raised", "Work")}
    assert new.links["ASKED_FROM"] == {("Question", "Raised")}
    assert new.signed_links - old.signed_links == {("ASKED_FROM", "Question", "Raised")}
    assert new.signed_kinds == old.signed_kinds  # a raise is a helper's record


def test_a_helper_slip_may_hold_the_raise_lines_and_no_slip_may_ask_from_a_raise():
    kinds = load_kinds(TEAM_FILE)
    for line in RAISE_LINES:
        slips.parse_grant(line, kinds)
    with pytest.raises(slips.SlipError):
        slips.parse_grant("link Question ASKED_FROM Raised", kinds)


def test_the_helper_slip_lines_carry_the_raise_lines_after_the_say_back_lines():
    lines = hooks.SLIP_LINES
    assert all(line in lines for line in RAISE_LINES)
    assert lines.index("link SaidBack OF Version") < lines.index(RAISE_LINES[0])


def test_a_raise_id_is_worked_out_from_the_copy_the_helper_and_the_version():
    one = questions.raised_item_id("emma", "agent-emma-claude1", "version-jonathan-1")
    assert one == questions.raised_item_id("emma", "agent-emma-claude1", "version-jonathan-1")
    assert one.startswith("raised-emma-") and len(one) == len("raised-emma-") + 16
    assert one != questions.raised_item_id("emma", "agent-emma-claude1", "version-jonathan-2")
    assert one != questions.raised_item_id("emma", "agent-emma-claude2", "version-jonathan-1")
    assert one != questions.raised_item_id("matthew", "agent-emma-claude1", "version-jonathan-1")
    assert len(questions.raised_item_id("c" * 30, "a" * 64, "v" * 64)) <= 64


def test_the_fixture_is_the_question_read_with_the_raises_and_raised_from():
    base = json.loads((REPO / "tests/fixtures/questions-answers.json").read_text())
    fx = json.loads((REPO / "tests/fixtures/raised-answers.json").read_text())
    assert set(fx) == set(base) | {"raised"}
    for q_base, q in zip(base["questions"], fx["questions"]):
        assert set(q) == set(q_base) | {"raised_from"}
        assert {k: v for k, v in q.items() if k != "raised_from"} == q_base
    by_id = {r["id"]: r for r in fx["raised"]}
    assert len(by_id) == 2
    fields = {"id", "line", "options", "at", "agent", "version", "idea", "part", "work", "question"}
    asked = [r for r in fx["raised"] if r["question"]]
    open_ = [r for r in fx["raised"] if not r["question"]]
    assert len(asked) == 1 and len(open_) == 1
    for r in fx["raised"]:
        assert set(r) == fields and set(r["agent"]) == {"id", "name", "tool", "laptop"}
        assert isinstance(r["options"], list) and len(r["options"]) <= 3
    assert [r["at"] for r in fx["raised"]] == sorted((r["at"] for r in fx["raised"]), reverse=True)
    from_q = [q for q in fx["questions"] if q["raised_from"]]
    assert [q["id"] for q in from_q] == [asked[0]["question"]]
    assert from_q[0]["raised_from"] == {"id": asked[0]["id"], "line": asked[0]["line"], "agent": asked[0]["agent"]["name"]}
