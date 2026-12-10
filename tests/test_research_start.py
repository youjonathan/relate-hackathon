"""The standing note sentence (docs/start.md, docs/join.md) and a copy made before research notes: `start`
offers the sentence once with the say-back one, `join` prints it, and a copy whose kinds and helper slip
predate research notes notes and hears about notes after the one upgrade prompt `start` already shows.

The offer is tested on its own with a terminal that answers, and under a pseudo-terminal through the real
`start` script (the steps of `tests/test_start.py`)."""

import json
import subprocess
import sys

import pytest

import test_changes
from gatekeeper import hooks, keys, passkeys, research, start
from gatekeeper import copy as copy_mod
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, REPO, TEAM_FILE, World, first
from test_hooks import SESSION, agent_id, context, folder_of, hook, rows, sign, start as start_up, started
from test_research_hooks import STATEMENT, notes, statement_lines
from test_start import NOTE, SAY_BACK, PASSPHRASE, claude_md, first_run, run_to_sentence_question, world as start_world  # noqa: F401
from test_research_notes import helper_slip_text


# ---- the sentence ------------------------------------------------------------------------------

def test_the_say_back_sentence_is_as_it_was_and_the_note_sentence_is_the_agreed_words():
    assert start.SAY_BACK_SENTENCE == SAY_BACK == ("When the hooks tell you about a signed change, record in one line, "
                                                   "with the say-back command they name, what the change means for your task.")
    assert start.NOTE_SENTENCE == NOTE == (
        "When you read something for this project that the team should keep (a page, a thread, a talk, another team's "
        "entry), save it as a research note with the note command the hooks name, saying what it supports, contradicts "
        "or concerns.")


class Tty:
    def isatty(self): return True
    def write(self, x): return len(x)
    def flush(self): pass


def offer(monkeypatch, project, state=None, answer="yes", tty=True):
    """`offer_sentences` with a terminal that answers `answer`; returns (changed, state, the questions asked)."""
    asked = []
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or answer)
    if tty:
        monkeypatch.setattr(start.sys, "stdin", Tty())
        monkeypatch.setattr(start.sys, "stdout", Tty())
    state = {} if state is None else state
    return start.offer_sentences(project, state, start.SENTENCES[:2]), state, asked   # the say-back and note sentences; the decide one is tested in test_decided.py


def test_when_both_are_missing_one_question_adds_both_as_their_own_paragraphs(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\n")
    changed, state, asked = offer(monkeypatch, tmp_path)
    assert changed and state == {"say_back_sentence": "added", "note_sentence": "added"}
    assert asked == [f"Add these sentences to {path}? (yes/no) "]
    assert path.read_bytes() == b"# Notes\n\n" + SAY_BACK.encode() + b"\n\n" + NOTE.encode() + b"\n"


def test_a_missing_file_is_created_with_both_on_one_yes(tmp_path, monkeypatch):
    changed, state, asked = offer(monkeypatch, tmp_path, answer="y")
    assert changed and asked == [f"Create the file and add these sentences to {tmp_path / 'CLAUDE.md'}? (yes/no) "]
    assert (tmp_path / "CLAUDE.md").read_bytes() == SAY_BACK.encode() + b"\n\n" + NOTE.encode() + b"\n"


@pytest.mark.parametrize("answer", ["no", "", "yes please", "maybe"])
def test_only_yes_or_y_adds_and_the_no_is_kept_for_both(tmp_path, monkeypatch, answer):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\n")
    changed, state, asked = offer(monkeypatch, tmp_path, answer=answer)
    assert changed and state == {"say_back_sentence": "declined", "note_sentence": "declined"} and len(asked) == 1
    assert path.read_bytes() == b"# Notes\n"
    again, _, asked_again = offer(monkeypatch, tmp_path, state=state)
    assert not again and asked_again == [] and path.read_bytes() == b"# Notes\n"


@pytest.mark.parametrize("before", ["declined", "added", "present"])
def test_when_only_the_note_sentence_is_missing_it_is_asked_about_alone(tmp_path, monkeypatch, before):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\n\n" + SAY_BACK.encode() + b"\n" if before != "declined" else b"# Notes\n")
    changed, state, asked = offer(monkeypatch, tmp_path, state={"say_back_sentence": before})
    assert changed and state == {"say_back_sentence": before, "note_sentence": "added"}
    assert asked == [f"Add this sentence to {path}? (yes/no) "]
    text = path.read_bytes()
    assert text.count(NOTE.encode()) == 1 and text.endswith(NOTE.encode() + b"\n")
    assert text.count(SAY_BACK.encode()) == (0 if before == "declined" else 1)   # a declined sentence stays out


def test_a_sentence_in_the_file_is_noticed_even_wrapped_and_only_the_other_is_asked(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    words = NOTE.split()
    before = ("# Notes\n\n" + " ".join(words[:9]) + "\n  " + "   ".join(words[9:]) + "\n").encode()
    path.write_bytes(before)
    changed, state, asked = offer(monkeypatch, tmp_path)
    assert changed and state == {"say_back_sentence": "added", "note_sentence": "present"}
    assert asked == [f"Add this sentence to {path}? (yes/no) "]
    assert path.read_bytes() == before + b"\n" + SAY_BACK.encode() + b"\n"


def test_both_present_asks_nothing_and_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(("# Notes\n\n" + NOTE + "\n\n" + SAY_BACK + "\n").encode())
    changed, state, asked = offer(monkeypatch, tmp_path, tty=False)
    assert changed and state == {"say_back_sentence": "present", "note_sentence": "present"} and asked == []


def test_without_a_terminal_it_asks_nothing_keeps_nothing_and_prints_the_note_sentence(tmp_path, monkeypatch, capsys):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\n")
    monkeypatch.setattr(start.sys, "stdin", type("S", (), {"isatty": lambda self: False})())
    changed, state, asked = offer(monkeypatch, tmp_path, tty=False)
    assert not changed and state == {} and asked == [] and path.read_bytes() == b"# Notes\n"
    assert NOTE in " ".join(capsys.readouterr().out.split())


def test_the_files_own_line_ending_is_kept_for_both_sentences(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\r\n\r\nSome notes.\r\n")
    offer(monkeypatch, tmp_path)
    assert path.read_bytes() == (b"# Notes\r\n\r\nSome notes.\r\n\r\n" + SAY_BACK.encode() + b"\r\n\r\n"
                                 + NOTE.encode() + b"\r\n")


def test_the_say_back_offer_alone_leaves_the_note_sentence_out(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"x\n")
    asked = []
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or "yes")
    monkeypatch.setattr(start.sys, "stdin", Tty())
    monkeypatch.setattr(start.sys, "stdout", Tty())
    state = {}
    assert start.offer_say_back_sentence(tmp_path, state) and state == {"say_back_sentence": "added", "decided_sentence": "added"}
    assert asked == [f"Add these sentences to {path}? (yes/no) "]
    assert path.read_bytes() == b"x\n\n" + SAY_BACK.encode() + b"\n\n" + start.DECIDED_SENTENCE.encode() + b"\n"


# ---- `start` under a pseudo-terminal -------------------------------------------------------------

def test_start_asks_once_for_both_adds_both_and_a_second_run_asks_nothing(start_world):
    world = start_world
    path = claude_md(world)
    before = b"# My project\n\n" + start.DECIDED_SENTENCE.encode() + b"\n"   # the decide sentence is already there: tested in test_start.py
    path.write_bytes(before)
    r = run_to_sentence_question(world, passkeys.SoftwarePasskey())
    flat = " ".join(r.seen.split())
    assert f"Add these sentences to {path}? (yes/no)" in flat and SAY_BACK in flat and NOTE in flat
    r.send("yes")
    code, out = r.finish()
    assert code == 0, out
    assert path.read_bytes() == before + b"\n" + SAY_BACK.encode() + b"\n\n" + NOTE.encode() + b"\n"
    state = json.loads(world.home.joinpath("start.json").read_text())
    assert state["say_back_sentence"] == "added" and state["note_sentence"] == "added"
    after, state_before = path.read_bytes(), world.home.joinpath("start.json").read_bytes()
    code, out2 = world.run().finish()
    assert code == 0 and "sentence" not in out2 and path.read_bytes() == after
    assert world.home.joinpath("start.json").read_bytes() == state_before
    code, _ = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=60)
    assert code == 0 and path.read_bytes() == after   # a stop never touches it


def test_a_project_that_has_the_say_back_sentence_is_asked_about_the_note_sentence_alone_once(start_world):
    world = start_world
    path = claude_md(world)
    path.write_bytes(b"# Notes\n\n" + SAY_BACK.encode() + b"\n\n" + start.DECIDED_SENTENCE.encode() + b"\n")
    r = run_to_sentence_question(world, passkeys.SoftwarePasskey())
    flat = " ".join(r.seen.split())
    assert f"Add this sentence to {path}? (yes/no)" in flat and NOTE in flat and "say-back command they name" not in flat
    r.send("no")
    code, out = r.finish()
    assert code == 0, out
    assert path.read_bytes() == b"# Notes\n\n" + SAY_BACK.encode() + b"\n\n" + start.DECIDED_SENTENCE.encode() + b"\n"
    state = json.loads(world.home.joinpath("start.json").read_text())
    assert state["say_back_sentence"] == "present" and state["note_sentence"] == "declined"
    code, out2 = world.run().finish()
    assert code == 0 and "sentence" not in out2 and path.read_bytes() == b"# Notes\n\n" + SAY_BACK.encode() + b"\n\n" + start.DECIDED_SENTENCE.encode() + b"\n"


# ---- `join` -------------------------------------------------------------------------------------

def test_join_offers_the_note_sentence_beside_the_say_back_one_asks_only_on_a_terminal_and_not_when_the_file_holds_it(
        tmp_path, monkeypatch, capsys):
    from gatekeeper import join
    from test_opencode_setup import git_project, no_terminal, terminal
    monkeypatch.setattr(start, "processes_in", lambda folders: [])
    monkeypatch.setattr(start.shutil, "which", lambda name: None)
    project, _second = git_project(tmp_path)
    claude = project / "CLAUDE.md"

    # no terminal: the note sentence is printed beside the say-back one, nothing is asked, the file is not written
    no_terminal(monkeypatch)
    state = {"project": str(project)}
    assert join.join_sentences(project, state) is False
    out = capsys.readouterr().out
    assert "Not asked (no terminal)" in out and NOTE in out and SAY_BACK in out
    assert not claude.exists() and "note_sentence" not in state

    # a terminal and yes: the file is created once, each sentence its own paragraph, and the answer is kept
    asked = terminal(monkeypatch, ["yes"])
    assert join.join_sentences(project, state) is True
    assert len(asked) == 1 and asked[0].startswith(f"Create the file and add these sentences to {claude}? (yes/no)")
    assert claude.read_text().count(NOTE) == 1 and state["note_sentence"] == "added"
    written = claude.read_bytes()
    assert join.join_sentences(project, state) is False and len(asked) == 1 and claude.read_bytes() == written

    # the file already holds the sentences, here wrapped by hand: nothing is asked and nothing is rewritten
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    held = "# Notes\n\n" + SAY_BACK + "\n\n" + NOTE.replace(" (a page", "\n(a page") + "\n\n" + start.DECIDED_SENTENCE + "\n"
    (other / "CLAUDE.md").write_text(held)
    asked = terminal(monkeypatch, [])
    st = {"project": str(other)}
    join.join_sentences(other, st)
    assert asked == [] and st["note_sentence"] == "present" and (other / "CLAUDE.md").read_text() == held


# ---- a copy made before research notes ---------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop and a cloud copy on the team's kinds file of commit 1f7e2bf (no research notes), with a
    helper slip of the hooks' own lines as they were then."""
    old = REPO / "tests" / "fixtures" / "team-before-research-notes.toml"   # the kinds file at commit 1f7e2bf
    assert b"ResearchNote" not in old.read_bytes()
    monkeypatch.setattr(test_changes, "TEAM_FILE", old)
    w = World(tmp_path)
    older = [x for x in hooks._HOOK_SLIP_LINES[:hooks._HOOK_SLIP_LINES.index("link SaidBack OF Version") + 1]
             if "Option" not in x.split()]   # the lines as they were then, before the option, session and decided ones
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], older, 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_notes_and_is_told_about_notes_after_the_one_upgrade_prompt(old_world, ups):
    world = old_world
    # before: no statement, and the command is refused in one plain line
    up, out = started(world, ups)
    assert STATEMENT not in context(out) and "-m gatekeeper.hooks claim" in context(out)
    refused = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note", "--copy", str(world.laptop), "--session",
                              SESSION, "--title", "T", "--summary", "S", "--address", "a"], capture_output=True, text=True,
                             cwd=folder_of(world), env=ENV, timeout=120)
    assert refused.returncode == 1 and "this copy's kinds have no ResearchNote" in refused.stderr
    up.stop()
    # the prompt `./start` shows: the kinds upgrade (the repo's kinds file), then the newer helper slip
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    copy = Copy.open(world.laptop)
    book, _ = copy_mod.load_slipbook(copy)
    current = book.current(L)
    assert not research.slip_allows_notes(current)
    text = start.helper_slip_job(copy, L, current)
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    book, _ = copy_mod.load_slipbook(Copy.open(world.laptop))
    assert research.slip_allows_notes(book.current(L))
    assert start.helper_slip_job(Copy.open(world.laptop), L, book.current(L)) is None   # nothing more to offer
    # after: `up` says notes are allowed, the statement is there, and the command records a note
    up = start_up(world, ups)
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["ok"] and answer["notes"] is True
    out, _, _ = hook(world, "SessionStart", "tell", session="55555555-aaaa-bbbb-cccc-666666666666", extra={"source": "startup"})
    assert len(statement_lines(context(out))) == 1
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "note", "--copy", str(world.laptop), "--session", SESSION,
                           "--title", "After the upgrade", "--summary", "S", "--address", "a"], capture_output=True,
                          text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    assert [r["title"] for r in notes(world)] == ["After the upgrade"]
