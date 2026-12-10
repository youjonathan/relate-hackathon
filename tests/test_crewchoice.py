"""What the research crew runs with when the orchestrator decides (`crewchoice`, docs/crew.md): the defaults, the deadline's
shortening, a person's kept changes and their 24 hours, the route's limits, the words and the line. No model is called."""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import crew, crewchoice

UTC = timezone.utc
NOW = datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def copy(tmp_path):
    d = tmp_path / "jonathan"
    d.mkdir()
    return d


def at(minutes):
    return NOW + timedelta(minutes=minutes)


def pick(copy, deadline=None, now=NOW):
    return crewchoice.choose(copy, now, deadline=deadline, tz=UTC)


def test_the_defaults_are_the_old_forms_and_the_line_says_them(copy):
    c = pick(copy)
    assert (c["minutes"], c["dollars"], c["rounds"], c["model"]) == (30, 10, 4, crew.DEFAULT_MODEL) == (30, 10, 4, "sonnet")
    assert c["why"] == {}
    assert c["line"] == "It stops at whichever comes first: 30 minutes, 10 dollars of your Claude usage, or 4 rounds (model: sonnet)."
    assert crewchoice.line(c) == c["line"]


def test_a_deadline_inside_the_time_box_shortens_it_to_end_fifteen_minutes_before(copy):
    c = pick(copy, deadline=NOW.replace(hour=12, minute=35))   # 35 minutes away: 20 minutes of room
    assert c["minutes"] == 20
    assert c["why"] == {"minutes": "20 minutes, so it ends before the deadline at 12:35 PM"}
    assert c["line"].endswith(" 20 minutes, so it ends before the deadline at 12:35 PM.") and "20 minutes, 10 dollars" in c["line"]
    assert pick(copy, deadline=at(45))["minutes"] == 30 and pick(copy, deadline=at(45))["why"] == {}   # exactly fits
    assert pick(copy, deadline=at(44))["minutes"] == 29
    assert pick(copy, deadline=at(600))["minutes"] == 30


def test_a_deadline_with_no_room_still_runs_five_minutes_and_says_it_is_close(copy):
    for deadline in (at(19), at(10), at(-30)):
        c = pick(copy, deadline=deadline)
        assert c["minutes"] == 5 and "close" in c["why"]["minutes"], deadline
    assert pick(copy, deadline=at(20))["minutes"] == 5 and "close" not in pick(copy, deadline=at(20))["why"]["minutes"]


def test_a_deadline_is_read_from_the_copy_only_when_not_given(copy):
    assert crewchoice.choose(copy, NOW, tz=UTC)["minutes"] == 30   # a folder with no plan: no deadline


def test_a_persons_change_is_kept_on_this_laptop_wins_and_is_in_the_line(copy):
    crewchoice.set(copy, "minutes", 60, "Jonathan", NOW)
    crewchoice.set(copy, "dollars", 20, "Jonathan", NOW)
    crewchoice.set(copy, "rounds", 6, "Emma", NOW)
    crewchoice.set(copy, "model", "opus", "Matthew", NOW)
    kept = json.loads((copy / "research" / "choices.json").read_text())
    assert kept["minutes"] == {"value": 60.0, "by": "Jonathan", "at": "2026-12-11T12:00:00Z"} and set(kept) == {"minutes", "dollars", "rounds", "model"}
    assert not list((copy / "research").glob("*.tmp"))
    c = pick(copy, deadline=at(40))   # the person's minutes win over the deadline
    assert (c["minutes"], c["dollars"], c["rounds"], c["model"]) == (60, 20, 6, "opus")
    assert c["why"]["minutes"] == "60 minutes, as Jonathan asked in Talk" and c["why"]["rounds"] == "6 rounds, as Emma asked in Talk"
    assert "60 minutes, as Jonathan asked in Talk; 20 dollars, as Jonathan asked in Talk" in c["line"]
    assert c["line"].startswith("It stops at whichever comes first: 60 minutes, 20 dollars of your Claude usage, or 6 rounds (model: opus).")


def test_a_change_holds_for_24_hours_and_a_newer_one_replaces_it(copy):
    crewchoice.set(copy, "rounds", 6, "Jonathan", NOW)
    assert pick(copy, now=NOW + timedelta(hours=23, minutes=59))["rounds"] == 6
    c = pick(copy, now=NOW + timedelta(hours=24))
    assert c["rounds"] == 4 and c["why"] == {}
    crewchoice.set(copy, "rounds", 3, "Emma", NOW + timedelta(hours=2))
    assert pick(copy, now=NOW + timedelta(hours=25))["rounds"] == 3


def test_a_kept_value_outside_the_limits_is_clamped_and_a_damaged_file_is_ignored(copy):
    from gatekeeper import crewwrites
    path = copy / "research" / "choices.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"minutes": {"value": 99999, "by": "Jonathan", "at": "2026-12-11T11:00:00Z"},
                                "rounds": {"value": 0, "by": "Jonathan", "at": "2026-12-11T11:00:00Z"},
                                "dollars": {"value": "ten", "by": "Jonathan", "at": "2026-12-11T11:00:00Z"},
                                "model": {"value": "gpt-4", "by": "Jonathan", "at": "2026-12-11T11:00:00Z"},
                                "other": {"value": 1, "by": "x", "at": "2026-12-11T11:00:00Z"}}))
    c = pick(copy)
    assert c["minutes"] == crewwrites.MINUTES[1] and c["rounds"] == crewwrites.ROUNDS[0] and c["dollars"] == 10 and c["model"] == "sonnet"
    path.write_text("not json")
    assert pick(copy)["minutes"] == 30


def test_set_refuses_with_one_plain_line_and_keeps_nothing(copy):
    bad = [("minutes", 0, "Jonathan"), ("minutes", 100000, "Jonathan"), ("minutes", "30", "Jonathan"), ("minutes", True, "Jonathan"),
           ("dollars", 0, "Jonathan"), ("dollars", 5000, "Jonathan"), ("rounds", 2.5, "Jonathan"), ("rounds", 0, "Jonathan"),
           ("rounds", 21, "Jonathan"), ("model", "gpt-4", "Jonathan"), ("model", 7, "Jonathan"), ("model", "sonnet; rm -rf", "Jonathan"),
           ("until", 5, "Jonathan"), ("minutes", 30, ""), ("minutes", 30, None), ("minutes", 30, "Jon\nathan")]
    for name, value, by in bad:
        with pytest.raises(crewchoice.ChoiceError) as e:
            crewchoice.set(copy, name, value, by, NOW)
        assert str(e.value) and "\n" not in str(e.value) and "Traceback" not in str(e.value), (name, value, by)
    with pytest.raises(crewchoice.ChoiceError):
        crewchoice.set(copy / "nowhere", "minutes", 30, "Jonathan", NOW)
    assert not (copy / "research").exists()
    crewchoice.set(copy, "model", "claude-opus-5-5", "Jonathan", NOW)   # a full model name is what the route accepts
    assert pick(copy)["model"] == "claude-opus-5-5"


def ctx(copy, now=NOW):
    return {"copy_dir": copy, "now": now}


def test_words_set_each_rule_and_answer_one_line(copy):
    assert crewchoice.words("research for 60 minutes", "Jonathan", ctx(copy)) == "Done: research runs for 60 minutes at most."
    assert crewchoice.words("Research up to 20 dollars.", "Jonathan", ctx(copy)) == "Done: research uses 20 dollars at most."
    assert crewchoice.words("research for at most 6 rounds", "Jonathan", ctx(copy)) == "Done: research runs for 6 rounds at most."
    assert crewchoice.words("research with opus", "Jonathan", ctx(copy)) == "Done: research uses the opus model."
    c = pick(copy)
    assert (c["minutes"], c["dollars"], c["rounds"], c["model"]) == (60, 20, 6, "opus")
    class Ctx:
        copy_dir, now = copy, NOW
    class Hook:   # Talk's word hook: the copy folder is `root` and there is no `now`
        root = copy
    assert crewchoice.words("research for 45 minutes", "Emma", Ctx).startswith("Done")
    assert pick(copy)["minutes"] == 45 and pick(copy)["why"]["minutes"].endswith("as Emma asked in Talk")
    assert crewchoice.words("research for 50 minutes", "Emma", Hook).startswith("Done")
    assert crewchoice.words("research for 55 minutes", "Emma", {"root": copy}).startswith("Done")
    assert pick(copy, now=datetime.now(UTC))["minutes"] == 55


def test_words_refuse_a_number_outside_the_limits_in_one_line_and_ignore_everything_else(copy):
    for text in ("research for 0 minutes", "research for 99999 minutes", "research up to 0 dollars", "research up to 5000 dollars",
                 "research for at most 0 rounds", "research for at most 99 rounds"):
        answer = crewchoice.words(text, "Jonathan", ctx(copy))
        assert answer and not answer.startswith("Done") and "\n" not in answer, text
    assert not (copy / "research").exists()
    for text in ("research", "research with care", "research with gpt-4", "please research for 60 minutes", "research for 60 minutes\nand more",
                 "research for 2.5 rounds", "stop at 6", "", "research for sixty minutes", None, 5):
        assert crewchoice.words(text, "Jonathan", ctx(copy)) is None, text
    assert not (copy / "research").exists()
    assert crewchoice.words("research for 60 minutes", "", ctx(copy))   # no name: one plain line, nothing kept
    assert not (copy / "research").exists()


def test_the_switch_is_off_in_the_shipped_file_and_on_by_name(monkeypatch, copy):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert crewchoice.is_on(copy) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "orchestrator_decides")
    assert crewchoice.is_on(copy) is True


def test_two_writers_never_leave_a_torn_file(copy):
    def write(name, value):
        for i in range(20):
            crewchoice.set(copy, name, value, "Jonathan", NOW)
    ts = [threading.Thread(target=write, args=a) for a in (("minutes", 10), ("rounds", 3))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert set(json.loads((copy / "research" / "choices.json").read_text())) <= {"minutes", "rounds"}
