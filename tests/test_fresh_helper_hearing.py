"""A fresh helper hears the next part (`gatekeeper.freshhelper`, `handoutheard`, `claimcheck.next_part`, the hook's one line;
switch `fresh_helper`): a tired helper hears no hand-off a person's tap did not name it for, another helper of the sign-in
hears it with the tired helper's last note named, the tired helper sees one line once, and it is pointed to no next part.
Real copies, a real `up` and real hook runs, stand-in records and stand-in fullness readings only: no model, no real `claude`.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import os
import stat

import pytest

from gatekeeper import claimcheck, freshhelper, giveback, handout, handoutheard, hooks, keys, signins, talkchat
from gatekeeper.copy import Copy, install_slip
from gatekeeper.pagedata import ReadOnlyConnection
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World
from test_fresh_helper import carry, conn_of, put_reading, two_agents, work
from test_hooks import HOOK_ALLOW, SESSION, agent_id, b64, claim, context, hook, rows
from test_hooks import folder_of
from test_handout_heard import OTHER, TEXTS, plan, step
from test_research_notes import helper_slip_text
from test_work_list_handout import A_SCHOOL, A_PERSONAL, SCHOOL, agent, ok, sign_ins, kit  # noqa: F401  (the `kit` fixture)

NOTE_BRANCH = "overnight/r1/01-part"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "fresh_helper,work_list")


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record everything the hooks list, the give-back lines included."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, "cloud-helper", "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


@pytest.fixture
def hworld(tmp_path):
    """The laptop of the hook tests (one helper slip with the hooks' lines)."""
    w = World(tmp_path)
    lines = "".join(f'  "{a}",\n' for a in HOOK_ALLOW)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(w.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


@pytest.fixture
def hook_on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,fresh_helper")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,fresh_helper")


def hear(world, agent_id_):
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        return handoutheard.handouts_to(conn, agent_id_, world.laptop)
    finally:
        conn.close()


def lines(world, agent_id_):
    return [handoutheard.line_text(h) for h in hear(world, agent_id_)]


def gave_back(world, ids, n=0, agent=A_SCHOOL):
    """`agent` (A_SCHOOL) was handed ids[n] and gave it back with a note; ids[n] is open again."""
    handout.record(world.laptop, ids[n], "laptop", "chosen")
    giveback.record(world.laptop, part=ids[n], reason="near", note=giveback.note_path(ids[n]), branch=NOTE_BRANCH,
                    commit="abc1234", tests="3 passed", by="helper", agent=agent)


def end(up, agent_id_, n):
    """The Agent's session has ended (an `Ended` record), as its hook writes it."""
    eid = f"ended-laptop-{n:016x}"
    ok(up.submit({"action": "add_item", "kind": "Ended", "item_id": eid, "fields": {}}))
    ok(up.submit({"action": "add_link", "link": "ENDED", "from_id": agent_id_, "to_id": eid}))


def tell(world, agent_id_):
    conn = conn_of(world.laptop)
    try:
        return freshhelper.tired(conn, world.laptop, agent_id_)
    finally:
        conn.close()


# ---- hearing ------------------------------------------------------------------------------------

def test_a_helper_with_three_parts_hears_no_fourth_and_a_fresh_one_hears_it_with_the_note(world, ups, on):
    up, ids = carry(world, ups, 3)
    gave_back(world, ids)
    fourth = handout.record(world.laptop, ids[3], "laptop", "chosen")
    assert hear(world, A_SCHOOL) == []
    [h] = hear(world, A_PERSONAL)
    assert h["id"] == fourth and h["fresh"] == {"helper": "emma-claude", "part": ids[0],
                                                "path": giveback.note_path(ids[0]), "branch": NOTE_BRANCH}
    [line] = lines(world, A_PERSONAL)
    usual = f"The program handed you “{h['title']}” (version {h['version']})."
    assert line == usual + " " + freshhelper.fresh_line("emma-claude", giveback.note_path(ids[0]), NOTE_BRANCH)
    assert line.startswith(usual) and giveback.note_path(ids[0]) in line and NOTE_BRANCH in line and "emma-claude" in line


def test_an_ended_tired_helper_is_never_named(world, ups, on):
    up, ids = carry(world, ups, 3)
    gave_back(world, ids)
    end(up, A_SCHOOL, 1)   # it carried three parts, left a note, and its session is over
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    [h] = hear(world, A_PERSONAL)
    assert "fresh" not in h
    assert lines(world, A_PERSONAL)[0].endswith(f"(version {h['version']}).")


def test_between_two_live_tired_helpers_the_newest_work_is_named(world, ups, on):
    up, ids = carry(world, ups, 3)
    other = "agent-laptop-00000000000000b7"
    agent(up, other, "emma-claude-4")
    work(up, other, ids[3], 9)   # the newer Work, on a second tired helper (fullness over 60)
    put_reading(world.laptop, other, 80)
    gave_back(world, ids)
    gave_back(world, ids, 3, agent=other)
    handout.record(world.laptop, ids[4], "laptop", "chosen")
    [h] = hear(world, A_PERSONAL)
    assert h["fresh"]["helper"] == "emma-claude-4" and h["fresh"]["path"] == giveback.note_path(ids[3])


def test_with_no_note_hears_the_usual_line_only(world, ups, on):
    up, ids = carry(world, ups, 3)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    assert hear(world, A_SCHOOL) == []
    [line] = lines(world, A_PERSONAL)
    assert line.startswith("The program handed you “") and line.endswith(").") and "note" not in line


def test_fullness_61_is_tired_and_60_is_not(world, ups, on):
    up, ids = carry(world, ups, 2)
    gave_back(world, ids)
    fourth = handout.record(world.laptop, ids[3], "laptop", "chosen")
    put_reading(world.laptop, A_SCHOOL, 60)
    assert [h["id"] for h in hear(world, A_SCHOOL)] == [fourth] and "fresh" not in hear(world, A_SCHOOL)[0]
    assert [h["id"] for h in hear(world, A_PERSONAL)] == [fourth] and "fresh" not in hear(world, A_PERSONAL)[0]
    put_reading(world.laptop, A_SCHOOL, 61)
    assert hear(world, A_SCHOOL) == []
    [h] = hear(world, A_PERSONAL)
    assert h["id"] == fourth and h["fresh"]["path"] == giveback.note_path(ids[0])


def test_with_no_reading_the_count_decides_and_the_tired_line_says_so(world, ups, on):
    up, ids = carry(world, ups, 2)
    assert tell(world, A_SCHOOL) is None
    work(up, A_SCHOOL, ids[2], 3)
    got = tell(world, A_SCHOOL)
    assert got == {"why": "parts", "parts": 3, "percent": None, "count_only": True}
    line = freshhelper.tired_line(got)
    assert line.startswith("You have carried 3 parts") and freshhelper.TIRED_COUNT_ONLY.strip() in line
    put_reading(world.laptop, A_SCHOOL, 40)
    assert freshhelper.TIRED_COUNT_ONLY not in freshhelper.tired_line(tell(world, A_SCHOOL))
    put_reading(world.laptop, A_SCHOOL, 70)
    assert tell(world, A_SCHOOL)["why"] == "parts"
    assert freshhelper.tired_line({"why": "full", "parts": 1, "percent": 61, "count_only": False}).startswith(
        "Your conversation is 61% full")


def test_a_persons_tap_naming_the_tired_helper_still_reaches_it(world, ups, on):
    up, ids = carry(world, ups, 3)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    [plain_h] = hear(world, A_PERSONAL)
    handout.record(world.laptop, ids[3], "laptop", talkchat.TAKE_WHY.format(helper="emma-claude", part=plain_h["title"]),
                   by="Jonathan")
    assert talkchat.TAKE_WHY_RE.match(talkchat.TAKE_WHY.format(helper="emma-claude", part=plain_h["title"]))
    [h] = hear(world, A_SCHOOL)
    assert h["part"] == ids[3] and "fresh" not in h
    assert lines(world, A_SCHOOL) == [f"Jonathan handed you “{plain_h['title']}” (version {h['version']})."]
    assert hear(world, A_PERSONAL) == []   # the tap named the other helper


def test_a_hand_off_to_one_sign_in_passes_over_only_a_tired_helper_of_that_sign_in(world, ups, on, kit):
    up, ids = carry(world, ups, 3)
    sign_ins(world, kit, ("school", 7), ("personal", 5))
    signins.runs_under(world.laptop, A_SCHOOL, SCHOOL)
    other = "agent-laptop-00000000000000a9"
    from test_work_list_handout import agent
    agent(up, other, "emma-claude-3")
    signins.runs_under(world.laptop, other, SCHOOL)
    signins.runs_under(world.laptop, A_PERSONAL, signins.signin_id("laptop", "claude", "personal"))
    gave_back(world, ids)
    handout.record(world.laptop, ids[3], "laptop", "to school", signin=SCHOOL)
    assert hear(world, A_SCHOOL) == []
    [h] = hear(world, other)
    assert h["fresh"]["helper"] == "emma-claude"
    assert hear(world, A_PERSONAL) == []   # the hand-off goes to the school sign-in


# ---- the claim check ----------------------------------------------------------------------------

def test_a_tired_helper_turned_away_is_pointed_to_no_next_part(world, ups, on):
    up, ids = carry(world, ups, 3)
    me = "laptop"
    assert claimcheck.next_part(world.laptop, me, ids[0], A_SCHOOL) is None
    assert claimcheck.next_part(world.laptop, me, ids[0], A_PERSONAL) is not None   # a fresh helper is pointed to one
    assert claimcheck.next_part(world.laptop, me, ids[0]) is not None               # as is a caller that names no helper
    said = claimcheck.statement({"holder": {"name": "emma-claude-2", "laptop": "laptop", "since": None},
                                 "handout": None, "next": claimcheck.next_part(world.laptop, me, ids[0], A_SCHOOL)},
                                "History", world.laptop, None)
    assert "No other part is ready now" in said and "The next part ready" not in said   # a caller that does not say it is tired
    tired_said = claimcheck.statement({"holder": {"name": "emma-claude-2", "laptop": "laptop", "since": None},
                                       "handout": None, "tired": True, "next": None}, "History", world.laptop, None)
    assert tired_said.endswith(freshhelper.TURNED_AWAY) and "No other part is ready now" not in tired_said
    assert "fresh helper" in freshhelper.TURNED_AWAY and "same sign-in" in freshhelper.TURNED_AWAY


# ---- the switch off -----------------------------------------------------------------------------

def test_with_the_switch_off_everything_is_as_it_was(world, ups, fresh_helper_off, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    up, ids = carry(world, ups, 3)
    gave_back(world, ids)
    fourth = handout.record(world.laptop, ids[3], "laptop", "chosen")
    for who in (A_SCHOOL, A_PERSONAL):
        [h] = hear(world, who)
        assert h["id"] == fourth and "fresh" not in h
        assert lines(world, who)[0].endswith(f"(version {h['version']}).")
    assert tell(world, A_SCHOOL) is None
    assert claimcheck.next_part(world.laptop, "laptop", ids[0], A_SCHOOL) is not None


# ---- the tired helper's own line (the hook) -----------------------------------------------------

def tired_world(hworld, ups):
    up, _ = __import__("test_hooks").started(hworld, ups)
    hook(hworld, "SessionStart", session=OTHER, extra={"source": "startup"})
    plan(hworld, up)
    step(hworld), step(hworld, OTHER)
    freshhelper.set_settings(hworld.laptop.parent, parts=1)
    return up


def test_a_tired_helper_sees_its_line_once_and_a_mark_file_is_kept(hworld, ups, hook_on):
    tired_world(hworld, ups)
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    said = step(hworld)
    assert freshhelper.tired_line({"why": "parts", "parts": 1, "percent": None, "count_only": True}) in said
    assert "fullness could not be read" in said
    mark = freshhelper.told_file(hworld.laptop, agent_id(hworld))
    assert mark.exists() and stat.S_IMODE(os.stat(mark).st_mode) == 0o600
    assert step(hworld) == ""   # once
    assert "carried" not in step(hworld, OTHER)   # a helper that is not tired sees nothing


def test_a_new_session_of_the_same_helper_with_the_mark_kept_is_told_nothing_more(hworld, ups, hook_on):
    tired_world(hworld, ups)
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    freshhelper.mark_told(hworld.laptop, agent_id(hworld))
    assert step(hworld) == ""


def test_an_inner_helper_never_sees_the_line(hworld, ups, hook_on):
    up = tired_world(hworld, ups)
    inner_extra = {"agent_id": "inner-1", "agent_type": "Explore", "prompt": "go"}
    out, code, err = hook(hworld, "UserPromptSubmit", extra=inner_extra)
    assert code == 0, err
    inner = hooks.agent_item_id("laptop", SESSION, "inner-1")
    assert rows(hworld, "MATCH (a:Agent {id: $a}) RETURN a.id AS id", a=inner), "the inner helper is an Agent of the copy"
    work(up, inner, TEXTS, 77)   # the inner helper has carried a part: it would be tired if it were told
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    out, code, err = hook(hworld, "UserPromptSubmit", extra=inner_extra)
    assert code == 0, err
    assert "carried" not in json.dumps(out)
    assert not freshhelper.told_file(hworld.laptop, inner).exists()
    assert "carried" in step(hworld)   # the session's own helper is told


def test_with_the_switch_off_a_helper_that_carried_a_part_sees_no_new_line(hworld, ups, monkeypatch, fresh_helper_off):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    tired_world(hworld, ups)
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    assert "carried" not in step(hworld)
    assert not freshhelper.told_file(hworld.laptop, agent_id(hworld)).exists()


def test_a_fresh_helpers_step_text_carries_the_tired_helpers_note(hworld, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,fresh_helper,work_list")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,fresh_helper,work_list")
    tired_world(hworld, ups)
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    giveback.record(hworld.laptop, part=TEXTS, reason="near", note=giveback.note_path(TEXTS), branch=NOTE_BRANCH,
                    commit="abc1234", tests="3 passed", by="helper", agent=agent_id(hworld))
    handout.record(hworld.laptop, "choice-laptop-history", "laptop", "chosen")
    name = [r["name"] for r in rows(hworld, "MATCH (a:Agent {id: $a}) RETURN a.name AS name", a=agent_id(hworld))][0]
    said = step(hworld, OTHER)
    assert freshhelper.fresh_line(name, giveback.note_path(TEXTS), NOTE_BRANCH) in said
    assert "handed you" in said and "was passed over for this part" in said
    assert "passed over" not in step(hworld)   # the tired helper is not handed it


# ---- second review: a failed read never silences hearing; live and inner helpers ------------------

def register(up, agent_id_, n):
    """A session record for the Agent, as its hook writes it (an Agent with none is an inner helper)."""
    sid = f"session-laptop-{n:016x}"
    ok(up.submit({"action": "add_item", "kind": "Session", "item_id": sid,
                  "fields": {"session": f"s-{n}", "reach": "none", "folder": "f"}}))
    ok(up.submit({"action": "add_link", "link": "REGISTERED", "from_id": agent_id_, "to_id": sid}))


def test_a_copy_without_sign_in_kinds_still_lets_another_helper_hear(world, ups, on, monkeypatch):
    """Root cause: `_tired_here` ran the all-agents sign-in read even where the kinds lack `SignIn`; it raised, and
    `handouts_to` answered [] for every helper of the laptop."""
    from gatekeeper import signins
    up, ids = carry(world, ups, 3)
    monkeypatch.setattr(signins, "kinds_allow", lambda kinds: False)
    monkeypatch.setattr(handoutheard, "_RUNS_UNDER_ALL", "MATCH (a:Agent)-[:NO_SUCH_LINK]->(s:NoSuchKind) RETURN a.id AS agent, s.id AS id")
    gave_back(world, ids)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    assert hear(world, A_SCHOOL) == []
    [h] = hear(world, A_PERSONAL)
    assert h["part"] == ids[3]


def test_a_failed_heard_read_is_an_empty_set_and_hearing_stands(world, ups, on, monkeypatch):
    up, ids = carry(world, ups, 3)
    monkeypatch.setattr(handoutheard, "_HEARD_ALL", "MATCH (a:Agent)-[:NO_SUCH_LINK]->(s:NoSuchKind) RETURN a.id AS agent, s.id AS id")
    gave_back(world, ids)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    [h] = hear(world, A_PERSONAL)
    assert h["part"] == ids[3]


def test_a_tired_helper_whose_program_is_gone_is_passed_over_for_nobody(world, ups, on, monkeypatch):
    """Root cause: "live" looked only at the `Ended` record and a listing's end, not at `holders.gone_reason`."""
    from gatekeeper import holders
    up, ids = carry(world, ups, 3)
    gave_back(world, ids)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    [h] = hear(world, A_PERSONAL)
    assert "fresh" in h   # while its program runs (or is not known to be gone)
    holders.remember_process(world.laptop, A_SCHOOL, {"pid": 4242, "started": "x"})
    monkeypatch.setattr(holders, "_proc_stat", lambda pid: holders.GONE)
    [h] = hear(world, A_PERSONAL)
    assert "fresh" not in h


def test_an_inner_helper_is_never_passed_over(world, ups, on):
    """Root cause: any Agent of the laptop counted, but an inner helper (no session record, no listing) never hears a
    hand-off, so it cannot be passed over."""
    up, ids = carry(world, ups, 3)
    register(up, A_PERSONAL, 1)   # the helper that hears is a session of its own; A_SCHOOL has no session record
    gave_back(world, ids)
    handout.record(world.laptop, ids[3], "laptop", "chosen")
    [h] = hear(world, A_PERSONAL)
    assert "fresh" not in h
    register(up, A_SCHOOL, 2)   # with a session record it is a helper, and is named
    [h] = hear(world, A_PERSONAL)
    assert h["fresh"]["helper"] == "emma-claude"
