"""The All-Nighter's runner and the shared work list (switch `work_list`, docs/work-list.md): a helper the run stopped at the cap or
whose process died gives its part back with a state note on its branch, the part is open again, and another helper, started
under another sign-in, carries it on from that branch. One laptop, a real `up`, the stand-in `claude` (this file's wrapper dies,
holds, or commits a note, on the environment's say); no model, no Keychain read, no real Claude Code, Codex or OpenCode.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""
import json
import os
import subprocess
import sys

import pytest

from gatekeeper import giveback, handout, signins
from gatekeeper.overnight import layout, runner as runner_mod
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_handout_records import world  # noqa: F401  (the `world` fixture: slips that allow handouts, give-backs and sign-ins)
from test_overnight_run import NO_SUCH_SERVICE, kitchen, never_the_real_keychain  # noqa: F401  (the `kitchen` fixture)
from test_overnight_takes_next import argv, handouts, leaves

# what the stand-in does before the usual wrapper: dies on its first start (STANDIN_DIE_ONCE names a flag file), commits a state
# note of its own (STANDIN_NOTE_PART), and says where it runs (STANDIN_ENVLOG: folder, sign-in folder, whether a note is there)
PREFIX = '''import os, subprocess, sys
part = os.environ.get("STANDIN_NOTE_PART", "")
note = os.path.join(".all-nighter", "given-back", part + ".md")
log = os.environ.get("STANDIN_ENVLOG")
if log:
    with open(log, "a") as handle:
        handle.write(os.getcwd() + "|" + os.environ.get("CLAUDE_CONFIG_DIR", "") + "|" + str(bool(part) and os.path.exists(note)) + "\\n")
if part and os.environ.get("STANDIN_WRITE_NOTE"):
    os.makedirs(os.path.dirname(note), exist_ok=True)
    with open(note, "w") as handle:
        handle.write("Finished: the first half. Left: the second half. Where: the branch.\\n")
    for args in (["add", "--", note], ["-c", "user.name=Standin", "-c", "user.email=standin@example.com", "-c", "core.hooksPath=/dev/null",
                                       "commit", "-q", "-m", "state note"]):
        subprocess.run(["git", *args], check=True)
flag = os.environ.get("STANDIN_DIE_ONCE")
if flag and not os.path.exists(flag):
    open(flag, "w").write("x")
    sys.exit(3)
args = sys.argv[1:]
prompt = args[args.index("-p") + 1] if "-p" in args else ""
if os.environ.get("STANDIN_DIE_ALWAYS") and ("plan is: " + os.environ["STANDIN_DIE_ALWAYS"]) in prompt:
    sys.exit(3)
'''


@pytest.fixture
def work_on(monkeypatch):
    """`overnight`, `runner_next` and `work_list` on here and in every program a test starts (a test asks for it before `kitchen`)."""
    for env in (ENV, os.environ):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["overnight", "runner_next", "work_list"]))


@pytest.fixture
def next_only(monkeypatch):
    """The same with `work_list` left off."""
    for env in (ENV, os.environ):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["overnight", "runner_next"]))


def with_prefix(kitchen):
    """The kitchen's stand-in command, run after `PREFIX`."""
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    wrap.write_text(PREFIX + wrap.read_text())


def one_helper_env(kitchen, **extra):
    return {"STANDIN_ENVLOG": str(kitchen.world.tmp / "envlog.txt"), **extra}


def givebacks(root):
    data = PageData(root)
    try:
        return giveback.every(data)
    finally:
        data.close()


def note_on(kitchen, branch, part):
    done = subprocess.run(["git", "-C", str(kitchen.repo), "show", f"{branch}:{giveback.note_path(part)}"],
                          capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


# ---- the run stopped at the cap ---------------------------------------------------------------------------------

def test_a_helper_the_cap_stopped_gives_its_part_back_with_the_programs_note_on_its_branch(work_on, kitchen):
    with_prefix(kitchen)
    part = leaves(kitchen.world.laptop)[0]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert kitchen.data()["stop_reason"] == "cap"
    [record] = kitchen.records()
    assert record["part"]["id"] == part and record["end_reason"] == "cap" and not record["merge"]
    [back] = givebacks(kitchen.world.laptop)
    assert (back["part"], back["reason"], back["by"], back["branch"], back["note"]) == (
        part, "cap", "program", record["branch"], giveback.note_path(part))
    assert back["agent"] == "agent-laptop-talkbox"   # the program's own: no helper wrote it
    assert back["returns"] and back["returns"] not in {h["handout"] for h in handouts(kitchen.world.laptop).values()}   # the Handout is no longer in force
    assert back["commit"] == subprocess.run(["git", "-C", str(kitchen.repo), "rev-parse", record["branch"]],
                                            capture_output=True, text=True).stdout.strip()
    assert record["gave_back"] == {"id": back["id"], "reason": "cap", "by": "program", "note": giveback.note_path(part)}
    text = note_on(kitchen, record["branch"], part)
    assert text and giveback.REASON_WHY["cap"] in text and record["branch"] in text and "none ran" in text
    summary = kitchen.run().summary_txt.read_text()
    assert f"Helper 1 gave {record['part']['title']} back ({giveback.REASON_WHY['cap']}); its state note is {giveback.note_path(part)} on {record['branch']}." in summary


def test_a_note_the_helper_committed_itself_is_recorded_as_the_helpers_and_the_program_writes_none(work_on, kitchen):
    with_prefix(kitchen)
    part = leaves(kitchen.world.laptop)[0]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300", STANDIN_NOTE_PART=part, STANDIN_WRITE_NOTE="1"))
    assert done.returncode == 0, done.stdout + done.stderr
    [record] = kitchen.records()
    [back] = givebacks(kitchen.world.laptop)
    assert back["by"] == "helper" and back["reason"] == "cap" and back["part"] == part
    assert "Finished: the first half." in note_on(kitchen, record["branch"], part)   # its own words, not the program's
    assert record["gave_back"]["by"] == "helper"


def test_with_the_switch_off_the_cap_gives_nothing_back_and_the_part_is_skipped_as_before(work_list_off, next_only, kitchen):
    with_prefix(kitchen)
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_REJECT="five_hour", STANDIN_HOLD="300"))
    assert done.returncode == 0, done.stdout + done.stderr
    [record] = kitchen.records()
    assert record["end_reason"] == "cap" and "gave_back" not in record and "signin" not in record
    assert givebacks(kitchen.world.laptop) == []
    assert note_on(kitchen, record["branch"], record["part"]["id"]) is None
    assert giveback.REASON_WHY["cap"] not in kitchen.run().summary_txt.read_text()


# ---- a process that died ----------------------------------------------------------------------------------------

def test_a_helper_that_died_gives_its_part_back_and_the_part_is_started_again_and_merges(work_on, kitchen):
    with_prefix(kitchen)
    part = leaves(kitchen.world.laptop)[0]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_DIE_ONCE=str(kitchen.world.tmp / "died-once")))
    assert done.returncode == 0, done.stdout + done.stderr
    records = [r for r in kitchen.records() if r["part"]["id"] == part]
    assert [r["end_reason"] for r in records] == ["error", "finished"]
    assert records[0]["gave_back"]["reason"] == "ended" and records[0]["gave_back"]["by"] == "program"
    assert records[1]["merge"] and "gave_back" not in records[1]
    [back] = givebacks(kitchen.world.laptop)
    assert back["reason"] == "ended" and back["part"] == part
    assert kitchen.data()["stop_reason"] == "no-parts"   # every part was done in the end, the given-back one too


def test_a_part_given_back_twice_in_one_run_is_not_started_a_third_time_that_night(work_on, kitchen):
    with_prefix(kitchen)
    part = leaves(kitchen.world.laptop)[0]
    title = {p["id"]: p["title"] for p in runner_mod.plan.read_plan(kitchen.world.laptop)["parts"]}[part]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(kitchen, STANDIN_DIE_ALWAYS=title))
    assert done.returncode == 0, done.stdout + done.stderr
    mine = [r for r in kitchen.records() if r["part"]["id"] == part]
    assert [r["end_reason"] for r in mine] == ["error"] * runner_mod.MAX_GIVE_BACKS   # two helpers, each gave it back: no third starts on it
    assert all(r["gave_back"]["reason"] == "ended" for r in mine)
    assert len([g for g in givebacks(kitchen.world.laptop) if g["part"] == part]) == runner_mod.MAX_GIVE_BACKS   # each one is in the plan
    others = [r for r in kitchen.records() if r["part"]["id"] != part]
    assert others and all(r["end_reason"] == "finished" for r in others)   # the night went on with the other parts


# ---- another sign-in carries the part on ------------------------------------------------------------------------

def test_the_part_goes_to_a_sign_in_and_starts_from_the_branch_it_was_given_back_on(work_on, kitchen, tmp_path):
    with_prefix(kitchen)
    personal, school = tmp_path / "claude-personal", tmp_path / "claude-school"
    for folder in (personal, school):
        folder.mkdir()
    signins.add(kitchen.home, "claude", "personal", str(personal))
    signins.add(kitchen.home, "claude", "school", str(school))
    part = leaves(kitchen.world.laptop)[0]
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=one_helper_env(
        kitchen, STANDIN_DIE_ONCE=str(kitchen.world.tmp / "died-once"), STANDIN_NOTE_PART=part))
    assert done.returncode == 0, done.stdout + done.stderr
    records = [r for r in kitchen.records() if r["part"]["id"] == part]
    assert [r["end_reason"] for r in records] == ["error", "finished"]
    first, second = records
    [back] = givebacks(kitchen.world.laptop)
    assert first["gave_back"]["id"] == back["id"] and back["carried_by"]   # a Handout carries it on
    assert second["carried_from"] == {"giveback": back["id"], "branch": first["branch"], "tip": back["commit"]}
    assert second["start_commit"] == kitchen.data()["base_commit"]   # the safety checks start at the run's own commit, so they read the old branch's commits too
    assert second["start_commit"] != second["carried_from"]["tip"]
    assert second["signin"]["label"] in ("personal", "school") and second["signin"]["id"].startswith("signin-laptop-")
    assert "folder" not in json.dumps(second["signin"]) and str(tmp_path) not in json.dumps(second["signin"])
    lines = {ln.split("|")[0]: ln.split("|") for ln in (kitchen.world.tmp / "envlog.txt").read_text().splitlines()}
    assert lines[first["worktree"]][1] in (str(personal), str(school))   # both ran under a sign-in's folder
    assert lines[second["worktree"]][1] in (str(personal), str(school))
    assert lines[first["worktree"]][2] == "False"   # a first start has no note
    assert lines[second["worktree"]][2] == "True"   # the carried one had the note as a file in its working folder from its first moment
    assert second["merge"] and second["merge"]["tests_passed"]


# ---- the pieces of the Night ------------------------------------------------------------------------------------

def finished_night(kitchen):
    """A Night over a run that has ended (one part, no work list), to call its pieces on."""
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1))
    assert done.returncode == 0, done.stdout + done.stderr
    return runner_mod.Night(kitchen.run())


def branch_with(kitchen, name, path, text="x\n"):
    """A branch of the project off its current commit that adds `path`; the project is left on the branch it was on."""
    repo = str(kitchen.repo)

    def git(*a):
        return subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *a],
                              capture_output=True, text=True, check=True).stdout.strip()
    here = git("rev-parse", "--abbrev-ref", "HEAD")
    git("checkout", "-q", "-b", name)
    target = kitchen.repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    git("add", "-f", "--", path)
    git("commit", "-q", "-m", "work")
    tip = git("rev-parse", "HEAD")
    git("checkout", "-q", here)
    return tip


def test_a_branch_that_changes_the_hooks_files_is_not_used_to_carry_a_part_on(work_on, kitchen):
    night = finished_night(kitchen)
    night.settings["takes_next"] = True
    ok = branch_with(kitchen, "carry-ok", giveback.note_path("choice-laptop-history"))
    bad = branch_with(kitchen, "carry-bad", ".claude/settings.json", "{}\n")
    good = night.carried_from({"carries": {"id": "giveback-laptop-1", "branch": "carry-ok"}})
    assert good == {"giveback": "giveback-laptop-1", "branch": "carry-ok", "tip": ok}
    assert night.carried_from({"carries": {"id": "giveback-laptop-2", "branch": "carry-bad"}}) is None
    assert any("carry-bad was not used to carry the part on" in n for n in night.data["notes"])
    assert night.carried_from({"carries": {"id": "giveback-laptop-3", "branch": "no-such-branch"}}) is None   # not on this laptop
    assert night.carried_from({"carries": {"id": "x", "branch": "--upload-pack=evil"}}) is None
    assert night.carried_from({"carries": {"id": "x", "branch": "a..b"}}) is None
    assert night.carried_from({}) is None and night.carried_from(None) is None
    assert bad != ok


def test_a_sign_in_of_a_tool_that_does_not_start_tonight_is_one_line_and_no_sign_in(work_on, kitchen):
    night = finished_night(kitchen)
    night.settings["takes_next"] = True
    entry = {"id": "signin-laptop-0123456789abcdef", "tool": "claude", "label": "school", "folder": "/x", "helpers": 1}
    assert night.signin_for({"signin": entry}) == entry
    night.claude_limit = True   # no Claude helper starts tonight
    assert night.signin_for({"signin": entry}) is None
    assert night.signin_for({"signin": {**entry, "tool": "opencode"}}) is None
    assert night.signin_for({"signin": {**entry, "folder": ""}}) is None
    assert night.signin_for({}) is None and night.signin_for(None) is None
    said = [n for n in night.data["notes"] if "school" in n]
    assert len(said) == 2 and "starts on the usual program" in said[0]
    night.claude_limit = True
    assert night.signin_for({"signin": entry}) is None and [n for n in night.data["notes"] if "school" in n] == said   # each line once


def test_with_the_switch_off_the_pieces_do_nothing(work_list_off, next_only, kitchen):
    night = finished_night(kitchen)
    night.settings["takes_next"] = True
    entry = {"id": "signin-laptop-0123456789abcdef", "tool": "claude", "label": "school", "folder": "/x", "helpers": 1}
    assert night.signin_for({"signin": entry}) is None
    assert night.carried_from({"carries": {"id": "g", "branch": "main"}}) is None
    record = {"n": 1, "part": {"id": "choice-laptop-x", "title": "X"}, "branch": "b", "worktree": "/nowhere"}
    assert night.give_back_part(record, "cap") == "cap" and "gave_back" not in record
    assert night.give_back_part(dict(record), "finished") == "finished"


# ---- a sign-in is its own account, and its folder is the model's to leave alone -------------------------------------

REAL_CMD = "claude"   # not a stand-in, so the stored token is looked for


def test_a_helper_under_a_claude_sign_in_gets_its_folder_and_not_the_stored_token(monkeypatch, tmp_path):
    from gatekeeper.overnight import claude, safety
    monkeypatch.setattr(safety, "stored_token", lambda: "stored-token-value")
    environ = {"PATH": os.environ.get("PATH", ""), "CLAUDE_CODE_OAUTH_TOKEN": "an-inherited-token"}
    plain = claude.helper_env(environ, REAL_CMD)
    assert plain["CLAUDE_CODE_OAUTH_TOKEN"] == "stored-token-value"   # the usual helper: the stored token
    entry = {"tool": "claude", "label": "school", "folder": str(tmp_path / "claude-school"), "helpers": 1}
    under = claude.helper_env({**environ, "CLAUDE_CONFIG_DIR": "/somewhere/else"}, REAL_CMD, entry)
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in under and "stored-token-value" not in json.dumps(under) and "an-inherited-token" not in json.dumps(under)
    assert under["CLAUDE_CONFIG_DIR"] == entry["folder"] and under["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"
    monkeypatch.setattr(safety, "stored_token", lambda: None)   # no stored token: a sign-in's helper needs none
    assert claude.helper_env(environ, REAL_CMD, entry)["CLAUDE_CONFIG_DIR"] == entry["folder"]


def test_every_sign_ins_folder_is_kept_from_the_model_and_the_test_command(tmp_path):
    from gatekeeper.overnight import claude, safety
    home = tmp_path / "kit"
    copy = home / "copy"
    (copy / "keys").mkdir(parents=True)
    personal, school = tmp_path / "claude-personal", tmp_path / "claude-school"
    for folder in (personal, school):
        folder.mkdir()
    signins.add(home, "claude", "personal", str(personal))
    signins.add(home, "claude", "school", str(school), 2)
    found = safety.key_folders(copy)
    assert personal in found and school in found and copy / "keys" in found
    assert safety.key_folders(copy, home) == found
    settings = claude.sandbox_settings(None, tmp_path / "tree", None, found)
    for folder in (personal, school):   # the shell's sandbox and the three file tools
        assert str(folder) in settings["sandbox"]["filesystem"]["denyRead"]
        for tool in ("Read", "Grep", "Glob"):
            assert f"{tool}(/{folder})" in settings["permissions"]["deny"] and f"{tool}(/{folder}/**)" in settings["permissions"]["deny"]
    profile = safety.sandbox_profile(tmp_path / "tree", home=tmp_path / "h", temp=tmp_path / "t", copy=copy)
    for folder in (personal, school):   # the merge's test command
        assert f'(deny file-read* (subpath {json.dumps(str(folder))}))' in profile
    (home / signins.FILE_NAME).write_text("not json")   # a broken file names no folder; it is not a crash
    assert safety.key_folders(copy) == [copy / "keys", safety.config_folder()]


def test_a_percent_cap_is_refused_when_the_laptop_has_claude_sign_ins(work_on, kitchen, tmp_path):
    folder = tmp_path / "claude-school"
    folder.mkdir()
    cap = lambda *a: [("80%" if x == "6h" else x) for x in a]   # noqa: E731
    args = cap(*argv(kitchen, "--foreground", helpers=1))
    plain = kitchen.cli(*args)   # no sign-ins: the percent cap is judged as ever (the stand-in gives no weekly reading)
    assert runner_mod.PERCENT_WITH_SIGNINS not in plain.stderr + plain.stdout
    signins.add(kitchen.home, "claude", "school", str(folder))
    done = kitchen.cli(*args)
    assert done.returncode == 1 and done.stderr.strip() == "error: " + runner_mod.PERCENT_WITH_SIGNINS and kitchen.runs() == []
    assert str(kitchen.home) not in done.stderr
    hours = kitchen.cli(*argv(kitchen, "--foreground", helpers=1))   # helper-hours are as ever
    assert hours.returncode == 0, hours.stdout + hours.stderr


def test_with_the_switch_off_a_percent_cap_ignores_the_sign_ins(work_list_off, next_only, kitchen, tmp_path):
    folder = tmp_path / "claude-school"
    folder.mkdir()
    signins.add(kitchen.home, "claude", "school", str(folder))
    done = kitchen.cli(*[("80%" if x == "6h" else x) for x in argv(kitchen, "--foreground", helpers=1)])
    assert runner_mod.PERCENT_WITH_SIGNINS not in done.stderr + done.stdout


def test_a_broken_signins_file_names_the_file_and_not_the_folder_in_the_runs_notes(work_on, kitchen):
    kitchen.home.mkdir(parents=True, exist_ok=True)
    (kitchen.home / signins.FILE_NAME).write_text("not json")
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1))
    assert done.returncode == 0, done.stdout + done.stderr
    notes = kitchen.data()["notes"]
    assert any(signins.FILE_NAME in n for n in notes)
    text = json.dumps(notes) + kitchen.run().summary_txt.read_text()
    assert str(kitchen.home) not in text
