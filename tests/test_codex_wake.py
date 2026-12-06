"""The Codex wake (docs/always-on.md, "The wake"): a real running `up` with the switch `wake` on and a fake
`codex` program on the PATH that records its arguments. Codex sessions are registered through the real
Codex hooks. No real Codex runs here (`tools/codex-check/` and the vault's Evidence/Wake 2026-12-06 hold
the check with the real binary and the stand-in model)."""

import json
import stat
import time

import pytest

from gatekeeper import codexwake, hooks
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import MAYA, build_statement, first, second
from test_codex_hooks import CS, CS2, chook, claim_cmd, project
from test_hooks import CHOICE_MATCH, rows, sign, start, world  # noqa: F401
from test_hooks import claim as claude_claim, hook as claude_hook

FAKE = """#!/bin/sh
printf '%s\\t' "$@" >> "$FAKE_CODEX_LOG"
printf '\\n' >> "$FAKE_CODEX_LOG"
if [ -f "$FAKE_CODEX_LOG.fail" ]; then echo "boom" >&2; exit 3; fi
echo "Queued message m1 for thread t"
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake `codex` first on the PATH of every program this test starts; returns a reader of its calls."""
    bin_ = tmp_path / "fakebin"
    bin_.mkdir()
    prog = bin_ / "codex"
    prog.write_text(FAKE)
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "codex-calls.txt"
    monkeypatch.setitem(ENV, "PATH", f"{bin_}:{ENV['PATH']}")
    monkeypatch.setitem(ENV, "FAKE_CODEX_LOG", str(log))
    monkeypatch.delitem(ENV, "RELATE_SWITCHES_ON", raising=False)

    class Calls:
        path = log

        def all(self):
            return [l.rstrip("\t").split("\t") for l in log.read_text().splitlines()] if log.exists() else []

        def fail(self, on=True):
            f = log.with_name(log.name + ".fail")
            f.write_text("x") if on else f.unlink()
    return Calls()


def wake_on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")


def quiet(up, seconds=1.5):
    """Let a sync round and a wake round happen, then return."""
    up.call({"op": "sync"})
    time.sleep(seconds)


def begun(world, ups, session=CS, claim=CHOICE_MATCH):
    """`up` running, version 1 signed, a Codex session started with a task taken (it has heard version 1)."""
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", session=session, extra={"source": "startup"})
    assert code == 0, err
    if claim:
        done = claim_cmd(world, claim, "the task", session)
        assert done.returncode == 0, done.stderr
    return up


def test_a_signed_version_wakes_the_open_codex_once_and_a_new_one_wakes_it_again(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    quiet(up)
    assert fake.all() == []  # it has heard everything: nothing to wake for
    sign(world, up, second())
    got = wait_for(lambda: fake.all(), "a queue call")
    assert got == [["queue", "--thread", CS, "--message", codexwake.TEXT]], got
    assert "--resume" not in got[0] and "--trust" not in got[0]
    quiet(up)
    quiet(up)
    assert len(fake.all()) == 1  # not again for the same record, through two more rounds
    sign(world, up, build_statement(MAYA, "laptop", "version-laptop-v3", "idea-laptop-i1", "Texts only, no calendar.",
                                    "keep it simple", "version-laptop-v2", ("choice-laptop-matching", "choice-laptop-texts"),
                                    (), [("choice-laptop-extra", "version-laptop-v3", "Extra")]))
    # (the v2 record is still unheard, the hook never ran: only v3 is new, so one more call)
    wait_for(lambda: len(fake.all()) == 2, "a second queue call")
    quiet(up)
    assert len(fake.all()) == 2
    assert up.call({"op": "status"})["status"]["wake"]["woken"] == 2
    up.stop()


def test_a_restart_does_not_wake_for_a_record_it_woke_for(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    sign(world, up, second())
    wait_for(lambda: fake.all(), "a queue call")
    up.stop()
    up2 = start(world, ups)
    quiet(up2)
    assert len(fake.all()) == 1
    up2.stop()


def test_nothing_is_woken_with_the_switch_off(world, ups, fake):
    up = begun(world, ups)
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    assert up.call({"op": "status"})["status"]["wake"]["on"] is False
    up.stop()


def test_an_ended_session_is_not_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = begun(world, ups)
    out, code, err = chook(world, "SessionEnd")
    assert code == 0, err
    assert rows(world, "MATCH (:Agent)-[:ENDED]->(e:Ended) RETURN e.id AS id")
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    up.stop()


def test_a_claude_code_session_is_not_woken(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = claude_hook(world, "SessionStart", extra={"source": "startup"},
                                 env={"CLAUDE_CODE_HOST_SESSION_ID": "local_h", "CLAUDE_CODE_SESSION_ID": "11111111-aaaa-bbbb-cccc-222222222222"})
    assert code == 0, err
    got = rows(world, "MATCH (a:Agent)-[:REGISTERED]->(s:Session) RETURN a.tool AS tool, s.reach AS reach")
    assert [g["tool"] for g in got] == ["claude-code"], got
    claim = claude_claim(world, CHOICE_MATCH, "the task", session="11111111-aaaa-bbbb-cccc-222222222222")
    assert claim.returncode == 0, claim.stderr
    sign(world, up, second())
    quiet(up)
    assert fake.all() == []
    up.stop()


def test_another_copys_session_is_not_woken(world, ups, fake, monkeypatch):
    """A helper cannot make an Agent for another copy (its id must carry its own copy's name), so the
    filter is shown on the read: the same session, read as if this copy were `cloud`, is not listed."""
    from gatekeeper.copy import Copy
    from gatekeeper.pagedata import ReadOnlyConnection
    up = begun(world, ups)
    sign(world, up, second())
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        kinds = Copy.open(world.laptop).kinds
        mine = codexwake.pending(conn, "laptop", kinds)
        assert [(w["thread"], w["keys"]) for w in mine] == [(CS, ["version:version-laptop-v2"])], mine
        assert codexwake.pending(conn, "cloud", kinds) == []
    finally:
        conn.close()
    up.stop()


def test_a_failing_codex_is_logged_and_noted_and_up_goes_on(world, ups, fake, monkeypatch):
    wake_on(monkeypatch)
    fake.fail()
    up = begun(world, ups)
    sign(world, up, second())
    wait_for(lambda: fake.all(), "a queue call")
    st = wait_for(lambda: up.call({"op": "status"})["status"]["wake"]["last_error"] and up.call({"op": "status"})["status"],
                  "the failure in state.json")
    assert "boom" in st["wake"]["last_error"] and "exit 3" in st["wake"]["last_error"]
    assert "warning: wake:" in up.stderr()
    assert up.proc.poll() is None and up.call({"op": "ping"})["pong"]
    # a record that failed is not tried again at once; once codex works again a later round wakes it
    quiet(up)
    assert len(fake.all()) == 1
    up.stop()


def test_a_codex_that_is_not_there_does_not_stop_up(world, ups, tmp_path, monkeypatch):
    wake_on(monkeypatch)
    monkeypatch.setitem(ENV, "PATH", "/usr/bin:/bin")
    up = begun(world, ups)
    sign(world, up, second())
    st = wait_for(lambda: up.call({"op": "status"})["status"]["wake"]["last_error"] and up.call({"op": "status"})["status"],
                  "a note that codex is missing")
    assert "not found" in st["wake"]["last_error"] and st["wake"]["codex"] is None
    assert up.call({"op": "ping"})["pong"]
    up.stop()


def test_the_thread_id_is_never_an_option():
    assert codexwake.THREAD.match("0199abcd-1234") and not codexwake.THREAD.match("--resume")
    assert not codexwake.THREAD.match("-x") and not codexwake.THREAD.match("a b")
