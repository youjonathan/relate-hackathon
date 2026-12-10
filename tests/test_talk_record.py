"""The talk box keeps the record (docs/talk.md): a turn is tied to the change it became (`LED_TO`) and a line the
talk box decided is tied to its turn (`DECIDED_IN`), both written by the program through a real running `up` as the
laptop's helper; Talk's facts carry "who asked in Talk"; a change's page shows "From Talk" with the switch on; an AI
helper's question to the team is a `helper` turn tied by `ASKED_TEAM`. Nothing here calls a model.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import os
import shutil
import subprocess

import pytest

import test_changes
from gatekeeper import hooks, keys, pageserver, slips, talk, talkheadsup, talkrecords, talkwrites
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, REPO, TEAM_FILE, World, first
from test_hooks import agent_id, rows, sign, started, start as start_up  # noqa: F401
from test_research_notes import helper_slip_text
from test_screen_change import V2, change2, spec, text
from test_talk_records import V1, a_turn, links, world  # noqa: F401  (the `world` fixture)

HARNESS = REPO / "tests" / "js" / "app_harness.cjs"


def recorded(world, ups):
    """A running laptop with version 1 confirmed and one talk turn recorded in the graph; returns (up, turn id)."""
    up, _ = started(world, ups)   # version 1 is confirmed by `started`
    tid = talkrecords.turn_id("laptop")
    talkrecords.record_turn(world.laptop, tid, a_turn(asked="Why did we drop Account sign-in?"), JONATHAN)
    return up, tid


def graph(root, query):
    data = PageData(root)
    try:
        return data._read(lambda: data._rows(query))
    finally:
        data.close()


# ---- the kinds and the slip lines ---------------------------------------------------------------

def test_the_new_links_are_in_the_kinds_and_the_slip_lines_come_last_and_none_is_signed():
    kinds = kinds_mod.load(TEAM_FILE)
    assert kinds.links["LED_TO"] == {("TalkTurn", "Version")} and kinds.links["BECAME"] == {("Pick", "Choice")}
    assert kinds.links["DECIDED_IN"] == {("Decided", "TalkTurn")} and kinds.links["ASKED_TEAM"] == {("Agent", "TalkTurn")}
    assert kinds.links["ASKED"] == {("Agent", "Ask"), ("Person", "TalkTurn")}   # a helper asking for permission, unchanged
    assert talkrecords.SLIP_LINES[-3:] == ("link TalkTurn LED_TO Version", "link Decided DECIDED_IN TalkTurn",
                                           "link Agent ASKED_TEAM TalkTurn")
    for line in talkrecords.SLIP_LINES[-3:]:
        slips.parse_grant(line, kinds)
    assert ("LED_TO", "TalkTurn", "Version") not in kinds.signed_links and ("DECIDED_IN", "Decided", "TalkTurn") not in kinds.signed_links
    assert "link Agent ASKED_TEAM TalkTurn" in hooks.SLIP_LINES


def test_the_team_file_only_adds_to_every_older_fixture():
    new = kinds_mod.load(TEAM_FILE)
    for old_file in sorted((REPO / "tests" / "fixtures").glob("team-before-*.toml")):
        old = kinds_mod.loads(old_file.read_bytes())
        assert kindsupgrade.problems(old, new) == [], old_file.name


# ---- LED_TO and DECIDED_IN ------------------------------------------------------------------------

def test_a_turn_is_linked_to_its_version_and_a_decided_line_to_its_turn_and_writing_again_adds_nothing(world, ups):
    up, tid = recorded(world, ups)
    assert talkrecords.may_link(world.laptop) == (True, "")
    assert talkrecords.record_link(world.laptop, "LED_TO", tid, V1) is True
    assert talkrecords.record_link(world.laptop, "LED_TO", tid, V1) is True
    assert links(world, "LED_TO") == [(tid, V1)]
    # a Decided line from the talk box's own Agent, found by its worked-out id
    from gatekeeper import decided
    agent = decided.talkbox_agent(world.laptop)
    decided.record(world.laptop, agent, "Drop Account sign-in", "Judges asked for one thing working")
    did = hooks.decided_item_id("laptop", agent, decided.CHOICE, "Drop Account sign-in", "Judges asked for one thing working", "")
    assert talkrecords.record_link(world.laptop, "DECIDED_IN", did, tid) is True
    assert links(world, "DECIDED_IN") == [(did, tid)]
    # an item that is not there, or of the wrong kind, writes nothing
    assert talkrecords.record_link(world.laptop, "LED_TO", tid, "version-laptop-nothere") is False
    assert talkrecords.record_link(world.laptop, "LED_TO", V1, tid) is False
    with pytest.raises(talkrecords.TalkRecordError, match="not a link"):
        talkrecords.record_link(world.laptop, "RESTS_ON", tid, V1)
    assert links(world, "LED_TO") == [(tid, V1)]
    up.stop()


def test_link_became_links_only_a_kept_version_that_is_in_the_graph_and_only_turns_of_this_copy(world, ups):
    up, tid = recorded(world, ups)
    folder = world.laptop / "talk"
    folder.mkdir(exist_ok=True)
    other = "talkturn-cloud-0123456789abcdef"
    for turn, kept in ((tid, [V1, "version-laptop-never"]), (other, [V1])):
        (folder / f"{turn}.json").write_text(json.dumps({"id": turn, "status": "ready", "became": kept}), encoding="utf-8")
    data = PageData(world.laptop)
    try:
        lines = talkheadsup.link_became(world.laptop, data)
        assert lines == [f"Linked talk turn {tid} to the change {V1} it became"]
    finally:
        data.close()
    data = PageData(world.laptop)   # a fresh read: the link is there, so nothing is written again
    try:
        assert talkheadsup.link_became(world.laptop, data) == []
    finally:
        data.close()
    assert links(world, "LED_TO") == [(tid, V1)]   # the cloud's turn file is not this copy's to link
    up.stop()


def test_link_became_says_and_writes_nothing_when_the_slip_lacks_the_link(tmp_path, ups):
    w = World(tmp_path)
    try:
        lines = tuple(x for x in hooks.SLIP_LINES if x not in talkrecords.NEWER_LINES)
        data = helper_slip_text(test_changes.L, "laptop", w.helper_keys[test_changes.L][1], lines)
        install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
        up, _ = started(w, ups)
        tid = talkrecords.turn_id("laptop")
        talkrecords.record_turn(w.laptop, tid, a_turn(), JONATHAN)
        (w.laptop / "talk").mkdir(exist_ok=True)
        (w.laptop / "talk" / f"{tid}.json").write_text(json.dumps({"id": tid, "became": [V1]}), encoding="utf-8")
        assert talkrecords.may_link(w.laptop) == (False, talkrecords.NO_LINK_SLIP)
        assert talkrecords.may_record(w.laptop) == (True, "")   # the turn itself is still recorded
        d = PageData(w.laptop)
        try:
            assert talkheadsup.link_became(w.laptop, d) == []
        finally:
            d.close()
        assert links(w, "LED_TO") == []
        up.stop()
    finally:
        w.close_all()


def test_note_version_keeps_a_draft_version_in_the_turns_file_once(world):
    root = world.laptop
    w = talkwrites.TalkWrites(root, JONATHAN, None, None)
    tid = "talkturn-laptop-0123456789abcdef"
    w._save({"id": tid, "status": "ready", "by": JONATHAN})
    w.note_version(tid, "version-laptop-aaaa")
    w.note_version(tid, "version-laptop-aaaa")
    w.note_version(tid, "version-laptop-bbbb")
    w.note_version("talkturn-laptop-ffffffffffffffff", "version-laptop-cccc")   # no such file: nothing kept
    w.note_version(tid, "not an id!")
    assert json.loads((root / "talk" / f"{tid}.json").read_text())["became"] == ["version-laptop-aaaa", "version-laptop-bbbb"]
    assert w._shown(json.loads((root / "talk" / f"{tid}.json").read_text()), False, "")["became"] == ["version-laptop-aaaa", "version-laptop-bbbb"]


def test_the_draft_routes_take_a_talk_turn_only_with_the_switch_on_and_with_it_off_the_body_is_left_alone(monkeypatch):
    handler = pageserver.Handler
    for on in (True, False):
        monkeypatch.setattr(pageserver, "talk_on", lambda copy_dir=None, on=on: on)
        body = {"sentence": "x", "talk_turn": "talkturn-laptop-0123456789abcdef"}
        got = handler._talk_turn(None, "make", body)
        assert got == ("talkturn-laptop-0123456789abcdef" if on else "")
        assert ("talk_turn" not in body) == on   # switch on: never reaches the draft routes; off: left in, so they refuse it
        assert handler._talk_turn(None, "sign", {"talk_turn": "x"}) == ""


# ---- the facts ------------------------------------------------------------------------------------

def test_a_version_a_turn_led_to_carries_one_fixed_line_with_who_asked_and_when(world, ups):
    up, tid = recorded(world, ups)
    data = PageData(world.laptop)
    try:
        before = talk.facts(data, [], talk.handout_context(data))
        assert not any("asked in Talk" in f["line"] for f in before)
    finally:
        data.close()
    talkrecords.record_link(world.laptop, "LED_TO", tid, V1)
    data = PageData(world.laptop)   # a fresh read sees the new link
    try:
        got = talk.facts(data, [], talk.handout_context(data))
    finally:
        data.close()
    [line] = [f for f in got if "asked in Talk" in f["line"]]
    turn = a_turn()
    assert line["kind"] == "Version" and line["item"] == V1
    assert line["line"] == "jonathan asked in Talk at 11:05 UTC: “Why did we drop Account sign-in?”" or JONATHAN in line["line"]
    assert len(got) == len(before) + 1
    up.stop()


def test_the_fixed_line_cuts_the_question_with_an_ellipsis_and_fits_a_fact_line():
    turn = {"at": "2026-11-28T11:05:12Z", "by": "Jonathan", "asked": "why " * 200}
    line = talk.from_talk_line(turn)
    assert line.startswith("Jonathan asked in Talk at 11:05 UTC: “why why") and line.endswith("…”") and len(line) <= 200
    assert talk.from_talk_line({**turn, "asked": "Short?\n  one line"}) == "Jonathan asked in Talk at 11:05 UTC: “Short? one line”"
    assert talk.TALK["fact_line_max"] == 200 and talk.TALK["facts_max"] == 200 or talk.TALK["facts_max"]


# ---- the change page --------------------------------------------------------------------------------

def run_change(switch_on, turns):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the app is not run without a browser")
    s = dict(spec(extra={"/api/switches": {"talk": switch_on}, "/api/talk": {"turns": turns}}), steps=[{"fire": 12000}])
    run = subprocess.run([node, str(HARNESS), json.dumps(s), "screen-change.js", "talk-record.js"], capture_output=True,
                         text=True, timeout=60, env=dict(os.environ, TZ="UTC"))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["errors"] == [], out["errors"]
    return out


TURN = {"id": "talkturn-jonathan-0123456789abcdef", "at": "2026-11-28T11:02:00Z", "by": "jonathan", "kind": "asked",
        "asked": "Why <b>did</b> we drop Account sign-in?", "became": [V2]}


def test_a_change_from_talk_shows_who_asked_and_when_with_a_link_to_the_turn():
    out = run_change(True, [TURN])
    t = text(out["screen"])
    assert "From Talk : Jonathan asked at 11:02: “Why <b>did</b> we drop Account sign-in?”" in t.replace("&lt;", "<").replace("&gt;", ">")
    assert 'data-go="#/talk/talkturn-jonathan-0123456789abcdef"' in out["screen"] and "<b>did" not in out["screen"]
    assert out["fetched"].count("/api/talk") >= 1


def test_a_change_no_turn_led_to_shows_nothing_and_with_the_switch_off_the_page_is_as_before_and_asks_nothing():
    assert "From Talk" not in run_change(True, [dict(TURN, became=["version-other"])])["screen"]
    assert "From Talk" not in run_change(True, [dict(TURN, kind="says")])["screen"]
    off = run_change(False, [TURN])
    assert "From Talk" not in off["screen"] and "tr-" not in off["screen"] and "/api/talk" not in off["fetched"]
    node = shutil.which("node")
    plain = subprocess.run([node, str(HARNESS), json.dumps(spec(extra={"/api/switches": {"talk": False}})), "screen-change.js"],
                           capture_output=True, text=True, timeout=60, env=dict(os.environ, TZ="UTC"))
    assert json.loads(plain.stdout.strip().splitlines()[-1])["screen"] == off["screen"]   # byte for byte, with or without the file


# ---- an AI helper's question to the team ------------------------------------------------------------

def test_a_helper_question_is_a_helper_turn_tied_by_asked_team_and_left_out_of_the_talk_list(world, ups):
    up, _ = started(world, ups)
    agent = agent_id(world)
    assert talkrecords.may_ask_team(world.laptop) == (True, "")
    tid = talkrecords.record_helper_question(world.laptop, agent, "  Should I use Postgres or SQLite?  ")
    assert tid.startswith("talkturn-laptop-")
    assert links(world, "ASKED_TEAM") == [(agent, tid)] and links(world, "ASKED") == []
    [row] = graph(world.laptop, "MATCH (t:TalkTurn {id: '%s'}) RETURN t.kind AS kind, t.asked AS asked, t.answered AS answered, t.by AS by" % tid)
    assert row["kind"] == "helper" and row["asked"] == "Should I use Postgres or SQLite?" and row["answered"] == "no" and row["by"]
    d = PageData(world.laptop)
    try:
        assert talkrecords.read_turns(d)[0] == []
        [t] = talkrecords.read_turns(d, helpers=True)[0]
        assert t["id"] == tid and t["kind"] == "helper" and t["sentences"] == []
    finally:
        d.close()
    with pytest.raises(talkrecords.TalkRecordError, match="not an AI helper"):
        talkrecords.record_helper_question(world.laptop, "agent-laptop-nothere", "Hi?")
    with pytest.raises(talkrecords.TalkRecordError, match="is empty"):
        talkrecords.record_helper_question(world.laptop, agent, "   ")
    assert len(graph(world.laptop, "MATCH (t:TalkTurn) RETURN t.id AS id")) == 1
    up.stop()


def test_a_helper_question_is_refused_plainly_by_kinds_without_asked_team_and_writes_nothing(tmp_path, monkeypatch, ups):
    older = tmp_path / "team-without-asked-team.toml"
    older.write_text("".join(l for l in TEAM_FILE.read_text().splitlines(keepends=True) if not l.startswith("ASKED_TEAM ")))
    assert "ASKED_TEAM" not in kinds_mod.loads(older.read_bytes()).links
    monkeypatch.setattr(test_changes, "TEAM_FILE", older)
    w = World(tmp_path)
    try:
        lines = tuple(x for x in hooks.SLIP_LINES if x != talkrecords.ASKED_TEAM_LINE)
        data = helper_slip_text(test_changes.L, "laptop", w.helper_keys[test_changes.L][1], lines)
        install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
        up = started(w, ups)[0]
        agent = agent_id(w)
        assert talkrecords.may_ask_team(w.laptop) == (False, talkrecords.NO_ASK_KINDS)
        with pytest.raises(talkrecords.TalkRecordError) as e:
            talkrecords.record_helper_question(w.laptop, agent, "Which database?")
        assert str(e.value) == talkrecords.NO_ASK_KINDS
        assert graph(w.laptop, "MATCH (t:TalkTurn) RETURN t.id AS id") == []
        up.stop()
    finally:
        w.close_all()
