"""Changing what All-Nighter chose, said in Talk (src/gatekeeper/talkrun.py, docs/talk.md "Changing what All-Nighter
chose"): the grammar (pure), the stop time across midnight with an explicit zone, each command through a real `up` and a
page server in this process, the refusals, a paste that changes nothing and goes to the stand-in model, the switches off,
and the `EXTRA` hook. Words are stand-ins."""

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from gatekeeper import handout, runchange, talkchat, talkrun
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_runchange import read_of
from test_talk_records import world  # noqa: F401  (the team copies whose helpers may record everything)
from test_talk_routes import AGENT, Live, standin, with_agent  # noqa: F401

PST = ZoneInfo("America/Los_Angeles")
CTX = {"parts": {"choice-a": "Groundwork", "choice-b": "Keyboard row", "choice-c": "Go to market"},
       "laptops": ["emma", "jonathan", "matthew"], "copy_name": "jonathan", "current": {}, "kinds": True,
       "agents": {"agent-e": {"name": "emma-claude", "person": "emma"}, "agent-m": {"name": "matthew-codex-1", "person": "matthew"}},
       "helper_laptops": {"agent-e": "emma", "agent-m": "matthew"}}


def say(text, now=None, ctx=CTX):
    return talkrun.run("/nowhere", "jonathan", text, ctx, now)


# ---- the grammar -------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, kind", [
    ("stop at 6", "stop"), ("Stop at 6pm", "stop"), ("stop at 6:30 am.", "stop"), ("stop at 18:00!", "stop"),
    ("end at 6 tonight", "stop"), ("please stop at 6", "stop"), ("stop at 6, please", "stop"),
    ("don't use codex", "codex"), ("Don’t use Codex tonight", "codex"), ("no codex tonight", "codex"),
    ("stop using codex", "codex"), ("use codex", "codex"), ("don't use codex on emma's laptop", "codex"),
    ("keep half of emma's week", "keep"), ("keep half of emma's usage", "keep"), ("keep 30% of emma's week", "keep"),
    ("leave emma 30%", "keep"), ("keep a tenth of everyone's usage", "keep"), ("keep half of our usage", "keep"),
    ("run 3 helpers", "helpers"), ("run 3 helpers at once", "helpers"), ("3 helpers at once", "helpers"),
    ("run two helpers on matthew's laptop", "helpers"),
    ("test with `make test`", "test"), ("tests: `make test`", "test"), ("use `make test` for tests", "test"),
    ("test with `make test` please", "test"), ("Please use `make test` for tests.", "test"), ("tests: `make test`.", "test"),
    ("no tests", "test"), ("No test command.", "test"),
    ("give Groundwork to matthew-codex-1", "give"), ("hand Groundwork to emma-claude", "give"),
    ("take Groundwork back", "back"),
    ("pull an all-nighter", "pull"), ("Pull an all-nighter.", "pull"), ("please start tonight's run", "pull"), ("start the all-nighter!", "pull"), ("start tonight's all-nighter", "pull"), ("Start the night.", "pull"), ("don't build Groundwork tonight", "back"),
])
def test_a_message_that_is_wholly_one_command_is_one(text, kind):
    assert talkrun.grammar(text)[0] == kind


@pytest.mark.parametrize("text", [
    "stop at 6 and then tell Emma", "who should stop at 6?", "stop at 6\nplease", "stop at 6 " + "x" * 200,
    "I think we should stop at 6", "keep half", "why don't we use codex", "test the app", "",
    "Emma: stop at 6\nJonathan: ok", "Test: does the login page work on Safari?", "Tests: 3 failing, can someone look?",
    "tests: make test", "test with make test", "should we pull an all-nighter?", "pull an all-nighter?", "let's pull an all-nighter", "Start tonight.", "start tonight", "start the run", "start a run", "start our run",
    "begin the run", "begin the night", "kick off the run", None, 5, "give Groundwork", "take it easy",
])
def test_anything_else_is_not_a_command(text):
    assert talkrun.grammar(text) is None


def test_the_test_command_keeps_its_own_case_and_dots():
    assert talkrun.grammar("tests: `pytest -q .`.") == ("test", {"cmd": "pytest -q ."})
    assert talkrun.grammar("test with `./Run Tests -v`.") == ("test", {"cmd": "./Run Tests -v"})


# ---- the stop time -----------------------------------------------------------------------------------

def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.fixture
def pacific(monkeypatch):
    monkeypatch.setattr(talkrun, "ZONE", PST)


@pytest.mark.parametrize("now, text, until", [
    (utc(2026, 12, 11, 2, 0), "stop at 6", "2026-12-11T14:00:00Z"),            # 6 PM Dec 10 in Pacific: 6 AM comes first
    (utc(2026, 12, 11, 7, 50), "stop at 6", "2026-12-11T14:00:00Z"),           # 11:50 PM: 6 AM tomorrow, across midnight
    (utc(2026, 12, 11, 7, 50), "stop at 12:10 am", "2026-12-11T08:10:00Z"),    # twenty minutes on, past midnight
    (utc(2026, 12, 11, 7, 50), "stop at 12:05 am", "2026-12-11T08:05:00Z"),    # exactly 15 minutes is allowed
    (utc(2026, 12, 11, 7, 50), "stop at 18:00", "2026-12-12T02:00:00Z"),       # tomorrow evening
    (utc(2026, 12, 11, 7, 50), "stop at 6pm tomorrow", "2026-12-12T02:00:00Z"),
    (utc(2026, 12, 11, 18, 0), "stop at 6", "2026-12-12T02:00:00Z"),           # 10 AM: 6 PM comes first
    (utc(2026, 12, 11, 18, 0), "stop at 6:30 am", "2026-12-12T14:30:00Z"),   # 6:30 AM next morning is 20.5 hours on
    (utc(2026, 12, 11, 18, 0), "end at 12", "2026-12-11T20:00:00Z"),           # noon, two hours on
])
def test_the_stop_time_is_the_next_such_local_time(pacific, now, text, until):
    kind, parts = talkrun.grammar(text)
    assert talkrun.stop_time(parts, now).strftime("%Y-%m-%dT%H:%M:%SZ") == until


@pytest.mark.parametrize("now, text, reason", [
    (utc(2026, 12, 11, 7, 50), "stop at 12:00 am", talkrun.TOO_SOON),           # ten minutes
    (utc(2026, 12, 11, 18, 0), "stop at 25:00", None), (utc(2026, 12, 11, 18, 0), "stop at 6:75", None),
    (utc(2026, 12, 11, 18, 0), "stop at 13pm", None), (utc(2026, 12, 11, 18, 0), "stop at 0", None),
])
def test_a_time_too_soon_or_not_a_time_is_one_plain_line(pacific, now, text, reason):
    got = say(text, now)
    assert "\n" not in got and got.endswith("nothing was changed.")
    if reason:
        assert got == reason


def test_a_stop_time_over_24_hours_on_is_refused(monkeypatch):
    monkeypatch.setattr(talkrun, "_at", lambda day, h, m: datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc))
    kind, parts = talkrun.grammar("stop at 6")
    with pytest.raises(talkrun.Refused) as e:
        talkrun.stop_time(parts, utc(2026, 12, 11, 7, 0))
    assert str(e.value) == talkrun.TOO_FAR


# ---- the program's words, with the records stubbed -----------------------------------------------------

@pytest.fixture
def seen(monkeypatch):
    got = []
    monkeypatch.setattr(runchange, "record", lambda root, setting, value, laptop="", by="", why="": got.append(("run", setting, value, laptop, by, why)) or "rid")
    monkeypatch.setattr(handout, "record", lambda root, part, laptop, why, by="", replaces=None, brief="": got.append(("hand", part, laptop, why, by, replaces, brief)) or "hid")
    return got


NOW = utc(2026, 12, 11, 18, 0)


def test_every_command_records_what_it_says_and_answers_in_fixed_words(seen, pacific):
    assert say("stop at 6", NOW) == "Done: All-Nighter stops at 6:00 PM PST, on every laptop."
    assert say("don't use codex tonight on emma's laptop") == "Done: no Codex helpers start on emma's laptop tonight."
    assert say("no codex") == "Done: no Codex helpers start on any laptop tonight."
    assert say("use codex") == "Done: Codex helpers may start on any laptop tonight."
    assert say("keep half of emma's week") == "Done: emma's laptop keeps half of its usage free."
    assert say("keep 30% of Emma's usage") == "Done: emma's laptop keeps 30% of its usage free."
    assert say("keep a tenth of everyone's usage") == "Done: every laptop keeps a tenth of its usage free."
    assert say("keep half of our usage") == "Done: every laptop keeps half of its usage free."
    assert say("leave emma 30%") == "Done: emma's laptop keeps 30% of its usage free."
    assert say("run 3 helpers at once on matthew's laptop") == "Done: 3 helpers at once on matthew's laptop."
    assert say("3 helpers at once") == "Done: 3 helpers at once on every laptop."
    assert say("test with `make test`") == "Done: tests run `make test` on this laptop."
    assert say("no tests") == "Done: no test command runs on this laptop."
    assert say("give groundwork to Matthew-Codex-1") == "Done: Groundwork goes to matthew-codex-1."
    assert say("take Groundwork back") == "Done: Groundwork is taken back from every laptop."
    assert [r[:4] for r in seen if r[0] == "run"] == [
        ("run", "until", "2026-12-12T02:00:00Z", ""), ("run", "codex", "off", "emma"), ("run", "codex", "off", ""),
        ("run", "codex", "on", ""), ("run", "keep", "50", "emma"), ("run", "keep", "30", "emma"), ("run", "keep", "10", ""),
        ("run", "keep", "50", ""), ("run", "keep", "30", "emma"), ("run", "helpers", "3", "matthew"),
        ("run", "helpers", "3", ""), ("run", "test", "make test", "jonathan"), ("run", "test", "", "jonathan")]
    assert all(r[4] == "jonathan" for r in seen if r[0] == "run")
    assert seen[0][5] == "stop at 6" and seen[1][5] == "don't use codex tonight on emma's laptop"   # the person's own words
    give, back = [r for r in seen if r[0] == "hand"]
    assert give == ("hand", "choice-a", "matthew", talkchat.TAKE_WHY.format(helper="matthew-codex-1", part="Groundwork"),
                    "jonathan", None, talkchat.TAKE_BRIEF.format(part="Groundwork"))
    assert back[1:3] == ("choice-a", "") and back[4] == "jonathan"


def test_a_hand_off_replaces_the_one_in_force_and_a_part_title_may_hold_a_to(seen):
    ctx = {**CTX, "current": {"choice-c": {"handout": "handout-x-1", "laptop": "emma"}}}
    assert say("hand go to market to emma-claude", ctx=ctx) == "Done: Go to market goes to emma-claude."
    assert seen[0][5] == "handout-x-1" and seen[0][2] == "emma"


@pytest.mark.parametrize("text, line", [
    ("stop at 6:99", talkrun.BAD_TIME.format(text="“6:99”")),
    ("don't use codex on nobody's laptop", talkrun.NO_LAPTOP_NAMED.format(name="nobody's laptop")),
    ("keep half of nobody's week", talkrun.NO_LAPTOP_NAMED.format(name="nobody")),
    ("keep 95% of emma's week", runchange.BAD_KEEP),
    ("leave emma 100%", runchange.BAD_KEEP),
    ("run 7 helpers", talkrun.BAD_NUMBER), ("run 0 helpers", talkrun.BAD_NUMBER),
    ("give Nowhere to emma-claude", talkrun.NO_PART.format(name="Nowhere")),
    ("give Groundwork to nobody", talkrun.NO_HELPER.format(name="nobody")),
])
def test_a_refusal_is_one_plain_line_and_records_nothing(seen, pacific, text, line):
    assert say(text, NOW) == line and "\n" not in line and seen == []


def test_words_that_name_nothing_the_plan_has_are_left_to_the_model(seen):
    for text in ("take it back", "give me a minute to think", "don't build Nowhere", "give Nowhere to nobody"):
        assert say(text) is None
    assert seen == []


def test_a_helper_with_no_known_laptop_is_refused(seen):
    ctx = {**CTX, "helper_laptops": {}}
    assert say("give Groundwork to emma-claude", ctx=ctx) == talkrun.NO_HELPER_LAPTOP.format(name="emma-claude") and seen == []


def test_a_copy_without_hand_offs_is_refused(seen):
    assert say("give Groundwork to emma-claude", ctx={**CTX, "kinds": False}) == talkrun.NO_HANDOUTS and seen == []


def test_a_record_that_fails_is_its_plain_line(monkeypatch):
    def refuse(*a, **k):
        raise runchange.RunChangeError(runchange.NOT_UP)
    monkeypatch.setattr(runchange, "record", refuse)
    assert say("no tests") == runchange.NOT_UP


def test_the_extra_hook_is_tried_after_the_commands_and_gets_the_text_the_person_and_the_context(seen, monkeypatch):
    calls = []
    monkeypatch.setattr(talkrun, "EXTRA", [lambda t, p, c: calls.append((t, p, c)) or None,
                                           lambda t, p, c: "Done: crew." if t == "crew on" else None])
    assert say("crew on") == "Done: crew." and calls[0][:2] == ("crew on", "jonathan") and calls[0][2]["laptops"] is CTX["laptops"] and {"copy_dir", "now", "person", "copy_name"} <= set(calls[0][2])
    assert say("no tests") == "Done: no test command runs on this laptop." and len(calls) == 1   # a command is never offered to EXTRA
    assert say("something else") is None and len(calls) == 2


# ---- through a real `up` and a page server ---------------------------------------------------------------

def ask(page, text):
    status, body = page.post("/api/talk", {"asked": text})
    assert status == 202, body
    return page.done(body["id"])


def words(turn):
    return " ".join(s["text"] for s in turn["sentences"])


def test_each_command_is_recorded_through_a_real_up_and_answered_for_everyone(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,orchestrator_decides")
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        later = datetime.now(timezone.utc).astimezone() + timedelta(hours=3)
        turn = ask(page, f"stop at {later.hour}:{later.minute:02d}")
        assert turn["status"] == "ready" and turn["for"] == [] and standin.calls == 0
        assert words(turn).startswith("Done: All-Nighter stops at ") and words(turn).endswith(", on every laptop.")
        ask(page, "no codex tonight on laptop's laptop")
        ask(page, "keep half of laptop's week")
        ask(page, "run 2 helpers at once")
        ask(page, "test with `make test`")
        rows = {(r["setting"], r["laptop"]): r for r in read_of(world.laptop)}
        assert set(rows) == {("until", ""), ("codex", "laptop"), ("keep", "laptop"), ("helpers", ""), ("test", "laptop")}
        assert (rows["until", ""]["by"], rows["until", ""]["why"]) == ("jonathan", f"stop at {later.hour}:{later.minute:02d}")
        assert [rows[k]["value"] for k in (("codex", "laptop"), ("keep", "laptop"), ("helpers", ""), ("test", "laptop"))] == ["off", "50", "2", "make test"]
        got = datetime.strptime(rows["until", ""]["value"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        assert abs((got - later.astimezone(timezone.utc)).total_seconds()) < 120
        # the answer is a shared turn the graph carries (for everyone)
        assert ask(page, "no tests")["shared"] is True
        assert standin.calls == 0
    finally:
        page.stop()
        up.stop()


def test_a_part_is_given_to_a_helper_and_taken_back_through_a_real_up(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,orchestrator_decides")
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        turn = ask(page, "give History to laptop helper")
        assert words(turn) == "Done: History goes to laptop helper."
        data = PageData(world.laptop)
        try:
            held = handout.current(data)["choice-laptop-history"]
        finally:
            data.close()
        assert (held["laptop"], held["by"]) == ("laptop", "jonathan")
        assert held["why"] == talkchat.TAKE_WHY.format(helper="laptop helper", part="History")
        assert held["brief"] == talkchat.TAKE_BRIEF.format(part="History")
        first = held["handout"]
        assert words(ask(page, "take history back")) == "Done: History is taken back from every laptop."
        data = PageData(world.laptop)
        try:
            now = handout.current(data)["choice-laptop-history"]
        finally:
            data.close()
        assert now["laptop"] == "" and now["handout"] != first
        assert words(ask(page, "give History to nobody")) == talkrun.NO_HELPER.format(name="nobody")
        assert standin.calls == 0
    finally:
        page.stop()
        up.stop()


def test_without_up_running_it_is_one_plain_line_and_nothing_is_recorded(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,orchestrator_decides")
    with_agent(world, ups).stop()   # the graph exists, up is not running
    page = Live(world.laptop)
    try:
        turn = ask(page, "no tests")
        assert words(turn) == runchange.NOT_UP and read_of(world.laptop) == [] and standin.calls == 0
    finally:
        page.stop()


def test_a_pasted_team_chat_changes_nothing_and_goes_to_the_model(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,orchestrator_decides")
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        ask(page, "Emma: ok\nMatthew: let's stop at 6\nEmma: and no codex")
        ask(page, "should we stop at 6?")
        ask(page, "Tests: 3 failing, can someone look?")
        ask(page, "Test: does the login page work on Safari?")
        assert standin.calls >= 4 and read_of(world.laptop) == []
    finally:
        page.stop()
        up.stop()


def test_with_the_switch_off_every_message_goes_to_the_model(world, ups, standin, monkeypatch, orchestrator_decides_off):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        ask(page, "no tests")
        assert standin.calls >= 1 and read_of(world.laptop) == []
    finally:
        page.stop()
        up.stop()


def test_the_extra_hook_answers_through_the_page(world, ups, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,orchestrator_decides")
    monkeypatch.setattr(talkrun, "EXTRA", [lambda t, p, c: "Done: crew is on." if t == "start the crew" else None])
    up = with_agent(world, ups)
    page = Live(world.laptop)
    try:
        assert words(ask(page, "start the crew")) == "Done: crew is on." and standin.calls == 0
        ask(page, "who is the crew?")
        assert standin.calls >= 1
    finally:
        page.stop()
        up.stop()
