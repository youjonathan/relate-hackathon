"""The work list's side of the hooks (switch `work_list`, docs/work-list.md): `hooks give-back` (a helper hands its part back
with a state note committed on its branch), the sentence of the session opening that names it, a helper's sign-in recorded
at its start, and the same command done by the hook for a Codex helper. Real `up`, the real hook programs, stand-in
sessions only; no model, no real Claude Code, Codex or OpenCode. With the switch off nothing is said and nothing recorded.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import subprocess
import sys

import pytest

from gatekeeper import giveback, hooks, signins
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_codex_hooks import CS, bash, chook, printed, project
from test_hooks import (CHOICE_DRAG, SESSION, agent_id, claim, context, folder_of, git, hook, rows, sign,  # noqa: F401
                        start, started, world)
from test_changes import first

GIVEBACKS = ("MATCH (a:Agent)-[:GAVE_BACK]->(g:GiveBack)-[:GIVES_BACK]->(c:Choice) "
             "RETURN a.id AS agent, g.reason AS reason, g.by AS by, g.branch AS branch, g.note AS note, c.id AS part")
SIGNIN_ROWS = ("MATCH (a:Agent)-[:RUNS_UNDER]->(s:SignIn) RETURN a.id AS agent, s.tool AS tool, s.label AS label")


@pytest.fixture
def switch_on(monkeypatch):
    """`work_list` on here and in every program a test starts through `test_always_on.ENV`."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "work_list")


def working_repo(world, branch="overnight/run1/01-drag"):
    """The helper's working folder as a git worktree on its own branch, with one commit."""
    folder = folder_of(world)
    git("init", "-q", "-b", "main", cwd=folder)
    git("config", "user.email", "jonathan@example.com", cwd=folder)
    git("config", "user.name", "Jonathan", cwd=folder)
    (folder / "work.txt").write_text("first\n")
    git("add", ".", cwd=folder)
    git("commit", "-q", "-m", "first", cwd=folder)
    git("checkout", "-q", "-b", branch, cwd=folder)
    return folder


def give_back(world, *args, session=SESSION, folder=None):
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.hooks", "give-back", "--copy", str(world.laptop), "--session", session, *args],
        capture_output=True, text=True, cwd=folder or folder_of(world), env=ENV, timeout=120)


def note(folder, part, text="Done: the sounds. Left: the volume. Where: work.txt.\n", commit=True):
    path = folder / giveback.note_path(part)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if commit:
        git("add", "--", str(path.relative_to(folder)), cwd=folder)
        git("commit", "-q", "-m", "state note", cwd=folder)


# ---- the command ----------------------------------------------------------------------------

def test_with_the_switch_off_the_command_is_refused_and_the_opening_says_nothing_of_it(work_list_off, world, ups):
    working_repo(world)
    up, out = started(world, ups)
    assert "give-back" not in context(out) and "given-back" not in context(out)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    done = give_back(world, "--reason", "near")
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.strip() == "error: " + hooks.GIVE_BACK_OFF
    assert rows(world, GIVEBACKS) == [] and rows(world, SIGNIN_ROWS) == []


def test_the_opening_names_the_command_with_the_switch_on_and_the_state_note_path(world, ups, switch_on):
    working_repo(world)
    up, out = started(world, ups)
    text = context(out)
    line = [ln for ln in text.splitlines() if "give-back" in ln][0]
    assert giveback.note_path("PART_ID") in line and "--reason" in line and "commit it on this branch" in line
    assert hooks.give_back_command(world.laptop, "SESSION_ID").split(" -m ")[1].startswith("gatekeeper.hooks give-back --copy")


def test_a_helper_gives_its_part_back_only_with_its_note_committed_on_its_branch(world, ups, switch_on):
    folder = working_repo(world)
    started(world, ups)
    nothing = give_back(world, "--reason", "near")   # no task yet
    assert nothing.returncode == 1 and nothing.stderr.strip() == "error: " + hooks.GIVE_BACK_NO_TASK
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    path = giveback.note_path(CHOICE_DRAG)
    missing = give_back(world, "--reason", "near")
    assert missing.returncode == 1 and "not committed on overnight/run1/01-drag" in missing.stderr and path in missing.stderr
    note(folder, CHOICE_DRAG, commit=False)   # written, not committed
    assert give_back(world, "--reason", "near").returncode == 1
    elsewhere = give_back(world, "--reason", "near", "--note", "notes.md")
    assert elsewhere.returncode == 1 and path in elsewhere.stderr
    note(folder, CHOICE_DRAG)
    done = give_back(world, "--reason", "near", "--note", path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"The part {CHOICE_DRAG} is given back to the open list with its note at {path} on overnight/run1/01-drag."
    assert rows(world, GIVEBACKS) == [{"agent": agent_id(world), "reason": "near", "by": "helper",
                                       "branch": "overnight/run1/01-drag", "note": path, "part": CHOICE_DRAG}]
    assert give_back(world, "--reason", "slow").returncode == 2   # argparse: only near, ended or cap


def test_a_detached_head_gives_nothing_back(world, ups, switch_on):
    folder = working_repo(world)
    started(world, ups)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    note(folder, CHOICE_DRAG)
    git("checkout", "-q", "--detach", cwd=folder)
    done = give_back(world, "--reason", "ended")
    assert done.returncode == 1 and done.stderr.strip() == "error: " + hooks.GIVE_BACK_NO_BRANCH
    assert rows(world, GIVEBACKS) == []


def test_a_session_cannot_give_back_a_part_its_agent_does_not_hold(world, ups, switch_on):
    import json
    folder = working_repo(world)
    started(world, ups)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    other = "choice-laptop-somethingelse"
    note(folder, other)
    state = (folder / hooks.state_dir_of(hooks.program_of(folder, SESSION)) / f"{hooks.sha16(SESSION)}.json")
    data = json.loads(state.read_text())
    data["work"]["choice"] = other   # the helper's own file now says another part; the plan does not
    state.write_text(json.dumps(data))
    done = give_back(world, "--reason", "near")
    assert done.returncode == 1 and done.stderr.strip() == "error: " + giveback.NOT_HELD
    assert rows(world, GIVEBACKS) == []


def test_a_branch_name_that_is_not_plain_gives_nothing_back(world, ups, switch_on):
    folder = working_repo(world, branch="odd#branch")
    started(world, ups)
    assert claim(world, CHOICE_DRAG, "the sounds").returncode == 0
    note(folder, CHOICE_DRAG)
    done = give_back(world, "--reason", "near")
    assert done.returncode == 1 and "plain branch name" in done.stderr
    assert rows(world, GIVEBACKS) == []


# ---- Codex: the hook does the command --------------------------------------------------------

def test_the_command_has_a_codex_form_only_with_the_switch_on(work_list_off, world, monkeypatch):
    cmd = hooks.give_back_command(world.laptop, CS).replace("--reason near", "--reason cap")
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert not hooks.helper_form(cmd, world.laptop)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    assert hooks.helper_form(cmd, world.laptop)
    sub, ns = hooks.parse_helper_command(cmd)
    assert sub == "give-back" and ns.reason == "cap" and ns.session == CS and ns.note is None
    assert hooks.parse_helper_command(cmd.replace("--reason cap", "--reason slow")) is None


def test_the_hook_does_a_codex_helpers_give_back_in_every_mode(world, ups, switch_on):
    top, sub = project(world)
    git("config", "user.email", "jonathan@example.com", cwd=top)
    git("config", "user.name", "Jonathan", cwd=top)
    (top / "work.txt").write_text("first\n")
    git("add", ".", cwd=top)
    git("commit", "-q", "-m", "first", cwd=top)
    git("checkout", "-q", "-b", "overnight/run1/02-codex", cwd=top)
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", "tell", CS, {"source": "startup"})
    assert code == 0, err
    assert "give-back" in context(out)
    line = f"PYTHONPATH={hooks.Path(hooks.__file__).resolve().parents[1]} {sys.executable} -m gatekeeper.hooks claim " \
           f"--copy {world.laptop} --session {CS} --choice {CHOICE_DRAG} \"the sounds\""
    out, code, err = chook(world, "PreToolUse", "tell", CS, extra=bash(line))
    assert code == 0 and "Recorded the task" in printed(out)[0]
    cmd = hooks.give_back_command(world.laptop, CS)
    out, code, err = chook(world, "PreToolUse", "tell", CS, extra=bash(cmd))
    text, rc = printed(out)
    assert rc == 1 and "is not committed on overnight/run1/02-codex" in text, text   # the hook ran it: the note is not there yet
    note(top, CHOICE_DRAG)
    out, code, err = chook(world, "PreToolUse", "record", CS, extra=bash(cmd))
    text, rc = printed(out)
    assert rc == 0 and "is given back to the open list" in text, text
    assert [r["by"] for r in rows(world, GIVEBACKS)] == ["helper"]


# ---- the sign-in a helper runs under ---------------------------------------------------------

def sign_ins(world, tmp_path):
    """The laptop's signins file (in the kit home, the copy folder's parent) with two Claude sign-ins."""
    personal, school = tmp_path / "claude-personal", tmp_path / "claude-school"
    for folder in (personal, school):
        folder.mkdir()
    signins.add(world.laptop.parent, "claude", "personal", str(personal))
    signins.add(world.laptop.parent, "claude", "school", str(school))
    return personal, school


def test_a_session_started_in_a_signins_folder_runs_under_that_sign_in(world, ups, switch_on, tmp_path):
    personal, school = sign_ins(world, tmp_path)
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env={"CLAUDE_CONFIG_DIR": str(school)})
    assert code == 0, err
    assert rows(world, SIGNIN_ROWS) == [{"agent": agent_id(world), "tool": "claude", "label": "school"}]
    again, code, err = hook(world, "UserPromptSubmit", "tell", extra={"prompt": "go"}, env={"CLAUDE_CONFIG_DIR": str(school)})
    assert code == 0 and len(rows(world, SIGNIN_ROWS)) == 1


def test_a_session_in_no_listed_folder_records_no_sign_in_and_says_nothing(world, ups, switch_on, tmp_path):
    sign_ins(world, tmp_path)
    other = tmp_path / "claude-other"
    other.mkdir()
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env={"CLAUDE_CONFIG_DIR": str(other)})
    assert code == 0 and err == ""
    assert rows(world, SIGNIN_ROWS) == [] and rows(world, "MATCH (s:SignIn) RETURN s.id AS id") == []
    assert "an app saves everything you copy" in context(out)   # the opening is what it always was


def test_a_broken_signins_file_never_stops_the_hook(world, ups, switch_on, tmp_path):
    (world.laptop.parent / signins.FILE_NAME).write_text("this is not json")
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"})
    assert code == 0 and err == "" and "an app saves everything you copy" in context(out)
    assert rows(world, SIGNIN_ROWS) == []


def test_with_the_switch_off_no_sign_in_is_recorded(work_list_off, world, ups, tmp_path):
    personal, school = sign_ins(world, tmp_path)
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env={"CLAUDE_CONFIG_DIR": str(school)})
    assert code == 0
    assert rows(world, "MATCH (s:SignIn) RETURN s.id AS id") == [] and rows(world, SIGNIN_ROWS) == []
