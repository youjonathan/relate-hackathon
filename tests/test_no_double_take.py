"""No part taken twice; a holder that has gone lets go (switch `no_double_take`, docs/holders.md).

Every `up`, hook and claim is a real subprocess against temporary copies; a holder's "program" is a stand-in Python
process (a long test call is a stand-in process that sleeps). No real Claude Code, Codex or OpenCode runs here, and no
model is called."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import claimcheck, holdernote, handout, holders, hooks, keys, switches
from gatekeeper.copy import Copy, install_slip
import test_always_on
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, b64, first
from test_hooks import CHOICE_MATCH, SESSION, claim, folder_of, hook, rows, sign, start, world  # noqa: F401

S2 = "22222222-aaaa-bbbb-cccc-333333333333"
S3 = "33333333-aaaa-bbbb-cccc-444444444444"
NEXT = "choice-laptop-accountsignin"  # the first open leaf part in the plan's order once History is taken
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, switches.ENV, holders.SWITCH)
    monkeypatch.setenv(switches.ENV, holders.SWITCH)


def agent(session, copy="laptop"):
    return hooks.agent_item_id(copy, session)


def works_of(world, session, copy=None):
    q = ("MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) RETURN w.id AS work, c.id AS part")
    return rows(world, q, a=agent(session)) if copy is None else _rows_in(copy, q, a=agent(session, copy.name))


def _rows_in(copy_dir, statement, **params):
    from gatekeeper import sorting
    from gatekeeper.pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=True).stdout


def repo_on_branch(folder, branch="feature-history"):
    folder.mkdir(exist_ok=True)
    git(folder, "init", "-q", "-b", "main")
    git(folder, "config", "user.name", "Emma")
    git(folder, "config", "user.email", "emma@example.invalid")
    (folder / "app.py").write_text("print('clipboard')\n")
    git(folder, "add", "app.py")
    git(folder, "commit", "-q", "-m", "first")
    git(folder, "checkout", "-q", "-b", branch)
    (folder / "history.py").write_text("HISTORY = []\n")
    git(folder, "add", "history.py")
    git(folder, "commit", "-q", "-m", "history list")
    return folder


def began(world, ups, session=SESSION, folder=None):
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"}, session=session, folder=folder)
    assert code == 0, err


def ready(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    return up


def held_by_program(world, session, part, folder):
    """A stand-in program process that starts the session (its session-start hook keeps this process as the session's
    program, as Claude Code's own process is kept) and claims the part, then stays alive, as a helper's program does
    while one long test call runs. Returns the Popen."""
    start = json.dumps({"session_id": session, "cwd": str(folder), "hook_event_name": "SessionStart", "source": "resume"})
    hook_cmd = [sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", "tell",
                "--person", "jonathan"]
    claim_cmd = [sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice", part,
                 "--session", session, "history list"]
    script = ("import subprocess, sys, time\n"
              f"subprocess.run({hook_cmd!r}, input={start!r}, text=True, cwd={str(folder)!r}, capture_output=True)\n"
              f"done = subprocess.run({claim_cmd!r}, cwd={str(folder)!r}, capture_output=True)\n"
              "print('claimed', done.returncode, flush=True)\n"
              "time.sleep(600)\n")
    p = subprocess.Popen([sys.executable, "-c", script], env=ENV, stdout=subprocess.PIPE, text=True, cwd=folder)
    assert p.stdout.readline().split() == ["claimed", "0"]
    assert holders._kept(world.laptop, agent(session))["pid"] == p.pid
    return p


# ---- the reads, pure --------------------------------------------------------------------------

def row(agent_id, name, program, at, part="choice-x-a", work=None):
    return {"agent": agent_id, "name": name, "tool": program, "work": work or f"work-{agent_id}", "at": at,
            "part": part, "title": "History"}


def test_holders_count_only_registered_or_listed_agents_by_their_latest_task():
    a, b, inner = "agent-laptop-" + "a" * 16, "agent-cloud-" + "b" * 16, "agent-laptop-" + "c" * 16
    data = {"works": [row(a, "emma-claude", "claude-code", "2026-12-10T10:00:00Z"),
                      row(b, "matthew-codex-1", "codex", "2026-12-10T10:05:00Z"),
                      row(inner, "inner", "claude-code", "2026-12-10T10:01:00Z")],
            "took": [{"agent": a, "work": f"work-{a}", "at": "2026-12-10T10:00:00Z"},
                     {"agent": b, "work": f"work-{b}", "at": "2026-12-10T10:05:00Z"},
                     {"agent": inner, "work": f"work-{inner}", "at": "2026-12-10T10:01:00Z"}],
            "sessions": [{"agent": a, "session": "s1", "folder": "/w"}, {"agent": b, "session": "s2", "folder": "/v"}],
            "ended": [], "listed": [], "listing_ended": []}
    held = holders.holders(data)["choice-x-a"]
    assert [h["agent"] for h in held] == [a, b]
    assert [h["laptop"] for h in held] == ["laptop", "cloud"]
    data["took"].append({"agent": a, "work": "work-later", "at": "2026-12-10T11:00:00Z"})  # a later task elsewhere
    assert [h["agent"] for h in holders.holders(data)["choice-x-a"]] == [b]
    data["ended"].append({"agent": b, "at": "2026-12-10T12:00:00Z"})
    assert holders.holders(data)["choice-x-a"][0]["ended"] is True


def test_held_by_two_says_why_in_one_line():
    a = {"agent": "a", "name": "emma-claude", "program": "claude-code", "laptop": "laptop", "listed": False}
    b = {"agent": "b", "name": "matthew-codex-1", "program": "codex", "laptop": "cloud", "listed": False}
    j = {"agent": "j", "name": "jonathan-opencode", "program": "opencode", "laptop": "laptop", "listed": False}
    c = {**a, "agent": "c", "name": "emma-claude-2"}
    assert holders.why_two([a]) is None
    assert holders.why_two([a, b]) == holders.WHY_APART.format(a="emma-claude (laptop)", b="matthew-codex-1 (cloud)")
    assert holders.why_two([a, {**j, "listed": True}]) == holders.WHY_NO_HOOKS.format(a="jonathan-opencode (laptop)")
    assert holders.why_two([a, j]) == holders.WHY_SAME_TIME  # OpenCode's plugin runs the claim check too
    assert holders.why_two([a, c]) == holders.WHY_SAME_TIME
    assert all("\n" not in w for w in (holders.WHY_APART, holders.WHY_NO_HOOKS, holders.WHY_SAME_TIME))


def test_a_claim_keeps_no_wrapper_and_never_replaces_the_session_starts_process(tmp_path, monkeypatch):
    a = "agent-laptop-" + "a" * 16
    tree = {10: ("make", 9, "s10"), 9: ("bash", 8, "s9"), 8: ("claude", 1, "s8")}  # claude > bash > make > the claim
    real = holders._proc_stat
    monkeypatch.setattr(holders, "_proc_stat", lambda pid: tree.get(pid, holders.GONE))
    assert holders.program_process(10)["pid"] == 10  # the session-start hook's walk takes the first non-shell
    assert holders.program_process(10, known_only=True) == {"pid": 8, "started": "s8", "name": "claude"}
    monkeypatch.setattr(holders, "_proc_stat", real)
    holders.remember_process(tmp_path, a, {"pid": os.getpid(), "started": "x", "name": "claude"})
    holders.remember_process(tmp_path, a, {"pid": 1234, "started": "y", "name": "claude"}, replace=False)
    assert holders._kept(tmp_path, a)["pid"] == os.getpid()


def test_a_process_that_cannot_be_looked_at_is_not_gone(tmp_path, monkeypatch):
    a = "agent-laptop-" + "a" * 16
    holders.remember_process(tmp_path, a, {"pid": 4242, "started": "x"})
    monkeypatch.setattr(holders, "_proc_stat", lambda pid: holders.UNKNOWN)
    assert holders.process_gone(tmp_path, a) is False
    monkeypatch.setattr(holders, "_proc_stat", lambda pid: holders.GONE)
    assert holders.process_gone(tmp_path, a) is True


def test_no_note_goes_on_an_all_nighter_branch(tmp_path):
    folder = repo_on_branch(tmp_path / "work", "overnight/r1/01-history")
    assert not holdernote.may_write(folder, "overnight/r1/01-history")


def test_a_process_kept_is_gone_only_when_it_has_ended(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        holders.remember_process(tmp_path, "agent-laptop-" + "a" * 16, {"pid": p.pid, "started": holders._proc_stat(p.pid)[2]})
        assert holders.process_gone(tmp_path, "agent-laptop-" + "a" * 16) is False
    finally:
        p.kill()
        p.wait()
    assert holders.process_gone(tmp_path, "agent-laptop-" + "a" * 16) is True
    assert holders.process_gone(tmp_path, "agent-laptop-" + "b" * 16) is False  # nothing kept: never a guess
    holders.remember_process(tmp_path, "agent-laptop-" + "c" * 16, {"pid": os.getpid(), "started": "not the start"})  # noqa
    assert holders.process_gone(tmp_path, "agent-laptop-" + "c" * 16) is True  # the id is a later process's


def test_the_program_process_skips_shells(tmp_path):
    script = tmp_path / "ask.py"
    script.write_text("import json\nfrom gatekeeper import holders\nprint(json.dumps(holders.program_process()))\n")
    out = subprocess.run([shutil.which("sh"), "-c", f"{sys.executable} {script}; true"], capture_output=True, text=True,
                         env=ENV)  # the shell stays the parent; the program above it is this test's process
    assert json.loads(out.stdout)["pid"] == os.getpid(), out.stderr


def test_a_note_goes_on_the_branch_without_touching_the_working_files(tmp_path):
    folder = repo_on_branch(tmp_path / "work")
    (folder / "history.py").write_text("HISTORY = ['unsaved']\n")  # a change still in the working folder
    before = git(folder, "status", "--porcelain")
    commit = holdernote.write_on_branch(folder, "feature-history", ".given-back/p.md", "# note\n", "Given back: p")
    assert commit and git(folder, "rev-parse", "feature-history").strip() == commit
    assert git(folder, "show", "feature-history:.given-back/p.md") == "# note\n"
    assert git(folder, "status", "--porcelain") == before  # the note is in the index too; the unsaved change stays
    assert (folder / "history.py").read_text() == "HISTORY = ['unsaved']\n"
    assert not holdernote.may_write(folder, "main") and not holdernote.may_write(folder, None)
    assert holdernote.may_write(folder, "feature-history")


def test_the_note_says_what_the_record_knows():
    text = holdernote.note_text({"part": "choice-laptop-history", "part_title": "History", "holder": "emma-claude",
                               "program": "claude-code", "laptop": "laptop", "since": "2026-12-10T10:00:00Z",
                               "gone": "process", "at": "2026-12-10T11:00:00Z", "branch": "feature-history",
                               "commit": "abc1234 history list", "files": ["src/history.py"], "tests": None})
    for words in ("# Given back: History", "emma-claude", "its program is no longer running", "feature-history",
                  "abc1234 history list", "Last test results: none recorded", "- src/history.py"):
        assert words in text


# ---- the claim, end to end -----------------------------------------------------------------------

def test_a_second_claim_from_another_helper_is_turned_away_and_offered_the_next_part(world, ups, on):
    ready(world, ups)
    began(world, ups, SESSION)
    assert claim(world, CHOICE_MATCH, "history list").returncode == 0
    began(world, ups, S2)
    done = claim(world, CHOICE_MATCH, "history again", session=S2)
    assert done.returncode == 1
    said = done.stderr + done.stdout
    assert '"History" is already taken:' in said and "has held it since" in said
    assert "so your task was not recorded" in said
    assert f"The next part ready is \"Account sign-in\" ({NEXT})" in said
    assert f"--choice {NEXT}" in said
    assert works_of(world, S2) == []  # not recorded as work
    line = rows(world, "MATCH (a:Agent {id: $a})-[:DECIDED]->(d:Decided) RETURN d.chose AS chose, d.why AS why",
                a=agent(S2))
    assert len(line) == 1 and line[0]["chose"].startswith("Left History to") and "turned away" in line[0]["why"]
    assert claim(world, NEXT, "sign-in screen", session=S2).returncode == 0  # the offered part is free
    assert claim(world, CHOICE_MATCH, "history, more", session=SESSION).returncode == 0  # the holder itself goes on


def test_the_claim_check_asks_up_and_reads_the_same_without_it(world, ups, on):
    # A claim asks the running `up` (no read-only server of its own to start: a run's claims come one after another);
    # with `up` down it reads the graph itself, and both answers are the same.
    ready(world, ups)
    began(world, ups, SESSION)
    assert claim(world, CHOICE_MATCH, "history list").returncode == 0
    from gatekeeper import claimcheck
    from gatekeeper.pagedata import ReadOnlyConnection
    answer = hooks.Gate(world.laptop).call({"op": "holders", "part": CHOICE_MATCH})
    assert answer["ok"] and [h["agent"] for h in answer["held"]] == [agent(SESSION)] and answer["title"] == "History"
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        direct = claimcheck.facts(conn, CHOICE_MATCH)
    finally:
        conn.close()
    assert {k: answer[k] for k in direct} == direct   # `carried` is part of the answer with fresh_helper on
    down = hooks.Gate(world.laptop)
    down.down = True
    assert claimcheck._read(world.laptop, CHOICE_MATCH, down) == direct


def test_with_the_switch_off_the_second_take_happens_as_before(world, ups, no_double_take_off):
    ready(world, ups)
    began(world, ups, SESSION)
    began(world, ups, S2)
    assert claim(world, CHOICE_MATCH, "history list").returncode == 0
    assert claim(world, CHOICE_MATCH, "history again", session=S2).returncode == 0
    assert not (world.laptop / holders.FOLDER).exists()


def test_an_ended_sessions_claim_is_freed_and_its_part_given_back_with_a_note(world, ups, on):
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    assert claim(world, CHOICE_MATCH, "history list", folder=folder).returncode == 0
    hook(world, "PostToolUse", folder=folder, extra={"tool_name": "Write", "tool_input": {"file_path": str(folder / "history.py")},
                                                     "tool_response": {"filePath": str(folder / "history.py")}})
    _, code, err = hook(world, "SessionEnd", extra={"reason": "logout"}, folder=folder)
    assert code == 0, err
    done = holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z")
    assert [(d["agent"], d["part"], d["gone"], d["note"]) for d in done] == [(agent(SESSION), CHOICE_MATCH, "ended", "branch")]
    note = git(folder, "show", f"feature-history:.given-back/{CHOICE_MATCH}.md")
    assert "its session ended" in note and "feature-history" in note and "history list" in note
    assert holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z") == []  # once
    began(world, ups, S2, folder)
    assert claim(world, CHOICE_MATCH, "history, picked up", session=S2, folder=folder).returncode == 0


def test_a_holder_whose_program_is_gone_lets_go_and_the_next_claim_takes_it(world, ups, on):
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    p = held_by_program(world, SESSION, CHOICE_MATCH, folder)
    p.kill()
    p.wait()
    began(world, ups, S2, folder)
    done = claim(world, CHOICE_MATCH, "history, picked up", session=S2, folder=folder)
    assert done.returncode == 0, done.stderr
    assert rows(world, "MATCH (a:Agent {id: $a})-[:ENDED]->(e:Ended) RETURN e.id AS id", a=agent(SESSION))
    assert "its program is no longer running" in git(folder, "show", f"feature-history:.given-back/{CHOICE_MATCH}.md")


def test_a_holder_inside_a_25_minute_test_call_is_not_freed(world, ups, on):
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    p = held_by_program(world, SESSION, CHOICE_MATCH, folder)  # its program runs one long test call
    try:
        # 25 minutes with no hook: the busy mark and the kept process are that old (longer than BUSY_STALE and than
        # the All-Nighter's default test limit of 20 minutes); only the clock says so, the process still runs
        quiet = time.time() - 25 * 60
        state = folder / hooks.STATE_DIR / f"{hooks.sha16(SESSION)}.json"
        data = json.loads(state.read_text())
        data["busy"] = quiet
        state.write_text(json.dumps(data))
        kept = holders.proc_path(world.laptop, agent(SESSION))
        kept.write_text(json.dumps({**json.loads(kept.read_text()), "at": quiet}))
        assert 25 * 60 > hooks.BUSY_STALE
        assert holdernote.sweep(world.laptop, "laptop", hooks.Gate(world.laptop), ended_since="2000-01-01T00:00:00Z") == []
        began(world, ups, S2, folder)
        done = claim(world, CHOICE_MATCH, "history again", session=S2, folder=folder)
        assert done.returncode == 1 and "is already taken" in done.stderr
        assert not rows(world, "MATCH (a:Agent {id: $a})-[:ENDED]->(e:Ended) RETURN e.id AS id", a=agent(SESSION))
        assert git(folder, "ls-tree", "feature-history", ".given-back") == ""
    finally:
        p.kill()
        p.wait()


def test_up_lets_go_of_a_gone_holder_by_itself(world, ups, on, monkeypatch):
    monkeypatch.setitem(ENV, holders.EVERY_ENV, "1")  # `up` looks every minute; this test's `up` every second
    folder = repo_on_branch(world.tmp / "work")
    ready(world, ups)
    began(world, ups, SESSION, folder)
    p = held_by_program(world, SESSION, CHOICE_MATCH, folder)
    p.kill()
    p.wait()
    wait_for(lambda: rows(world, "MATCH (a:Agent {id: $a})-[:ENDED]->(e:Ended) RETURN e.id AS id", a=agent(SESSION)),
             "up to free the gone holder")
    wait_for(lambda: git(folder, "ls-tree", "--name-only", "-r", "feature-history", ".given-back"), "the note on the branch")
    from gatekeeper.overnight import plan
    taken = {p["id"]: p["taken_by"] for p in plan.read_plan(world.laptop)["parts"]}
    assert taken[CHOICE_MATCH] is None  # given back to open


# ---- what it cannot stop: two copies apart --------------------------------------------------------

def cloud_ready(world):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{C}"\nversion = 2\nkey = "{b64(world.helper_keys[C][1])}"\ncopy = "cloud"\n'
            f"allow = [\n{lines}]\n").encode()
    for root in (world.cloud, world.laptop):  # each copy re-checks the other's records against the slip it holds
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))


def cloud_hook(world, event, session, extra=None):
    folder = world.tmp / "cloud-work"
    folder.mkdir(exist_ok=True)
    data = {"session_id": session, "cwd": str(folder), "hook_event_name": event, **(extra or {})}
    return subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.cloud), "--mode", "tell",
                           "--person", "matthew"], input=json.dumps(data), capture_output=True, text=True, cwd=folder,
                          env=ENV, timeout=120)


def cloud_claim(world, part, title, session):
    folder = world.tmp / "cloud-work"
    return subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.cloud), "--choice", part,
                           "--session", session, title], capture_output=True, text=True, cwd=folder, env=ENV, timeout=120)


def _shared_took(path) -> bool:
    """True once the file holds a TOOK link: a claim is three records (the Work, its SERVES link, its TOOK link) and
    `up` shares what it has at each round, so a file with the Work alone is a claim cut short."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return False
    return any((json.loads(l).get("action") or {}).get("link") == "TOOK" for l in lines if l.strip())


def carry(src_shared, copy_name, dst_shared):
    shutil.copyfile(src_shared / f"{copy_name}.jsonl", dst_shared / f"{copy_name}.jsonl")


def test_two_copies_apart_are_shown_as_held_by_two(world, ups, on):
    cloud_ready(world)
    apart = world.tmp / "shared-cloud"
    apart.mkdir()
    up = ups(world.laptop, world.shared, L, every="0.5").ready()
    sign(world, up, first())
    wait_for(lambda: (world.shared / "laptop.jsonl").exists() and "version-laptop-v1" in (world.shared / "laptop.jsonl").read_text(),
             "the laptop to share version 1")
    carry(world.shared, "laptop", apart)
    ups(world.cloud, apart, C, every="0.5").ready()
    wait_for(lambda: _rows_in(world.cloud, "MATCH (c:Choice {id: $c}) RETURN c.id AS id", c=CHOICE_MATCH),
             "the cloud copy to take version 1")
    began(world, ups, SESSION)
    assert claim(world, CHOICE_MATCH, "history list").returncode == 0
    assert cloud_hook(world, "SessionStart", S2, {"source": "startup"}).returncode == 0
    done = cloud_claim(world, CHOICE_MATCH, "history on the cloud", S2)
    assert done.returncode == 0, done.stderr  # apart: the cloud copy cannot see the laptop's claim
    wait_for(lambda: _shared_took(apart / "cloud.jsonl"), "the cloud to share its whole claim")
    carry(apart, "cloud", world.shared)
    wait_for(lambda: len(holders.read(world.laptop).get(CHOICE_MATCH, [])) == 2, "the laptop to see both holders")
    out = subprocess.run([sys.executable, "-m", "gatekeeper.holders", str(world.laptop), "--json"], capture_output=True,
                         text=True, env=ENV, timeout=120)
    part = next(p for p in json.loads(out.stdout)["parts"] if p["part"] == CHOICE_MATCH)
    assert sorted(h["laptop"] for h in part["holders"]) == ["cloud", "laptop"]
    assert part["why"] and "two laptops whose copies had not swapped records yet" in part["why"]
    text = subprocess.run([sys.executable, "-m", "gatekeeper.holders", str(world.laptop)], capture_output=True,
                          text=True, env=ENV, timeout=120).stdout
    assert "held by 2:" in text

    # a person's hand-out still decides: Jonathan hands History to the cloud copy; a new laptop helper is turned away
    handout.record(world.laptop, CHOICE_MATCH, "cloud", "Matthew is on it", by="jonathan")
    began(world, ups, S3)
    done = claim(world, CHOICE_MATCH, "history, a third", session=S3)
    assert done.returncode == 1 and "Jonathan handed \"History\" to laptop cloud" in done.stderr


def test_the_agents_screen_marks_a_part_held_by_two_with_the_line():
    from gatekeeper import agentroutes
    sessions = [{"session": "s1", "name": "emma-claude", "program": "claude-code", "laptop": "laptop",
                 "task": {"serves": [{"id": "p"}]}},
                {"session": "s2", "name": "matthew-codex-1", "program": "codex", "laptop": "cloud",
                 "task": {"serves": [{"id": "p"}]}}]
    working = agentroutes.working_by_part(sessions)
    assert agentroutes.working_why(working["p"]) == holders.WHY_APART.format(a="emma-claude (laptop)",
                                                                             b="matthew-codex-1 (cloud)")
