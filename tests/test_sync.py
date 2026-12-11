"""Two copies (laptop, cloud) swapping signed records through a shared folder."""

import json
import os
import threading
from pathlib import Path

import pytest

from gatekeeper import actions, demo_seed, keys, permissions
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.gatekeeper import ArrivalOutcome, Gatekeeper, GatekeeperError
from gatekeeper.records import canonical, make_record
from gatekeeper.slips import SlipError
from gatekeeper.store import Store, refusal_id_for
from gatekeeper.sync import export_records, pull, sync
from gatekeeper.tampered import TamperedGatekeeper

DEMO = Path(__file__).resolve().parent.parent / "demo"
L, C = "laptop-helper", "cloud-helper"
NOW = "2026-11-26T12:00:00Z"


HELPER_COPY = {L: "laptop", C: "cloud"}


def slip_bytes(helper, public_key, tmp_dir, *, version=None, drop=None, copy=None):
    """A demo slip's text with the helper's key and copy lines after the version line."""
    text = (DEMO / "slips" / f"{helper}.toml").read_text()
    if drop:
        text = text.replace(f'  "{drop}",\n', "")
    if version:
        text = text.replace("version = 1", f"version = {version}")
    pub = Path(tmp_dir) / f"{helper}.pub"
    keys.save_public_key(public_key, pub)
    line = f'key = "{pub.read_text().strip()}"\ncopy = "{copy or HELPER_COPY[helper]}"\n'
    pub.unlink()
    head, sep, rest = text.partition("\nversion = ")
    version_line, _, tail = rest.partition("\n")
    return f"{head}{sep}{version_line}\n{line}{tail}".encode()


LAYER_LABELS = set(permissions.LAYER_LABELS)
LAYER_LINK_TYPES = set(permissions.LAYER_LINKS)


def memory_only(snap):
    """A snapshot without the permission layer (its items and links)."""
    return {"items": [i for i in snap["items"] if not LAYER_LABELS & set(i["labels"])],
            "links": [x for x in snap["links"] if x[1] not in LAYER_LINK_TYPES]}


class World:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp_path / "owner.pub")
        self.keys = {L: keys.generate_keypair(), C: keys.generate_keypair()}
        self.shared = tmp_path / "shared"
        self.shared.mkdir()
        self.laptop = self.make_copy("laptop", L)
        self.cloud = self.make_copy("cloud", C)
        self._open = []

    def make_copy(self, name, holds=None, extra_keys=None):
        root = init_copy(self.tmp / name, name, self.tmp / "owner.pub")
        copy = Copy.open(root)
        for helper in (L, C):
            self.install(root, helper)
        for helper, private in ({holds: self.keys[holds][0]} if holds else {}).items():
            keys.save_private_key(private, copy.keys_dir / f"{helper}.key")
        for helper, private in (extra_keys or {}).items():
            keys.save_private_key(private, copy.keys_dir / f"{helper}.key")
        return root

    def install(self, root, helper, **kw):
        data = slip_bytes(helper, self.keys[helper][1], self.tmp, **kw)
        install_slip(Copy.open(root), data, keys.sign(self.owner, data))

    def open(self, root, cls=Gatekeeper):
        gk = cls.open(root, lock_attempts=2, lock_wait=0.05)
        self._open.append(gk)
        return gk

    def close_all(self):
        for gk in self._open:
            gk.close()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def seeds_for(helper):
    return [a for h, a in demo_seed.seed_actions() if h == helper]


def submit_all(gk, helper):
    for action in seeds_for(helper):
        out = gk.submit(helper, actions.to_dict(action))
        assert out.outcome == "accepted", out


def seeded_pair(world):
    """Both copies open, seeded through the shared folder and in step."""
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    assert {o.outcome for o in pull(cloud, world.shared)} == {"received"}
    submit_all(cloud, C)
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    return laptop, cloud


def direct_snapshot(tmp_path):
    with Store.open(tmp_path / "direct") as s:
        demo_seed.seed(s)
        return s.snapshot()


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


def kinds(outcomes):
    return [o.outcome for o in outcomes]


def log_kinds(root):
    return [e["kind"] for e in lines(Path(root) / "changes.jsonl")]


# ---- the happy path ---------------------------------------------------------------------

def test_seeding_through_sync_matches_a_direct_seed(world, tmp_path):
    laptop, cloud = seeded_pair(world)
    direct = direct_snapshot(tmp_path)
    assert memory_only(laptop.snapshot()) == direct
    assert memory_only(cloud.snapshot()) == direct
    assert laptop.snapshot() == cloud.snapshot()  # the permission layers match too
    assert laptop.positions() == {"cloud": 2} and cloud.positions() == {"laptop": 13}
    assert log_kinds(world.laptop).count("own") == 13
    assert log_kinds(world.laptop).count("received") == 2


def test_no_echoes_and_exports_hold_only_own_records(world):
    laptop, cloud = seeded_pair(world)
    before = (laptop.snapshot(), log_kinds(world.laptop), log_kinds(world.cloud))
    for _ in range(3):
        for gk in (cloud, laptop):
            outs = sync(gk, world.shared)
            assert set(kinds(outs)) == {"skipped"}
    assert (laptop.snapshot(), log_kinds(world.laptop), log_kinds(world.cloud)) == before
    for name in ("laptop", "cloud"):
        records = lines(world.shared / f"{name}.jsonl")
        assert records and {r["copy"] for r in records} == {name}
        assert [r["seq"] for r in records] == list(range(1, len(records) + 1))
    assert len(lines(world.shared / "laptop.jsonl")) == 13


def test_export_is_atomic_and_counts(world):
    laptop = world.open(world.laptop)
    assert export_records(laptop, world.shared) == 0
    submit_all(laptop, L)
    assert export_records(laptop, world.shared) == 13
    assert sorted(p.name for p in world.shared.iterdir()) == ["laptop.jsonl"]
    text = (world.shared / "laptop.jsonl").read_text()
    assert all(line == canonical(json.loads(line)).decode() for line in text.splitlines())


def test_export_of_unchanged_records_leaves_the_file_alone(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    target = world.shared / "laptop.jsonl"
    before = (target.stat().st_ino, target.stat().st_mtime_ns, target.stat().st_size)
    assert export_records(laptop, world.shared) == 13
    assert (target.stat().st_ino, target.stat().st_mtime_ns, target.stat().st_size) == before   # not rewritten
    assert sorted(p.name for p in world.shared.iterdir()) == ["laptop.jsonl"]   # no temp file left
    target.write_text("hand edited\n")
    assert export_records(laptop, world.shared) == 13 and len(lines(target)) == 13   # a changed file is written back


def test_two_up_loops_with_nothing_new_do_not_wake_each_other(tmp_path):
    """Each copy's round exports its own file; with nothing changed the file is not rewritten, so the other copy's wait for its
    next round (which starts early when a file in the shared folder changes) is not cut short: the rounds keep the pace."""
    import types
    from gatekeeper.always_on import AlwaysOn
    shared = tmp_path / "shared"
    for d in ("slips", "joins", "invites"):
        (shared / d).mkdir(parents=True)
    stop = threading.Event()
    rounds = {"a": 0, "b": 0}

    class Up(types.SimpleNamespace):
        _inbound_signature = AlwaysOn._inbound_signature
        _wait_for_round = AlwaysOn._wait_for_round

    def loop(name):
        gk = types.SimpleNamespace(copy=types.SimpleNamespace(name=name), own_records=lambda: [{"copy": name, "seq": 1}])
        # the early start on a change in the shared folder is git mode only (`--push-marker`); a shared folder keeps the timer
        up = Up(shared=shared, copy=gk.copy, every=2.0, stop_event=stop, sync_now=threading.Event(),
                push_marker=tmp_path / f"marker-{name}", _inbound_seen=())
        while not stop.is_set():
            export_records(gk, shared)
            rounds[name] += 1
            up._inbound_seen = up._inbound_signature()
            up._wait_for_round()

    threads = [threading.Thread(target=loop, args=(n,)) for n in ("a", "b")]
    for t in threads:
        t.start()
    stop.wait(6.0)
    stop.set()
    for t in threads:
        t.join()
    # 6 s at 2 s a round is 3 or 4 rounds each; a loop that rewrote its file every round woke the other at each 0.5 s look
    assert 3 <= rounds["a"] <= 5 and 3 <= rounds["b"] <= 5, rounds


def test_read_positions_survive_a_restart(world):
    laptop, cloud = seeded_pair(world)
    laptop.close()
    again = world.open(world.laptop)
    assert again.positions() == {"cloud": 2}
    outs = pull(again, world.shared)
    assert kinds(outs) == ["skipped", "skipped"]


def test_honest_scene_is_received_and_snapshots_match(world):
    laptop, cloud = seeded_pair(world)
    scene = (DEMO / "scenes" / "cloud-one-copy.jsonl").read_text().splitlines()[:5]
    for line in scene:
        out = cloud.submit(C, json.loads(line))
        assert out.outcome == "accepted", out
    export_records(cloud, world.shared)
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "skipped"] + ["received"] * 5
    assert laptop.snapshot() == cloud.snapshot()


# ---- the one more thing: a tampered gatekeeper ------------------------------------------

def tampered_removal(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    cloud = world.open(world.cloud, TamperedGatekeeper)
    pull(cloud, world.shared)
    out = cloud.submit(C, {"action": "remove_item", "item_id": "decision-email-login"})
    assert out.outcome == "accepted", out  # its own gatekeeper no longer checks the slip
    export_records(cloud, world.shared)
    return laptop, cloud, out


def test_tampered_cloud_record_is_refused_on_laptop(world):
    laptop, cloud, out = tampered_removal(world)
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["refused"]
    o = outs[0]
    assert o.origin_copy == "cloud" and o.origin_seq == out.seq == 1
    assert o.helper == C and o.slip_version == 1
    assert o.headline == "cloud-helper may not remove Decision"
    assert o.missing == ("remove Decision", "unlink Decision APPLIES_TO CodeArea")
    assert o.refusal_id == refusal_id_for("cloud", 1)
    items = {i["id"] for i in laptop.snapshot()["items"]}
    assert "decision-email-login" in items and o.refusal_id in items
    why = laptop.why_refused(refusal_id_for("cloud", out.seq))
    assert why["helper"] == C and why["slip_version"] == 1 and why["step"] == "slip"
    assert why["missing_lines"] == sorted(o.missing)
    assert why["touched_id"] == "decision-email-login" and why["touched_kind"] == "Decision"
    assert "decision-email-login" not in {i["id"] for i in cloud.snapshot()["items"]}
    json.dumps(o.to_dict())


def test_hand_edited_record_is_stopped_for_its_signature_then_the_re_export_is_received(world):
    laptop, cloud = seeded_pair(world)
    assert cloud.submit(C, {"action": "add_item", "kind": "Note", "item_id": "note-9",
                            "fields": {"text": "honest"}}).outcome == "accepted"
    export_records(cloud, world.shared)
    path = world.shared / "cloud.jsonl"
    rows = lines(path)
    rows[-1]["action"]["fields"]["text"] = "edited by hand"
    path.write_text("".join(canonical(r).decode() + "\n" for r in rows))
    before = (log_kinds(world.laptop), laptop.positions())
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "skipped", "stopped"]
    assert outs[-1].headline == "bad signature on record 3 from cloud"
    assert "signature does not verify" in outs[-1].reason
    assert (log_kinds(world.laptop), laptop.positions()) == before  # nothing logged
    snap = laptop.snapshot()
    assert not any(i["id"] == "note-9" for i in snap["items"])
    assert not any(i["labels"] == ["Refusal"] for i in snap["items"])
    # the sender re-exports, overwriting the bad file: the genuine record arrives
    export_records(cloud, world.shared)
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "skipped", "received"]
    note = next(i for i in laptop.snapshot()["items"] if i["id"] == "note-9")
    assert note["fields"]["text"] == "honest"


def test_hand_edited_own_log_refuses_the_next_open(world):
    laptop, cloud = seeded_pair(world)
    cloud.close()
    path = world.cloud / "changes.jsonl"
    rows = lines(path)
    own = next(i for i, e in enumerate(rows) if e["kind"] == "own")
    rows[own]["record"]["action"]["fields"]["title"] = "Hand edited"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    with pytest.raises(GatekeeperError, match="signature does not verify"):
        Gatekeeper.open(world.cloud)


def test_forged_identity_and_unknown_helper_are_stopped_not_logged(world):
    laptop = world.open(world.laptop)
    action = {"action": "add_item", "kind": "Note", "item_id": "note-1", "fields": {"text": "x"}}
    forged = make_record(1, "mallory", L, NOW, action, world.keys[C][0])
    ghost = make_record(1, "ghost", "ghost-helper", NOW, action, world.keys[C][0])
    for name, rec in (("mallory", forged), ("ghost", ghost)):
        (world.shared / f"{name}.jsonl").write_text(canonical(rec).decode() + "\n")
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["stopped", "stopped"]
    assert [o.origin_copy for o in outs] == ["ghost", "mallory"]
    assert all(o.reason and len(o.headline) <= 60 for o in outs)
    assert outs[0].headline == "bad signature on record 1 from ghost"
    assert "no slip for ghost-helper" in outs[0].reason
    assert outs[1].headline == "bad signature on record 1 from mallory"
    assert log_kinds(world.laptop) == [] and laptop.positions() == {}
    assert not any(i["id"] == "note-1" for i in laptop.snapshot()["items"])


# ---- reading the shared folder ----------------------------------------------------------

def test_gap_unreadable_line_and_ignored_files(world):
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud)
    for i in range(3):
        cloud.submit(C, {"action": "add_item", "kind": "Task", "item_id": f"task-n{i}",
                         "fields": {"title": f"t{i}"}})
    export_records(cloud, world.shared)
    path = world.shared / "cloud.jsonl"
    rows = path.read_text().splitlines(keepends=True)
    path.write_text(rows[0] + rows[2])  # record 2 dropped
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["received", "stopped"]
    assert "record 2 from cloud is missing" in outs[1].reason
    assert laptop.positions() == {"cloud": 1}
    assert len(log_kinds(world.laptop)) == 1
    path.write_text(rows[0] + "this is not json\n" + rows[1] + rows[2])
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "stopped"] and outs[1].origin_seq is None
    path.write_text("".join(rows))
    assert kinds(pull(laptop, world.shared)) == ["skipped", "received", "received"]
    # files that are not other copies' record files
    (world.shared / "laptop.jsonl").write_text("garbage\n")
    (world.shared / "Not A Copy.jsonl").write_text("garbage\n")
    (world.shared / "notes.txt").write_text("garbage\n")
    (world.shared / "zed.jsonl.tmp").write_text("garbage\n")
    assert kinds(pull(laptop, world.shared)) == ["skipped"] * 3


def test_a_long_line_is_unreadable_and_the_next_file_is_still_read(world):
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud)
    assert cloud.submit(C, {"action": "add_item", "kind": "Note", "item_id": "note-1",
                            "fields": {"text": "x"}}).outcome == "accepted"
    export_records(cloud, world.shared)
    (world.shared / "aaa.jsonl").write_text("x" * 1_100_000 + "\n")
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["stopped", "received"]
    assert [o.origin_copy for o in outs] == ["aaa", "cloud"]


def test_pull_of_a_missing_folder_is_empty(world, tmp_path):
    laptop = world.open(world.laptop)
    assert pull(laptop, tmp_path / "nowhere") == []


# ---- the newest slip rule ---------------------------------------------------------------

def test_newest_slip_this_copy_knows_decides(world):
    laptop, cloud = seeded_pair(world)
    assert cloud.submit(C, {"action": "add_item", "kind": "Note", "item_id": "note-5",
                            "fields": {"text": "a note"}}).outcome == "accepted"
    export_records(cloud, world.shared)
    world.install(world.laptop, C, version=2, drop="add Note (text)")  # same key, fewer rights
    laptop.reload_slips()
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "skipped", "refused"]
    assert outs[-1].headline == "cloud-helper may not add Note (text)"
    assert outs[-1].slip_version == 2
    assert not any(i["id"] == "note-5" for i in laptop.snapshot()["items"])


# ---- local key rules --------------------------------------------------------------------

def test_local_key_rules(world):
    wrong, _ = keys.generate_keypair()
    root = world.make_copy("third", extra_keys={C: wrong})  # no laptop-helper key at all
    gk = world.open(root)
    note = {"action": "add_item", "kind": "Note", "fields": {"text": "x"}}
    out = gk.submit(L, note)
    assert out.outcome == "refused" and out.headline == "laptop-helper cannot sign on this copy"
    assert "holds no key" in out.reason and len(out.headline) <= 60
    out = gk.submit(C, note)
    assert out.outcome == "refused" and out.headline == "cloud-helper cannot sign on this copy"
    assert "not the key in its slip" in out.reason and out.slip_version == 1
    assert (root / "changes.jsonl").read_text() == ""


# ---- stale ------------------------------------------------------------------------------

def test_both_sides_edit_the_same_field_and_each_records_a_clash(world):
    laptop, cloud = seeded_pair(world)
    edit = lambda value: {"action": "edit_field", "item_id": "task-12", "field": "status",
                          "last_seen": "todo", "value": value}
    assert laptop.submit(L, edit("doing")).outcome == "accepted"
    assert cloud.submit(C, edit("done")).outcome == "accepted"
    sync(cloud, world.shared)
    laptop_outs = sync(laptop, world.shared)
    cloud_outs = sync(cloud, world.shared)
    assert kinds(laptop_outs)[-1] == "clash" and kinds(cloud_outs)[-1] == "clash"
    assert log_kinds(world.laptop)[-1] == "clash" and log_kinds(world.cloud)[-1] == "clash"
    clash = lines(world.laptop / "changes.jsonl")[-1]
    assert set(clash) == {"n", "kind", "at", "record", "clash_id", "base"}
    assert clash["clash_id"].startswith("clash-") and clash["base"] and all(n >= 1 for _, n in clash["base"])
    status = lambda gk: next(i for i in gk.snapshot()["items"]
                             if i["id"] == "task-12")["fields"]["status"]
    assert status(laptop) == "doing" and status(cloud) == "done"


# ---- rebuild ----------------------------------------------------------------------------

def test_rebuild_after_received_refused_and_stale(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    cloud = world.open(world.cloud, TamperedGatekeeper)
    pull(cloud, world.shared)
    submit_all(cloud, C)
    export_records(cloud, world.shared)
    assert kinds(pull(laptop, world.shared)) == ["received", "received"]
    cloud.submit(C, {"action": "edit_field", "item_id": "task-12", "field": "status",
                     "last_seen": "todo", "value": "done"})
    cloud.submit(C, {"action": "remove_item", "item_id": "decision-email-login"})
    export_records(cloud, world.shared)
    forged = make_record(1, "mallory", L, NOW, {"action": "remove_item", "item_id": "task-7"},
                         world.keys[C][0])
    (world.shared / "mallory.jsonl").write_text(canonical(forged).decode() + "\n")
    laptop.submit(L, {"action": "edit_field", "item_id": "task-12", "field": "status",
                      "last_seen": "todo", "value": "doing"})
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["skipped", "skipped", "clash", "refused", "stopped"]  # mallory: forged
    before = laptop.snapshot()
    laptop.close()
    assert sorted(set(log_kinds(world.laptop))) == ["clash", "own", "received", "refused"]
    aside = Gatekeeper.rebuild(world.laptop)
    assert aside is not None
    again = world.open(world.laptop)
    assert again.snapshot() == before
    assert sum(i["labels"] == ["Refusal"] for i in before["items"]) == 1
    assert again.positions() == {"cloud": 4}


def test_rebuild_refuses_a_log_with_a_bad_signature(world):
    laptop, cloud = seeded_pair(world)
    laptop.close()
    path = world.laptop / "changes.jsonl"
    rows = lines(path)
    rows[0]["record"]["action"]["fields"]["title"] = "x"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    with pytest.raises(GatekeeperError, match="signature"):
        Gatekeeper.rebuild(world.laptop)
    assert not list(world.laptop.glob("graph.*"))


# ---- receive on its own -----------------------------------------------------------------

def test_receive_stops_on_garbage_and_never_raises(world):
    laptop = world.open(world.laptop)
    for junk in (None, 5, "x", [], {}, {"seq": 1}, {"seq": 0, "copy": "a", "helper": "b",
                                                     "at": NOW, "action": {}, "sig": "s"}):
        out = laptop.receive(junk)
        assert isinstance(out, ArrivalOutcome) and out.outcome == "stopped"
    lone = {"seq": 1, "copy": "other", "helper": C, "at": NOW,
            "action": {"action": "remove_item", "item_id": "x\ud800"}, "sig": "s"}
    assert laptop.receive(lone).outcome == "stopped"
    assert log_kinds(world.laptop) == []


def test_own_records_come_back_as_skipped(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    rec = laptop.own_records()[0]
    out = laptop.receive(rec)
    assert out.outcome == "skipped" and out.origin_copy == "laptop"


def test_gatekeeper_only_ids_are_invalid_for_helpers(world):
    laptop = world.open(world.laptop)
    for item_id in ("refusal-x", "helper-x", "slip-x", "slipline-x"):
        out = laptop.submit(L, {"action": "add_item", "kind": "Note", "item_id": item_id,
                                "fields": {"text": "x"}})
        assert out.outcome == "invalid", out


# ---- many threads -----------------------------------------------------------------------

def test_receives_and_submits_from_several_threads(world):
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    pull(cloud, world.shared)
    for i in range(10):
        assert cloud.submit(C, {"action": "add_item", "kind": "Note", "item_id": f"note-c{i}",
                                "fields": {"text": f"c{i}"}}).outcome == "accepted"
    export_records(cloud, world.shared)
    results, errors = [], []

    def submitter(t):
        try:
            for i in range(8):
                results.append(laptop.submit(L, {"action": "add_item", "kind": "Task",
                                                 "fields": {"title": f"t{t}-{i}"}}))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    def puller():
        try:
            results.extend(pull(laptop, world.shared))
            export_records(laptop, world.shared)
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=submitter, args=(t,)) for t in range(3)]
    threads += [threading.Thread(target=puller), threading.Thread(target=puller)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    got = [getattr(r, "outcome") for r in results]
    assert got.count("accepted") == 24 and got.count("received") == 10
    assert set(got) <= {"accepted", "received", "skipped"}
    laptop.close()
    entries = lines(world.laptop / "changes.jsonl")
    assert [e["n"] for e in entries] == list(range(1, len(entries) + 1))
    assert len(entries) == 13 + 24 + 10
    world.open(world.laptop)  # the log rules hold on reopen


# ---- forged records cannot use up another copy's record numbers -------------------------

def unsigned_note_records(count, claimed_copy="laptop"):
    return [{"seq": n, "copy": claimed_copy, "helper": L, "at": NOW,
             "action": {"action": "add_item", "kind": "Note", "item_id": f"note-f{n}",
                        "fields": {"text": "forged"}}, "sig": "AAAA"}
            for n in range(1, count + 1)]


def test_reviewer_attack_unsigned_records_claiming_laptop_in_cloud_file(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    third = world.open(world.make_copy("third"))
    (world.shared / "cloud.jsonl").write_text(
        "".join(canonical(r).decode() + "\n" for r in unsigned_note_records(13)))
    outs = pull(third, world.shared)
    assert kinds(outs) == ["stopped"] + ["received"] * 13  # cloud.jsonl stops at line 1
    assert outs[0].origin_copy == "cloud" and "claims to be from another copy" in outs[0].reason
    assert third.positions() == {"laptop": 13}  # laptop's real records all arrived
    assert log_kinds(world.tmp / "third") == ["received"] * 13
    assert not any(i["id"].startswith("note-f") for i in third.snapshot()["items"])


def test_wrong_copy_line_is_stopped_with_nothing_logged(world):
    third = world.open(world.make_copy("third"))
    (world.shared / "cloud.jsonl").write_text(
        "".join(canonical(r).decode() + "\n" for r in unsigned_note_records(3)))
    outs = pull(third, world.shared)
    assert kinds(outs) == ["stopped"]
    assert log_kinds(world.tmp / "third") == [] and third.positions() == {}


def test_cloud_helper_signed_records_claiming_laptop_in_laptop_file(world):
    laptop = world.open(world.laptop)
    submit_all(laptop, L)
    third = world.open(world.make_copy("third"))
    forged = [make_record(n, "laptop", C, NOW,
                          {"action": "add_item", "kind": "Note", "item_id": f"note-f{n}",
                           "fields": {"text": "forged"}}, world.keys[C][0])
              for n in range(1, 14)]  # genuinely signed by cloud-helper, claiming to be laptop
    (world.shared / "laptop.jsonl").write_text(
        "".join(canonical(r).decode() + "\n" for r in forged))
    outs = pull(third, world.shared)
    assert kinds(outs) == ["stopped"]
    assert outs[0].headline == "forged record 1 from laptop"
    assert "binds it to copy cloud" in outs[0].reason
    assert third.positions() == {} and log_kinds(world.tmp / "third") == []
    # laptop exports its real records over the bad file: all of them are received
    export_records(laptop, world.shared)
    outs = pull(third, world.shared)
    assert kinds(outs) == ["received"] * 13
    assert third.positions() == {"laptop": 13}
    assert not any(i["id"].startswith("note-f") for i in third.snapshot()["items"])


def test_a_slip_with_a_key_but_no_copy_is_rejected(world):
    text = (DEMO / "slips" / f"{L}.toml").read_text()
    pub = world.tmp / "k.pub"
    keys.save_public_key(world.keys[L][1], pub)
    head, sep, rest = text.partition("\nversion = ")
    version_line, _, tail = rest.partition("\n")
    data = f'{head}{sep}{version_line}\nkey = "{pub.read_text().strip()}"\n{tail}'.encode()
    with pytest.raises(SlipError, match="must also name the copy"):
        install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))


def test_local_write_refused_when_the_slip_names_another_copy(world):
    wrong_place = world.make_copy("third", extra_keys={C: world.keys[C][0]})
    gk = world.open(wrong_place)  # holds cloud-helper's real key, but its slip says "cloud"
    out = gk.submit(C, {"action": "add_item", "kind": "Note", "fields": {"text": "x"}})
    assert out.outcome == "refused" and out.headline == "cloud-helper cannot sign on this copy"
    assert "binds it to copy cloud, not third" in out.reason
    assert (wrong_place / "changes.jsonl").read_text() == ""


def test_open_refuses_a_log_whose_slip_names_another_copy(world):
    laptop, cloud = seeded_pair(world)
    laptop.close()
    world.install(world.laptop, C, version=2, copy="elsewhere")
    with pytest.raises(GatekeeperError, match="binds it to copy elsewhere, not cloud"):
        Gatekeeper.open(world.laptop)


def test_open_checks_the_signature_of_refused_entries_too(world):
    laptop, cloud, out = tampered_removal(world)
    assert kinds(pull(laptop, world.shared)) == ["refused"]
    laptop.close()
    path = world.laptop / "changes.jsonl"
    rows = lines(path)
    refused = next(r for r in rows if r["kind"] == "refused")
    refused["record"]["action"]["item_id"] = "decision-other"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    with pytest.raises(GatekeeperError, match="signature does not verify"):
        Gatekeeper.open(world.laptop)


# ---- special files in the shared folder -------------------------------------------------

@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named-pipe files (os.mkfifo) on Windows")
def test_a_named_pipe_in_the_shared_folder_is_skipped_not_waited_on(world):
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud)
    assert cloud.submit(C, {"action": "add_item", "kind": "Note", "item_id": "note-1",
                            "fields": {"text": "x"}}).outcome == "accepted"
    export_records(cloud, world.shared)
    os.mkfifo(world.shared / "aaa.jsonl")
    os.symlink(world.shared / "aaa.jsonl", world.shared / "bbb.jsonl")  # a link to a pipe
    warnings, result = [], []
    t = threading.Thread(target=lambda: result.extend(
        sync(laptop, world.shared, warn=warnings.append)), daemon=True)
    t.start()
    t.join(timeout=15)
    assert not t.is_alive(), "sync hung on a named pipe"
    assert kinds(result) == ["received"]
    assert len(warnings) == 2 and all("not a regular file" in w for w in warnings)
    assert "aaa.jsonl" in warnings[0] and "bbb.jsonl" in warnings[1]


def test_a_folder_in_place_of_the_own_file_skips_the_export_but_still_pulls(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    pull(cloud, world.shared)
    submit_all(cloud, C)
    export_records(cloud, world.shared)
    (world.shared / "laptop.jsonl").unlink()
    (world.shared / "laptop.jsonl").mkdir()
    warnings = []
    outs = sync(laptop, world.shared, warnings.append)
    assert kinds(outs) and set(kinds(outs)) == {"received"}
    assert len(warnings) == 1 and "laptop.jsonl" in warnings[0] and ".tmp" not in warnings[0]
    assert (world.shared / "laptop.jsonl").is_dir()
    assert [p.name for p in world.shared.iterdir() if p.name.endswith(".tmp")] == []


def test_a_failed_export_is_named_by_its_real_file_and_the_pull_still_runs(world, monkeypatch):
    import gatekeeper.sync as sync_mod
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    submit_all(laptop, L)
    export_records(laptop, world.shared)
    pull(cloud, world.shared)
    submit_all(cloud, C)
    export_records(cloud, world.shared)

    for gk in (laptop, cloud, laptop):  # slips are exchanged first, so only the export is left to fail
        sync_mod.exchange_slips(gk, world.shared, sync_mod.SlipSharing(), lambda m: None)

    def boom(*a, **k):
        raise PermissionError(13, "Permission denied")
    (world.shared / "laptop.jsonl").write_text("")  # the file differs from the records, so the export has to write it
    monkeypatch.setattr(sync_mod.os, "replace", boom)
    warnings = []
    outs = sync(laptop, world.shared, warnings.append)
    assert set(kinds(outs)) == {"received"}
    assert len(warnings) == 1 and "laptop.jsonl" in warnings[0] and ".tmp" not in warnings[0]
    assert [p.name for p in world.shared.iterdir() if p.name.endswith(".tmp")] == []


# ---- the permission layer ---------------------------------------------------------------

def layer_of(snap):
    return {"items": [i for i in snap["items"] if LAYER_LABELS & set(i["labels"])],
            "links": [x for x in snap["links"] if x[1] in LAYER_LINK_TYPES]}


def edit_graph(root, *statements):
    import relate
    conn = relate.connect(str(Path(root) / "graph"))
    try:
        for s in statements:
            conn.execute(s)
    finally:
        conn.close()


def test_both_copies_have_the_same_permission_layer_and_reopening_changes_nothing(world):
    laptop, cloud = seeded_pair(world)
    layer = layer_of(laptop.snapshot())
    assert layer["items"] and layer == layer_of(cloud.snapshot())
    before = (laptop.snapshot(), cloud.snapshot())
    laptop.close(), cloud.close()
    again = (world.open(world.laptop).snapshot(), world.open(world.cloud).snapshot())
    assert again == before


def test_a_hand_made_allows_link_is_undone_and_decides_nothing(world):
    laptop, cloud, out = tampered_removal(world)
    assert kinds(pull(laptop, world.shared)) == ["refused"]  # makes cloud-helper's SlipLine
    clean = laptop.snapshot()
    laptop.close()
    edit_graph(world.laptop,
               "MATCH (s:Slip {id: 'slip-cloud-helper-v1'}), (l:SlipLine {text: 'remove Decision'}) "
               "CREATE (s)-[:ALLOWS]->(l)")
    with Store.open(world.laptop / "graph") as s:
        assert len(s.snapshot()["links"]) == len(clean["links"]) + 1
    again = world.open(world.laptop)
    assert again.snapshot() == clean  # the hand-made link is gone
    # the cloud's tampered gatekeeper removes a second decision; the laptop still refuses it
    assert cloud.submit(C, {"action": "remove_item",
                            "item_id": "decision-prices-in-cents"}).outcome == "accepted"
    export_records(cloud, world.shared)
    outs = pull(again, world.shared)
    assert kinds(outs) == ["skipped", "refused"]
    assert outs[-1].headline == "cloud-helper may not remove Decision"
    assert any(i["id"] == "decision-prices-in-cents" for i in again.snapshot()["items"])


@pytest.mark.parametrize("how", ["reload", "reopen"])
def test_a_newer_slip_moves_current_slip_and_keeps_the_old_one_as_history(world, how):
    laptop, cloud = seeded_pair(world)
    world.install(world.laptop, C, version=2, drop="add Note (text)")
    if how == "reload":
        laptop.reload_slips()
        snap = laptop.snapshot()
    else:
        laptop.close()
        snap = world.open(world.laptop).snapshot()
    links = layer_of(snap)["links"]
    assert ["helper-cloud-helper", "CURRENT_SLIP", "slip-cloud-helper-v2"] in links
    assert ["helper-cloud-helper", "CURRENT_SLIP", "slip-cloud-helper-v1"] not in links
    allows = lambda v: [x for x in links if x[:2] == [f"slip-cloud-helper-v{v}", "ALLOWS"]]
    assert len(allows(1)) == 5 and len(allows(2)) == 4  # version 1 stays with all its lines
    assert ["helper-cloud-helper", "HAS_SLIP", "slip-cloud-helper-v1"] in links
