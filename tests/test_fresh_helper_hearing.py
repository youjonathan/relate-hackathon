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
from test_work_list_handout import A_SCHOOL, A_PERSONAL, SCHOOL, sign_ins, kit  # noqa: F401  (the `kit` fixture)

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


def gave_back(world, ids, n=0):
    """A (`A_SCHOOL`) handed ids[n] and gave it back with a note; ids[n] is open again."""
    handout.record(world.laptop, ids[n], "laptop", "chosen")
    giveback.record(world.laptop, part=ids[n], reason="near", note=giveback.note_path(ids[n]), branch=NOTE_BRANCH,
                    commit="abc1234", tests="3 passed", by="helper", agent=A_SCHOOL)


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


def test_with_no_note_the_fresh_helper_hears_the_usual_line_only(world, ups, on):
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
    assert line.startswith("You have carried 3 parts in a row") and freshhelper.TIRED_COUNT_ONLY.strip() in line
    put_reading(world.laptop, A_SCHOOL, 40)
    assert freshhelper.TIRED_COUNT_ONLY not in freshhelper.tired_line(tell(world, A_SCHOOL))
    put_reading(world.laptop, A_SCHOOL, 70)
    assert tell(world, A_SCHOOL)["why"] == "parts"
    assert freshhelper.tired_line({"why": "full", "parts": 1, "percent": 61, "count_only": False}).startswith(
        "Your conversation is 61% full")


def test_a_persons_tap_naming_the_tired_helper_still_reaches_it(world, ups, on):
    up, ids = carry(world, ups, 3)
    title = next(h for h in [handoutheard.handouts_to] if h)  # noqa: F841  (the title is read from the hand-off below)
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
    assert "No other part is ready now" in said and "The next part ready" not in said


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


def test_with_the_switch_off_a_helper_that_carried_a_part_sees_no_new_line(hworld, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    tired_world(hworld, ups)
    assert claim(hworld, TEXTS, "Keyboard row").returncode == 0
    assert "carried" not in step(hworld)
    assert not freshhelper.told_file(hworld.laptop, agent_id(hworld)).exists()
