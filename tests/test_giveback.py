"""Giving a part back (`gatekeeper.giveback`, switch `work_list`): the state note committed on the part's branch, the
`GiveBack` record through a real running `up`, and the reads that say which parts are open again. Real git in temporary
folders (no remote, no network, the person's own git settings never read); no helper process, no model.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import os
import subprocess
import time

import pytest

from gatekeeper import giveback, handout, hooks
from gatekeeper import kinds as kinds_mod
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, REPO, TEAM_FILE, first
from test_handout_records import CAL, SIGNIN, two_copies, world  # noqa: F401  (the `world` fixture)
from test_hooks import sign

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-taking.toml"
AGENT = "agent-laptop-00000000000000a1"
BR = "overnight/r1/01-saver"   # the branch repo_with_branch checks out


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")


@pytest.fixture
def plain_git(tmp_path, monkeypatch):
    """git that reads none of the person's settings and no author from the environment."""
    home = tmp_path / "gitless-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)


def git(where, *args, check=True):
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True)
    if check:
        assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def repo_with_branch(tmp_path, branch="overnight/r1/01-saver", user=True):
    """A repo with one commit on `main` and a worktree on `branch`, as a helper's worktree is."""
    main = tmp_path / "project"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    if user:
        git(main, "config", "user.name", "Emma")
        git(main, "config", "user.email", "emma@example.com")
    (main / "app.py").write_text("print('hi')\n")
    git(main, "add", "app.py")
    git(main, "-c", "user.name=Seed", "-c", "user.email=seed@example.com", "commit", "-q", "-m", "seed")
    tree = tmp_path / "tree"
    git(main, "worktree", "add", "-q", "-b", branch, str(tree))
    return main, tree


def refused(fn, *args, **kw):
    with pytest.raises(giveback.GiveBackError) as e:
        fn(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def read(root, fn):
    data = PageData(root)
    try:
        return fn(data)
    finally:
        data.close()


# ---- the fixed pieces ---------------------------------------------------------------------------

def test_the_note_path_is_one_file_for_each_part():
    assert giveback.note_path(CAL) == f".all-nighter/given-back/{CAL}.md"


def test_the_carry_line_is_the_one_fixed_sentence():
    assert (giveback.carry_line("Jonathan", "“Calendar view” (version version-laptop-v1)", "emma-claude", giveback.note_path(CAL), "overnight/r1/01-cal")
            == f"Jonathan handed you “Calendar view” (version version-laptop-v1); emma-claude started it; its note is {giveback.note_path(CAL)} on overnight/r1/01-cal.")


def test_the_kinds_file_allows_give_backs_and_the_one_before_does_not():
    assert giveback.kinds_allow(kinds_mod.load(TEAM_FILE))
    assert not giveback.kinds_allow(kinds_mod.loads(OLD_FILE.read_bytes()))


def test_the_slip_lines_are_in_the_hooks_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips
    kinds = kinds_mod.load(TEAM_FILE)
    for line in giveback.SLIP_LINES:
        slips.parse_grant(line, kinds)
        assert line in hooks.SLIP_LINES
    assert "GiveBack" not in kinds.signed_kinds and not any("GiveBack" in l for l in kinds.signed_links)


# ---- the program's note -------------------------------------------------------------------------

def test_the_program_note_is_made_only_from_what_it_is_given():
    text = giveback.program_note("Calendar view", CAL, "ended", "overnight/r1/01-cal", "abc1234", "12 passed", "emma-claude")
    for piece in ("Calendar view", CAL, "emma-claude", "overnight/r1/01-cal", "abc1234", "12 passed", giveback.REASON_WHY["ended"]):
        assert piece in text
    assert "commits on this branch" in text and text.endswith("\n")
    assert giveback.program_note("T", CAL, "near", "b", "c", "", "h").count("none ran") == 1
    assert giveback.program_note("T", CAL, "cap", "b", "c", "x", "h") != giveback.program_note("T", CAL, "near", "b", "c", "x", "h")
    assert giveback.program_note("T", CAL, "near", "b", "c", "x", "h") == giveback.program_note("T", CAL, "near", "b", "c", "x", "h")
    assert "\x00" not in giveback.program_note("T\x00\nx", CAL, "near", "b\nc", "c", "t\nu", "h\n")
    assert "\n- Last test results: t u\n" in giveback.program_note("T", CAL, "near", "b", "c", "t\nu", "h")
    assert refused(giveback.program_note, "T", CAL, "tired", "b", "c", "", "h").startswith("The reason")


def test_a_long_test_line_is_cut_in_the_note():
    text = giveback.program_note("T", CAL, "near", "b", "c", "x" * 1000, "h")
    assert "x" * 300 not in text and "…" in text


# ---- the note on the branch ---------------------------------------------------------------------

def test_the_note_is_committed_on_the_branch_with_the_repos_own_author(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path)
    commit = giveback.write_note(tree, CAL, "Done: the grid.\nLeft: the header.", "Give back the calendar", BR)
    assert commit == git(tree, "rev-parse", "HEAD") == git(main, "rev-parse", "overnight/r1/01-saver")
    assert (tree / giveback.note_path(CAL)).read_text() == "Done: the grid.\nLeft: the header.\n"
    assert git(tree, "log", "-1", "--format=%an <%ae>|%cn <%ce>|%s") == "Emma <emma@example.com>|Emma <emma@example.com>|Give back the calendar"
    assert git(tree, "show", "--name-only", "--format=", "HEAD") == giveback.note_path(CAL)   # the note alone
    assert giveback.note_on_branch(main, "overnight/r1/01-saver", CAL)
    assert giveback.note_on_branch(tree, "overnight/r1/01-saver", CAL)
    assert not giveback.note_on_branch(main, "main", CAL)   # only on the part's branch
    assert not giveback.note_on_branch(main, "overnight/r1/01-saver", SIGNIN)
    assert not giveback.note_on_branch(main, "nope", CAL)
    assert not giveback.note_on_branch(main, "-x", CAL) and not giveback.note_on_branch(main, "", CAL)
    assert not giveback.note_on_branch(tmp_path / "nowhere", "main", CAL)


def test_with_no_author_in_the_repo_the_run_s_own_is_used(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path, user=False)
    giveback.write_note(tree, CAL, "a note", "m", BR)
    assert git(tree, "log", "-1", "--format=%an <%ae>|%cn <%ce>") == "All-Nighter <all-nighter@localhost>|All-Nighter <all-nighter@localhost>"


def test_only_a_missing_half_of_the_author_is_filled_in(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path, user=False)
    git(main, "config", "user.name", "Emma")
    giveback.write_note(tree, CAL, "a note", "m", BR)
    assert git(tree, "log", "-1", "--format=%an <%ae>") == "Emma <all-nighter@localhost>"


def test_an_author_in_the_environment_counts_as_the_persons_own(tmp_path, plain_git, monkeypatch):
    main, tree = repo_with_branch(tmp_path, user=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Matthew")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "matthew@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Matthew")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "matthew@example.com")
    giveback.write_note(tree, CAL, "a note", "m", BR)
    assert git(tree, "log", "-1", "--format=%an <%ae>") == "Matthew <matthew@example.com>"


def test_no_repository_hook_runs_and_other_changes_stay_out_of_the_commit(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path)
    hooks_dir = tmp_path / "hooks"
    hooks_dir.mkdir()
    marker = tmp_path / "hook-ran"
    for name in ("pre-commit", "commit-msg", "post-commit"):
        script = hooks_dir / name
        script.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
        script.chmod(0o755)
    git(main, "config", "core.hooksPath", str(hooks_dir))
    (tree / "app.py").write_text("print('changed')\n")
    (tree / "staged.py").write_text("x = 1\n")
    git(tree, "add", "staged.py")
    (tree / "loose.py").write_text("y = 2\n")
    giveback.write_note(tree, CAL, "a note", "m", BR)
    assert not marker.exists()
    assert git(tree, "show", "--name-only", "--format=", "HEAD") == giveback.note_path(CAL)
    status = git(tree, "status", "--porcelain")
    assert status.splitlines() == ["M app.py", "A  staged.py", "?? loose.py"]   # nothing else was touched (git() trims the first space)


def test_writing_the_same_note_again_commits_nothing_new(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path)
    one = giveback.write_note(tree, CAL, "a note", "m", BR)
    assert giveback.write_note(tree, CAL, "a note", "m", BR) == one
    assert git(tree, "rev-list", "--count", "HEAD") == "2"
    two = giveback.write_note(tree, CAL, "a changed note", "m2", BR)
    assert two != one and git(tree, "rev-list", "--count", "HEAD") == "3"


def test_a_folder_that_is_no_worktree_or_no_branch_is_one_plain_line(tmp_path, plain_git):
    (tmp_path / "plain").mkdir()
    assert "not a git worktree" in refused(giveback.write_note, tmp_path / "plain", CAL, "x", "m", BR)
    assert "not a git worktree" in refused(giveback.write_note, tmp_path / "missing", CAL, "x", "m", BR)
    main, tree = repo_with_branch(tmp_path)
    git(tree, "checkout", "-q", "--detach")
    assert "not on a branch" in refused(giveback.write_note, tree, CAL, "x", "m", BR)
    assert not (tree / ".all-nighter").exists()
    for bad in ("../x", "Choice", "a b", ""):
        assert "not a part id" in refused(giveback.write_note, tree, bad, "x", "m", BR)


# ---- the record ---------------------------------------------------------------------------------

def one_copy(world, ups):
    up = ups(world.laptop, world.shared, L, every="30").ready()
    sign(world, up, first())
    return up


def args(part=CAL, **kw):
    base = dict(part=part, reason="near", note=giveback.note_path(part), branch="overnight/r1/01-cal", commit="abc1234",
                tests="3 passed")
    base.update(kw)
    return base


def test_every_record_is_refused_with_the_switch_off(work_list_off, world, ups):
    one_copy(world, ups)
    assert refused(giveback.record, world.laptop, **args()) == giveback.OFF
    assert giveback.may_record(world.laptop) == (False, giveback.OFF)
    assert read(world.laptop, giveback.every) == [] and read(world.laptop, giveback.returned) == set()


def test_may_record_says_each_reason(world, ups, on):
    assert giveback.may_record(world.laptop) == (False, giveback.NOT_UP)
    one_copy(world, ups)
    assert giveback.may_record(world.laptop) == (True, "")


def test_may_record_says_when_the_kinds_are_too_old(tmp_path, on):
    import test_changes
    from gatekeeper import keys
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "o.pub")
    root = test_changes.init_copy(tmp_path / "old", "old", tmp_path / "o.pub", OLD_FILE)
    assert giveback.may_record(root) == (False, giveback.NO_KINDS)
    assert refused(giveback.record, root, **args()) == giveback.NO_KINDS


def test_a_give_back_records_the_item_and_its_three_links(world, ups, on):
    up = one_copy(world, ups)
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": AGENT,
                      "fields": {"name": "emma-claude", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    hid = handout.record(world.laptop, CAL, "laptop", "chosen")
    gid = giveback.record(world.laptop, by="helper", agent=AGENT, **args())
    assert gid.startswith("giveback-laptop-") and len(gid) == len("giveback-laptop-") + 16
    [g] = read(world.laptop, giveback.every)
    assert g["id"] == gid and g["part"] == CAL and g["agent"] == AGENT and g["helper"] == "emma-claude"
    assert (g["reason"], g["by"], g["note"], g["branch"], g["commit"], g["tests"]) == (
        "near", "helper", giveback.note_path(CAL), "overnight/r1/01-cal", "abc1234", "3 passed")
    assert g["why"] == giveback.REASON_WHY["near"] and g["at"] and g["returns"] == hid and g["carried_by"] is None
    assert read(world.laptop, giveback.returned) == {hid}
    assert read(world.laptop, giveback.open_givebacks) == {CAL: g}


def test_a_give_back_returns_the_handout_so_the_part_is_open_again(world, ups, on):
    one_copy(world, ups)
    hid = handout.record(world.laptop, CAL, "laptop", "chosen")
    other = handout.record(world.laptop, SIGNIN, "laptop", "chosen")
    assert set(read(world.laptop, handout.current)) == {CAL, SIGNIN}
    giveback.record(world.laptop, **args())
    now = read(world.laptop, handout.current)
    assert set(now) == {SIGNIN} and now[SIGNIN]["handout"] == other and hid not in {h["handout"] for h in now.values()}


def test_a_program_give_back_comes_from_the_talk_boxs_agent(world, ups, on):
    one_copy(world, ups)
    giveback.record(world.laptop, **args(reason="cap"), by="program", why="")
    [g] = read(world.laptop, giveback.every)
    assert g["agent"] == "agent-laptop-talkbox" and g["by"] == "program" and g["why"] == giveback.REASON_WHY["cap"]
    assert g["returns"] is None   # the part had no Handout, so there is nothing to return


def test_a_part_taken_back_by_a_person_is_not_reopened(world, ups, on):
    one_copy(world, ups)
    handout.record(world.laptop, CAL, "", "taken back", by="Jonathan")
    giveback.record(world.laptop, **args())
    assert read(world.laptop, giveback.returned) == set()
    assert read(world.laptop, handout.current)[CAL]["laptop"] == ""


def test_the_newest_give_back_of_a_part_is_the_open_one_until_a_handout_carries_it(world, ups, on):
    one_copy(world, ups)
    handout.record(world.laptop, CAL, "laptop", "chosen")
    old = giveback.record(world.laptop, **args(reason="near"))
    time.sleep(1.1)   # `at` has one-second steps
    hid = handout.record(world.laptop, CAL, "laptop", "again", carries=old)
    newer = giveback.record(world.laptop, **args(reason="ended"))
    both = {g["id"]: g for g in read(world.laptop, giveback.every)}
    assert both[old]["carried_by"] == hid and both[newer]["carried_by"] is None and both[old]["returns"]
    assert read(world.laptop, lambda d: giveback.open_givebacks(d)[CAL]["id"]) == newer
    assert read(world.laptop, giveback.carried) == {hid: old}


def test_a_carried_give_back_is_open_again_when_its_carrying_handout_is_no_longer_in_force(world, ups, on):
    one_copy(world, ups)
    handout.record(world.laptop, CAL, "laptop", "chosen")
    gid = giveback.record(world.laptop, **args())
    carrying = handout.record(world.laptop, CAL, "laptop", "again", carries=gid)
    assert read(world.laptop, giveback.open_givebacks) == {}
    time.sleep(1.1)
    handout.record(world.laptop, CAL, "laptop", "lapsed, so given again", replaces=carrying)   # the carrying one is replaced
    assert list(read(world.laptop, giveback.open_givebacks)) == [CAL]


def test_a_give_back_is_refused_in_one_plain_line_for_what_it_cannot_record(world, ups, on):
    one_copy(world, ups)
    assert refused(giveback.record, world.laptop, **args(reason="tired")).startswith("The reason")
    assert refused(giveback.record, world.laptop, **args(), by="robot").startswith("Who wrote")
    assert refused(giveback.record, world.laptop, **args(part="choice-laptop-nothing")).endswith("so nothing was recorded.")
    assert "not a part in the plan" in refused(giveback.record, world.laptop, **args(part="choice-laptop-nothing"))
    assert "not an Agent of this laptop" in refused(giveback.record, world.laptop, agent="agent-cloud-00000000000000b1", **args())
    assert "is empty" in refused(giveback.record, world.laptop, **args(branch=" "))
    assert "is empty" in refused(giveback.record, world.laptop, **args(commit=""))
    assert "is empty" in refused(giveback.record, world.laptop, **args(note=""))
    assert "longer than the 300" in refused(giveback.record, world.laptop, why="w" * 301, **args())
    assert "must be text" in refused(giveback.record, world.laptop, **args(branch=None))
    assert refused(giveback.record, world.laptop, **{**args(), "part": 7}).startswith("The part")
    assert read(world.laptop, giveback.every) == []


def test_a_long_test_line_is_cut_not_refused(world, ups, on):
    one_copy(world, ups)
    giveback.record(world.laptop, **args(tests="line one\nline two " + "x" * 600))
    [g] = read(world.laptop, giveback.every)
    assert len(g["tests"]) == giveback.TESTS_MAX and g["tests"].startswith("line one line two ") and g["tests"].endswith("…")


def test_a_give_back_with_the_gatekeeper_down_is_one_plain_line(world, on):
    assert refused(giveback.record, world.laptop, **args()) == giveback.NOT_UP


def test_reads_are_empty_for_kinds_without_give_backs(tmp_path):
    import test_changes
    from gatekeeper import keys
    from gatekeeper.gatekeeper import Gatekeeper
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "o.pub")
    root = test_changes.init_copy(tmp_path / "old", "old", tmp_path / "o.pub", OLD_FILE)
    Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05).close()
    assert read(root, giveback.every) == [] and read(root, giveback.returned) == set()
    assert read(root, giveback.open_givebacks) == {} and read(root, giveback.carried) == {}
    assert read(root, handout.current) == {}


# ---- the review's fixes: safe git, the branch, the handout, the note, the test line ---------------

def test_the_note_is_written_with_the_runs_own_git_and_only_on_the_branch_it_is_told(tmp_path, plain_git, monkeypatch):
    from gatekeeper.overnight import merge
    main, tree = repo_with_branch(tmp_path)
    marker = tmp_path / "fsmonitor-ran"
    script = tmp_path / "fsmonitor.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    git(tree, "config", "core.fsmonitor", str(script))   # a helper can write the shared git settings
    calls = []
    real = merge._git
    monkeypatch.setattr(merge, "_git", lambda folder, *a, **kw: (calls.append(a), real(folder, *a, **kw))[1])
    giveback.write_note(tree, CAL, "a note", "m", BR)
    assert calls and any(a[:1] == ("add",) for a in calls) and any("commit" in a for a in calls)   # the run's own git, every call
    assert not marker.exists()   # `core.fsmonitor=false`: the program a helper named never ran
    assert "not on other/branch" not in refused(giveback.write_note, tree, CAL, "a note", "m", BR + "x")
    assert f"is on {BR}, not {BR}x" in refused(giveback.write_note, tree, CAL, "a note", "m", BR + "x")
    for bad in ("", "-x", "a b", "../x", "x" * 201, None):
        assert "plain branch name" in refused(giveback.write_note, tree, CAL, "a note", "m", bad)
    assert git(tree, "log", "--format=%s") .count("\n") == 1   # the refused calls committed nothing: seed and one note


def test_a_link_where_the_note_goes_is_refused_and_nothing_is_written_outside(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tree / ".all-nighter").symlink_to(outside)
    assert "link" in refused(giveback.write_note, tree, CAL, "a note", "m", BR)
    assert list(outside.iterdir()) == []


def test_the_note_the_branch_and_the_test_line_are_the_programs_own(world, ups, on):
    one_copy(world, ups)
    assert f"must be at {giveback.note_path(CAL)}" in refused(giveback.record, world.laptop, **args(note="notes/other.md"))
    assert f"must be at {giveback.note_path(SIGNIN)}" in refused(giveback.record, world.laptop, **args(note=giveback.note_path(CAL), part=SIGNIN))
    for bad in ("-rf", "a b", "x/../y", "x;rm", "end.lock", "/abs"):
        assert "plain branch name" in refused(giveback.record, world.laptop, **args(branch=bad))
    assert "longer than the 200" in refused(giveback.record, world.laptop, **args(branch="x" * 201))
    assert read(world.laptop, giveback.every) == []
    giveback.record(world.laptop, **args(branch="feature/ok_1.2-x"))
    giveback.record(world.laptop, **args(tests="2 failed in /home/emma/secret/proj/tests/a.py and ~/.config/x, 3 passed\t\x07ok"))
    shown = sorted(g["tests"] for g in read(world.laptop, giveback.every))   # two give-backs in one second: no fixed order
    assert shown[0] == "2 failed in and , 3 passed ok" and "/" not in shown[0] and "~" not in shown[0]
    assert giveback.clean_tests("tests/a.py::t PASSED (0.1s)") == "tests/a.py::t PASSED (0.1s)"
    assert len(giveback.clean_tests("y" * 900)) == giveback.TESTS_MAX


def test_the_program_note_holds_no_path_from_the_test_line():
    text = giveback.program_note("Calendar", CAL, "cap", "overnight/r1/01-cal", "abc1234", "failed in /Users/emma/x/t.py", "helper 01")
    assert "/Users" not in text and "failed in" in text


def test_a_part_handed_to_another_laptop_is_never_reopened_by_this_laptops_give_back(world, ups, on):
    two_copies(world, ups)
    cloud = handout.record(world.laptop, CAL, "cloud", "the cloud takes it", by="Jonathan")
    assert refused(giveback.record, world.laptop, **args()) == giveback.NOT_YOURS
    assert refused(giveback.record, world.laptop, **args(), by="program") == giveback.NOT_YOURS
    assert read(world.laptop, giveback.every) == []
    assert read(world.laptop, handout.current)[CAL]["handout"] == cloud   # still in force
    time.sleep(1.1)
    mine = handout.record(world.laptop, CAL, "laptop", "this laptop, by a person", by="Jonathan", replaces=cloud)
    giveback.record(world.laptop, **args())
    assert read(world.laptop, giveback.returned) == {mine}   # a person's hand-off to this laptop is returned


def test_agent_holds_is_true_only_for_the_part_of_the_agents_current_task(world, ups, on):
    up = one_copy(world, ups)
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": AGENT,
                      "fields": {"name": "emma-claude", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    assert not giveback.agent_holds(world.laptop, AGENT, CAL)   # no task yet
    assert not giveback.agent_holds(world.laptop, "agent-laptop-nobody", CAL)
