import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import relate

from gatekeeper import actions, demo_seed, keys
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.gatekeeper import (Gatekeeper, GatekeeperError, change_record,
                                   parse_change_record)
from gatekeeper.store import Store

DEMO = Path(__file__).resolve().parent.parent / "demo" / "slips"
L, C = "laptop-helper", "cloud-helper"


@pytest.fixture
def owner(tmp_path):
    priv, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    return priv, tmp_path / "owner.pub"


@pytest.fixture
def copy_dir(tmp_path, owner):
    root = init_copy(tmp_path / "copy", "test-copy", owner[1])
    copy = Copy.open(root)
    for f in sorted(DEMO.glob("*.toml")):
        data = f.read_bytes()
        install_slip(copy, data, keys.sign(owner[0], data))
    return root


def seed(gk):
    for helper, action in demo_seed.seed_actions():
        out = gk.submit(helper, actions.to_dict(action))
        assert out.outcome == "accepted", out


def snapshot_of(graph_dir):
    with Store.open(graph_dir) as s:
        return s.snapshot()


def replay_snapshot(tmp_path, copy_dir):
    lines = (Path(copy_dir) / "changes.jsonl").read_text().splitlines()
    with Store.open(tmp_path / "replay-check") as s:
        for line in lines:
            rec = parse_change_record(line)
            assert s.apply(actions.from_dict(rec["action"]), rec["helper"]).outcome == "applied"
        return s.snapshot()


def jsonl(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


@pytest.fixture
def gk(copy_dir):
    g = Gatekeeper.open(copy_dir, lock_attempts=2, lock_wait=0.05)
    yield g
    g.close()


def test_seed_matches_direct_seed(tmp_path, copy_dir, gk):
    seed(gk)
    gk.close()
    with Store.open(tmp_path / "direct") as s:
        demo_seed.seed(s)
        direct = s.snapshot()
    assert snapshot_of(Path(copy_dir) / "graph") == direct


def test_record_functions_roundtrip():
    rec = change_record(3, "c", "cloud-helper", "2026-11-26T10:00:00Z",
                        {"action": "remove_item", "item_id": "task-1"})
    assert parse_change_record(json.dumps(rec)) == rec
    for bad in ('{"seq":1}', "[]", "nope", json.dumps({**rec, "sig": "x"}),
                json.dumps({**rec, "seq": 0}), json.dumps({**rec, "at": "yesterday"})):
        with pytest.raises(ValueError):
            parse_change_record(bad)


def test_cloud_helper_scenarios(copy_dir, gk):
    seed(gk)
    n = len(demo_seed.seed_actions())
    out = gk.submit(C, {"action": "add_item", "kind": "Task",
                        "fields": {"title": "New task", "status": "todo"}})
    assert out.outcome == "accepted" and out.seq == n + 1
    assert out.item_id.startswith("task-") and out.slip_version == 1
    assert len(out.headline) <= 60
    json.dumps(out.to_dict())

    out = gk.submit(C, {"action": "edit_field", "item_id": "task-12", "field": "status",
                        "value": "done", "last_seen": "todo"})
    assert out.outcome == "accepted" and out.seq == n + 2

    out = gk.submit(C, {"action": "edit_field", "item_id": "task-7", "field": "status",
                        "value": "done", "last_seen": "todo"})
    assert out.outcome == "refused" and out.missing == ("edit Task (status)",)

    out = gk.submit(C, {"action": "remove_item", "item_id": "decision-email-login"})
    assert out.outcome == "refused"
    assert out.headline == "cloud-helper may not remove Decision"
    assert out.missing == ("remove Decision", "unlink Decision APPLIES_TO CodeArea")

    out = gk.submit(C, {"action": "edit_field", "item_id": "task-12", "field": "status",
                        "value": "blocked", "last_seen": "todo"})
    assert out.outcome == "stale" and out.current_value == "done"
    assert out.seq is None

    changes, refusals = jsonl(copy_dir / "changes.jsonl"), jsonl(copy_dir / "refusals.jsonl")
    assert [c["seq"] for c in changes] == list(range(1, n + 3))
    assert [c["helper"] for c in changes][-2:] == [C, C]
    assert changes[-1]["action"]["value"] == "done"
    assert changes[-1]["at"].endswith("Z") and changes[-1]["copy"] == "test-copy"
    assert [r["outcome"] for r in refusals] == ["refused", "refused", "stale"]
    assert refusals[0]["request"]["item_id"] == "task-7"


def test_garbage_requests_are_invalid_and_never_raise(copy_dir, gk):
    circular = {}
    circular["self"] = circular
    cases = [
        "text", None, 5, [1, 2], {}, {"action": "nope"}, {"action": ["x"]},
        {"action": "remove_item", "item_id": "task-7", "extra": 1},
        {"action": "add_item", "kind": "Task", "fields": {"title": "x", "created_by": "me"}},
        {"action": "add_item", "kind": "Task", "created_by": "me", "fields": {}},
        {"action": "remove_item", "item_id": "task-7", "helper": "laptop-helper"},
        {"action": "add_item", "kind": "Task", "fields": {"title": "x" * 100_000}},
        {"action": "add_item", "kind": "Task", "fields": {"title": float("nan")}},
        {"action": "add_item", "kind": ["Task"], "fields": {}},
        {"action": "remove_item", "item_id": "x" * 100_000},
        {"action": "remove_item", "item_id": "x\ud800"},
        {"action": "edit_field", "item_id": "task-7", "field": "status", "value": "a",
         "last_seen": None, 1: 2},
        {"action": "add_item", "kind": "Task", "fields": {"title": object()}},
        {"action": "add_item", "kind": "Task", "fields": circular},
        {"action": "remove_item", "item_id": "nobody"},
        {"action": "add_link", "link": "TOUCHES", "from_id": "a", "to_id": "a"},
    ]
    for helper, req in [(C, c) for c in cases] + [("Bad Name", {}), (None, {}), (C, {"action": "x"})]:
        out = gk.submit(helper, req)
        assert out.outcome == "invalid", (req, out)
        assert len(out.headline) <= 60 and len(out.reason) <= 300
        json.dumps(out.to_dict())
    assert (copy_dir / "changes.jsonl").read_text() == ""
    refusals = jsonl(copy_dir / "refusals.jsonl")
    assert len(refusals) == len(cases) + 3
    big = [r for r in refusals if isinstance(r["request"], dict) and "truncated" in r["request"]]
    assert big and len(big[0]["request"]["start"]) == 2000
    assert any(r["request"] == {"unreadable": True} for r in refusals)


def test_helper_with_no_slip_refused(copy_dir, gk):
    out = gk.submit("stranger", {"action": "add_item", "kind": "Note", "fields": {"text": "hi"}})
    assert out.outcome == "refused" and "no slip" in out.headline
    assert (copy_dir / "changes.jsonl").read_text() == ""
    assert len(jsonl(copy_dir / "refusals.jsonl")) == 1


def test_reload_slips_after_install(copy_dir, owner, gk):
    req = {"action": "add_item", "kind": "Note", "fields": {"text": "hi"}}
    assert gk.submit("new-helper", req).outcome == "refused"
    data = b'helper = "new-helper"\nversion = 1\nallow = ["add Note (text)"]\n'
    install_slip(Copy.open(copy_dir), data, keys.sign(owner[0], data))
    assert gk.submit("new-helper", req).outcome == "refused"  # not read yet
    gk.reload_slips()
    assert gk.submit("new-helper", req).outcome == "accepted"
    assert gk.slip_errors == []


def test_restart_continues_seq(copy_dir, gk):
    seed(gk)
    gk.close()
    with pytest.raises(GatekeeperError):
        gk.submit(C, {})
    with Gatekeeper.open(copy_dir) as g2:
        out = g2.submit(C, {"action": "add_item", "kind": "Task", "fields": {"title": "t"}})
        assert out.seq == len(demo_seed.seed_actions()) + 1


def tamper(copy_dir):
    conn = relate.connect(str(copy_dir / "graph"))
    conn.execute("CREATE (n:Task {id: 'task-sneaky', title: 'x'})")
    conn.close()


def test_tamper_then_rebuild(tmp_path, copy_dir, gk):
    seed(gk)
    gk.close()
    tamper(copy_dir)
    with pytest.raises(GatekeeperError, match="(?i)rebuild"):
        Gatekeeper.open(copy_dir)
    aside = Gatekeeper.rebuild(copy_dir)
    assert aside.is_dir() and aside.name.startswith("graph.before-rebuild-")
    assert any(i["id"] == "task-sneaky" for i in snapshot_of(aside)["items"])
    with Gatekeeper.open(copy_dir):
        pass
    assert snapshot_of(copy_dir / "graph") == replay_snapshot(tmp_path, copy_dir)
    assert not any(i["id"] == "task-sneaky" for i in snapshot_of(copy_dir / "graph")["items"])


def test_deleted_graph_then_rebuild(tmp_path, copy_dir, gk):
    import shutil
    seed(gk)
    gk.close()
    shutil.rmtree(copy_dir / "graph")
    with pytest.raises(GatekeeperError, match="(?i)rebuild"):
        Gatekeeper.open(copy_dir)
    Gatekeeper.rebuild(copy_dir)
    with Gatekeeper.open(copy_dir):
        pass
    assert snapshot_of(copy_dir / "graph") == replay_snapshot(tmp_path, copy_dir)


def test_malformed_log_refuses_start(copy_dir, gk):
    seed(gk)
    gk.close()
    with open(copy_dir / "changes.jsonl", "a") as f:
        f.write("not json\n")
    with pytest.raises(GatekeeperError, match="malformed"):
        Gatekeeper.open(copy_dir)


def test_log_gap_refuses_start(copy_dir, gk):
    seed(gk)
    gk.close()
    lines = (copy_dir / "changes.jsonl").read_text().splitlines(keepends=True)
    (copy_dir / "changes.jsonl").write_text("".join(lines[:3] + lines[4:]))
    with pytest.raises(GatekeeperError):
        Gatekeeper.open(copy_dir)


HOLDER = """
import sys, time, relate
conn = relate.connect(sys.argv[1])
print("held", flush=True)
time.sleep(float(sys.argv[2]))
conn.close()
"""


def hold(copy_dir, seconds):
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(copy_dir / "graph"), str(seconds)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    return p


def test_lock_retry_succeeds_then_fails_with_one_attempt(copy_dir):
    p = hold(copy_dir, 1.0)
    try:
        with Gatekeeper.open(copy_dir, lock_attempts=40, lock_wait=0.1):
            pass
    finally:
        p.wait(timeout=15)
    p = hold(copy_dir, 1.5)
    try:
        with pytest.raises(GatekeeperError, match="another program"):
            Gatekeeper.open(copy_dir, lock_attempts=1)
    finally:
        p.wait(timeout=15)


def test_second_open_of_open_copy_fails(copy_dir, gk):
    with pytest.raises(GatekeeperError, match="another gatekeeper or rebuild"):
        Gatekeeper.open(copy_dir, lock_attempts=3, lock_wait=0.05)
    assert gk.submit(C, {"action": "add_item", "kind": "Task",
                         "fields": {"title": "t"}}).outcome == "accepted"


def test_rebuild_refuses_while_running(copy_dir, gk):
    with pytest.raises(GatekeeperError, match="another gatekeeper or rebuild"):
        Gatekeeper.rebuild(copy_dir, lock_attempts=2, lock_wait=0.05)
    assert not list(copy_dir.glob("graph.*"))


def test_concurrent_submits(tmp_path, copy_dir, gk):
    results, errors = [], []

    def work(t):
        try:
            for i in range(10):
                results.append(gk.submit(C, {"action": "add_item", "kind": "Task",
                                             "fields": {"title": f"t{t}-{i}"}}))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=work, args=(t,)) for t in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(results) == 50
    assert all(r.outcome == "accepted" for r in results)
    assert sorted(r.seq for r in results) == list(range(1, 51))
    gk.close()
    assert [c["seq"] for c in jsonl(copy_dir / "changes.jsonl")] == list(range(1, 51))
    with Gatekeeper.open(copy_dir):
        pass
