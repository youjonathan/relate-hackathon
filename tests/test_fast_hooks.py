"""The hooks ask the running `up` for what a helper has not heard (docs/hooks.md), not Relate's
read-only server. The old way (`hooks.read_view`) stays in the code so these tests can compare
the two on the same graph: the example session and the reviewer cases of test_hooks.py."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import client, hooks, session, sorting
from gatekeeper.pagedata import ReadOnlyConnection
from test_always_on import ENV, Up, ups  # noqa: F401  (the `ups` fixture)
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, agent_id, claim, context, folder_of, hook, sign,
                        started, stopped_helper, world, write_tool)  # noqa: F401

EXAMPLE = Path(__file__).resolve().parents[1] / "demo" / "sessions" / "example"
MAYA = "maya"


def through_json(value):
    return json.loads(json.dumps(value))


def asked(root, agent, person=None, all_=False, start=False, since=None):
    answer = client.call(root, {"op": "start" if start else "unheard", "agent": agent, "person": person,
                                "all": all_, "since": since}, timeout=20)
    assert answer["ok"], answer
    return answer


def assert_same(root, agent, person=None):
    """The socket's view is the old read-only server's view, field for field."""
    for all_ in (False, True):
        old = hooks.read_view(root, agent, person, all_)
        new = asked(root, agent, person, all_, start=True)["view"]
        assert through_json(old) == new
        assert list(old) == list(new)  # even in the same order
        assert list(old["versions"]) == list(new["versions"])
        no_live = asked(root, agent, person, all_)["view"]
        assert no_live == {k: v for k, v in new.items() if k != "live"}
        # what the helper is told is built from the view, so the same view is the same text
        for a, b in zip(old["versions"].values(), new["versions"].values()):
            assert hooks.version_facts(a, "x") == hooks.version_facts(b, "x")
            assert hooks.deny_reason(a) == hooks.deny_reason(b)
        assert hooks.intro_text(root, old["live"], None) == hooks.intro_text(root, new["live"], None)


def test_the_example_reads_the_same_through_the_gatekeeper(tmp_path, ups):
    session.play(EXAMPLE, tmp_path / "play")
    root = tmp_path / "play" / "maya"
    ups(root, tmp_path / "shared", "maya-helper", every="3600").ready()
    versions = hooks.read_view(root, "agent-nobody", None, True)["versions"]
    assert versions and any(v["answer"] is None for v in versions.values())
    conn = ReadOnlyConnection(root / "graph")
    try:
        me = sorting.run(conn, "MATCH (a:Agent) RETURN a.id AS id ORDER BY id")
    finally:
        conn.close()
    assert me, "the example has helpers"
    for who in ["agent-nobody", *[r["id"] for r in me[:4]]]:
        assert_same(root, who)
    assert_same(root, "agent-nobody", "person-that-is-not-there")


@pytest.mark.parametrize("mode", ["tell", "stop"])
def test_the_reviewer_cases_read_the_same_through_the_gatekeeper(world, ups, mode):
    up = stopped_helper(world, ups, mode)           # a stopped helper under version 2
    other = "55555555-0000-0000-0000-666666666666"
    hook(world, "SessionStart", mode, extra={"source": "startup"}, session=other)
    assert claim(world, CHOICE_MATCH, "matching", session=other).returncode == 0
    hook(world, "PostToolUse", mode, session=other, extra=write_tool(folder_of(world) / "shared.py"))
    for who in (agent_id(world), agent_id(world, other), agent_id(world, "nobody")):
        assert_same(world.laptop, who, hooks.named_id(world.laptop, "Person", MAYA))


def test_the_hook_text_is_what_the_old_read_would_give(world, ups):
    up = stopped_helper(world, ups)
    out, code, err = hook(world, "PostToolUse", extra=write_tool(folder_of(world) / "more.py"))
    assert code == 0, err
    old = hooks.read_view(world.laptop, agent_id(world), None, True)
    entry = old["versions"]["version-laptop-v2"]
    assert context(out) == hooks.version_facts(entry, hooks.plain(f"{folder_of(world).name} {SESSION[:8]}", 100))


def test_the_reads_never_write(world, ups):
    up = stopped_helper(world, ups)
    before = up.call({"op": "status"})["status"]["last_change"]
    log = (world.laptop / "changes.jsonl").read_bytes()
    for _ in range(3):
        asked(world.laptop, agent_id(world), all_=True, start=True)
        asked(world.laptop, "agent-nobody")
        assert client.call(world.laptop, {"op": "choice", "id": CHOICE_DRAG})["found"] is True
        assert client.call(world.laptop, {"op": "choice", "id": "choice-nope"})["found"] is False
    assert up.call({"op": "status"})["status"]["last_change"] == before
    assert (world.laptop / "changes.jsonl").read_bytes() == log


def test_a_read_that_asks_since_the_last_change_says_unchanged(world, ups):
    up = stopped_helper(world, ups)
    last = asked(world.laptop, agent_id(world))["last_change"]
    same = asked(world.laptop, agent_id(world), since=last)
    assert same == {"ok": True, "last_change": last, "unchanged": True}
    assert "view" in asked(world.laptop, agent_id(world), since=last - 1)


@pytest.mark.parametrize("request_", [
    {"op": "unheard"}, {"op": "unheard", "agent": 5}, {"op": "start", "agent": "a", "person": 3},
    {"op": "unheard", "agent": "a", "all": "yes"}, {"op": "unheard", "agent": "a", "since": "1"},
    {"op": "unheard", "agent": "a", "since": True}, {"op": "choice"}, {"op": "choice", "id": 4}])
def test_a_bad_read_is_refused_in_plain_words(world, ups, request_):
    up = stopped_helper(world, ups)
    answer = up.call(request_)
    assert answer["ok"] is False and answer["error"]


def test_a_read_does_not_hold_up_a_write(world, ups):
    import time
    up = stopped_helper(world, ups)
    ts = []
    for _ in range(20):
        t = time.perf_counter()
        asked(world.laptop, agent_id(world), all_=True, start=True)
        ts.append(time.perf_counter() - t)
    assert max(ts) < 1.0, ts


def test_a_hook_never_starts_a_relate_server(world, ups):
    """Running a hook moment in this process loads neither the read-only server's code nor Relate's
    client program."""
    up = stopped_helper(world, ups)
    code = ("import sys, json\nfrom gatekeeper import hooks\n"
            "data = {'session_id': %r, 'cwd': %r, 'hook_event_name': 'SessionStart', 'source': 'startup'}\n"
            "print(json.dumps(hooks.run_hook(%r, 'tell', 'maya', json.dumps(data))) != 'null')\n"
            "print('gatekeeper.pagedata' in sys.modules, 'mcp' in sys.modules, 'gatekeeper.sorting' in sys.modules)\n"
            % (SESSION, str(folder_of(world)), str(world.laptop)))
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=ENV,
                          cwd=folder_of(world), timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split("\n")[1:2] == ["False False False"], done.stdout


def test_down_and_no_answer_behave_as_before(world, tmp_path):
    """No `up`: a claim writes a note and a hook tells nothing (more in test_hooks.py)."""
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"})
    assert out is None and code == 0, err
    assert (world.laptop / "pending.jsonl").exists()
