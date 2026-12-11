"""`start` and `join` install the OpenCode plugin where OpenCode is found and offer the standing sentences
where OpenCode reads them. Unit tests of the functions with a faked terminal and a faked process scan (no real
`claude`, `codex` or `opencode` is started)."""

import json
import subprocess

import pytest

from gatekeeper import hooks, join, launcher_win, passkeys, start
from gatekeeper.invitecodes import JoinHome
from test_start import PASSPHRASE, World

PLUGIN = hooks.OPENCODE_PLUGIN_PATH
CLAUDE = hooks.SHARED_SETTINGS
LAUNCHER = hooks.LAUNCHER_PATH
NO_BROWSER = {"RELATE_NO_BROWSER": "1"}


class Tty:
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


def fake_home(tmp_path, cls=start.Home):
    home = cls(tmp_path / "kit")
    home.copy.mkdir(parents=True)
    (home.copy / "copy.toml").write_text('name = "jonathan-laptop"\n')
    return home


def terminal(monkeypatch, answers):
    asked = []
    monkeypatch.setattr(start, "ask", lambda prompt: (asked.append(prompt), answers.pop(0))[1])
    monkeypatch.setattr(start.sys, "stdin", Tty())
    monkeypatch.setattr(start.sys, "stdout", Tty(start.sys.stdout))
    monkeypatch.setattr(join, "ask", start.ask)
    monkeypatch.setattr(join.sys, "stdin", Tty())
    monkeypatch.setattr(join.sys, "stdout", Tty(join.sys.stdout))
    return asked


def no_terminal(monkeypatch):
    monkeypatch.setattr(start, "ask", lambda prompt: pytest.fail("asked without a terminal"))


@pytest.fixture
def world():
    w = World()
    try:
        yield w
    finally:
        w.cleanup()


@pytest.fixture(autouse=True)
def no_real_processes(monkeypatch):
    monkeypatch.setattr(start, "processes_in", lambda folders: [])
    monkeypatch.setattr(start.shutil, "which", lambda name: None)


def with_opencode_folder(second):
    (second / ".opencode").mkdir()


# ---- opencode_found --------------------------------------------------------------------------------

def test_found_by_a_opencode_folder_or_our_plugin_and_nothing_else(tmp_path):
    project, second = git_project(tmp_path)
    assert start.opencode_found(project) is None
    with_opencode_folder(second)
    why = start.opencode_found(project)
    assert why and ".opencode folder" in why and str(second) in why


def test_found_by_our_plugin_current_or_older_but_not_a_foreign_file(tmp_path):
    project, _second = git_project(tmp_path)
    (project / PLUGIN).parent.mkdir(parents=True)
    (project / PLUGIN).write_text("// somebody else's plugin\n")
    assert "folder" in (start.opencode_found(project) or "folder")   # the .opencode folder is there
    assert "plugin is already" not in start.opencode_found(project)
    (project / PLUGIN).write_text(hooks.OPENCODE_PLUGIN_MARK + " an older copy\n")
    assert "plugin is already" in start.opencode_found(project)
    (project / PLUGIN).write_bytes(hooks.OPENCODE_PLUGIN_SOURCE.read_bytes())
    assert "plugin is already" in start.opencode_found(project)


def test_found_by_a_process_only_where_a_program_is_found(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    monkeypatch.setattr(start, "processes_in", lambda folders: [(99001, "node", "node /usr/lib/bin/opencode --x")])
    assert start.opencode_found(project) is None   # no program: no scan
    monkeypatch.setattr(start.shutil, "which", lambda name: "/usr/bin/opencode")
    assert "OpenCode process" in start.opencode_found(project)
    monkeypatch.setattr(start, "processes_in", lambda folders: [(99002, "claude", "claude -p hi")])
    assert start.opencode_found(project) is None


# ---- the question and what it installs -------------------------------------------------------------

def test_yes_installs_the_plugin_names_it_in_the_commit_note_and_is_not_asked_again(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    with_opencode_folder(second)
    home, state = fake_home(tmp_path), {}
    asked = terminal(monkeypatch, ["yes"])
    rows = start.hooks_step(project, home, state, "jonathan", "tell")
    assert len(asked) == 1 and asked[0].startswith(f"OpenCode was found in this project (a .opencode folder in {second}).")
    assert state["opencode_hooks"] == "yes" and json.loads(home.state.read_text())["opencode_hooks"] == "yes"
    assert hooks.opencode_plugin_current(project) and not (second / PLUGIN).exists()
    assert [r["installed"] for r in rows] == [True, False]
    out = capsys.readouterr().out
    assert f"{LAUNCHER}, {CLAUDE}, {PLUGIN}, {launcher_win.ATTRIBUTES}." in out
    assert out.count(hooks.OPENCODE_NOTE.format(plugin=PLUGIN)) == 1
    start.hooks_step(project, home, dict(state), "jonathan", "tell")
    assert len(asked) == 1 and capsys.readouterr().out == ""


def test_no_is_kept_and_installs_no_plugin(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    with_opencode_folder(second)
    home, state = fake_home(tmp_path), {}
    asked = terminal(monkeypatch, ["no"])
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert state["opencode_hooks"] == "no" and not (project / PLUGIN).exists()
    assert hooks.OPENCODE_NOTE.format(plugin=PLUGIN) not in capsys.readouterr().out
    start.hooks_step(project, home, dict(state), "jonathan", "tell")
    assert len(asked) == 1


def test_nothing_found_asks_nothing(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home, state = fake_home(tmp_path), {}
    asked = terminal(monkeypatch, [])
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert asked == [] and "opencode_hooks" not in state


def test_no_terminal_keeps_nothing_and_prints_the_command_with_codex_when_wanted(tmp_path, monkeypatch, capsys):
    project, second = git_project(tmp_path)
    with_opencode_folder(second)
    home, state = fake_home(tmp_path), {"codex_hooks": "yes"}
    no_terminal(monkeypatch)
    start.hooks_step(project, home, state, "jonathan", "tell")
    out = capsys.readouterr().out
    assert "opencode_hooks" not in state and not home.state.exists() and not (project / PLUGIN).exists()
    assert "Not asked (no terminal): OpenCode was found" in out
    again = f"cd {project} && {start.START_SCRIPT} --home {home.root} --person jonathan"   # the form `start` prints its restart line in
    assert f"run this again in a terminal: {again}" in out and "hooks install" not in out
    state = {}
    start.hooks_step(project, home, state, "jonathan", "tell")
    assert f"run this again in a terminal: {again}" in capsys.readouterr().out and "opencode_hooks" not in state


def test_a_kept_yes_installs_without_asking_and_a_kept_answer_means_no_search(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    home = fake_home(tmp_path)
    asked = terminal(monkeypatch, [])
    monkeypatch.setattr(start, "opencode_found", lambda p: pytest.fail("searched although an answer was kept"))
    start.hooks_step(project, home, {"opencode_hooks": "yes"}, "jonathan", "tell")
    assert asked == [] and hooks.opencode_plugin_current(project)


def test_hooks_in_place_wants_the_plugin_to_be_the_current_copy_only_when_asked(tmp_path):
    project, _second = git_project(tmp_path)
    home = fake_home(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell")
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell")
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", opencode=True)
    changed = start.install_hooks(project, home.copy, "jonathan", "tell", opencode=True)
    assert changed == [PLUGIN]
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell", opencode=True)
    (project / PLUGIN).write_text(hooks.OPENCODE_PLUGIN_MARK + " an older copy\n")   # older: not the current copy
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell", opencode=True)
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell")


def test_shared_files_and_bytes_include_the_plugin_only_when_wanted(tmp_path):
    project, _second = git_project(tmp_path)
    assert PLUGIN not in start.shared_files() and PLUGIN in start.shared_files(opencode=True)
    assert PLUGIN not in start.shared_bytes(project, False) and start.shared_bytes(project, False, True)[PLUGIN] is None


def test_the_closing_line_counts_working_folders_with_the_plugin(tmp_path):
    project, second = git_project(tmp_path)
    home = fake_home(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell", opencode=True)
    state = {"project": str(project), "person": "jonathan", "port": 1, "mode": "tell", "opencode_hooks": "yes"}
    words = start.closing_words(home, state, 1, 2, start.hook_rows(project))
    assert [w for w in words if w.startswith("  OpenCode plugin:")] == [start.opencode_closing_line(state)]
    assert "1 of 2 working folders" in start.opencode_closing_line(state)
    state["opencode_hooks"] = "no"
    assert not any("OpenCode plugin" in w for w in start.closing_words(home, state, 1, 2, start.hook_rows(project)))


# ---- the AGENTS.md offer --------------------------------------------------------------------------

def test_agents_offer_for_opencode_only_when_agents_md_exists_and_never_creates_one(tmp_path, monkeypatch):
    project, _second = git_project(tmp_path)
    assert not start.agents_offer_wanted(project, {"opencode_hooks": "yes"})
    assert not start.agents_offer_wanted(project, {"opencode_hooks": "no"})
    (project / "AGENTS.md").write_text("# Agents\n")
    assert start.agents_offer_wanted(project, {"opencode_hooks": "yes"})
    assert not start.agents_offer_wanted(project, {"opencode_hooks": "no"})
    assert not start.agents_offer_wanted(project, {})
    assert start.agents_offer_wanted(project, {"codex_hooks": "yes"})   # Codex: as before, even with no file yet
    (project / "AGENTS.md").unlink()
    assert start.agents_offer_wanted(project, {"codex_hooks": "yes"}) and not (project / "AGENTS.md").exists()


def run_to_opencode_question(world):
    """`start` under a pseudo-terminal, as test_start_codex.py runs it, as far as the OpenCode question."""
    (world.second / ".opencode").mkdir()
    r = world.run(env_extra=NO_BROWSER)
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Waiting for it.")
    world.admit(passkeys.SoftwarePasskey())
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    r.expect("OpenCode was found in this project")
    r.expect("(yes/no) ")
    return r


def test_the_whole_command_offers_the_sentences_to_an_existing_agents_md_and_carries_the_answer_over(world):
    (world.project / "AGENTS.md").write_text("# Agents\n")
    r = run_to_opencode_question(world)
    r.send("yes")
    r.expect("AGENTS.md")
    r.expect("(yes/no) ")
    r.send("y")
    code, out = r.finish()
    assert code == 0, out
    assert (world.project / PLUGIN).is_file()
    assert start.SAY_BACK_SENTENCE in (world.project / "AGENTS.md").read_text()
    state = json.loads((world.home / "start.json").read_text())
    assert state["opencode_hooks"] == "yes" and state["say_back_sentence_agents"] == "added"
    code, again = world.run(env_extra=NO_BROWSER).finish(timeout=90)   # a prompt would hang: nobody types
    assert code == 0 and "OpenCode was found" not in again, again
    assert json.loads((world.home / "start.json").read_text())["opencode_hooks"] == "yes"   # carried over from the saved start.json


def test_the_whole_command_never_creates_agents_md_for_opencode(world):
    r = run_to_opencode_question(world)
    r.send("yes")
    code, out = r.finish()
    assert code == 0, out
    assert (world.project / PLUGIN).is_file() and not (world.project / "AGENTS.md").exists()
    assert "AGENTS.md" not in out
    state = json.loads((world.home / "start.json").read_text())
    assert state["opencode_hooks"] == "yes" and "say_back_sentence_agents" not in state


# ---- join ----------------------------------------------------------------------------------------

def join_world(tmp_path):
    project, second = git_project(tmp_path)
    home = fake_home(tmp_path, JoinHome)
    return project, second, home, {"version": 1, "project": str(project), "person": "jonathan", "mode": "tell"}


def test_join_with_the_plugin_committed_asks_nothing_and_writes_nothing(tmp_path, monkeypatch):
    project, _second, home, state = join_world(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell", opencode=True)
    before = (project / PLUGIN).read_bytes()
    no_terminal(monkeypatch)
    assert join.join_opencode(project, home, state, "jonathan", "tell") is False
    assert "opencode_hooks" not in state and (project / PLUGIN).read_bytes() == before


def test_a_plugin_that_arrives_by_git_pull_gets_its_state_folder_excluded_on_the_next_join(tmp_path, monkeypatch, capsys):
    project, _second, home, state = join_world(tmp_path)
    start.install_hooks(project, home.copy, "jonathan", "tell")   # the owner's committed Claude files, no plugin yet
    join.join_hooks(project, home.copy, "jonathan", "tell")
    exclude = hooks.exclude_file(project)
    assert "/.opencode/relate-hooks/" not in exclude.read_text().splitlines()
    (project / PLUGIN).parent.mkdir(parents=True)   # what `git pull` does: the committed plugin appears
    (project / PLUGIN).write_bytes(hooks.OPENCODE_PLUGIN_SOURCE.read_bytes())
    assert not start.hooks_in_place(project, home.copy, "jonathan", "tell")   # the exclude line is still missing
    no_terminal(monkeypatch)   # the second run asks nothing it was already answered
    join.join_hooks(project, home.copy, "jonathan", "tell")
    assert join.join_opencode(project, home, state, "jonathan", "tell") is False and "opencode_hooks" not in state
    assert "/.opencode/relate-hooks/" in exclude.read_text().splitlines()
    assert start.hooks_in_place(project, home.copy, "jonathan", "tell")
    (project / ".opencode" / "relate-hooks").mkdir()
    (project / ".opencode" / "relate-hooks" / "ses.json").write_text("{}")
    status = subprocess.run(["git", "-C", str(project), "status", "--porcelain", "--untracked-files=all"],
                            capture_output=True, text=True).stdout
    assert "relate-hooks" not in status


def test_join_asks_once_where_the_plugin_is_absent_and_yes_writes_only_the_plugin(tmp_path, monkeypatch, capsys):
    project, second, home, state = join_world(tmp_path)
    with_opencode_folder(second)
    start.install_hooks(project, home.copy, "jonathan", "tell")   # the owner's committed Claude files
    claude_before = {rel: (project / rel).read_bytes() for rel in (LAUNCHER, CLAUDE)}
    asked = terminal(monkeypatch, ["yes"])
    assert join.join_opencode(project, home, state, "jonathan", "tell") is True
    assert len(asked) == 1 and state["opencode_hooks"] == "yes"
    assert hooks.opencode_plugin_current(project)
    assert {rel: (project / rel).read_bytes() for rel in (LAUNCHER, CLAUDE)} == claude_before
    out = capsys.readouterr().out
    assert f"Commit these files in {project}: {PLUGIN}." in out
    assert "/.opencode/relate-hooks/" in hooks.exclude_file(project).read_text()
    assert join.join_opencode(project, home, state, "jonathan", "tell") is False   # a second run: nothing to do
    assert len(asked) == 1


def test_join_no_is_kept_and_not_asked_again_and_no_terminal_prints_the_command(tmp_path, monkeypatch, capsys):
    project, second, home, state = join_world(tmp_path)
    with_opencode_folder(second)
    asked = terminal(monkeypatch, ["no"])
    assert join.join_opencode(project, home, state, "jonathan", "tell") is True
    assert state["opencode_hooks"] == "no" and not (project / PLUGIN).exists()
    assert join.join_opencode(project, home, state, "jonathan", "tell") is False and len(asked) == 1
    capsys.readouterr()
    monkeypatch.undo()
    monkeypatch.setattr(start, "processes_in", lambda folders: [])
    monkeypatch.setattr(start.shutil, "which", lambda name: None)
    fresh = {"version": 1, "project": str(project)}
    again = f"{join.JOIN_SCRIPT} CODE --home {home.root}"
    assert join.join_opencode(project, home, fresh, "jonathan", "tell", again) is False
    out = capsys.readouterr().out
    assert "Not asked (no terminal): OpenCode was found" in out and f"run this again in a terminal: {again}" in out
    assert "hooks install" not in out   # never a command that rewrites the files the owner committed
    assert "opencode_hooks" not in fresh and not (project / PLUGIN).exists()


def test_join_finding_no_opencode_asks_nothing(tmp_path, monkeypatch):
    project, _second, home, state = join_world(tmp_path)
    no_terminal(monkeypatch)
    assert join.join_opencode(project, home, state, "jonathan", "tell") is False and state == {
        "version": 1, "project": str(project), "person": "jonathan", "mode": "tell"}


def test_join_offers_the_sentences_yes_adds_no_declines_present_is_silent(tmp_path, monkeypatch, capsys):
    project, _second, home, state = join_world(tmp_path)
    (project / "CLAUDE.md").write_text("# Notes\n\n" + start.SAY_BACK_SENTENCE + "\n")
    asked = terminal(monkeypatch, ["yes"])
    assert join.join_sentences(project, state) is True
    assert len(asked) == 1 and state["say_back_sentence"] == "present"
    assert state["note_sentence"] == state["decided_sentence"] == "added"
    text = (project / "CLAUDE.md").read_text()
    assert start.NOTE_SENTENCE in text and start.DECIDED_SENTENCE in text and text.count(start.SAY_BACK_SENTENCE) == 1
    assert join.join_sentences(project, state) is False and len(asked) == 1   # answered: silent
    # a project whose file has none: no declines it and keeps that
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    (other / "CLAUDE.md").write_text("# Notes\n")
    st = {"project": str(other)}
    asked = terminal(monkeypatch, ["no"])
    join.join_sentences(other, st)
    assert {st[k] for k in ("say_back_sentence", "note_sentence", "decided_sentence")} == {"declined"}
    assert (other / "CLAUDE.md").read_text() == "# Notes\n"


def test_join_offers_the_agents_file_only_when_opencode_is_in_place_and_the_file_exists(tmp_path, monkeypatch):
    project, _second, home, state = join_world(tmp_path)
    (project / "CLAUDE.md").write_text("# Notes\n")
    (project / "AGENTS.md").write_text("# Agents\n")
    start.install_hooks(project, home.copy, "jonathan", "tell")   # no plugin: no AGENTS.md offer
    asked = terminal(monkeypatch, ["no", "yes"])
    join.join_sentences(project, state)
    assert len(asked) == 1 and "agents_sentence" not in state and "say_back_sentence_agents" not in state
    start.install_hooks(project, home.copy, "jonathan", "tell", opencode=True)   # plugin committed: the offer is made
    join.join_sentences(project, state)
    assert len(asked) == 2 and str(project / "AGENTS.md") in asked[1]
    assert start.SAY_BACK_SENTENCE in (project / "AGENTS.md").read_text()
    assert state["say_back_sentence_agents"] == "added"
    (project / "AGENTS.md").unlink()   # never created for OpenCode
    state2 = {"project": str(project)}
    asked = terminal(monkeypatch, ["no"])
    join.join_sentences(project, state2)
    assert len(asked) == 1 and not (project / "AGENTS.md").exists()


def test_join_without_a_terminal_prints_the_sentences_and_keeps_nothing(tmp_path, monkeypatch, capsys):
    project, _second, home, state = join_world(tmp_path)
    no_terminal(monkeypatch)
    assert join.join_sentences(project, state) is False
    out = capsys.readouterr().out
    assert "Not asked (no terminal)" in out and start.NOTE_SENTENCE in out
    assert "say_back_sentence" not in state and not (project / "CLAUDE.md").exists()
