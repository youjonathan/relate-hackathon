"""The note command (docs/research.md), against a real running `up` in temporary folders, with the
fixtures of `test_say_back.py`. Every `up` and every command is a real subprocess; `up` is stopped by
its process id. Passkeys are software passkeys, so these tests show the checks work, not that a real
passkey protects anyone."""

import re
import subprocess
import sys
from datetime import date

import pytest

from gatekeeper import eventtext, hooks, keys, research
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN, b64
from test_event_statements import LN1, event_text
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, folder_of, rows, sign,  # noqa: F401
                        started)
from test_research_notes import helper_slip_text
from test_changes import World

IDEA = "idea-laptop-i1"
V1 = "version-laptop-v1"
SESSION_B = "33333333-aaaa-bbbb-cccc-444444444444"
PAGE = "A thread: one thing working perfectly beat a pile of features.\nSecond line."
SHA = eventtext.sha256_text(PAGE)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES + research.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def ready(world, ups):
    """`up` running, version 1 and the event signed, the session started (its Agent exists)."""
    up, _ = started(world, ups)
    text = event_text()
    answer = up.call({"op": "person_statement", "person": JONATHAN, "statement": text,
                      "assertion": world.sign(text), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return up


def note(world, *args, session=SESSION, sub="note", env=None):
    return subprocess.run(
        [sys.executable, "-m", "gatekeeper.research", sub, "--copy", str(world.laptop),
         *(["--session", session] if session else []), *args],
        capture_output=True, text=True, cwd=folder_of(world), env={**ENV, **(env or {})}, timeout=120)


def notes(world):
    return rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id, n.title AS title, n.summary AS summary, "
                       "n.address AS address, n.sha256 AS sha, n.read AS read, n.at AS at ORDER BY n.id")


def links(world, link):
    return sorted((r["a"], r["b"]) for r in rows(
        world, f"MATCH (a)-[:{link}]->(b) RETURN a.id AS a, b.id AS b"))


def refused(done, *words):
    err = done.stderr.strip()
    assert done.returncode == 1 and err.startswith("error: ") and len(err.splitlines()) == 1, (done.returncode, err)
    assert "Traceback" not in err
    for w in words:
        assert w in err, (w, err)
    return err


def test_a_note_is_recorded_under_the_sessions_agent_with_each_link(world, ups):
    ready(world, ups)
    done = note(world, "--title", "One thing working", "--summary", "A thread: one feature done well.",
                "--address", "https://example.org/thread", "--supports", LN1, "--contradicts", CHOICE_DRAG,
                "--concerns", IDEA, "--read", "2026-12-04")
    assert done.returncode == 0, done.stderr
    nid = research.note_item_id("laptop", agent_id(world), "https://example.org/thread", "One thing working")
    out = done.stdout.strip().splitlines()
    assert out[0] == f'Recorded note {nid}: "One thing working" (5 of 5 steps accepted)'
    assert any(l.strip().startswith("supports ScoringLine") and "Creativity" in l for l in out[1:])
    assert any(l.strip().startswith("contradicts Choice") and "Copy alerts" in l for l in out[1:])
    assert any(l.strip().startswith("concerns Idea") and "Clipboard" in l for l in out[1:])
    [row] = notes(world)
    assert row["id"] == nid and row["title"] == "One thing working" and row["read"] == "2026-12-04"
    assert row["address"] == "https://example.org/thread" and row["sha"] == "" and row["at"].endswith("Z")
    assert links(world, "NOTED") == [(agent_id(world), nid)]
    assert links(world, "SUPPORTS") == [(nid, LN1)] and links(world, "CONTRADICTS") == [(nid, CHOICE_DRAG)]
    assert links(world, "CONCERNS") == [(nid, IDEA)]


def test_a_text_file_sets_the_fingerprint_and_is_saved_where_the_event_keeps_its_pages(world, ups, tmp_path):
    ready(world, ups)
    page = tmp_path / "thread.txt"
    page.write_text(PAGE, encoding="utf-8")
    done = note(world, "--title", "A thread", "--summary", "pasted", "--text-file", str(page), "--supports", CHOICE_MATCH)
    assert done.returncode == 0, done.stderr
    [row] = notes(world)
    assert row["sha"] == SHA and row["address"] == "" and row["read"] == date.today().isoformat()
    assert (world.laptop / "sources" / f"{SHA}.txt").read_text(encoding="utf-8") == PAGE
    assert row["id"] == research.note_item_id("laptop", agent_id(world), SHA, "A thread")


def test_a_person_may_be_the_one_who_noted_it_and_an_unknown_person_is_refused(world, ups):
    ready(world, ups)
    done = note(world, "--title", "Jonathan's find", "--summary", "from a talk", "--address", "x", "--person", JONATHAN, session=None)
    assert done.returncode == 0, done.stderr
    [row] = notes(world)
    person = hooks.named_id(world.laptop, "Person", JONATHAN)
    assert links(world, "NOTED") == [(person, row["id"])]
    err = refused(note(world, "--title", "Nobody's", "--summary", "s", "--address", "x", "--person", "zed", session=None),
                  "zed has confirmed nothing on this team yet")
    assert len(notes(world)) == 1 and "--session" not in err


def test_note_link_adds_links_to_an_existing_note_and_says_so_when_all_are_there(world, ups):
    ready(world, ups)
    assert note(world, "--title", "T", "--summary", "S", "--address", "a").returncode == 0
    [row] = notes(world)
    done = note(world, "--note", row["id"], "--supports", LN1, CHOICE_MATCH, "--contradicts", CHOICE_DRAG, sub="note-link")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0].startswith(f'Linked note {row["id"]}: "T" (3 of 3 steps accepted)')
    assert links(world, "SUPPORTS") == sorted([(row["id"], LN1), (row["id"], CHOICE_MATCH)])
    again = note(world, "--note", row["id"], "--supports", LN1, sub="note-link")
    refused(again, "already recorded")
    refused(note(world, "--note", "choice-laptop-backgroundsaver", "--supports", LN1, sub="note-link"), "not a research note")
    refused(note(world, "--note", row["id"], sub="note-link"), "no id was given")
    assert len(links(world, "SUPPORTS")) == 2


def test_a_second_note_may_replace_the_first(world, ups):
    ready(world, ups)
    assert note(world, "--title", "T", "--summary", "S", "--address", "a").returncode == 0
    [first] = notes(world)
    assert note(world, "--title", "T again", "--summary", "S2", "--address", "a", "--replaces", first["id"]).returncode == 0
    second = [r for r in notes(world) if r["id"] != first["id"]][0]
    assert links(world, "REPLACES") == [(second["id"], first["id"])]


@pytest.mark.parametrize("args,words", [
    (["--supports", "no-such-item"], "no item has the id no-such-item"),
    (["--replaces", CHOICE_MATCH], "is not a research note"),
    (["--supports", LN1, "--contradicts", LN1], "both as supports and as contradicts"),
    (["--read", "2026-13-45"], "not a real date"),
    (["--read", "12/5"], "YYYY-MM-DD"),
    (["--title", ""], "title is empty"),
    (["--title", "x" * (research.TITLE_MAX + 1)], "longer than the 100 allowed"),
    (["--summary", " \n\t "], "summary is empty"),
    (["--summary", "y" * (research.SUMMARY_MAX + 1)], "longer than the 300 allowed"),
    (["--supports"] + [f"{CHOICE_MATCH}x{i}" for i in range(research.SUPPORTS_MAX + 1)], "at most 20"),
])
def test_refusals_record_nothing(world, ups, args, words):
    ready(world, ups)
    argv = []
    for flag, value in {"--title": "T", "--summary": "S", "--address": "a"}.items():
        if flag not in args:
            argv += [flag, value]
    done = note(world, *argv, *args)
    refused(done, words)
    assert notes(world) == [] and links(world, "NOTED") == []


@pytest.mark.parametrize("address", [CHOICE_MATCH, "choice-laptop-a137dec7", "agent-laptop-664d263fe77e8abf", "version-x-1"])
def test_an_address_that_is_the_id_of_an_item_is_refused_in_one_line_and_records_nothing(world, ups, address):
    ready(world, ups)
    err = refused(note(world, "--title", "T", "--summary", "S", "--address", address, "--supports", LN1),
                  "looks like the id of an item")
    assert len(err.strip().splitlines()) == 1
    assert notes(world) == [] and links(world, "NOTED") == []


def test_a_web_address_a_crew_label_and_a_label_with_spaces_stay_allowed(world, ups):
    ready(world, ups)
    for n, address in enumerate(["https://example.org/a-b-c", "http://example.org/x", "crew:rules", "Saturday crew talk"]):
        assert note(world, "--title", f"T{n}", "--summary", "S", "--address", address).returncode == 0
    assert len(notes(world)) == 4


def test_a_support_that_is_the_wrong_kind_is_refused(world, ups):
    ready(world, ups)
    refused(note(world, "--title", "T", "--summary", "S", "--address", "a", "--supports", agent_id(world)),
            "is a Agent, not a scoring line")
    assert notes(world) == []


def test_a_note_needs_an_address_or_a_text_file_and_a_readable_file(world, ups, tmp_path):
    ready(world, ups)
    refused(note(world, "--title", "T", "--summary", "S"), "needs the address it was read at or a text file")
    refused(note(world, "--title", "T", "--summary", "S", "--text-file", str(tmp_path / "nope.txt")), "could not be read")
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe\x00bad")
    refused(note(world, "--title", "T", "--summary", "S", "--text-file", str(bad)), "could not be read")
    big = tmp_path / "big.txt"
    big.write_text("x" * (eventtext.PASTE_MAX + 1))
    refused(note(world, "--title", "T", "--summary", "S", "--text-file", str(big)), "a pasted page may hold")
    assert notes(world) == [] and not (world.laptop / "sources").exists()


def test_a_down_gatekeeper_records_nothing_and_notes_nothing(world, ups, tmp_path):
    up = ready(world, ups)
    assert up.stop() == 0
    page = tmp_path / "t.txt"
    page.write_text(PAGE)
    refused(note(world, "--title", "T", "--summary", "S", "--text-file", str(page)), "The gatekeeper is not running")
    assert not (world.laptop / "pending.jsonl").exists() and not (world.laptop / "sources" / f"{SHA}.txt").exists()


def test_a_helper_slip_without_the_note_lines_is_refused_with_the_gatekeepers_reason(world, ups):
    lines = "".join(f'  "{a}",\n' for a in hooks._HOOK_SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 3\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    ready(world, ups)
    err = refused(note(world, "--title", "T", "--summary", "S", "--address", "a"), "the gatekeeper did not take the note")
    assert "ResearchNote" in err and notes(world) == []


def test_a_session_whose_helper_is_not_in_the_graph_yet_is_refused(world, ups):
    ready(world, ups)
    refused(note(world, "--title", "T", "--summary", "S", "--address", "a", session=SESSION_B), "not in the graph yet")
    assert notes(world) == []


def test_running_it_again_finishes_a_half_recorded_note_and_a_whole_one_changes_nothing(world, ups):
    up = ready(world, ups)
    nid = research.note_item_id("laptop", agent_id(world), "https://example.org/h", "Half")
    answer = up.call({"op": "submit", "request": {"action": "add_item", "kind": "ResearchNote", "item_id": nid,
                                                  "fields": {"title": "Half", "summary": "only the item", "address": "https://example.org/h",
                                                             "sha256": "", "read": "2026-12-01"}}})
    assert answer["outcome"]["outcome"] == "accepted"
    args = ("--title", "Half", "--summary", "only the item", "--address", "https://example.org/h", "--supports", LN1)
    done = note(world, *args)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(f"Finished the note {nid} that was only partly recorded")
    assert links(world, "NOTED") == [(agent_id(world), nid)] and links(world, "SUPPORTS") == [(nid, LN1)]
    again = note(world, *args)
    refused(again, f"A note {nid} is already recorded", "stays as it was")
    assert len(notes(world)) == 1 and len(links(world, "SUPPORTS")) == 1


def test_the_command_text_runs_as_written_and_names_the_hooks_module(world, ups):
    text = research.note_command(world.laptop, SESSION)
    assert " -m gatekeeper.hooks note --copy " in text and f"--session {SESSION}" in text
    for placeholder in ('"title"', '"one-line summary"', "--text-file FILE", "--supports ID"):
        assert placeholder in text
    link = research.note_link_command(world.laptop)
    assert " -m gatekeeper.hooks note-link --copy " in link and "--note ID --supports ID" in link and "SESSION_ID" in link
    assert re.search(r"PYTHONPATH=\S+ \S+python\S* -m", text)


# ---- the text file is checked before it is read ----------------------------------------------

def test_a_text_file_just_over_the_limit_or_not_a_regular_file_is_refused_without_reading_it_all(tmp_path):
    import os
    limit = eventtext.PASTE_MAX * 4
    just_over = tmp_path / "over.txt"
    just_over.write_bytes(b"x" * (limit + 1))
    with pytest.raises(research.ResearchError, match="longer than the 60000 characters"):
        research._read_text_file(just_over)
    ok = tmp_path / "ok.txt"
    ok.write_text("é" * eventtext.PASTE_MAX, encoding="utf-8")  # two bytes each, within the limit
    text, sha = research._read_text_file(ok)
    assert len(text) == eventtext.PASTE_MAX and sha == eventtext.sha256_text(text)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)  # nobody writes to it: opening or reading it must not wait
    for odd in (fifo, "/dev/zero"):
        with pytest.raises(research.ResearchError, match="is not a regular file"):
            research._read_text_file(odd)
    with pytest.raises(research.ResearchError, match="could not be read"):
        research._read_text_file(tmp_path / "missing.txt")
