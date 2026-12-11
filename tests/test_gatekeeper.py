import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import relate

from gatekeeper import actions, demo_seed, keys, permissions
from gatekeeper.copy import Copy, create_helper_key, init_copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.records import parse_entry, verify_record
from gatekeeper.slips import load_slip, slip_views
from gatekeeper.store import Store

DEMO = Path(__file__).resolve().parent.parent / "demo" / "slips"
L, C = "laptop-helper", "cloud-helper"


@pytest.fixture
def owner(tmp_path):
    priv, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    return priv, tmp_path / "owner.pub"


def keyed_slip(helper, public_key, tmp_dir=None, copy_name="test-copy"):
    """The demo slip's text with the helper's `key` and `copy` lines after the version line."""
    text = (DEMO / f"{helper}.toml").read_text()
    pub = Path(tmp_dir or ".") / f"{helper}.pub"
    keys.save_public_key(public_key, pub)
    line = f'key = "{pub.read_text().strip()}"\ncopy = "{copy_name}"\n'
    pub.unlink()
    head, sep, rest = text.partition("\nversion = ")
    version, _, tail = rest.partition("\n")
    return f"{head}{sep}{version}\n{line}{tail}".encode()


@pytest.fixture
def copy_dir(tmp_path, owner):
    root = init_copy(tmp_path / "copy", "test-copy", owner[1])
    copy = Copy.open(root)
    for helper in (L, C):
        data = keyed_slip(helper, create_helper_key(copy, helper), tmp_path)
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
    lines = (Path(copy_dir) / "changes.jsonl").read_text().splitlines(keepends=True)
    with Store.open(tmp_path / "replay-check") as s:
        for line in lines:
            rec = parse_entry(line)["record"]
            assert s.apply(actions.from_dict(rec["action"]), rec["helper"]).outcome == "applied"
        book, _ = load_slipbook(Copy.open(copy_dir))
        s.project_permissions(slip_views(book))
        return s.snapshot()


LAYER_LABELS = set(permissions.LAYER_LABELS)
LAYER_LINK_TYPES = set(permissions.LAYER_LINKS)


def memory_only(snap):
    """A snapshot without the permission layer (its items and links)."""
    return {"items": [i for i in snap["items"] if not LAYER_LABELS & set(i["labels"])],
            "links": [x for x in snap["links"] if x[1] not in LAYER_LINK_TYPES]}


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
    assert memory_only(snapshot_of(Path(copy_dir) / "graph")) == direct


def test_log_entries_are_signed_own_records(copy_dir, gk):
    seed(gk)
    entries = jsonl(copy_dir / "changes.jsonl")
    assert [e["n"] for e in entries] == list(range(1, 16))
    assert {e["kind"] for e in entries} == {"own"}
    slip = load_slip(next((copy_dir / "slips").glob("cloud-helper.v1.*.toml")),
                     keys.load_public_key(copy_dir / "owner.pub"))
    cloud = [e["record"] for e in entries if e["record"]["helper"] == C]
    assert cloud and all(verify_record(r, slip.key) for r in cloud)
    assert all(r["copy"] == "test-copy" for r in (e["record"] for e in entries))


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
    changes = [c["record"] for c in changes]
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
    assert out.outcome == "refused" and out.headline == "stranger cannot sign on this copy"
    assert (copy_dir / "changes.jsonl").read_text() == ""
    assert len(jsonl(copy_dir / "refusals.jsonl")) == 1


def test_reload_slips_after_install(tmp_path, copy_dir, owner, gk):
    req = {"action": "add_item", "kind": "Note", "fields": {"text": "hi"}}
    assert gk.submit("new-helper", req).outcome == "refused"
    pub = create_helper_key(Copy.open(copy_dir), "new-helper")
    keys.save_public_key(pub, tmp_path / "nh.pub")
    data = (f'helper = "new-helper"\nversion = 1\nkey = "{(tmp_path / "nh.pub").read_text().strip()}"\n'
            'copy = "test-copy"\n'
            'allow = ["add Note (text)"]\n').encode()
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
    with pytest.raises(GatekeeperError, match="another running All-Nighter or a rebuild"):
        Gatekeeper.open(copy_dir, lock_attempts=3, lock_wait=0.05)
    assert gk.submit(C, {"action": "add_item", "kind": "Task",
                         "fields": {"title": "t"}}).outcome == "accepted"


def test_rebuild_refuses_while_running(copy_dir, gk):
    with pytest.raises(GatekeeperError, match="another running All-Nighter or a rebuild"):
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
    assert [c["record"]["seq"] for c in jsonl(copy_dir / "changes.jsonl")] == list(range(1, 51))
    with Gatekeeper.open(copy_dir):
        pass


# ---- finding 2: outside changes the open-time check must catch -------------------------

def plant(copy_dir, statement):
    conn = relate.connect(str(copy_dir / "graph"))
    conn.execute(statement)
    conn.close()


@pytest.mark.parametrize("statement", [
    "MATCH ()-[r:TOUCHES]->() SET r.planted = 'x'",
    "MATCH (n {id: 'task-7'}) SET n:Decision",
    "CREATE (n:Task {text: 'no id'})",
])
def test_open_refuses_each_outside_change(copy_dir, gk, statement):
    seed(gk)
    gk.close()
    plant(copy_dir, statement)
    with pytest.raises(GatekeeperError, match="does not match the change log.*Rebuild"):
        Gatekeeper.open(copy_dir)


def test_open_refuses_true_changed_to_one(copy_dir, gk):
    out = gk.submit(C, {"action": "add_item", "kind": "Task", "item_id": "task-1",
                        "fields": {"title": True}})
    assert out.outcome == "accepted", out
    gk.close()
    plant(copy_dir, "MATCH (n {id: 'task-1'}) SET n.title = 1")
    with pytest.raises(GatekeeperError, match="does not match the change log"):
        Gatekeeper.open(copy_dir)


# ---- finding 3: the copy lock ------------------------------------------------------------

def hold_copy_lock(copy_dir):
    import fcntl   # POSIX only
    fd = os.open(copy_dir / ".gatekeeper.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def lock_is_free(copy_dir):
    import fcntl   # POSIX only
    fd = os.open(copy_dir / ".gatekeeper.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def test_gatekeeper_refuses_while_rebuild_holds_the_lock(copy_dir):
    fd = hold_copy_lock(copy_dir)
    try:
        with pytest.raises(GatekeeperError, match="another running All-Nighter or a rebuild"):
            Gatekeeper.open(copy_dir, lock_attempts=2, lock_wait=0.05)
        with pytest.raises(GatekeeperError, match="another running All-Nighter or a rebuild"):
            Gatekeeper.rebuild(copy_dir, lock_attempts=2, lock_wait=0.05)
    finally:
        os.close(fd)
    assert lock_is_free(copy_dir)
    Gatekeeper.open(copy_dir).close()


def test_copy_lock_released_on_close_and_after_failed_open(copy_dir, gk):
    assert not lock_is_free(copy_dir)
    gk.close()
    assert lock_is_free(copy_dir)
    seed_gk = Gatekeeper.open(copy_dir)
    seed(seed_gk)
    seed_gk.close()
    tamper(copy_dir)
    with pytest.raises(GatekeeperError, match="does not match"):
        Gatekeeper.open(copy_dir)
    assert lock_is_free(copy_dir)
    Gatekeeper.rebuild(copy_dir)
    assert lock_is_free(copy_dir)


def test_graph_missing_with_log_still_refuses_and_frees_lock(copy_dir, gk):
    import shutil
    seed(gk)
    gk.close()
    shutil.rmtree(copy_dir / "graph")
    with pytest.raises(GatekeeperError, match="graph folder is missing"):
        Gatekeeper.open(copy_dir)
    assert lock_is_free(copy_dir)


# ---- finding 1: a second gatekeeper waiting while the first writes ---------------------------

def test_second_gatekeeper_waits_then_gets_the_right_next_seq(copy_dir):
    a = Gatekeeper.open(copy_dir)
    seed(a)
    n = len(demo_seed.seed_actions())
    box = {}

    def start_b():
        try:
            box["b"] = Gatekeeper.open(copy_dir, lock_attempts=400, lock_wait=0.05)
        except BaseException as e:  # pragma: no cover
            box["err"] = e

    t = threading.Thread(target=start_b)
    t.start()
    t.join(timeout=0.5)
    assert t.is_alive()  # B is waiting; with the old order it had already read the log
    for value, seen in (("done", "todo"), ("todo", "done")):
        out = a.submit(C, {"action": "edit_field", "item_id": "task-12", "field": "status",
                           "value": value, "last_seen": seen})
        assert out.outcome == "accepted", out
    a.close()
    t.join(timeout=20)
    assert not t.is_alive() and "err" not in box, box
    b = box["b"]
    try:
        out = b.submit(C, {"action": "add_item", "kind": "Task", "fields": {"title": "late"}})
        assert out.outcome == "accepted" and out.seq == n + 3
    finally:
        b.close()
    assert [c["record"]["seq"] for c in jsonl(copy_dir / "changes.jsonl")] == list(range(1, n + 4))


# ---- finding 6: a refusal that cannot be written is counted -------------------------------

def test_refusal_log_failure_is_counted(copy_dir, gk):
    (copy_dir / "refusals.jsonl").chmod(0o444)
    try:
        out = gk.submit(C, {"action": "nope"})
        assert out.outcome == "invalid"
        assert gk.refusal_log_failures == 1
    finally:
        (copy_dir / "refusals.jsonl").chmod(0o644)
    gk.submit(C, {"action": "nope"})
    assert gk.refusal_log_failures == 1 and len(jsonl(copy_dir / "refusals.jsonl")) == 1


# ---- finding 8: unfinished last line, change-log write failure ----------------------------

def test_unfinished_last_line_refuses_start(copy_dir, gk):
    seed(gk)
    gk.close()
    path = copy_dir / "changes.jsonl"
    text = path.read_text()
    path.write_text(text[:-1])  # the last record loses its newline
    with pytest.raises(GatekeeperError, match="not finished"):
        Gatekeeper.open(copy_dir)
    path.write_text(text + text.splitlines()[-1][:20])  # a half-written extra line
    with pytest.raises(GatekeeperError, match="line 16 is malformed"):
        Gatekeeper.open(copy_dir)


def test_change_log_write_failure_stops_restart_refuses_rebuild_recovers(
        tmp_path, copy_dir, gk, monkeypatch):
    seed(gk)
    n = len(demo_seed.seed_actions())
    real = Gatekeeper._append

    def failing(path, record):
        if path.name == "changes.jsonl":
            raise OSError("disk full")
        real(path, record)

    monkeypatch.setattr(Gatekeeper, "_append", staticmethod(failing))
    req = {"action": "add_item", "kind": "Task", "fields": {"title": "lost"}}
    out = gk.submit(C, req)
    assert out.outcome == "invalid" and out.headline == "All-Nighter stopped"
    again = gk.submit(C, {"action": "add_item", "kind": "Task", "fields": {"title": "x"}})
    assert again.headline == "All-Nighter stopped"
    gk.close()
    monkeypatch.undo()
    assert len(jsonl(copy_dir / "changes.jsonl")) == n
    with pytest.raises(GatekeeperError, match="(?i)rebuild"):
        Gatekeeper.open(copy_dir)
    Gatekeeper.rebuild(copy_dir)
    with Gatekeeper.open(copy_dir) as g2:
        out = g2.submit(C, req)
        assert out.outcome == "accepted" and out.seq == n + 1
    assert snapshot_of(copy_dir / "graph") == replay_snapshot(tmp_path, copy_dir)


# ---- re-review fixes: dates, leftover graph folder, a store that will not close ----------

@pytest.mark.parametrize("value", ["date('2026-01-01')", "datetime()"])
def test_open_refuses_a_date_value_with_a_plain_error(copy_dir, gk, value):
    seed(gk)
    gk.close()
    plant(copy_dir, f"MATCH (n {{id: 'task-7'}}) SET n.when = {value}")
    with pytest.raises(GatekeeperError, match="does not match the change log.*Rebuild"):
        Gatekeeper.open(copy_dir)
    assert lock_is_free(copy_dir)


def test_failed_start_removes_the_graph_folder_it_made(copy_dir):
    import shutil
    shutil.rmtree(copy_dir / "graph", ignore_errors=True)
    (copy_dir / "changes.jsonl").write_text("not json\n")
    assert not (copy_dir / "graph").exists()
    with pytest.raises(GatekeeperError, match="line 1 is malformed"):
        Gatekeeper.open(copy_dir)
    assert not (copy_dir / "graph").exists()
    assert lock_is_free(copy_dir)


def test_failed_start_keeps_a_graph_folder_that_was_already_there(copy_dir, gk):
    seed(gk)
    gk.close()
    with open(copy_dir / "changes.jsonl", "a") as f:
        f.write("not json\n")
    with pytest.raises(GatekeeperError, match="malformed"):
        Gatekeeper.open(copy_dir)
    assert (copy_dir / "graph").is_dir()


def test_close_releases_the_lock_even_if_the_store_will_not_close(copy_dir, monkeypatch):
    real_close = Store.close

    def failing(self):
        real_close(self)
        raise RuntimeError("close broke")

    g = Gatekeeper.open(copy_dir)
    monkeypatch.setattr(Store, "close", failing)
    with pytest.raises(GatekeeperError, match="close broke"):
        g.close()
    monkeypatch.setattr(Store, "close", real_close)
    assert lock_is_free(copy_dir)
    Gatekeeper.open(copy_dir).close()


def test_failed_start_with_a_store_that_will_not_close_raises_not_hangs(copy_dir, monkeypatch):
    import shutil
    shutil.rmtree(copy_dir / "graph", ignore_errors=True)
    (copy_dir / "changes.jsonl").write_text("not json\n")
    real_close = Store.close

    def failing(self):
        real_close(self)
        raise RuntimeError("close broke")

    monkeypatch.setattr(Store, "close", failing)
    errors = []

    def attempt():
        try:
            Gatekeeper.open(copy_dir)
        except BaseException as e:
            errors.append(e)

    t = threading.Thread(target=attempt, daemon=True)
    t.start()
    t.join(10)
    assert not t.is_alive(), "Gatekeeper.open hung"
    assert len(errors) == 1 and isinstance(errors[0], GatekeeperError)
    assert "malformed" in str(errors[0])
    monkeypatch.setattr(Store, "close", real_close)
    assert lock_is_free(copy_dir)


# ---- signed log: structure and signatures checked on open -------------------------------

def edit_line(copy_dir, index, change):
    path = copy_dir / "changes.jsonl"
    lines = path.read_text().splitlines()
    entry = json.loads(lines[index])
    change(entry)
    lines[index] = json.dumps(entry, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n")


def test_hand_edited_own_record_refuses_start(copy_dir, gk):
    seed(gk)
    gk.close()
    edit_line(copy_dir, 0, lambda e: e["record"]["action"]["fields"].update(title="Edited"))
    with pytest.raises(GatekeeperError, match=r"line 1 .*signature does not verify"):
        Gatekeeper.open(copy_dir)
    with pytest.raises(GatekeeperError, match="signature"):
        Gatekeeper.rebuild(copy_dir)
    assert lock_is_free(copy_dir)


def test_own_record_signed_with_another_key_refuses_start(copy_dir, gk):
    seed(gk)
    gk.close()
    stranger, _ = keys.generate_keypair()
    from gatekeeper.records import make_record
    edit_line(copy_dir, 2, lambda e: e.update(record=make_record(
        3, "test-copy", L, "2026-11-26T10:00:00Z", e["record"]["action"], stranger)))
    with pytest.raises(GatekeeperError, match=r"line 3 .*signature"):
        Gatekeeper.open(copy_dir)


@pytest.mark.parametrize("change", [
    lambda e: e.update(n=5),
    lambda e: e["record"].update(copy="other-copy"),
    lambda e: e["record"].update(seq=2),
])
def test_structure_breaks_refuse_start(copy_dir, gk, change):
    seed(gk)
    gk.close()
    edit_line(copy_dir, 0, change)
    with pytest.raises(GatekeeperError, match="line 1 is malformed"):
        Gatekeeper.open(copy_dir)


def test_missing_slip_refuses_start(tmp_path, copy_dir, gk):
    import shutil
    seed(gk)
    gk.close()
    keep = tmp_path / "slips-away"
    shutil.move(str(copy_dir / "slips"), keep)
    (copy_dir / "slips").mkdir()
    with pytest.raises(GatekeeperError, match="no slip is known"):
        Gatekeeper.open(copy_dir)
    shutil.rmtree(copy_dir / "slips")
    shutil.move(str(keep), copy_dir / "slips")
    Gatekeeper.open(copy_dir).close()


def test_a_junk_key_file_for_another_helper_does_not_stop_a_write(copy_dir, gk):
    (copy_dir / "keys" / "old-helper.key").write_text("not a key at all")
    out = gk.submit(C, {"action": "add_item", "kind": "Note", "fields": {"text": "still works"}})
    assert out.outcome == "accepted", out
    # a junk file for the helper that is asking is still a plain, named refusal
    (copy_dir / "keys" / "laptop-helper.key").write_text("junk")
    out = gk.submit(L, {"action": "add_item", "kind": "Note", "fields": {"text": "x"}})
    assert out.outcome == "refused" and "laptop-helper.key" in out.reason


# ---- the permission layer in the graph ---------------------------------------------------

def layer_of(snap):
    """Only the permission layer of a snapshot: its items and its links."""
    return {"items": [i for i in snap["items"] if LAYER_LABELS & set(i["labels"])],
            "links": [x for x in snap["links"] if x[1] in LAYER_LINK_TYPES]}


def hand_edit(copy_dir, *statements):
    conn = relate.connect(str(copy_dir / "graph"))
    try:
        for s in statements:
            conn.execute(s)
    finally:
        conn.close()


def test_a_fresh_copy_gets_the_layer_and_reopening_changes_nothing(copy_dir):
    with Gatekeeper.open(copy_dir) as g:
        first = g.snapshot()
    layer = layer_of(first)
    assert {"Helper", "Slip", "SlipLine", "Kind", "Field"} <= {
        label for i in layer["items"] for label in i["labels"]}
    assert ["helper-cloud-helper", "CURRENT_SLIP", "slip-cloud-helper-v1"] in layer["links"]
    for _ in range(2):
        with Gatekeeper.open(copy_dir) as g:
            assert g.snapshot() == first


def test_rebuild_keeps_the_layer(tmp_path, copy_dir, gk):
    seed(gk)
    before = layer_of(gk.snapshot())
    gk.close()
    Gatekeeper.rebuild(copy_dir)
    after = snapshot_of(copy_dir / "graph")
    assert layer_of(after) == before and before["links"]
    assert after == replay_snapshot(tmp_path, copy_dir)
    with Gatekeeper.open(copy_dir) as g:
        assert g.snapshot() == after


def test_a_hand_added_kind_is_remade_away_but_a_stray_helper_stops_the_start(copy_dir, gk):
    seed(gk)
    clean = gk.snapshot()
    gk.close()
    hand_edit(copy_dir, "CREATE (:Kind {id: 'kind-sneaky', name: 'Sneaky'})")
    with Gatekeeper.open(copy_dir) as g:  # Kind items belong to the projection: remade
        assert g.snapshot() == clean
    hand_edit(copy_dir, "CREATE (:Helper {id: 'helper-sneaky', name: 'sneaky'})")
    with pytest.raises(GatekeeperError, match="(?i)does not match the change log"):
        Gatekeeper.open(copy_dir)

