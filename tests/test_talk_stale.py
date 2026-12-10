"""An answer that rested on a line of the plan that has since changed (talk.changed_since, talkwrites, talknext,
screen-talk.js): the program says so in fixed words, never the model. The whole path runs on a real `up` with a page
server in this process and the stand-in for Anthropic (a made-up key, no real call; a port the system gives)."""

import json
import subprocess
from pathlib import Path

import pytest

from gatekeeper import talk
from gatekeeper.changes import build_statement
from gatekeeper.pagedata import PageData
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN
from test_hooks import sign
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, standin  # noqa: F401  (the `standin` fixture)

CAL = "choice-laptop-backgroundsaver"
SIGN = "choice-laptop-accountsignin"
ADDS = [(CAL, "version-laptop-v1", "Background saver"), (SIGN, "version-laptop-v1", "Account sign-in")]
OLD_NOTE = "Shows the shifts by week."
NEW_NOTE = "Shows the shifts by month."
OLD_LINE = f"Part in the plan now: Background saver. {OLD_NOTE}"
NEW_LINE = f"Part in the plan now: Background saver. {NEW_NOTE}"


def v1():
    return build_statement(JONATHAN, "laptop", "version-laptop-v1", "idea-laptop-i1", "copies are saved in an app", "the first plan",
                           "", (), (), ADDS, "Clipboard", part_notes=[(CAL, OLD_NOTE)])


def v2(note=NEW_NOTE, goes=()):
    stays = tuple(p for p in (CAL, SIGN) if p not in goes)
    return build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-i1", "the calendar shows months", "people think in months",
                           "version-laptop-v1", stays, goes, [], part_notes=[(CAL, note)] if CAL in stays else [])


def f(kind, item, line):
    return {"kind": kind, "item": item, "line": line, "id": "f1", "read": ""}


def r(kind, item, line):
    return {"kind": kind, "item": item, "line": line}


def v2_is_read(page):
    """Wait until the page server's own read-only reader shows version 2 as the current one: the reader follows
    the writer's log and lags by a fraction of a second behind a signed change, so a read right after `sign` can
    still show version 1 (docs/relate-notes.md)."""
    def check():
        got = page.get("/api/changes")[1]["changes"]
        return any(v["id"] == "version-laptop-v2" and v["current"] for v in got) or None
    wait_for(check, "the page server to read version 2", 30)


# ---- changed_since ----------------------------------------------------------------------------

def test_a_line_that_is_the_same_is_not_flagged():
    turn = {"rests_on": [r("Choice", "p1", "A"), r("ScoringLine", "s1", "S"), r("RequiredItem", "i1", "I"), r("Work", "w1", "W")]}
    now = [f("Choice", "p1", "A"), f("ScoringLine", "s1", "S"), f("RequiredItem", "i1", "I"), f("Work", "w1", "W")]
    assert talk.changed_since(turn, now) == []


def test_a_changed_line_gives_the_old_and_the_new():
    turn = {"rests_on": [r("ScoringLine", "s1", "Scoring line Fit, 20 points: nothing answers it yet.")]}
    now = [f("ScoringLine", "s1", "Scoring line Fit, 20 points: answered by Texts.")]
    assert talk.changed_since(turn, now) == [{"was": "Scoring line Fit, 20 points: nothing answers it yet.",
                                              "now": "Scoring line Fit, 20 points: answered by Texts."}]


def test_an_item_that_is_gone_gives_an_empty_now():
    turn = {"rests_on": [r("Choice", "p1", "Part in the plan now: Gone. Note.")]}
    assert talk.changed_since(turn, [f("Choice", "p2", "Part in the plan now: Other.")]) == \
        [{"was": "Part in the plan now: Gone. Note.", "now": ""}]


def test_an_item_with_several_lines_is_unchanged_when_one_is_the_same_and_else_takes_the_likeliest():
    now = [f("Choice", "p1", "“Calendar” is handed to jonathan's laptop: because."),
           f("Choice", "p1", "Part in the plan now: Calendar. New note.")]
    assert talk.changed_since({"rests_on": [r("Choice", "p1", "Part in the plan now: Calendar. New note.")]}, now) == []
    assert talk.changed_since({"rests_on": [r("Choice", "p1", "Part in the plan now: Calendar. Old note.")]}, now) == \
        [{"was": "Part in the plan now: Calendar. Old note.", "now": "Part in the plan now: Calendar. New note."}]


def test_what_someone_said_and_the_kinds_that_move_with_every_version_are_never_flagged():
    turn = {"rests_on": [r("TalkTurn", "t1", "Emma asked: x"), r("Version", "v1", "The plan now is version 1"),
                         r("Agent", "a1", "jonathan-laptop heard version 1."), r("", "", "The event is X.")]}
    assert talk.changed_since(turn, []) == []
    assert talk.changed_since({}, []) == [] and talk.changed_since({"rests_on": None}, []) == []


def test_nothing_is_called_gone_when_the_facts_were_cut_at_the_limit():
    turn = {"rests_on": [r("Choice", "p1", "Gone line")]}
    full = [f("Version", f"v{i}", "x") for i in range(talk.TALK["facts_max"])]
    assert talk.changed_since(turn, full) == []


# ---- the whole path ---------------------------------------------------------------------------

def test_an_answer_that_rested_on_a_part_line_says_so_when_the_line_changes_and_the_news_says_it_once(world, ups, standin):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, v1())
    page = Live(world.laptop)
    try:
        data = PageData(world.laptop)
        try:
            facts = talk.facts(data, [], talk.handout_context(data))
        finally:
            data.close()
        line = next(x for x in facts if x["kind"] == "Choice" and x["item"] == CAL)
        assert line["line"] == OLD_LINE, line
        sign_in = next(x for x in facts if x["kind"] == "Version" and "was made by" in x["line"])
        standin.reply = {"answered": True, "sentences": [{"text": "The calendar shows weeks.", "facts": [line["id"]]}],
                         "wants_change": False, "change": None}
        weeks = page.ask("What does the calendar show?")
        assert weeks["status"] == "ready" and weeks["answered"] is True, weeks
        assert [x["line"] for x in weeks["rests_on"]] == [OLD_LINE]
        standin.reply = {"answered": True, "sentences": [{"text": "Version 1 was made by Jonathan.", "facts": [sign_in["id"]]}],
                         "wants_change": False, "change": None}
        other = page.ask("Who made version 1?")
        assert other["status"] == "ready", other
        before = page.get("/api/talk")[1]
        assert [t["changed"] for t in before["turns"]] == [[], []]
        assert not [l for l in page.get("/api/talk/next")[1]["news"]["lines"] if "rested on" in l["line"]]

        sign(world, up, v2())
        v2_is_read(page)
        got = {t["id"]: t for t in page.get("/api/talk")[1]["turns"]}
        assert got[weeks["id"]]["changed"] == [{"was": OLD_LINE, "now": NEW_LINE}]
        assert got[other["id"]]["changed"] == []
        assert page.get(f"/api/talk/{weeks['id']}")[1].get("changed", []) in ([], [{"was": OLD_LINE, "now": NEW_LINE}])

        news = page.get("/api/talk/next")[1]["news"]["lines"]
        stale = [l for l in news if "rested on" in l["line"]]
        assert [l["line"] for l in stale] == ["An answer to Jonathan's question “What does the calendar show?” rested on a line that has changed."]
        page.post("/api/talk/next/seen", {})
        again = page.get("/api/talk/next")[1]["news"]["lines"]
        assert not [l for l in again if "rested on" in l["line"]]
    finally:
        page.stop()


def test_a_part_that_is_dropped_is_no_longer_in_the_plan(world, ups, standin):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, v1())
    page = Live(world.laptop)
    try:
        data = PageData(world.laptop)
        try:
            facts = talk.facts(data, [], talk.handout_context(data))
        finally:
            data.close()
        line = next(x for x in facts if x["kind"] == "Choice" and x["item"] == CAL and x["line"] == OLD_LINE)
        standin.reply = {"answered": True, "sentences": [{"text": "The calendar shows weeks.", "facts": [line["id"]]}],
                         "wants_change": False, "change": None}
        weeks = page.ask("What does the calendar show?")
        assert weeks["status"] == "ready", weeks
        sign(world, up, v2(goes=(CAL,)))
        v2_is_read(page)
        got = {t["id"]: t for t in page.get("/api/talk")[1]["turns"]}
        now = got[weeks["id"]]["changed"]
        assert len(now) == 1 and now[0]["was"] == OLD_LINE
        assert now[0]["now"].startswith("The part Background saver was dropped") or now[0]["now"] == "", now
    finally:
        page.stop()
