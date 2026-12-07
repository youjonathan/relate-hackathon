"""A hand-off reaches the helper (docs/handout.md, "Hearing a hand-off"): the helper a part is handed to hears one fixed
line at its next step, once, and it is recorded heard (`Heard OF Handout`). Behind the `talk` switch. Every `up` and every
hook is a real subprocess; no real Claude Code or Codex runs here."""

import json

import pytest

from gatekeeper import codexwake, handout, handoutheard, hooks, keys, talkchat
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, second
from test_hooks import SESSION, agent_id, context, folder_of, hook, rows, sign, started  # noqa: F401
from test_hooks import world  # noqa: F401  (the `world` fixture)
from test_research_notes import helper_slip_text

TEXTS = "choice-laptop-texts"
OTHER = "other-helper"


@pytest.fixture
def on(monkeypatch):
    """The `talk` switch on for the `up` and every hook a test starts."""
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")


def plan(world, up):
    """Version 2 signed: `Texts` is a part of the plan, and version 2 is the second of its chain."""
    sign(world, up, second())


def hand(world, part=TEXTS, laptop="laptop", why="Chosen by the program", by="", brief="", replaces=None):
    return handout.record(world.laptop, part, laptop, why, by=by, replaces=replaces, brief=brief)


def name_of(world, session=SESSION):
    [r] = rows(world, "MATCH (a:Agent {id: $a}) RETURN a.name AS name", a=agent_id(world, session))
    return r["name"]


def heard_handouts(world, session=SESSION):
    return rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(h:Handout) RETURN h.id AS id",
                a=agent_id(world, session))


def step(world, session=SESSION):
    out, code, err = hook(world, "UserPromptSubmit", session=session, extra={"prompt": "go"})
    assert code == 0, err
    return json.dumps(out) if out else ""


def two_helpers(world, ups):
    up, _ = started(world, ups)
    hook(world, "SessionStart", session=OTHER, extra={"source": "startup"})
    plan(world, up)
    step(world), step(world, OTHER)   # the new version is heard by both
    return up


def test_a_tap_that_named_a_helper_reaches_that_helper_once_and_no_other(world, ups, on):
    two_helpers(world, ups)
    hid = hand(world, why=talkchat.TAKE_WHY.format(helper=name_of(world), part="Texts"), by="Maya",
               brief="Build the text sign-up.")
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "Maya handed you “Texts” (v2). Brief: “Build the text sign-up.”"
    assert [r["id"] for r in heard_handouts(world)] == [hid]
    assert step(world) == ""   # a later step does not repeat it
    assert step(world, OTHER) == "" and heard_handouts(world, OTHER) == []   # the other helper on the laptop hears nothing


def test_a_hand_off_with_no_named_helper_reaches_every_helper_on_the_laptop_and_the_program_is_the_giver(world, ups, on):
    two_helpers(world, ups)
    hand(world)
    for session in (SESSION, OTHER):
        out, _, _ = hook(world, "UserPromptSubmit", session=session, extra={"prompt": "go"})
        assert context(out) == "The program handed you “Texts” (v2)."
        assert step(world, session) == ""


def test_a_hand_off_is_heard_by_the_handed_laptops_helpers_only(world, ups, on):
    two_helpers(world, ups)
    hid = hand(world)
    conn = lambda s, p: rows(world, s, **p)
    assert [h["id"] for h in handoutheard.handouts_to(conn, agent_id(world))] == [hid]
    assert handoutheard.handouts_to(conn, "agent-cloud-1") == [] and handoutheard.handouts_to(conn, "") == []


def test_the_version_is_the_one_current_when_the_hand_off_was_recorded(world, ups, on):
    up, _ = started(world, ups)
    plan(world, up)
    hand(world)
    conn = lambda s, p: rows(world, s, **p)
    [h] = handoutheard.handouts_to(conn, agent_id(world))
    assert h["version"] == 2 and h["title"] == "Texts"
    # a hand-off older than every version (clocks that differ) is numbered by the version that holds the part now
    assert handoutheard._version_number(conn, "version-laptop-v2", "2000-01-01T00:00:00Z") == 2
    assert handoutheard._version_number(conn, "version-laptop-v1", "2999-01-01T00:00:00Z") == 1
    assert handoutheard._version_number(conn, "version-laptop-v2", "2999-01-01T00:00:00Z") == 2


def test_a_replaced_hand_off_is_heard_only_in_its_newest_form(world, ups, on):
    two_helpers(world, ups)
    first_one = hand(world, brief="old words")
    newest = hand(world, brief="new words", replaces=first_one)
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "The program handed you “Texts” (v2). Brief: “new words”"
    assert [r["id"] for r in heard_handouts(world)] == [newest]
    # a heard one that a person then replaces (an edited brief) is heard again, once, in its new form
    hand(world, brief="edited words", by="Maya", replaces=newest)
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "Maya handed you “Texts” (v2). Brief: “edited words”"
    assert step(world) == ""


def test_a_take_back_is_heard_by_nobody(world, ups, on):
    two_helpers(world, ups)
    first_one = hand(world)
    hand(world, laptop="", why="Taken back", by="Maya", replaces=first_one)
    for session in (SESSION, OTHER):
        assert step(world, session) == "" and heard_handouts(world, session) == []


def test_with_the_switch_off_nothing_is_shown_kept_or_recorded(world, ups):
    two_helpers(world, ups)
    hand(world)
    assert step(world) == ""
    assert heard_handouts(world) == []
    assert "told_handouts" not in json.dumps([p.read_text() for p in (folder_of(world) / ".claude" / "relate-hooks").glob("*.json")])


def test_a_slip_without_heard_of_handout_shows_no_line_and_writes_no_heard_item(world, ups, on):
    up = two_helpers(world, ups)
    hand(world)
    up.stop()
    lines = tuple(x for x in hooks.SLIP_LINES if x != handoutheard.LINE)   # an older slip, which the next `up` reads
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], lines, 3)
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    ups(world.laptop, world.shared, L, every="30").ready()
    before = rows(world, "MATCH (h:Heard) RETURN count(h) AS n")
    for _ in range(2):
        assert step(world) == ""
    assert rows(world, "MATCH (h:Heard) RETURN count(h) AS n") == before


def test_the_slip_lines_hold_the_new_line_and_the_gate_reads_slip_and_kinds(world, ups):
    started(world, ups)
    from gatekeeper import kinds as kinds_mod
    from test_changes import TEAM_FILE
    assert handoutheard.LINE in hooks.SLIP_LINES
    kinds = kinds_mod.load(TEAM_FILE)
    assert handoutheard.kinds_allow(kinds) and not handoutheard.may_hear(kinds, None)
    assert handoutheard.may_hear_here(world.laptop)


def test_the_waiter_wakes_an_idle_claude_helper_for_a_hand_off_and_the_next_hook_records_it(world, ups, on, monkeypatch, tmp_path):
    import test_wake_hooks as w
    kit = tmp_path / "waiter-kit.env"   # the waiter re-reads its mode in the kit file the launcher names
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,wake")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,wake")
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)
    up, _ = started(world, ups)
    plan(world, up)
    step(world)
    hook(world, "Stop")   # the helper's turn ends: it is idle
    hid = hand(world)
    text = w.wait(world)
    assert text is not None and "The program handed you “Texts” (v2)." in text and text.endswith(hooks.WAKE_QUIET)
    assert heard_handouts(world) == []   # printed, not yet confirmed
    assert w.wait(world, timeout=1.0) is None   # not woken twice for it
    assert step(world) == ""   # the next hook confirms and tells nothing again
    assert [r["id"] for r in heard_handouts(world)] == [hid]
    assert w.wait(world, timeout=1.0) is None


def test_the_codex_wake_counts_an_unheard_hand_off_as_a_reason(world, ups, on):
    up, _ = started(world, ups)
    plan(world, up)
    agent = agent_id(world)
    hand(world)
    conn = lambda s, p: rows(world, s, **p)
    ids = [h["id"] for h in handoutheard.handouts_to(conn, agent)]
    assert len(ids) == 1
    c = {"agent": agent, "handouts": ids, "versions": [], "overturns": []}
    assert codexwake.keys_of(c, {"agents": {}}) == [f"handout:{ids[0]}"]
    assert codexwake.keys_of(c, {"agents": {"x": {"told_handouts": ids}}}) == []
    assert codexwake.keys_of(c, None) == []   # a state file nobody can read: nothing is known to be unheard
