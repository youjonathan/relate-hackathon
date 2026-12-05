"""`start` offers the Codex hooks when it finds Codex in the project (docs/start.md).

Unit tests of the functions where that is enough; two runs of the real `start` script under a
pseudo-terminal (test_start.py's way) for the whole command. `HOME` is a temporary folder and
`RELATE_NO_BROWSER=1` in every run."""

import json
import subprocess
from pathlib import Path

import pytest

from gatekeeper import hooks, passkeys, start
from test_start import PASSPHRASE, SAY_BACK, World

NO_BROWSER = {"RELATE_NO_BROWSER": "1"}
CODEX = Path(".codex") / "hooks.json"
CLAUDE = Path(".claude") / "settings.local.json"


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
    (home.copy / "copy.toml").write_text('name = "maya-laptop"\n')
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
    return {str(p): p.read_bytes() for f in folders for p in (f / CODEX, f / CLAUDE)}


# ---- codex_found ----------------------------------------------------------------------------

def test_codex_found_by_a_codex_folder_in_a_second_working_folder(tmp_path):
    project, second = git_project(tmp_path)
    assert start.codex_found(project) is None
    (second / ".codex").mkdir()
    why = start.codex_found(project)
    assert why and ".codex folder" in why and str(second) in why


def test_codex_found_when_our_hooks_are_already_installed(tmp_path):
    project, _second = git_project(tmp_path)
    start.install_hooks(project, fake_copy(tmp_path).copy, "maya", "tell", codex=True)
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
    start.hooks_step(project, home, {"codex_hooks": "no"}, "maya", "tell")


# ---- the question and what it installs ------------------------------------------------------------

def test_the_question_is_asked_once_and_yes_installs_both_files_in_every_working_folder(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, ["yes"])
    rows = start.hooks_step(project, home, state, "maya", "tell")
    assert asked == [f"Codex was found in this project (a .codex folder in {second}). Install the hooks for "
                     "Codex too, so Codex helpers hear a signed change at their next step? (yes/no) "]
    assert state["codex_hooks"] == "yes" and json.loads(home.state.read_text())["codex_hooks"] == "yes"
    for f in (project, second):
        assert (f / CLAUDE).exists() and (f / CODEX).exists()
    assert all(r["installed"] and r["codex"]["installed"] for r in rows)
    assert capsys.readouterr().out.count(hooks.CODEX_APPROVE) == 1
    # a second run asks nothing, changes nothing and does not say the approval step again
    before = snapshot(project, second)
    start.hooks_step(project, home, dict(state), "maya", "tell")
    assert len(asked) == 1 and capsys.readouterr().out == "" and snapshot(project, second) == before


def test_no_installs_claude_codes_only_and_is_kept(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, ["no"])
    start.hooks_step(project, home, state, "maya", "tell")
    assert state["codex_hooks"] == "no"
    for f in (project, second):
        assert (f / CLAUDE).exists() and not (f / CODEX).exists()
    assert hooks.CODEX_APPROVE not in capsys.readouterr().out
    start.hooks_step(project, home, dict(state), "maya", "tell")
    assert len(asked) == 1


def test_nothing_found_asks_nothing(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home, state = fake_copy(tmp_path), {}
    asked = terminal(monkeypatch, [])
    start.hooks_step(project, home, state, "maya", "tell")
    assert asked == [] and "codex_hooks" not in state


def test_no_terminal_asks_nothing_keeps_nothing_and_prints_the_command(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    (second / ".codex").mkdir()
    home, state = fake_copy(tmp_path), {}
    monkeypatch.setattr(start, "ask", lambda prompt: pytest.fail("asked without a terminal"))
    start.hooks_step(project, home, state, "maya", "tell")
    out = capsys.readouterr().out
    assert "codex_hooks" not in state and not home.state.exists()
    assert "Not asked (no terminal)" in out and "gatekeeper.hooks install" in out and "--codex" in out
    assert str(project) in out and str(home.copy) in out and "--person maya" in out and "--mode tell" in out
    assert not (project / CODEX).exists() and (project / CLAUDE).exists()


def test_a_yes_from_an_earlier_run_installs_without_asking_and_a_changed_mode_reinstalls(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    asked = terminal(monkeypatch, [])
    start.hooks_step(project, home, {"codex_hooks": "yes"}, "maya", "tell")
    start.hooks_step(project, home, {"codex_hooks": "yes"}, "maya", "record")
    assert asked == []
    assert all(r["codex"]["mode"] == "record" and r["mode"] == "record" for r in rows_of(project))


def test_hooks_in_place_wants_the_codex_entries_to_match_only_when_asked(tmp_path):
    project, second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "maya", "tell")
    assert start.hooks_in_place(rows_of(project), home.copy, "maya", "tell")
    assert not start.hooks_in_place(rows_of(project), home.copy, "maya", "tell", codex=True)
    start.install_hooks(project, home.copy, "maya", "tell", codex=True)
    rows = rows_of(project)
    assert start.hooks_in_place(rows, home.copy, "maya", "tell", codex=True)
    assert not start.hooks_in_place(rows, home.copy, "bo", "tell", codex=True)
    assert not start.hooks_in_place(rows, home.copy, "maya", "stop", codex=True)
    hooks.install_codex_one(second, home.copy.resolve(), "maya", "record")   # one folder's Codex entries differ
    assert not start.hooks_in_place(rows_of(project), home.copy, "maya", "tell", codex=True)


def test_join_calls_work_unchanged(tmp_path):
    """`join.py` calls `hooks_in_place(rows, copy, person, mode)` and `install_hooks(project, copy, person, mode)`."""
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    assert not start.hooks_in_place(rows_of(project), home.copy, "maya", "tell")
    start.install_hooks(project, home.copy, "maya", "tell")
    assert start.hooks_in_place(rows_of(project), home.copy, "maya", "tell")
    assert not any(r["codex"]["installed"] for r in rows_of(project))
    src = (Path(start.__file__).parent / "join.py").read_text()
    assert "start.hooks_in_place(rows, home.copy, person, mode)" in src
    assert "start.install_hooks(project, home.copy, person, mode)" in src


def test_a_tracked_codex_file_is_warned_about_and_the_routine_lines_are_not_printed(tmp_path, capsys):
    project, second = git_project(tmp_path)
    (project / ".codex").mkdir()
    (project / CODEX).write_text("{}\n")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", "add", "-f", str(CODEX)], cwd=project, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-q", "-m", "codex"], cwd=project, check=True)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "maya", "tell", codex=True)
    out = capsys.readouterr().out
    assert f"{project}: .codex/hooks.json is tracked by git here, so our entries will show in `git status` there" in out
    assert "hooks installed" not in out and "installed in" not in out and hooks.CODEX_APPROVE not in out
    start.install_hooks(second, home.copy, "maya", "tell")   # nothing tracked: nothing printed
    assert capsys.readouterr().out == ""


# ---- the closing words -----------------------------------------------------------------------

def test_the_closing_words_count_the_codex_folders_only_when_installed(tmp_path):
    project, _second = git_project(tmp_path)
    home = fake_copy(tmp_path)
    start.install_hooks(project, home.copy, "maya", "tell", codex=True)
    state = {"person": "maya", "port": 1, "project": str(project), "mode": "tell"}
    assert "Codex hooks" not in "\n".join(start.closing_words(home, state, 1, 2, rows_of(project)))
    said = "\n".join(start.closing_words(home, {**state, "codex_hooks": "yes"}, 1, 2, rows_of(project)))
    assert "Codex hooks:     2 of 2 working folders" in said and "/hooks" in said


# ---- the AGENTS.md offer ---------------------------------------------------------------------

def test_the_agents_offer_adds_the_sentence_as_its_own_paragraph_and_claude_md_is_unchanged(tmp_path, monkeypatch):
    agents, claude = tmp_path / "AGENTS.md", tmp_path / "CLAUDE.md"
    agents.write_bytes(b"# Agents\n\nNotes.\n")
    claude.write_bytes(b"# Claude\n")
    terminal(monkeypatch, ["yes"])
    state = {}
    assert start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    assert agents.read_bytes() == b"# Agents\n\nNotes.\n\n" + SAY_BACK.encode() + b"\n"
    assert state == {"say_back_sentence_agents": "added"} and claude.read_bytes() == b"# Claude\n"
    assert not start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    terminal(monkeypatch, ["yes"])   # the CLAUDE.md offer, with its own key, asks and adds as before
    assert start.offer_say_back_sentence(tmp_path, state)
    assert claude.read_bytes() == b"# Claude\n\n" + SAY_BACK.encode() + b"\n"
    assert state == {"say_back_sentence_agents": "added", "say_back_sentence": "added"}


def test_the_agents_offer_names_the_file_and_no_makes_nothing(tmp_path, monkeypatch):
    asked = terminal(monkeypatch, ["no"])
    state = {}
    assert start.offer_say_back_sentence(tmp_path, state, "AGENTS.md", "say_back_sentence_agents")
    assert asked == [f"Create the file and add this sentence to {tmp_path / 'AGENTS.md'}? (yes/no) "]
    assert state == {"say_back_sentence_agents": "declined"} and not (tmp_path / "AGENTS.md").exists()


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
    assert "Codex hooks: 2 of 2 working folders" in flat and "only after the person approves them in /hooks" in flat
    for folder in (world.project, world.second):
        assert "--program codex" in (folder / CODEX).read_text()
        assert "gatekeeper.hooks run" in (folder / CLAUDE).read_text()
    assert (world.project / "AGENTS.md").read_text() == SAY_BACK + "\n\n" + start.NOTE_SENTENCE + "\n"
    state = json.loads((world.home / "start.json").read_text())
    assert state["codex_hooks"] == "yes" and state["say_back_sentence_agents"] == "added" and state["note_sentence_agents"] == "added"
    watched = [world.home / "start.json", world.project / "AGENTS.md", world.project / CODEX, world.second / CODEX,
               world.project / CLAUDE, world.second / CLAUDE]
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
    for folder in (world.project, world.second):
        assert not (folder / CODEX).exists()
        assert "gatekeeper.hooks run" in (folder / CLAUDE).read_text()
    assert json.loads((world.home / "start.json").read_text())["codex_hooks"] == "no"
    code, again = world.run(env_extra=NO_BROWSER).finish(timeout=90)
    assert code == 0 and "Codex was found" not in again, again
