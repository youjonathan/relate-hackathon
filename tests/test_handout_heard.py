"""A hand-off reaches the helper (docs/handout.md, "Hearing a hand-off"): the helper a part is handed to hears one fixed
line at its next step, once, and it is recorded heard (`Heard OF Handout`). Behind the `talk` switch. Every `up` and every
hook is a real subprocess; no real Claude Code or Codex runs here."""

import json

import pytest

from gatekeeper import codexwake, handout, handoutheard, hooks, keys, talkchat
from gatekeeper.copy import Copy, install_slip
from test_codex_hooks import chook
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, second
from test_hooks import SESSION, agent_id, claim, context, folder_of, hook, rows, sign, started  # noqa: F401
from test_hooks import world  # noqa: F401  (the `world` fixture)
from test_research_notes import helper_slip_text

TEXTS = "choice-laptop-keyboardrow"
OTHER = "other-helper"


@pytest.fixture
def two_world(tmp_path):
    """The laptop and the cloud copy of `test_talk_messages_records.py`'s `world`, with this file's `world` left alone."""
    from test_changes import C, World
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


@pytest.fixture
def on(monkeypatch):
    """The `talk` switch on for the `up` and every hook a test starts."""
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")


def plan(world, up):
    """Version 2 signed: `Keyboard row` is a part of the plan, and version 2 is the second of its chain."""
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
    hid = hand(world, why=talkchat.TAKE_WHY.format(helper=name_of(world), part="Keyboard row"), by="Jonathan",
               brief="Build the keyboard row.")
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "Jonathan handed you “Keyboard row” (version version-laptop-v2)."   # the brief is not in the line
    assert [r["id"] for r in heard_handouts(world)] == [hid]
    assert step(world) == ""   # a later step does not repeat it
    assert step(world, OTHER) == "" and heard_handouts(world, OTHER) == []   # the other helper on the laptop hears nothing


def test_a_hand_off_with_no_named_helper_reaches_every_helper_on_the_laptop_and_the_program_is_the_giver(world, ups, on):
    two_helpers(world, ups)
    hand(world)
    for session in (SESSION, OTHER):
        out, _, _ = hook(world, "UserPromptSubmit", session=session, extra={"prompt": "go"})
        assert context(out) == "The program handed you “Keyboard row” (version version-laptop-v2)."
        assert step(world, session) == ""


def test_a_hand_off_is_heard_by_the_handed_laptops_helpers_only(world, ups, on):
    two_helpers(world, ups)
    hid = hand(world)
    conn = lambda s, p: rows(world, s, **p)
    assert [h["id"] for h in handoutheard.handouts_to(conn, agent_id(world), world.laptop)] == [hid]
    other_laptop = "agent-cloud-" + "0" * 16   # an id `sessions.laptop_of` reads: another laptop's helper
    assert handoutheard.handouts_to(conn, other_laptop, world.laptop) == [] and handoutheard.handouts_to(conn, "", world.laptop) == []


def test_the_version_is_named_the_way_the_helpers_other_lines_name_it(world, ups, on):
    up, _ = started(world, ups)
    plan(world, up)
    hand(world)
    conn = lambda s, p: rows(world, s, **p)
    [h] = handoutheard.handouts_to(conn, agent_id(world), world.laptop)
    assert h["version"] == "version-laptop-v2" and h["title"] == "Keyboard row" and "brief" not in h
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    text = context(out)   # the helper's first step also hears the version itself: the same id in both lines
    assert "A change is current: version version-laptop-v2," in text
    assert "The program handed you “Keyboard row” (version version-laptop-v2)." in text
    # the same words as the line that tells the helper a change is current: "version <id>"
    entry = hooks.version_entry({"id": h["version"], "signer": "jonathan", "at": "2026-01-01T00:00:00Z", "sentence": "x"}, False)
    assert f"version {h['version']}, made by" in hooks.version_facts(entry, "work")
    assert rows(world, "MATCH (v:Version {id: $v}) RETURN v.id AS id", v=h["version"]) == [{"id": h["version"]}]


def test_a_replaced_hand_off_is_heard_only_in_its_newest_form(world, ups, on):
    two_helpers(world, ups)
    first_one = hand(world, brief="old words")
    newest = hand(world, brief="new words", replaces=first_one)
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "The program handed you “Keyboard row” (version version-laptop-v2)."
    assert [r["id"] for r in heard_handouts(world)] == [newest]
    # a heard one that a person then replaces (an edited brief) is heard again, once, in its new form
    hand(world, brief="edited words", by="Jonathan", replaces=newest)
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "Jonathan handed you “Keyboard row” (version version-laptop-v2)."
    assert step(world) == ""


def test_a_take_back_is_heard_by_nobody(world, ups, on):
    two_helpers(world, ups)
    first_one = hand(world)
    hand(world, laptop="", why="Taken back", by="Jonathan", replaces=first_one)
    for session in (SESSION, OTHER):
        assert step(world, session) == "" and heard_handouts(world, session) == []


def test_with_the_switch_off_nothing_is_shown_kept_or_recorded(world, ups, off):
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
    assert text is not None and "The program handed you “Keyboard row” (version version-laptop-v2)." in text and text.endswith(hooks.WAKE_QUIET)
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
    ids = [h["id"] for h in handoutheard.handouts_to(conn, agent, world.laptop)]
    assert len(ids) == 1
    c = {"agent": agent, "handouts": ids, "versions": [], "overturns": []}
    assert codexwake.keys_of(c, {"agents": {}}) == [f"handout:{ids[0]}"]
    assert codexwake.keys_of(c, {"agents": {"x": {"told_handouts": ids}}}) == []
    assert codexwake.keys_of(c, None) == []   # a state file nobody can read: nothing is known to be unheard


# ---- who hears a hand-off that names no helper ------------------------------------------------

def test_a_hand_off_that_names_no_helper_is_not_heard_once_a_helper_of_the_laptop_has_claimed_the_part(world, ups, on):
    two_helpers(world, ups)
    hand(world)
    assert claim(world, TEXTS, "Keyboard row", session=OTHER).returncode == 0   # the other helper takes the part after the hand-off
    for session in (SESSION, OTHER, "opened-later"):   # the claimer, the helper that did not, and one opened afterwards
        hook(world, "SessionStart", session=session, extra={"source": "startup"})
        assert "handed you" not in step(world, session) and heard_handouts(world, session) == []


def test_a_hand_off_that_names_a_helper_is_heard_by_it_even_when_another_helper_claimed_the_part(world, ups, on):
    two_helpers(world, ups)
    hid = hand(world, why=talkchat.TAKE_WHY.format(helper=name_of(world), part="Keyboard row"), by="Jonathan")
    assert claim(world, TEXTS, "Keyboard row", session=OTHER).returncode == 0
    assert "handed you" in step(world)
    assert [r["id"] for r in heard_handouts(world)] == [hid]


def test_a_listed_helpers_claim_on_the_laptop_holds_back_an_unnamed_hand_off_as_the_team_page_says(world, ups, on):
    """A helper listed by a person (`docs/listed-helpers.md`) has an id `sessions.laptop_of` cannot read; the hook
    gives it its listing's laptop as the Team page does, so its claim counts and the hooked helpers hear nothing."""
    from test_changes import JONATHAN
    from test_listed_helpers import listing
    from gatekeeper.event import LISTED_ID_MARK
    from gatekeeper.pagedata import PageData
    up = two_helpers(world, ups)
    hand(world)
    listed = f"agent-laptop-{LISTED_ID_MARK}0a1b2c3d"
    text = listing(agent=listed, work="work-laptop-listed1", title="Keyboard row", part=TEXTS, person=JONATHAN)
    answer = up.call({"op": "person_statement", "person": JONATHAN, "statement": text,
                      "assertion": world.sign(text), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    data = PageData(world.laptop)
    try:
        page = data.helpers()["helpers"]
        [mine] = [h for h in page if h["id"] == listed]
        assert mine["laptop"] == "laptop" and [c["id"] for w in mine["works"] for c in w["choices"]] == [TEXTS]
        [h] = [h for h in data._read(lambda: data._rows(handout._HANDOUTS))]
        entry = {h["part"]: {"handout": h["id"], "laptop": h["laptop"], "at": h["at"], "why": h["why"], "by": h["by"]}}
        assert talkchat.unclaimed_laptops(page, entry, {TEXTS}) == set()   # the Team page's rule: claimed
        conn = data.conn
        assert listed in [x["id"] for x in handoutheard._helpers(conn, "laptop", world.laptop)]
        for session in (SESSION, OTHER):
            assert handoutheard.handouts_to(conn, agent_id(world, session), world.laptop) == []   # the hook's rule agrees
    finally:
        data.close()
    assert step(world) == "" and step(world, OTHER) == "" and heard_handouts(world) == []


def test_an_inner_helper_never_hears_a_hand_off(world, ups, on):
    two_helpers(world, ups)
    hand(world)
    inner = {"agent_id": "inner-1", "agent_type": "Explore", "prompt": "go"}
    out, code, err = hook(world, "UserPromptSubmit", extra=inner)
    assert code == 0, err
    assert "handed you" not in json.dumps(out)
    assert rows(world, "MATCH (:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(h:Handout) RETURN h.id AS id",
                a=hooks.agent_item_id("laptop", SESSION, "inner-1")) == []
    assert "handed you" in step(world)   # the session's own helper still hears it


# ---- the line ---------------------------------------------------------------------------------

def test_the_line_holds_who_handed_it_which_part_and_which_version_and_no_brief(world, ups, on):
    two_helpers(world, ups)
    hand(world, by="jonathan", brief="Secret model-drafted brief words")
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "Jonathan handed you “Keyboard row” (version version-laptop-v2)."   # a lowercase stored name starts with a capital
    assert "Brief" not in handoutheard.line_text({"by": "", "title": "Keyboard row", "version": "v", "brief": "x"})


# ---- a lost heard record ----------------------------------------------------------------------

def test_a_heard_record_the_gatekeeper_did_not_answer_is_written_at_a_later_step_and_the_line_is_not_shown_twice(world, ups, on, monkeypatch):
    two_helpers(world, ups)
    hid = hand(world)
    data = {"session_id": SESSION, "cwd": str(folder_of(world)), "hook_event_name": "UserPromptSubmit", "prompt": "go"}
    real = hooks.client.call

    def slow(copy, request, timeout=2.0):
        if request.get("op") == "submit" and request["request"].get("kind") == "Heard":
            raise hooks.NoAnswer("too slow")
        return real(copy, request, timeout)

    monkeypatch.setattr(hooks.client, "call", slow)
    out = hooks.run_hook(world.laptop, "tell", "jonathan", json.dumps(data))
    assert "handed you “Keyboard row”" in context(out) and heard_handouts(world) == []
    assert hooks.run_hook(world.laptop, "tell", "jonathan", json.dumps(data)) is None   # not shown twice while the record is lost
    monkeypatch.setattr(hooks.client, "call", real)
    assert hooks.run_hook(world.laptop, "tell", "jonathan", json.dumps(data)) is None
    assert [r["id"] for r in heard_handouts(world)] == [hid]   # written quietly at a later step
    assert hooks.run_hook(world.laptop, "tell", "jonathan", json.dumps(data)) is None


# ---- the switch and the mode ------------------------------------------------------------------

def test_with_the_switch_off_a_woken_hand_off_is_not_recorded_heard(world, ups, off):
    two_helpers(world, ups)
    hid = hand(world)
    state_path = next(p for p in (folder_of(world) / ".claude" / "relate-hooks").glob("*.json")
                      if json.loads(p.read_text()).get("session_id") == SESSION)
    state = json.loads(state_path.read_text())
    state["agents"]["main"].setdefault("woken_handouts", []).append(hid)
    state_path.write_text(json.dumps(state))
    assert step(world) == ""
    assert heard_handouts(world) == []


def test_in_record_mode_a_hand_off_is_not_told_or_recorded(world, ups, on):
    two_helpers(world, ups)
    hand(world)
    out, code, err = hook(world, "UserPromptSubmit", mode="record", extra={"prompt": "go"})
    assert code == 0, err
    assert out is None and heard_handouts(world) == []
    assert "handed you" in step(world)   # tell mode still hears it


def test_with_the_switch_off_the_codex_wake_reads_no_hand_off_and_the_claude_waiter_gives_none(world, ups, monkeypatch, tmp_path, off):
    import test_wake_hooks as w
    from gatekeeper.pagedata import ReadOnlyConnection
    kit = tmp_path / "waiter-kit.env"
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setenv(hooks.KIT_ENV, str(kit))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ATTENDED", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")   # `wake` on, `talk` off
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)
    up, _ = started(world, ups)
    plan(world, up)
    step(world)
    hook(world, "Stop")
    assert chook(world, "SessionStart", extra={"source": "startup"})[1] == 0   # an open Codex session on the laptop
    hand(world)
    assert w.wait(world, timeout=1.0) is None   # the Claude Code waiter
    seen = []
    real = codexwake.candidates
    monkeypatch.setattr(codexwake, "candidates", lambda *a, **k: seen.append(k.get("handouts")) or real(*a, **k))
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        waker = codexwake.Waker(world.laptop)
        waker.run(lambda fn: fn(conn, 0), Copy.open(world.laptop).kinds, "laptop")
        assert seen == [False] and waker.handouts is False
        kinds = Copy.open(world.laptop).kinds
        assert real(conn, "laptop", kinds, handouts=True, copy_dir=world.laptop) == []   # the view reads none either
        monkeypatch.setenv("RELATE_SWITCHES_ON", "wake,talk")   # with `talk` on the same Codex session is a candidate
        [c] = real(conn, "laptop", kinds, handouts=True, copy_dir=world.laptop)
        assert len(c["handouts"]) == 1
    finally:
        conn.close()


def test_a_hand_off_is_heard_once_after_up_restarts(world, ups, on):
    up = two_helpers(world, ups)
    hid = hand(world)
    assert "handed you" in step(world, OTHER)
    up.stop()
    ups(world.laptop, world.shared, L, every="30").ready()
    assert step(world, OTHER) == ""
    assert [r["id"] for r in heard_handouts(world, OTHER)] == [hid]
    assert "handed you" in step(world)   # the other helper had not heard it
    assert step(world) == ""


def test_a_hand_off_heard_on_one_laptop_is_heard_on_neither_after_a_sync(two_world, ups):
    """The two-laptop setup of `test_talk_double_answer.py` (its `world` is this file's `two_world`)."""
    from test_changes import C
    from test_handout_records import sync_all
    from test_talk_messages_records import hear, with_agents
    world = two_world
    agent = "agent-laptop-" + "a" * 16   # an id `sessions.laptop_of` reads (the other file's `agent-laptop-1` is not one)
    up_a, up_b = with_agents(world, ups)
    assert up_a.submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                        "fields": {"name": "laptop helper two", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    sign(world, up_a, second())
    sync_all(world, up_a, up_b)
    up_a, up_b = (ups(world.laptop, world.shared, L, every="30").ready(),
                  ups(world.cloud, world.shared, C, every="30").ready())
    hid = hand(world)
    sync_all(world, up_a, up_b)
    up_a, up_b = (ups(world.laptop, world.shared, L, every="30").ready(),
                  ups(world.cloud, world.shared, C, every="30").ready())

    def to(root):
        from gatekeeper.pagedata import ReadOnlyConnection
        conn = ReadOnlyConnection(root / "graph")
        try:
            return [h["id"] for h in handoutheard.handouts_to(conn, agent, root)]
        finally:
            conn.close()
    assert to(world.laptop) == [hid] == to(world.cloud)
    hear(up_a, "laptop", agent, hid)
    sync_all(world, up_a, up_b)
    assert to(world.laptop) == [] == to(world.cloud)
