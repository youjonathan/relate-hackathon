"""Sessions recorded by the hooks, and the read (docs/sessions.md): hook JSON fed to `run` against a
real running `up` in temporary folders, then `python -m gatekeeper.sessions` as a subprocess while `up`
runs. Every `up` and hook is a real subprocess, stopped by its process id. No real Claude Code or
Codex runs here."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import hooks, kindsupgrade, keys
from gatekeeper import kinds as kinds_mod
from gatekeeper.copy import Copy, install_slip
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN, b64, first, second
import test_changes
from test_codex_hooks import CS, chook, project
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, claim, folder_of, hook, rows, sign, start,  # noqa: F401
                        write_tool, world)

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
TOKEN = "tok-SECRET-0123456789-never-recorded"
S2 = "22222222-aaaa-bbbb-cccc-333333333333"
S3 = "33333333-aaaa-bbbb-cccc-444444444444"
SESSION_LINES = ("add Session (session, reach, folder)", "link Agent REGISTERED Session",
                 "add Ended (at)", "link Agent ENDED Ended")


@pytest.fixture(autouse=True)
def no_messaging_variables(monkeypatch):
    """The hooks' environment holds none of the session-messaging variables unless a test sets them
    (this test may itself run inside a Claude Code session that has them)."""
    for name in ("CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
                 "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_PID"):
        monkeypatch.delitem(ENV, name, raising=False)


def own(session=SESSION, host=None, sock=None, pid="4242", attended="1"):
    """The environment of a Claude Code session's own hook: its session id, whether a person is attending,
    its process id, and (when given) the desktop app's session id and the messaging socket."""
    env = {"CLAUDE_CODE_SESSION_ID": session, "CLAUDE_CODE_SESSION_ATTENDED": attended, "CLAUDE_PID": pid}
    if host:
        env["CLAUDE_CODE_HOST_SESSION_ID"] = host
    if sock:
        env["CLAUDE_CODE_MESSAGING_SOCKET"] = sock
    return env


def agent(session=SESSION, inner=""):
    return hooks.agent_item_id("laptop", session, inner)


def sessions_of(world):
    return rows(world, "MATCH (a:Agent)-[:REGISTERED]->(s:Session) "
                       "RETURN a.id AS agent, s.id AS item, s.session AS session, s.reach AS reach, "
                       "s.folder AS folder ORDER BY agent")


def ended_of(world):
    return rows(world, "MATCH (a:Agent)-[:ENDED]->(e:Ended) RETURN a.id AS agent, e.id AS item, e.at AS at "
                       "ORDER BY agent")


def begin(world, ups, session=SESSION, env=None):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"}, session=session, env=env)
    assert code == 0, err
    return up


def read(world, *args, check=True):
    done = subprocess.run([sys.executable, "-m", "gatekeeper.sessions", str(world.laptop), *args],
                          capture_output=True, text=True, env=ENV, timeout=120)
    if check:
        assert done.returncode == 0, done.stderr
    return done


def install_slip_without(world, dropped, version=3):
    """A newer slip for the laptop's helper that lacks the lines named in `dropped` (an older code's)."""
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES if a not in dropped)
    data = (f'helper = "{L}"\nversion = {version}\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))


# ---- the kinds file only adds -----------------------------------------------------------------

def old_team_text() -> str:
    """kinds/team.toml as it was before the Session and Ended kinds: those two tables and two links cut out."""
    text = re.sub(r"# a running AI coding session.*?\[kinds\.Ended\]\nfields = \[[^\n]*\n\n", "", TEAM_FILE.read_text(), flags=re.S)
    return re.sub(r"\nREGISTERED = [^\n]*\nENDED +=[^\n]*", "", text)


def test_the_kinds_file_only_adds_the_session_and_ended_kinds():
    new = kinds_mod.load(TEAM_FILE)
    old_text = old_team_text()
    assert old_text != TEAM_FILE.read_text()
    old = kinds_mod.loads(old_text.encode(), "old team.toml")
    assert "Session" not in old.fields and "Ended" not in old.fields and "REGISTERED" not in old.links
    assert kindsupgrade.problems(old, new) == []
    added = kindsupgrade.additions(old, new)
    assert any("Session" in a for a in added) and any("Ended" in a for a in added), added
    assert any("REGISTERED" in a for a in added) and any("ENDED" in a for a in added), added
    assert kindsupgrade.problems(new, old) != []  # the other way round it removes things
    assert set(new.fields["Session"]) == {"session", "reach", "folder"} and set(new.fields["Ended"]) == {"at"}
    assert new.links["REGISTERED"] == {("Agent", "Session")} and new.links["ENDED"] == {("Agent", "Ended")}
    for kind in old.fields:  # no field was added to a kind that was already there
        assert new.fields[kind] == old.fields[kind], kind


def test_the_slip_lines_for_sessions_are_in_the_hooks_list():
    assert set(SESSION_LINES) <= set(hooks.SLIP_LINES)
    new = kinds_mod.load(TEAM_FILE)
    assert hooks.kinds_allow_sessions(new)
    assert not hooks.kinds_allow_sessions(kinds_mod.shop())


# ---- registration -----------------------------------------------------------------------------

def test_claude_code_registers_a_session_with_its_own_socket_as_reach_before_the_host_id(world, ups):
    env = own(host="local_abc-123", sock="/tmp/cc-socks/4242.sock")
    up = begin(world, ups, env=env)
    got = sessions_of(world)
    assert got == [{"agent": agent(), "item": hooks.session_item_id("laptop", agent()), "session": SESSION,
                    "reach": "uds:/tmp/cc-socks/4242.sock", "folder": str(folder_of(world).resolve())}], got
    # once per session: later moments add nothing, even with other reach variables
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}), ("PostToolUse", write_tool(folder_of(world) / "a.py"))):
        assert hook(world, event, extra=extra, env=own(host="other"))[1] == 0
    assert sessions_of(world) == got
    assert rows(world, "MATCH (:Agent)-[r:REGISTERED]->(:Session) RETURN count(r) AS n") == [{"n": 1}]
    up.stop()


def test_claude_code_without_the_host_id_uses_the_messaging_socket(world, ups):
    up = begin(world, ups, env=own(sock="/tmp/cc-socks/4242.sock"))
    assert [s["reach"] for s in sessions_of(world)] == ["uds:/tmp/cc-socks/4242.sock"]
    up.stop()


@pytest.mark.parametrize("env, reach", [
    # a `claude -p` helper started from a desktop session: the host id is its parent's, the socket its own
    (own(host="local_parent", sock="/tmp/cc-socks/4242.sock", attended="0"), "uds:/tmp/cc-socks/4242.sock"),
    # with no socket of its own, an attended session's host id is its address
    (own(host="local_h"), "local_h"),
    (own(host="local_h", sock="/tmp/cc-socks/9999.sock"), "local_h"),
    # unattended with no socket of its own: nothing it can truthfully give
    (own(host="local_parent", attended="0"), ""),
    # a socket whose name is another process's: not this session's
    (own(sock="/tmp/cc-socks/9999.sock"), ""),
    # variables that belong to another session
    ({**own(host="local_x", sock="/tmp/cc-socks/4242.sock"), "CLAUDE_CODE_SESSION_ID": "someone-else"}, ""),
    ({k: v for k, v in own(host="local_x").items() if k != "CLAUDE_CODE_SESSION_ID"}, ""),
])
def test_a_variable_counts_only_for_the_session_that_owns_it(world, ups, env, reach):
    """Evidence in docs/sessions.md, "Nested sessions": a child session inherits its parent's variables."""
    up = begin(world, ups, env=env)
    assert [(s["reach"] or "") for s in sessions_of(world)] == [reach]
    up.stop()


def test_claude_code_with_neither_has_an_empty_reach(world, ups):
    up = begin(world, ups)
    got = sessions_of(world)
    assert len(got) == 1 and (got[0]["reach"] or "") == "", got
    up.stop()


def test_codex_registers_with_its_thread_id_as_reach(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", extra={"source": "startup"})
    assert code == 0, err
    got = sessions_of(world)
    cx_agent = hooks.agent_item_id("laptop", CS)
    assert got == [{"agent": cx_agent, "item": hooks.session_item_id("laptop", cx_agent), "session": CS,
                    "reach": f"codex-thread:{CS}", "folder": str(project(world)[0].resolve())}], got
    up.stop()


def test_an_inner_helper_gets_no_session_item(world, ups):
    up = begin(world, ups)
    out, code, err = hook(world, "PostToolUse", extra={**write_tool(folder_of(world) / "i.py"), "agent_id": "sub1",
                                                       "agent_type": "Explore"})
    assert code == 0, err
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.id AS id", a=agent(inner="sub1")) != []  # it is an Agent
    assert [s["agent"] for s in sessions_of(world)] == [agent()]  # but only the main session is registered
    hook(world, "SessionEnd", extra={"agent_id": "sub1"})
    assert [e["agent"] for e in ended_of(world)] == []
    up.stop()


@pytest.mark.parametrize("dropped", [SESSION_LINES, SESSION_LINES[:2], SESSION_LINES[2:], SESSION_LINES[:1]])
def test_an_older_slip_behaves_as_before(world, ups, dropped):
    install_slip_without(world, dropped)
    up = begin(world, ups)
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go"})[1] == 0
    out, code, err = hook(world, "SessionEnd", extra={"reason": "other"})
    assert out is None and code == 0 and err == ""
    assert sessions_of(world) == [] and ended_of(world) == []
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.tool AS tool", a=agent()) == [{"tool": "claude-code"}]
    assert not (world.laptop / "refusals.jsonl").exists() or (world.laptop / "refusals.jsonl").read_text() == ""
    assert not (world.laptop / "pending.jsonl").exists()
    up.stop()


def test_older_kinds_behave_as_before(tmp_path, monkeypatch, ups):
    """A copy made with the team's kinds before Session and Ended: its helper slip cannot hold the new lines."""
    old = tmp_path / "old-team.toml"
    old.write_text(old_team_text())
    assert "Session" not in kinds_mod.load(old).fields
    monkeypatch.setattr(test_changes, "TEAM_FILE", old)
    w = test_changes.World(tmp_path)
    try:
        install_slip_without(w, SESSION_LINES, version=2)
        up = start(w, ups)
        sign(w, up, first())
        assert hook(w, "SessionStart", extra={"source": "startup"})[1] == 0
        assert hook(w, "UserPromptSubmit", extra={"prompt": "go"})[1] == 0
        assert hook(w, "SessionEnd", extra={})[0] is None
        assert rows(w, "MATCH (a:Agent {id: $a}) RETURN a.tool AS tool", a=agent()) == [{"tool": "claude-code"}]
        assert not (w.laptop / "refusals.jsonl").exists() or (w.laptop / "refusals.jsonl").read_text() == ""
        done = subprocess.run([sys.executable, "-m", "gatekeeper.sessions", str(w.laptop)], capture_output=True,
                              text=True, env=ENV, timeout=120)
        assert done.returncode == 0 and "no Session" in done.stdout, done
        up.stop()
    finally:
        w.close_all()


# ---- the end ----------------------------------------------------------------------------------

def test_session_end_adds_an_ended_item_and_nothing_else(world, ups):
    up = begin(world, ups)
    before = rows(world, "MATCH (n) RETURN count(n) AS n")[0]["n"]
    out, code, err = hook(world, "SessionEnd", extra={"reason": "prompt_input_exit"})
    assert out is None and code == 0 and err == ""
    got = ended_of(world)
    assert [e["agent"] for e in got] == [agent()] and got[0]["item"] == hooks.ended_item_id("laptop", agent())
    assert got[0]["at"]
    assert rows(world, "MATCH (n) RETURN count(n) AS n")[0]["n"] == before + 1
    assert hook(world, "SessionEnd", extra={"reason": "other"})[1] == 0  # again: nothing more
    assert len(ended_of(world)) == 1
    up.stop()


def test_with_every_switch_off_a_closed_session_is_recorded_as_ended_and_is_no_longer_listed_running(world, ups, monkeypatch):
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON", raising=False)  # the switches are off for the hooks and for `up`
    up = begin(world, ups)
    assert chook(world, "SessionStart", extra={"source": "startup"})[1] == 0
    assert read(world).stdout.startswith("2 sessions running in laptop:")
    assert hook(world, "SessionEnd", extra={"reason": "prompt_input_exit"})[1] == 0
    assert chook(world, "SessionEnd")[1] == 0
    assert sorted(e["agent"] for e in ended_of(world)) == sorted([agent(), hooks.agent_item_id("laptop", CS)])
    done = read(world)
    assert done.stdout.startswith("0 sessions running in laptop:"), done.stdout
    up.stop()


def test_codex_session_end_adds_an_ended_item(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    assert chook(world, "SessionStart", extra={"source": "startup"})[1] == 0
    out, code, err = chook(world, "SessionEnd")
    assert out is None and code == 0 and err == ""
    assert [e["agent"] for e in ended_of(world)] == [hooks.agent_item_id("laptop", CS)]
    up.stop()


def test_session_end_with_the_gatekeeper_down_is_noted_and_taken_in_later(world, ups):
    up = begin(world, ups)
    assert up.stop() == 0
    out, code, err = hook(world, "SessionEnd", extra={})
    assert out is None and code == 0 and err == ""
    lines = [json.loads(l)["request"]["request"] for l in (world.laptop / "pending.jsonl").read_text().splitlines()]
    assert [(l["action"], l.get("kind") or l.get("link")) for l in lines] == [("add_item", "Ended"), ("add_link", "ENDED")]
    up2 = start(world, ups)
    notes = wait_for(lambda: up2.call({"op": "status"})["status"]["notes"], "notes")
    assert notes["taken"] == 2 and notes["refused"] == 0, notes
    assert [e["agent"] for e in ended_of(world)] == [agent()]
    up2.stop()


def test_a_session_registered_while_down_is_noted_and_taken_in_later(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    assert up.stop() == 0
    assert hook(world, "SessionStart", extra={"source": "startup"}, env=own(host="local_down"))[1] == 0
    lines = [json.loads(l)["request"]["request"] for l in (world.laptop / "pending.jsonl").read_text().splitlines()]
    assert [(l["action"], l.get("kind") or l.get("link")) for l in lines] == [
        ("add_item", "Agent"), ("add_item", "Session"), ("add_link", "REGISTERED")]
    up2 = start(world, ups)
    notes = wait_for(lambda: up2.call({"op": "status"})["status"]["notes"], "notes")
    assert notes["taken"] == 3 and notes["refused"] == 0, notes
    assert [s["reach"] for s in sessions_of(world)] == ["local_down"]
    up2.stop()


# ---- the token is never recorded --------------------------------------------------------------

def test_the_messaging_token_appears_nowhere(world, ups):
    env = {**own(host="local_tok", sock="/tmp/cc-socks/4242.sock"), "CLAUDE_CODE_MESSAGING_TOKEN": TOKEN,
           "ANTHROPIC_API_KEY": TOKEN, "CLAUDE_CODE_OAUTH_TOKEN": TOKEN}
    up = begin(world, ups, env=env)
    outputs = []
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}), ("PostToolUse", write_tool(folder_of(world) / "a.py")),
                         ("SessionEnd", {})):
        outputs.append(hook(world, event, extra=extra, env=env))
    sign(world, up, second())
    outputs.append(hook(world, "UserPromptSubmit", extra={"prompt": "again"}, env=env))
    outputs.append(chook(world, "SessionStart", extra={"source": "startup"}, env=env))
    outputs.append(chook(world, "SessionEnd", env=env))
    for flags in ((), ("--all",), ("--json", "--all"), ("--show-query",)):
        done = read(world, *flags)
        outputs.append((done.stdout, done.returncode, done.stderr))
    up.stop()
    assert TOKEN.encode() not in json.dumps(outputs, default=str).encode()
    found = []
    for root in (world.laptop, world.shared, folder_of(world), project(world)[0]):
        for path in Path(root).rglob("*"):
            if path.is_file() and not path.is_symlink():
                try:
                    if TOKEN.encode() in path.read_bytes():
                        found.append(str(path))
                except OSError:
                    pass
    assert found == []
    assert not (folder_of(world) / ".claude" / "relate-hooks").exists() or all(
        TOKEN not in p.read_text() for p in (folder_of(world) / ".claude" / "relate-hooks").rglob("*") if p.is_file())


# ---- the read ---------------------------------------------------------------------------------

def three_sessions(world, ups, tmp_socket):
    """`up` running; version 1 signed; a Claude Code session on the copy alerts part (with a socket file), one on
    the history part that has ended, and a Codex session with no task; then version 2 (drops the copy alerts part)."""
    up = start(world, ups)
    sign(world, up, first())
    assert hook(world, "SessionStart", extra={"source": "startup"}, env=own(sock=str(tmp_socket)))[1] == 0
    assert claim(world, CHOICE_DRAG, "alert handles").returncode == 0
    assert hook(world, "SessionStart", extra={"source": "startup"}, session=S2,
                env=own(session=S2, host="local_s2"))[1] == 0
    assert claim(world, CHOICE_MATCH, "matching tables", session=S2).returncode == 0
    assert chook(world, "SessionStart", extra={"source": "startup"})[1] == 0
    sign(world, up, second())
    return up


def test_the_read_lists_running_sessions_with_their_task_and_what_they_have_not_heard(world, ups, tmp_path):
    sock = tmp_path / "4242.sock"
    sock.write_text("")
    up = three_sessions(world, ups, sock)
    assert hook(world, "SessionEnd", extra={}, session=S2)[1] == 0
    done = read(world)
    lines = done.stdout.splitlines()
    assert lines[0] == "2 sessions running in laptop:" and lines[-1].startswith("A session that crashed leaves no Ended record")
    work, cx = [l for l in lines if l.startswith("  ")]
    assert "work 11111111" in work and "program claude-code" in work and "laptop laptop" in work
    assert f"folder {folder_of(world).resolve()}" in work and f"reach uds:{sock} (socket file exists)" in work
    assert "task 'alert handles' serving 'Copy alerts'" in work and "has not heard version-laptop-v2" in work
    assert "program codex" in cx and f"reach codex-thread:{CS}" in cx and "task none taken" in cx
    assert "local_s2" not in done.stdout  # it ended
    sock.unlink()
    assert "(socket file missing)" in read(world).stdout
    everything = read(world, "--all").stdout
    assert "3 sessions running and ended in laptop:" in everything
    ended = [l for l in everything.splitlines() if "local_s2" in l]
    assert len(ended) == 1 and "ended at " in ended[0] and "task 'matching tables' serving 'History'" in ended[0]
    up.stop()


def test_the_read_with_a_version_lists_only_the_sessions_it_touches(world, ups, tmp_path):
    up = three_sessions(world, ups, tmp_path / "4242.sock")
    done = read(world, "--version", "version-laptop-v2")
    body = [l for l in done.stdout.splitlines() if l.startswith("  ")]
    assert len(body) == 1 and "alert handles" in body[0] and "version-laptop-v2: stop, not heard" in body[0], done.stdout
    # once it has heard, the read says so
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go"})[1] == 0
    done = read(world, "--version", "version-laptop-v2", "--json")
    data = json.loads(done.stdout)
    assert [s["task"]["title"] for s in data["sessions"]] == ["alert handles"]
    v = data["sessions"][0]["version"]
    assert v["id"] == "version-laptop-v2" and v["answer"] == "stop" and v["heard"] is True and v["heard_at"]
    bad = read(world, "--version", "version-laptop-v1", check=False)  # replaced: not current
    assert bad.returncode == 1 and "not a current version" in bad.stderr
    up.stop()


def test_the_read_as_json_and_with_the_query(world, ups, tmp_path):
    sock = tmp_path / "4242.sock"
    sock.write_text("")
    up = three_sessions(world, ups, sock)
    data = json.loads(read(world, "--json", "--all").stdout)
    assert data["copy"] == "laptop" and data["current_versions"] == ["version-laptop-v2"]
    assert "crashed" in data["note"]
    by = {s["session"]: s for s in data["sessions"]}
    assert set(by) == {SESSION, S2, CS}
    s1 = by[SESSION]
    assert s1["program"] == "claude-code" and s1["laptop"] == "laptop" and s1["this_laptop"] is True
    assert s1["reach"] == f"uds:{sock}" and s1["socket"] == "exists" and s1["not_heard"] == ["version-laptop-v2"]
    assert s1["task"]["title"] == "alert handles" and s1["task"]["serves"] == [{"id": CHOICE_DRAG, "title": "Copy alerts"}]
    assert s1["ended"] is False and s1["ended_at"] is None
    assert by[CS]["task"] is None and by[S2]["socket"] is None and by[S2]["reach"] == "local_s2"
    text = read(world, "--show-query").stdout
    assert "MATCH (a:Agent)-[:REGISTERED]->(s:Session)" in text and "TOOK" in text
    assert text.splitlines()[-1].startswith("A session that crashed")
    with_q = json.loads(read(world, "--json", "--show-query").stdout)
    assert any("REGISTERED" in q for q in with_q["queries"].values())
    up.stop()


def test_the_read_takes_no_lock_and_refuses_a_folder_that_is_not_a_copy(world, ups, tmp_path):
    up = begin(world, ups)
    assert read(world).returncode == 0  # while `up` holds the copy
    assert up.call({"op": "ping"})["ok"]  # and `up` is still answering
    bad = subprocess.run([sys.executable, "-m", "gatekeeper.sessions", str(tmp_path / "nowhere")],
                         capture_output=True, text=True, env=ENV, timeout=60)
    assert bad.returncode == 1 and bad.stderr.startswith("error:")
    up.stop()


# ---- a newer slip on disk that `up` has not read yet --------------------------------------------

def test_a_slip_on_disk_that_up_has_not_loaded_is_not_acted_on(world, ups):
    """Slip v3 (no session lines) is in `up`; v4 (with them) is on disk. A session starting in that gap writes
    no refusal and is not marked for good; after `up`'s next round it is registered."""
    install_slip_without(world, SESSION_LINES, version=3)
    up = start(world, ups)
    assert up.call({"op": "sync"})["ok"]   # a round has run, so nothing is pending that would read the new slip
    held = up.call({"op": "status"})["status"]["slips_held"]
    install_slip_without(world, (), version=4)   # the full list, signed and installed on disk only
    assert hooks.sessions_allowed(world.laptop)   # what a hook reading the disk alone would have decided
    assert hook(world, "SessionStart", extra={"source": "startup"}, env=own())[1] == 0
    assert hook(world, "UserPromptSubmit", extra={"prompt": "go"}, env=own())[1] == 0
    assert up.call({"op": "status"})["status"]["slips_held"] == held   # `up` has not read it
    assert sessions_of(world) == []
    refusals = world.laptop / "refusals.jsonl"
    assert not refusals.exists() or refusals.read_text() == ""
    assert up.call({"op": "sync"})["ok"]   # the round that reads the slips again
    assert hook(world, "UserPromptSubmit", extra={"prompt": "again"}, env=own())[1] == 0
    assert [s["session"] for s in sessions_of(world)] == [SESSION]
    assert not refusals.exists() or refusals.read_text() == ""
    up.stop()


def test_up_says_whether_it_would_take_session_records(world, ups):
    up = start(world, ups)
    sign(world, up, first())
    ask = {"op": "unheard", "agent": agent(), "person": None, "all": False, "since": None}
    answer = up.call(ask)
    assert answer["sessions"] is True and answer["say_back"] is True
    assert up.call({**ask, "since": answer["last_change"]})["sessions"] is True   # the unchanged answer carries it too
    up.stop()


def test_the_end_hook_stays_inside_codexs_cap():
    assert 2 * hooks.END_WAIT < hooks.END_TIMEOUT == 3


def test_the_documented_step_makes_a_newer_helper_slip_with_the_session_lines(world):
    """docs/sessions.md, "A laptop admitted before this change": the first step of the owner's commands."""
    from gatekeeper import slips, start
    from gatekeeper.copy import load_slipbook
    install_slip_without(world, SESSION_LINES, version=3)   # what a laptop admitted earlier holds
    cp = Copy.open(world.laptop)
    book, _ = load_slipbook(cp)
    cur = book.current(L)
    assert not hooks.slip_allows_sessions(cur)
    text = start.helper_slip_text(cur.helper, keys.public_key_b64(cur.key), cur.copy, hooks.SLIP_LINES, cur.version + 1)
    newer = slips.parse_slip(text, kinds=cp.kinds)
    assert newer.version == 4 and newer.copy == cur.copy and hooks.slip_allows_sessions(newer)
    assert keys.public_key_b64(newer.key) == keys.public_key_b64(cur.key)


@pytest.mark.parametrize("mode, retried_at_a_tool_call", [("record", False), ("tell", True)])
def test_a_session_marked_no_is_asked_again_at_every_moment_except_in_record_mode_tool_calls(world, ups, mode, retried_at_a_tool_call):
    install_slip_without(world, SESSION_LINES, version=3)
    up = start(world, ups)
    assert hook(world, "SessionStart", mode, extra={"source": "startup"}, env=own())[1] == 0   # marked "no"
    assert sessions_of(world) == []
    install_slip_without(world, (), version=4)
    assert up.call({"op": "sync"})["ok"]   # `up` holds the full slip now
    assert hook(world, "PostToolUse", mode, extra=write_tool(folder_of(world) / "a.py"), env=own())[1] == 0
    assert bool(sessions_of(world)) is retried_at_a_tool_call
    assert hook(world, "UserPromptSubmit", mode, extra={"prompt": "go"}, env=own())[1] == 0
    assert [s["session"] for s in sessions_of(world)] == [SESSION]   # a prompt retries in every mode
    up.stop()
