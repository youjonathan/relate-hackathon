"""`start` offers the Codex hooks when it finds Codex in the project (docs/start.md).

Unit tests of the functions where that is enough; two runs of the real `start` script under a
pseudo-terminal (test_start.py's way) for the whole command. `HOME` is a temporary folder and
`RELATE_NO_BROWSER=1` in every run."""

import json
import subprocess
from pathlib import Path

import pytest

from gatekeeper import hooks, launcher, launcher_win, passkeys, start
from test_start import PAIR, PASSPHRASE, SAY_BACK, World

NO_BROWSER = {"RELATE_NO_BROWSER": "1"}
CODEX = hooks.CODEX_SETTINGS   # the shared files, in the main working folder only
CLAUDE = hooks.SHARED_SETTINGS
LAUNCHER = hooks.LAUNCHER_PATH
ATTRIBUTES = launcher_win.ATTRIBUTES   # written on every system


@pytest.fixture
def world():
    w = World()
    try:
        yield w
    finally:
        w.cleanup()


class Tty:
    """A terminal that shows what is written to it on the real (captured) output."""
    def __init__(self, out=None): self.out = out
    def isatty(self): return True
    def write(self, x): return self.out.write(x) if self.out else len(x)
    def flush(self): self.out and self.out.flush()


def git_project(tmp_path):
    project, second = tmp_path / "project", tmp_path / "second"
    project.mkdir()
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=project,
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (project / "a.txt").write_text("a\n")
    git("add", "a.txt")
    git("commit", "-q", "-m", "first")
    git("worktree", "add", "-q", str(second), "-b", "second")
    return project.resolve(), second.resolve()


def fake_copy(tmp_path):
    home = start.Home(tmp_path / "kit")
    home.copy.mkdir(parents=True)
    (home.copy / "copy.toml").write_text('name = "jonathan-laptop"\n')
    return home


def terminal(monkeypatch, answers):
    asked = []
    monkeypatch.setattr(start, "ask", lambda prompt: (asked.append(prompt), answers.pop(0))[1])
    monkeypatch.setattr(start.sys, "stdin", Tty())
    monkeypatch.setattr(start.sys, "stdout", Tty(start.sys.stdout))
    return asked


@pytest.fixture(autouse=True)
def no_real_processes(monkeypatch):
    monkeypatch.setattr(start, "processes_in", lambda folders: [])


def rows_of(project):
    return start.hook_rows(project)


def snapshot(*folders):
    kit = hooks.common_dir(folders[0]) / launcher.KIT_NAME
    return {str(p): p.read_bytes() for f in folders[:1] for p in (f / CODEX, f / CLAUDE, f / LAUNCHER, kit)}


# ---- codex_found ----------------------------------------------------------------------------

def test_codex_found_by_a_codex_folder_in_a_second_working_folder(tmp_path):
    project, second = git_project(tmp_path)
    assert start.codex_found(project) is None
    (second / ".codex").mkdir()
    why = start.codex_found(project)
    assert why and ".codex folder" in why and str(second) in why


def test_codex_found_when_our_hooks_are_already_installed(tmp_path):
    project, _second = git_project(tmp_path)
    start.install_hooks(project, fake_copy(tmp_path).copy, "jonathan", "tell", codex=True)
    assert "Codex hooks are already installed" in start.codex_found(project)


def test_codex_found_by_a_codex_process_and_not_by_another_program(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    monkeypatch.setattr(start.shutil, "which", lambda name: "/usr/bin/codex")
    monkeypatch.setattr(start, "processes_in", lambda folders: [(99001, "node", "node /usr/lib/bin/codex --x")])
    assert "Codex process" in start.codex_found(project)
    monkeypatch.setattr(start, "processes_in", lambda folders: [(99002, "claude", "claude -p hi")])
    assert start.codex_found(project) is None
    monkeypatch.setattr(start, "processes_in", lambda folders: None)
    assert start.codex_found(project) is None


def test_no_codex_program_on_the_path_means_no_process_scan_and_a_kept_answer_means_no_search(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    scans = []
    monkeypatch.setattr(start, "processes_in", lambda folders: scans.append(folders) or [(9, "codex", "codex")])
    monkeypatch.setattr(start.shutil, "which", lambda name: None)
    assert start.codex_found(project) is None and scans == []
    monkeypatch.setattr(start.shutil, "which", lambda name: "/usr/bin/codex")
    monkeypatch.setattr(start, "codex_found", lambda p: pytest.fail("searched although an answer was kept"))
    start.hooks_step(project, home, {"codex_hooks": "no"}, "jonathan", "tell")


# ---- the question and what it installs ------------------------------------------------------------

def test_the_question_is_asked_once_and_yes_installs_both_files_in_every_working_folder(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, ["yes"])
    rows = start.hooks_step(project, home, state, "jonathan", "tell")
    assert asked == [f"Codex was found in this project (a .codex folder in {second}). Install the hooks for "
                     "Codex too, so Codex helpers hear a signed change at their next step? (yes/no) "]
    assert state["codex_hooks"] == "yes" and json.loads(home.state.read_text())["codex_hooks"] == "yes"
    assert (project / CLAUDE).exists() and (project / CODEX).exists() and (project / LAUNCHER).exists()
    assert not (second / CLAUDE).exists() and not (second / CODEX).exists()   # no commit yet: the second folder has none
    assert [r["installed"] and r["codex"]["installed"] for r in rows] == [True, False]
    out = capsys.readouterr().out
    assert out.count(hooks.CODEX_APPROVE) == 1 and f"{LAUNCHER}, {CLAUDE}, {CODEX}, {ATTRIBUTES}." in out
    # a second run asks nothing, changes nothing and does not say the approval step again
    before = snapshot(project, second)
    start.hooks_step(project, home, dict(state), "jonathan", "tell")
    assert len(asked) == 1 and capsys.readouterr().out == "" and snapshot(project, second) == before


def test_no_installs_claude_codes_only_and_is_kept(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, ["no"])
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert state["codex_hooks"] == "no"
    assert (project / CLAUDE).exists() and not (project / CODEX).exists()
    assert hooks.CODEX_APPROVE not in capsys.readouterr().out
    start.hooks_step(project, home, dict(state), "jonathan", "tell")
    assert len(asked) == 1


def test_nothing_found_asks_nothing(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, [])
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert asked == [] and "codex_hooks" not in state


def test_no_terminal_asks_nothing_keeps_nothing_and_prints_the_command(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    monkeypatch.setattr(start, "ask", lambda prompt: pytest.fail("asked without a terminal"))
    start.hooks_step(project, home, state, "jonathan", "tell")
    out = capsys.readouterr().out
    assert "codex_hooks" not in state and not home.state.exists()
    assert "Not asked (no terminal)" in out and "gatekeeper.hooks install" in out and "--codex" in out
    assert str(project) in out and str(home.copy) in out and "--person jonathan" in out and "--mode tell" in out
    assert not (project / CODEX).exists() and (project / CLAUDE).exists()
    assert "--shared" in out


def test_a_yes_from_an_earlier_run_installs_without_asking_and_a_changed_mode_reinstalls(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    asked = terminal(monkeypatch, [])
    start.hooks_step(project, home, {"codex_hooks": "yes"}, "jonathan", "tell")
    start.hooks_step(project, home, {"codex_hooks": "yes"}, "jonathan", "record")
    assert asked == []
    assert hooks.read_kit(project)["RELATE_MODE"] == "record" and all(r["codex"]["installed"] for r in rows_of(project)[:1])


def test_hooks_in_place_wants_the_codex_file_to_be_there_only_when_asked_and_the_kit_to_match(tmp_path):
    project, second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell")
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell")
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    start.install_hooks(project, home.copy, "jonathan", "tell", codex=True)
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    assert not start.hooks_in_place(project, home.copy, "bo", "tell", codex=True)
    assert not start.hooks_in_place(project, home.copy, "jonathan", "stop", codex=True)
    assert not start.hooks_in_place(project, home.copy.parent / "other", "jonathan", "tell", codex=True)
    (project / LAUNCHER).write_text("changed\n")   # a launcher that is not the code's text is not in place
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    start.install_hooks(project, home.copy, "jonathan", "tell", codex=True)
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    (project / CODEX).unlink()
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)


def test_join_calls_work_as_the_shared_install_asks(tmp_path):
    """`join.py` calls `hooks_in_place(project, copy, person, mode)` and `install_hooks(project, copy, person, mode)`."""
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell")
    changed = start.install_hooks(project, home.copy, "jonathan", "tell")
    assert changed == [LAUNCHER, CLAUDE, ATTRIBUTES]
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell")
    assert not any(r["codex"]["installed"] for r in rows_of(project))
    assert start.install_hooks(project, home.copy, "jonathan", "record") == []   # a mode change: only the kit file
    src = (Path(start.__file__).parent / "join.py").read_text()
    assert "join_hooks(project, home.copy, person, mode)" in src and "start.hooks_in_place(project, copy_root, person, mode)" in src
    assert "start.install_hooks(project, copy_root, person, mode)" in src


def test_a_tracked_shared_file_is_kept_byte_for_byte_when_ours_is_already_in_it(tmp_path, capsys):
    project, second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell", codex=True)
    capsys.readouterr()
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=project, check=True, capture_output=True)
    git("add", "-A")
    git("commit", "-q", "-m", "hooks")
    before = snapshot(project)
    assert start.install_hooks(project, home.copy, "jonathan", "tell", codex=True) == []   # nothing written, nothing to commit
    assert snapshot(project) == before and capsys.readouterr().out == ""


# ---- the closing words -----------------------------------------------------------------------

def test_the_closing_words_count_the_codex_folders_only_when_installed(tmp_path):
    project, second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell", codex=True)
    state = {"person": "jonathan", "port": 1, "project": str(project), "mode": "tell"}
    assert "Codex hooks" not in "\n".join(start.closing_words(home, state, 1, 2, rows_of(project)))
    said = "\n".join(start.closing_words(home, {**state, "codex_hooks": "yes"}, 1, 2, rows_of(project)))
    assert "Codex hooks:     1 of 2 working folders" in said and "/hooks" in said
    assert "1 of 2 working folders" in said and f"not covered yet: {second}" in said


# ---- the AGENTS.md offer ---------------------------------------------------------------------

def test_the_agents_offer_adds_the_sentence_as_its_own_paragraph_and_claude_md_is_unchanged(tmp_path, monkeypatch):
    agents, claude = tmp_path / "AGENTS.md", tmp_path / "CLAUDE.md"
    agents.write_bytes(b"# Agents\n\nNotes.\n")
    claude.write_bytes(b"# Claude\n")
    terminal(monkeypatch, ["yes"])
    state = {}
    assert start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    assert agents.read_bytes() == b"# Agents\n\nNotes.\n\n" + PAIR.encode() + b"\n"
    assert state == {"say_back_sentence_agents": "added", "decided_sentence_agents": "added"} and claude.read_bytes() == b"# Claude\n"
    assert not start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    terminal(monkeypatch, ["yes"])   # the CLAUDE.md offer, with its own key, asks and adds as before
    assert start.offer_say_back_sentence(tmp_path, state)
    assert claude.read_bytes() == b"# Claude\n\n" + PAIR.encode() + b"\n"
    assert state == {"say_back_sentence_agents": "added", "decided_sentence_agents": "added", "say_back_sentence": "added", "decided_sentence": "added"}


def test_the_agents_offer_names_the_file_and_no_makes_nothing(tmp_path, monkeypatch):
    asked = terminal(monkeypatch, ["no"])
    state = {}
    assert start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    assert asked == [f"Create the file and add these sentences to {tmp_path / 'AGENTS.md'}? (yes/no) "]
    assert state == {"say_back_sentence_agents": "declined", "decided_sentence_agents": "declined"} and not (tmp_path / "AGENTS.md").exists()


# ---- the whole command ---------------------------------------------------------------------------

def run_to_codex_question(world, passkey):
    r = world.run(env_extra=NO_BROWSER)
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    r.expect("Codex was found in this project")
    r.expect("(yes/no) ")
    return r


def test_the_whole_command_yes_installs_both_files_offers_agents_md_and_a_second_run_changes_nothing(world):
    (world.second / ".codex").mkdir()
    r = run_to_codex_question(world, passkeys.SoftwarePasskey())
    r.send("yes")
    r.expect("trust each Relate hook")
    r.expect("Create the file and add these sentences to")
    r.send("y")
    code, out = r.finish()
    assert code == 0, out
    flat = " ".join(out.split())
    assert "Codex hooks: 1 of 2 working folders" in flat and "only after the person approves them in /hooks" in flat
    assert json.dumps(hooks.SHARED_CODEX_COMMAND)[1:-1] in (world.project / CODEX).read_text()
    assert json.dumps(hooks.SHARED_CLAUDE_COMMAND)[1:-1] in (world.project / CLAUDE).read_text()
    assert not (world.second / CODEX).exists() and "not covered yet" in out
    assert (world.project / "AGENTS.md").read_text() == SAY_BACK + "\n\n" + start.NOTE_SENTENCE + "\n\n" + start.DECIDED_SENTENCE + "\n"
    state = json.loads((world.home / "start.json").read_text())
    assert state["codex_hooks"] == "yes" and state["say_back_sentence_agents"] == "added"
    assert state["note_sentence_agents"] == "added" and state["decided_sentence_agents"] == "added"
    watched = [world.home / "start.json", world.project / "AGENTS.md", world.project / CODEX, world.project / LAUNCHER,
               world.project / CLAUDE, hooks.common_dir(world.project) / launcher.KIT_NAME]
    before = {str(p): p.read_bytes() for p in watched}
    code, again = world.run(env_extra=NO_BROWSER).finish(timeout=90)   # a prompt would hang: nobody types
    assert code == 0, again
    assert "Codex was found" not in again and "Installed the hooks" not in again and "trust each" not in again
    assert {str(p): p.read_bytes() for p in watched} == before


def test_the_whole_command_no_installs_claude_codes_only_and_a_second_run_asks_nothing(world):
    (world.second / ".codex").mkdir()
    r = run_to_codex_question(world, passkeys.SoftwarePasskey())
    r.send("no")
    code, out = r.finish()
    assert code == 0, out
    assert "Codex hooks:" not in out and "AGENTS.md" not in out
    assert not (world.project / CODEX).exists() and not (world.second / CODEX).exists()
    assert json.dumps(hooks.SHARED_CLAUDE_COMMAND)[1:-1] in (world.project / CLAUDE).read_text()
    assert json.loads((world.home / "start.json").read_text())["codex_hooks"] == "no"
    code, again = world.run(env_extra=NO_BROWSER).finish(timeout=90)
    assert code == 0 and "Codex was found" not in again, again


def test_a_rerun_of_start_after_a_shared_install_and_a_commit_writes_no_per_folder_entries(tmp_path, capsys):
    project, second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    state = {"codex_hooks": "yes"}
    start.hooks_step(project, home, state, "jonathan", "tell")
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=project,
                                    check=True, capture_output=True, text=True).stdout
    git("add", "-A")
    git("commit", "-q", "-m", "hooks")
    capsys.readouterr()
    before = snapshot(project)
    start.hooks_step(project, home, dict(state), "jonathan", "tell")
    assert capsys.readouterr().out == "" and snapshot(project) == before
    assert git("status", "--porcelain").strip() == ""
    assert not (second / ".claude" / "settings.local.json").exists() and not (project / ".claude" / "settings.local.json").exists()
    assert "relate-hooks" not in (project / CODEX).read_text() and str(home.copy) not in (project / CODEX).read_text()
    assert hooks.main(["status", str(project)]) == 0
    out = capsys.readouterr().out
    assert f"{project}: covered by Claude Code: the shared files with this clone's kit file; Codex: the shared files with this clone's kit file" in out


def test_a_project_installed_before_a_moment_was_added_gets_it_on_the_next_start(tmp_path, capsys, monkeypatch):
    """`hooks_in_place` wants exactly the code's current groups for every moment, timeouts included."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")  # SessionEnd is a moment only with the `wake` switch on
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    state = {"codex_hooks": "yes"}
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    capsys.readouterr()
    start.hooks_step(project, home, state, "jonathan", "tell")   # everything current: nothing changes, nothing said
    assert capsys.readouterr().out == ""
    for rel in (CLAUDE, CODEX):   # the old event set: our SessionEnd entry is not there
        data = json.loads((project / rel).read_text())
        data["hooks"].pop("SessionEnd")
        (project / rel).write_text(json.dumps(data, indent=2) + "\n")
        assert hooks.shared_present(project, rel)   # the old check would have called this in place
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    start.hooks_step(project, home, state, "jonathan", "tell")
    out = capsys.readouterr().out
    assert "Installed the hooks" in out and "Commit these files" in out and str(CLAUDE) in out and str(CODEX) in out
    for rel in (CLAUDE, CODEX):
        group = json.loads((project / rel).read_text())["hooks"]["SessionEnd"][0]["hooks"][0]
        assert group["timeout"] == hooks.END_TIMEOUT
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
    # a changed timeout is not current either
    data = json.loads((project / CLAUDE).read_text())
    data["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"] = 30
    (project / CLAUDE).write_text(json.dumps(data, indent=2) + "\n")
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", codex=True)
