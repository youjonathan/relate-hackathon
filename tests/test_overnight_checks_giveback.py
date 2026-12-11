"""Giving a part back after its second failed check (`gatekeeper.overnight.checks.give_back`): the note file
committed on the part's branch, one card for the morning summary, one `says` turn in Talk. Whole nights through the
CLI with the stand-in `claude`, and `give_back` called directly on a made-up night in a world with a running `up`.
No model is called."""
import json
import os
import re
import stat
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import talkrecords
from gatekeeper.overnight import cards, checks, layout, merge
from test_hooks import CHOICE_MATCH
from test_overnight_checks_run import ON, PASS_LINES, _night, use_resume_wrapper
from test_overnight_run import add_list, kitchen  # noqa: F401  (kitchen: a fixture)
from test_talk_messages_records import query, with_agents, world  # noqa: F401  (world: a fixture)
from test_always_on import ups  # noqa: F401  (the `ups` fixture)

FAILING = "the run's test command failed: expected 3, got 2"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def given_back_night(kitchen, capsys):
    use_resume_wrapper(kitchen)
    add_list(kitchen, capsys)
    _night(kitchen, {**ON, "STANDIN_RESULT_EXTRA": PASS_LINES, "STANDIN_RESUME_EXTRA": PASS_LINES})
    (record,) = kitchen.records()
    return record


def test_a_second_fail_commits_a_note_on_the_branch_and_makes_one_card(kitchen, capsys):
    record = given_back_night(kitchen, capsys)
    run, part, branch = kitchen.run(), record["part"], record["branch"]
    given = record["given_back"]
    assert given["note"] == f"all-nighter-notes/{part['id']}.md" and given["line"].endswith("expected 3, got 2")
    note = git(kitchen.repo, "show", f"{branch}:{given['note']}")
    assert note.startswith(f"# {part['title']}: given back\n")
    assert "expected 3, got 2" in note and branch in note and "failed twice" in note
    assert "- round 1: " in note and "- round 2: " in note
    assert git(kitchen.repo, "rev-parse", branch).strip() == given["commit"] == record["wip_commit"]
    assert "given back (helper 1)" in git(kitchen.repo, "log", "-1", "--format=%s", branch)
    (card,) = cards.load(run)
    assert card["question"] == f"“{part['title']}” was given back: the run's check of its work failed ({given['line']}). Who takes it?"
    assert card["source"] == "checks" and card["n"] == 1 and "expected 3, got 2" in card["evidence"]
    assert given["note"] in card["evidence"] and branch in card["evidence"] and card["why_person"] == checks.GIVEN_BACK_WHY
    assert len(list(run.cards.glob("*.json"))) == 1
    text = run.log.read_text()
    assert f"note {given['note']} on {branch}, a card for a person" in text
    assert record["end_reason"] == "checks-failed"


class FakeNight:
    """What `give_back` reads of the runner's `Night`."""

    def __init__(self, tmp, copy, project, skipped=None):
        self.run = layout.RunPaths(tmp / "run")
        self.run.root.mkdir(parents=True, exist_ok=True)
        self.kit = SimpleNamespace(copy=copy, project=project)
        self.skipped, self.said = set(), []

    def say(self, line):
        self.said.append(line)


def a_record(tmp, gone=True, session="sess-1"):
    worktree = tmp / "wt"
    if not gone:
        worktree.mkdir()
    return {"n": 1, "part": {"id": CHOICE_MATCH, "title": "History"}, "branch": "overnight/x/part",
            "worktree": str(worktree), "session": session,
            "checks": [{"round": 2, "results": [{"kind": "tests", "passed": False, "line": FAILING}]}]}


ROUND = {"round": 2, "failing": [FAILING], "passed": False, "results": []}


def turns(root):
    return query(root, "MATCH (t:TalkTurn) RETURN t.id AS id, t.kind AS kind, t.answer AS answer")


SENTENCE = (f"“History” was given back: the run's check of its work failed ({FAILING}). "
            f"Its note is all-nighter-notes/{CHOICE_MATCH}.md in the helper's folder, not committed.")  # its folder is no git repository


def test_talk_gets_one_says_turn_and_giving_back_again_adds_nothing(world, ups, tmp_path):
    with_agents(world, ups)
    night, record = FakeNight(tmp_path, world.laptop, tmp_path), a_record(tmp_path, gone=False)
    checks.give_back(night, record, dict(ROUND))
    (turn,) = turns(world.laptop)
    assert turn["kind"] == "says" and json.loads(turn["answer"])[0][0] == SENTENCE
    links = query(world.laptop, "MATCH (t:TalkTurn)-[r]->(x) RETURN type(r) AS link, x.id AS item")
    assert ("MENTIONS", CHOICE_MATCH) in {(r["link"], r["item"]) for r in links}
    assert not [line for line in night.said if "could not be told" in line]
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["given_back"]["commit"] is None and saved["given_back"]["note"]  # written, not committed
    (card,) = [json.loads(p.read_text()) for p in night.run.cards.glob("*.json")]
    assert "in the helper's folder, not committed" in card["evidence"] and " on overnight/x/part" not in card["evidence"]
    assert [line for line in night.said if "in the helper's folder, not committed, a card for a person" in line]
    checks.give_back(night, json.loads(night.run.helper(1).record.read_text()), dict(ROUND))
    assert len(turns(world.laptop)) == 1 and len(list(night.run.cards.glob("*.json"))) == 1
    assert [line for line in night.said if "could not be told" in line] == []
    assert night.skipped == {CHOICE_MATCH}


def test_a_gone_worktree_makes_no_note_one_log_line_and_still_the_card(world, ups, tmp_path):
    with_agents(world, ups)
    night, record = FakeNight(tmp_path, world.laptop, tmp_path), a_record(tmp_path, gone=True, session="")
    checks.give_back(night, record, dict(ROUND))
    assert [line for line in night.said if "the note was not committed: its folder is gone" in line]
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["given_back"]["commit"] is None and saved["given_back"]["note"] is None
    assert saved["end_reason"] == "checks-failed" and len(list(night.run.cards.glob("*.json"))) == 1
    (turn,) = turns(world.laptop)  # no session: the line rests on the part
    assert "No note was written." in json.loads(turn["answer"])[0][0]


def test_with_talk_off_no_turn_is_recorded(off, world, ups, tmp_path):
    with_agents(world, ups)
    night = FakeNight(tmp_path, world.laptop, tmp_path)
    checks.give_back(night, a_record(tmp_path), dict(ROUND))
    assert turns(world.laptop) == [] and len(list(night.run.cards.glob("*.json"))) == 1
    assert not [line for line in night.said if "Talk" in line]


def test_a_world_that_cannot_take_the_turn_says_so_and_the_card_is_still_made(world, tmp_path):
    night = FakeNight(tmp_path, world.laptop, tmp_path)  # no `up` is running in this copy
    checks.give_back(night, a_record(tmp_path), dict(ROUND))
    (line,) = [line for line in night.said if "the team could not be told in Talk: " in line]
    assert re.match(r"helper 01: the team could not be told in Talk: \S", line)
    assert len(list(night.run.cards.glob("*.json"))) == 1
    assert json.loads(night.run.helper(1).record.read_text())["end_reason"] == "checks-failed"


def test_the_talk_line_cuts_the_headline_first_to_fit(tmp_path):
    long = "x" * 900
    line = checks.talk_line({"id": "p", "title": "History"}, long, "all-nighter-notes/p.md", "overnight/x/p")
    assert len(line) <= talkrecords.SENTENCE_MAX and line.startswith("“History” was given back")
    assert line.endswith("Its note is all-nighter-notes/p.md on overnight/x/p.")


def test_a_round_one_note_says_why_the_helper_was_not_sent_back_and_round_two_says_twice():
    part, record = {"id": "p", "title": "History"}, {"branch": "b"}
    stopping = checks.note_text(part, record, {"round": 1, "failing": ["x"], "not_sent_back": "the run is stopping"}, [], None, "/proj")
    assert "The check failed once, and the run did not send it back: the run is stopping, so the part was given back." in stopping
    other = checks.note_text(part, record, {"round": 1, "failing": ["x"], "not_sent_back": "its folder is gone"}, [], None, "/proj")
    assert "did not send it back: its folder is gone, so" in other and "stopping" not in other
    assert "The check failed twice, so the part was given back." in checks.note_text(part, record, {"round": 2, "failing": ["x"]}, [], None, "/proj")


def test_giving_back_again_writes_no_second_note_and_moves_no_branch(tmp_path, off):
    repo, wt = tmp_path / "repo", tmp_path / "wt"
    repo.mkdir()
    ident = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    git(repo, *ident, "add", ".")
    git(repo, *ident, "commit", "-qm", "one")
    git(repo, "worktree", "add", "-q", "-b", "overnight/x/part", str(wt))
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    checks.give_back(night, record, dict(ROUND))
    first = git(repo, "rev-parse", "overnight/x/part").strip()
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["given_back"]["commit"] == first
    checks.give_back(night, saved, dict(ROUND))
    assert git(repo, "rev-parse", "overnight/x/part").strip() == first
    assert git(repo, "rev-list", "--count", "overnight/x/part").strip() == "2"
    assert json.loads(night.run.helper(1).record.read_text())["given_back"]["commit"] == first


def test_giving_back_a_part_whose_disk_record_holds_a_merge_keeps_the_merge_and_gives_nothing_back(tmp_path):
    night, record = FakeNight(tmp_path, tmp_path, tmp_path), a_record(tmp_path)
    rnd = {**ROUND, "then": "given-back"}
    record["checks"] = [rnd]
    night.run.helper(1).root.mkdir(parents=True)
    layout.write_json(night.run.helper(1).record, {"n": 1, "merge": {"commit": "abc", "at": "t"}})
    checks.give_back(night, record, rnd)
    saved = layout.read_json(night.run.helper(1).record)
    assert saved["merge"]["commit"] == "abc" and "given_back" not in saved and saved.get("end_reason") is None
    assert saved["checks"][0]["then"] == "merged" and record["merge"]["commit"] == "abc"
    assert cards.load(night.run) == [] and night.skipped == set() and night.said == []


def test_a_click_that_wants_the_merge_lock_while_the_note_is_made_waits_until_the_record_is_written(tmp_path, monkeypatch):
    night, record = FakeNight(tmp_path, tmp_path, tmp_path), a_record(tmp_path)
    night.data = {"integration_worktree": str(tmp_path / "integration")}
    paths = night.run.helper(1)
    paths.root.mkdir(parents=True)
    layout.write_json(paths.record, {"n": 1})
    seen = []

    def click():  # a person's Merge click: takes the lock, reads the record, writes its merge
        with merge.merge_lock(tmp_path / "integration"):
            on_disk = layout.read_json(paths.record)
            seen.append(("given_back" in on_disk, on_disk.get("end_reason")))
            layout.write_json(paths.record, {**on_disk, "merge": {"commit": "abc", "at": "t"}})

    thread = threading.Thread(target=click, daemon=True)

    def note(night, record, rnd):  # the click comes while the note is committed
        thread.start()
        thread.join(1.0)
        seen.append(("click waited", thread.is_alive()))
        return "all-nighter-notes/x.md", None, None

    monkeypatch.setattr(checks, "write_note", note)
    checks.give_back(night, record, dict(ROUND))
    thread.join(30)
    assert not thread.is_alive()
    assert seen == [("click waited", True), (True, "checks-failed")]  # the give-back was whole, then the click came
    saved = layout.read_json(paths.record)
    assert saved["merge"]["commit"] == "abc" and saved["given_back"]["note"] == "all-nighter-notes/x.md"


def test_a_merge_that_lands_before_the_give_back_takes_the_lock_means_nothing_is_given_back(tmp_path, monkeypatch):
    night, record = FakeNight(tmp_path, tmp_path, tmp_path), a_record(tmp_path)
    night.data = {"integration_worktree": str(tmp_path / "integration")}
    paths = night.run.helper(1)
    paths.root.mkdir(parents=True)
    layout.write_json(paths.record, {"n": 1})
    monkeypatch.setattr(checks, "write_note", lambda *a: pytest.fail("no note for a merged part"))
    monkeypatch.setattr(checks, "tell_talk", lambda *a: pytest.fail("no Talk turn for a merged part"))
    thread = threading.Thread(target=lambda: checks.give_back(night, record, rnd), daemon=True)
    rnd = dict(ROUND)
    with merge.merge_lock(tmp_path / "integration"):
        thread.start()
        thread.join(1.0)
        assert thread.is_alive()  # the give-back waits for the click's lock
        layout.write_json(paths.record, {"n": 1, "merge": {"commit": "abc", "at": "t"}})
    thread.join(30)
    assert not thread.is_alive()
    saved = layout.read_json(paths.record)
    assert saved["merge"]["commit"] == "abc" and "given_back" not in saved and saved.get("end_reason") is None
    assert rnd["then"] == "merged" and cards.load(night.run) == [] and night.skipped == set() and night.said == []


def a_worktree_with(tmp, plant):
    """A real folder for the helper with `plant(worktree, outside)` run in it, and `outside`, a folder beside it."""
    worktree, outside = tmp / "wt", tmp / "outside"
    worktree.mkdir()
    outside.mkdir()
    plant(worktree, outside)
    return worktree, outside


def plant_note_link(worktree, outside):
    (outside / "target.md").write_text("precious\n", encoding="utf-8")
    (worktree / "all-nighter-notes").mkdir()
    (worktree / "all-nighter-notes" / f"{CHOICE_MATCH}.md").symlink_to(outside / "target.md")


def plant_folder_link(worktree, outside):
    (outside / "target.md").write_text("precious\n", encoding="utf-8")
    (worktree / "all-nighter-notes").symlink_to(outside)


@pytest.mark.parametrize("plant", [plant_note_link, plant_folder_link])
def test_a_link_a_helper_left_where_the_note_goes_is_never_written_through(world, ups, tmp_path, plant, monkeypatch):
    with_agents(world, ups)
    worktree, outside = a_worktree_with(tmp_path, plant)
    night, record = FakeNight(tmp_path, world.laptop, tmp_path), a_record(tmp_path, gone=True)
    record["worktree"] = str(worktree)
    called = []
    real_commit = checks.merge.commit_wip
    monkeypatch.setattr(checks.merge, "commit_wip", lambda *a, **k: called.append(a) or real_commit(*a, **k))
    checks.give_back(night, record, dict(ROUND))
    assert (outside / "target.md").read_text(encoding="utf-8") == "precious\n"
    assert sorted(p.name for p in outside.iterdir()) == ["target.md"]  # nothing new written outside
    assert called == []  # no note was committed
    assert [line for line in night.said if "the note was not committed: a link stands where the note goes" in line]
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["given_back"]["commit"] is None and saved["end_reason"] == "checks-failed"
    assert len(list(night.run.cards.glob("*.json"))) == 1 and len(turns(world.laptop)) == 1
    # the note was refused, so neither the record, the card nor the Talk line names a note
    assert saved["given_back"]["note"] is None
    (card,) = [json.loads(p.read_text()) for p in night.run.cards.glob("*.json")]
    assert "all-nighter-notes" not in json.dumps(card) and "no note was written" in json.dumps(card)
    (turn,) = turns(world.laptop)
    said = json.loads(turn["answer"])[0][0]
    assert "all-nighter-notes" not in said and "Its note is" not in said and "No note was written." in said
    assert not [line for line in night.said if "all-nighter-notes" in line and "note all-nighter" in line]


def give_back_within(night, record, seconds=20):
    """give_back in a daemon thread, so a wait for ever fails the test instead of hanging pytest."""
    done = threading.Event()
    failure = []

    def go():
        try:
            checks.give_back(night, record, dict(ROUND))
        except BaseException as error:  # noqa: BLE001  (shown by the test)
            failure.append(error)
        done.set()

    threading.Thread(target=go, daemon=True).start()
    assert done.wait(seconds), "give_back is stuck: the note write waits for ever"
    assert not failure, failure


def a_repo_with_worktree(tmp):
    repo, wt = tmp / "repo", tmp / "wt"
    repo.mkdir()
    ident = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    git(repo, *ident, "add", ".")
    git(repo, *ident, "commit", "-qm", "one")
    git(repo, "worktree", "add", "-q", "-b", "overnight/x/part", str(wt))
    (wt / "all-nighter-notes").mkdir()
    return repo, wt


def test_a_named_pipe_where_the_note_goes_cannot_stall_the_give_back(tmp_path, off):
    repo, wt = a_repo_with_worktree(tmp_path)
    note = wt / "all-nighter-notes" / f"{CHOICE_MATCH}.md"
    os.mkfifo(note)
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    give_back_within(night, record)
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["end_reason"] == "checks-failed" and night.skipped == {CHOICE_MATCH}
    assert note.is_file() and not stat.S_ISFIFO(note.lstat().st_mode)  # the pipe is replaced by the note
    assert "given back" in note.read_text(encoding="utf-8")
    assert saved["given_back"]["commit"] and saved["given_back"]["note"] == f"all-nighter-notes/{CHOICE_MATCH}.md"
    assert sorted(p.name for p in note.parent.iterdir()) == [note.name]  # no temporary file is left


def test_a_hard_link_where_the_note_goes_never_overwrites_the_file_outside(tmp_path, off):
    repo, wt = a_repo_with_worktree(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("precious\n", encoding="utf-8")
    note = wt / "all-nighter-notes" / f"{CHOICE_MATCH}.md"
    os.link(outside, note)
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    give_back_within(night, record)
    assert outside.read_text(encoding="utf-8") == "precious\n"
    assert "given back" in note.read_text(encoding="utf-8")  # the note itself is written, in a new file
    assert sorted(p.name for p in note.parent.iterdir()) == [note.name]


def test_a_part_id_with_dots_and_slashes_cannot_leave_the_notes_folder():
    assert checks.note_path("../../etc/x") == "all-nighter-notes/etcx.md"
    assert checks.note_path("..") == "all-nighter-notes/part.md"


def test_a_note_that_was_committed_is_said_to_be_on_the_branch_everywhere(tmp_path, off):
    repo, wt = a_repo_with_worktree(tmp_path)
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    give_back_within(night, record)
    saved = json.loads(night.run.helper(1).record.read_text())
    note = saved["given_back"]["note"]
    assert saved["given_back"]["commit"] and note
    (card,) = [json.loads(p.read_text()) for p in night.run.cards.glob("*.json")]
    assert f"note {note} on overnight/x/part" in card["evidence"] and "not committed" not in card["evidence"]
    assert [line for line in night.said if f"note {note} on overnight/x/part, a card for a person" in line]
    part = {"id": "p", "title": "History"}
    assert checks.talk_line(part, "bad", note, "overnight/x/part", True).endswith(f"Its note is {note} on overnight/x/part.")
    said = checks.talk_line(part, "bad", note, "overnight/x/part", False)
    assert said.endswith(f"Its note is {note} in the helper's folder, not committed.")
    long = checks.talk_line({"id": "p", "title": "T" * 300}, "h" * 900, note, "b" * 200, False)
    assert len(long) <= talkrecords.SENTENCE_MAX


def swap_folder_for_a_link(monkeypatch, wt, outside):
    """After the run's link check passes and the folder is made, the helper swaps the folder for a link."""
    real_mkdir = Path.mkdir

    def mkdir(self, *args, **kwargs):
        real_mkdir(self, *args, **kwargs)
        if self == wt / "all-nighter-notes":
            self.rmdir()
            self.symlink_to(outside)

    monkeypatch.setattr(Path, "mkdir", mkdir)


def test_a_folder_swapped_for_a_link_after_the_check_gets_no_note_outside(tmp_path, off, monkeypatch):
    repo, wt = a_repo_with_worktree(tmp_path)
    (wt / "all-nighter-notes").rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    swap_folder_for_a_link(monkeypatch, wt, outside)
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    give_back_within(night, record)
    assert list(outside.iterdir()) == []  # nothing was written through the link
    saved = json.loads(night.run.helper(1).record.read_text())
    assert saved["given_back"]["note"] is None and saved["given_back"]["commit"] is None
    assert [line for line in night.said if "the note was not committed: the note could not be written" in line]


def test_failing_lines_longer_than_the_cards_cut_do_not_push_the_note_off_the_card(tmp_path, off):
    repo, wt = a_repo_with_worktree(tmp_path)
    night = FakeNight(tmp_path, tmp_path, repo)
    record = {**a_record(tmp_path), "worktree": str(wt), "branch": "overnight/x/part"}
    long_lines = [f"step {k} failed: " + "x" * 200 for k in range(1, 5)]
    assert len("; ".join(long_lines)) > cards.EVIDENCE_MAX
    checks.give_back(night, record, {**ROUND, "failing": long_lines})
    saved = json.loads(night.run.helper(1).record.read_text())
    note = saved["given_back"]["note"]
    (card,) = [json.loads(p.read_text()) for p in night.run.cards.glob("*.json")]
    assert card["evidence"].startswith(f"note {note} on overnight/x/part; step 1 failed: ")
