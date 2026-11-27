"""Two copies always agree about clashes (docs/clashes.md): the reviewer's sequences, a
randomized convergence test, the replay check, three copies and removed items."""

import json
import os
import random

import pytest

from gatekeeper import keys
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.records import make_record
from gatekeeper.store import clash_value_id_for, same_snapshot
from gatekeeper.sync import export_records, pull, sync

from test_clash_wiring import (NOW, clash_parts, edit, forge_into_shared, item, status)
from test_sync import C, L, kinds, lines, log_kinds, seeded_pair, submit_all, world  # noqa: F401


def waiting(gk):
    return [i for i in gk.snapshot()["items"]
            if i["labels"] == ["Clash"] and i["fields"]["status"] == "waiting"]


def quiet(world, laptop, cloud, rounds=12):
    """Sync both ways until two whole rounds in a row move nothing (a copy's export is not an
    outcome, so one quiet round can still hide a record the other copy has not read)."""
    calm = 0
    for _ in range(rounds):
        outs = sync(cloud, world.shared) + sync(laptop, world.shared)
        assert "stopped" not in kinds(outs), outs
        calm = calm + 1 if all(o.outcome == "skipped" for o in outs) else 0
        if calm == 2:
            return
    raise AssertionError("the copies never went quiet")


def same_everything(laptop, cloud):
    a, b = laptop.snapshot(), cloud.snapshot()
    if not same_snapshot(a, b):
        key = lambda x: json.dumps(x, sort_keys=True)
        only_a = [x for x in a["items"] + a["links"] if key(x) not in {key(y) for y in b["items"] + b["links"]}]
        only_b = [x for x in b["items"] + b["links"] if key(x) not in {key(y) for y in a["items"] + a["links"]}]
        raise AssertionError(f"the two copies differ\nonly laptop: {only_a}\nonly cloud: {only_b}")


def clash_items(gk):
    return clash_parts(gk.snapshot())


def entries(root, kind):
    return [e for e in lines(root / "changes.jsonl") if e["kind"] == kind]


# ---- the reviewer's sequences ------------------------------------------------------------

def test_sequence_a_one_copy_edits_a_field_twice_while_apart(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    edit(cloud, C, "blocked", last_seen="done")
    sync(cloud, world.shared)
    laptop_outs = sync(laptop, world.shared)
    assert kinds(laptop_outs)[-2:] == ["clash", "clash_update"]
    cloud_outs = sync(cloud, world.shared)
    assert kinds(cloud_outs)[-1] == "clash"
    assert clash_items(laptop) == clash_items(cloud)
    items, links = clash_items(laptop)
    assert len([i for i in items if i["labels"] == ["Clash"]]) == 1
    sides = {i["fields"]["copy"]: i["fields"] for i in items if i["labels"] == ["ClashValue"]}
    assert sides["cloud"]["value"] == "blocked" and sides["laptop"]["value"] == "doing"
    assert status(laptop) == "doing" and status(cloud) == "blocked"
    cid = laptop_outs[-1].clash_id
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(laptop) == "blocked"


def test_sequence_b_an_edit_after_the_clash_is_refused_and_an_early_remote_edit_updates(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)  # exports only the first cloud edit
    edit(cloud, C, "blocked", last_seen="done")  # before the cloud knows of the clash
    outs = sync(laptop, world.shared)
    assert kinds(outs)[-1] == "clash"
    out = laptop.submit(L, {"action": "edit_field", "item_id": "task-12", "field": "status",
                            "last_seen": "doing", "value": "review"})
    assert out.outcome == "refused" and out.headline == "task-12 status is waiting for a person"
    assert len(out.headline) <= 60 and status(laptop) == "doing"
    assert len(laptop.own_records()) == 14  # nothing was signed for the refused edit
    sync(cloud, world.shared)  # the cloud now has both its edits out and reads the laptop's
    assert kinds(sync(laptop, world.shared))[-1:] == ["clash_update"]
    assert clash_items(laptop) == clash_items(cloud)
    # the cloud is frozen too once it knows
    assert cloud.submit(C, {"action": "edit_field", "item_id": "task-12", "field": "status",
                            "last_seen": "blocked", "value": "x"}).outcome == "refused"
    cid = waiting(laptop)[0]["id"]
    assert laptop.settle(cid, "laptop", world.owner).outcome == "accepted"
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(cloud) == "doing"


@pytest.mark.parametrize("pick", ["cloud", "laptop"])
def test_sequence_c_an_edit_made_before_the_settlement_arrives(world, pick):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    edit(cloud, C, "blocked", last_seen="done")  # the cloud has not heard of the clash
    outs = sync(laptop, world.shared)
    cid = outs[-1].clash_id
    assert laptop.settle(cid, pick, world.owner).outcome == "accepted"
    sync(laptop, world.shared)
    cloud_outs = sync(cloud, world.shared)  # clash against the laptop's edit, then the settlement
    assert kinds(cloud_outs)[-2:] == ["clash", "received"]
    laptop_outs = sync(laptop, world.shared)  # the late edit is overtaken by the settlement
    assert kinds(laptop_outs)[-1] == "superseded" and laptop_outs[-1].clash_id == cid
    assert log_kinds(world.laptop)[-1] == "superseded"
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(laptop) == status(cloud) == ("done" if pick == "cloud" else "doing")
    assert not waiting(laptop) and not waiting(cloud)


def test_a_settlement_for_a_clash_the_other_copy_never_made(world):
    """The cloud's later edit agrees with the laptop's, so the cloud sees nothing to clash
    with; the laptop settled a clash against the cloud's earlier edit. The settlement makes the
    clash on the cloud (settled), so the graphs still end equal."""
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "review")
    sync(cloud, world.shared)  # only the first cloud edit is out
    edit(cloud, C, "doing", last_seen="review")  # the same value as the laptop's edit
    cid = sync(laptop, world.shared)[-1].clash_id
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"  # review
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(laptop) == status(cloud) == "review"
    assert "stale" in log_kinds(world.cloud) and "superseded" in log_kinds(world.laptop)
    assert not waiting(laptop) and not waiting(cloud)
    for gk in (laptop, cloud):
        gk.close()
    for root in (world.laptop, world.cloud):
        world.open(root).close()  # the startup check replays it


def test_two_sides_that_come_to_agree_drop_the_clash(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "review")
    sync(cloud, world.shared)
    edit(cloud, C, "doing", last_seen="review")
    sync(cloud, world.shared)
    sync(laptop, world.shared)  # clash (review vs doing), then the update: both say doing
    outs = sync(cloud, world.shared)
    assert not waiting(laptop) and not waiting(cloud)
    assert clash_items(laptop) == clash_items(cloud) == ([], [])
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(laptop) == "doing" and status(cloud) == "doing"
    # unfrozen again
    edit(laptop, L, "done", last_seen="doing")


def test_an_edit_after_the_settlement_is_a_normal_edit(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    cid = sync(laptop, world.shared)[-1].clash_id
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    edit(laptop, L, "archived", last_seen="done")  # the field is free again once settled
    quiet(world, laptop, cloud)
    same_everything(laptop, cloud)
    assert status(cloud) == "archived"


def test_a_same_value_is_not_a_clash_and_converges(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "done")
    edit(cloud, C, "done")
    quiet(world, laptop, cloud)
    assert "stale" in log_kinds(world.laptop) and "stale" in log_kinds(world.cloud)
    assert clash_items(laptop) == ([], [])
    same_everything(laptop, cloud)


# ---- randomized convergence ---------------------------------------------------------------

STATUSES = ["todo", "doing", "done", "blocked", "review"]
TASKS = ["task-12", "task-20", "task-21"]


def random_run(world, seed):
    rng = random.Random(seed)
    laptop, cloud = seeded_pair(world)
    for task in TASKS[1:]:
        out = cloud.submit(C, {"action": "add_item", "kind": "Task", "item_id": task,
                               "fields": {"title": task, "status": "todo"}})
        assert out.outcome == "accepted", out
    quiet(world, laptop, cloud)

    def edit_status(gk, helper):
        task = rng.choice(TASKS)
        out = gk.submit(helper, {"action": "edit_field", "item_id": task, "field": "status",
                                 "last_seen": status(gk, task), "value": rng.choice(STATUSES)})
        assert out.outcome in ("accepted", "refused"), out
        if out.outcome == "refused":
            assert out.headline.endswith("is waiting for a person"), out

    def settle_one(rng_pick=True):
        clashes = waiting(laptop)
        if clashes:
            clash = rng.choice(clashes)
            copies = sorted(i["fields"]["copy"] for i in laptop.snapshot()["items"]
                            if i["labels"] == ["ClashValue"]
                            and i["id"].startswith(f"clashvalue-{clash['id']}-"))
            out = laptop.settle(clash["id"], rng.choice(copies), world.owner)
            assert out.outcome == "accepted", out

    for _ in range(rng.randint(10, 20)):
        step = rng.choice(["laptop edit", "cloud edit", "laptop sync", "cloud sync", "settle"])
        if step == "laptop edit":
            edit_status(laptop, L)
        elif step == "cloud edit":
            edit_status(cloud, C)
        elif step == "laptop sync":
            sync(laptop, world.shared)
        elif step == "cloud sync":
            sync(cloud, world.shared)
        else:
            settle_one()
    for _ in range(10):
        quiet(world, laptop, cloud)
        if not waiting(laptop):
            break
        for _ in waiting(laptop):
            settle_one()
    quiet(world, laptop, cloud)
    return laptop, cloud


SEEDS = int(os.environ.get("CONVERGENCE_SEEDS", "40"))  # more seeds when hunting a bug


@pytest.mark.parametrize("seed", range(SEEDS))
def test_random_schedules_always_converge(world, seed):
    laptop, cloud = random_run(world, seed)
    try:
        same_everything(laptop, cloud)
        assert not waiting(laptop) and not waiting(cloud)
        before = {"laptop": laptop.snapshot(), "cloud": cloud.snapshot()}
        for gk in (laptop, cloud):
            gk.close()
        for name, root in (("laptop", world.laptop), ("cloud", world.cloud)):
            reopened = world.open(root)  # the startup check replays and re-checks every entry
            assert same_snapshot(reopened.snapshot(), before[name])
            reopened.close()
            assert Gatekeeper.rebuild(root) is not None
            rebuilt = world.open(root)
            assert same_snapshot(rebuilt.snapshot(), before[name])
            rebuilt.close()
    except BaseException:
        print(f"convergence failed for seed {seed}")
        raise


# ---- the log is the check -----------------------------------------------------------------

def clash_world(world):
    """Both copies clashed on task-12 status and swapped; both closed. Returns the log path
    of the laptop."""
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    laptop.close()
    cloud.close()
    return world.laptop / "changes.jsonl"


def rewrite(path, edit_entry):
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for row in rows:
        if row["kind"] == "clash":
            edit_entry(row)
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                            for r in rows))


def add_local(row):
    row["local"] = {"copy": "laptop", "seq": 14, "helper": L, "value": "forged"}


def change_base(row):
    row["base"] = {"copy": "laptop", "seq": 1}


def change_id(row):
    row["clash_id"] = "clash-0000000000000000"


def settlement_inside(row):
    row["record"] = {**row["record"], "helper": "owner",
                     "action": {"action": "settle_clash", "clash_id": row["clash_id"],
                                "item_id": "task-12", "field": "status", "value": "x",
                                "winner_copy": "cloud", "winner_seq": 3,
                                "loser_copy": "laptop", "loser_seq": 14, "loser_value": "doing",
                                "base_copy": "laptop", "base_seq": 2}}


def as_update(row):
    row["kind"] = "clash_update"
    del row["base"]


def as_stale(row):
    row["kind"] = "stale"
    row["current_value"] = "doing"
    del row["base"], row["clash_id"]


@pytest.mark.parametrize("change, why", [
    (add_local, "needs exactly"), (change_base, "base"), (change_id, "clash is clash-"),
    (settlement_inside, "edit_field"), (as_update, "should have been logged as clash"),
    (as_stale, "should have been logged as clash, not stale"),
])
def test_a_hand_edited_clash_entry_stops_the_copy_and_rebuild(world, change, why):
    path = clash_world(world)
    rewrite(path, change)
    with pytest.raises(GatekeeperError, match=why):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    with pytest.raises(GatekeeperError, match=why):
        Gatekeeper.rebuild(world.laptop, lock_attempts=2, lock_wait=0.05)


@pytest.mark.parametrize("kind", ["superseded", "clash_update"])
def test_a_hand_edited_superseded_or_update_entry_stops_the_copy(world, kind):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    edit(cloud, C, "blocked", last_seen="done")
    cid = sync(laptop, world.shared)[-1].clash_id
    if kind == "superseded":
        assert laptop.settle(cid, "laptop", world.owner).outcome == "accepted"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    assert kind in log_kinds(world.laptop)
    laptop.close()
    path = world.laptop / "changes.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for row in rows:
        if row["kind"] == kind:
            row["clash_id"] = "clash-0000000000000000"
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                            for r in rows))
    with pytest.raises(GatekeeperError, match="the clash is clash-"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    with pytest.raises(GatekeeperError, match="the clash is clash-"):
        Gatekeeper.rebuild(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_the_startup_message_names_the_line(world):
    path = clash_world(world)
    rewrite(path, change_base)
    n = [json.loads(x)["n"] for x in path.read_text().splitlines()
         if json.loads(x)["kind"] == "clash"][0]
    with pytest.raises(GatekeeperError, match=f"log entry {n} cannot be replayed"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_dropping_a_clash_entry_is_caught(world):
    path = clash_world(world)
    rows = path.read_text().splitlines()
    kept = [r for r in rows if json.loads(r)["kind"] != "clash"]
    assert len(kept) == len(rows) - 1
    # renumber so the log is well formed; the graph no longer matches or the log is refused
    fixed = []
    for n, r in enumerate(kept, 1):
        row = json.loads(r)
        row["n"] = n
        fixed.append(json.dumps(row, sort_keys=True, separators=(",", ":")))
    path.write_text("\n".join(fixed) + "\n")
    with pytest.raises(GatekeeperError):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_a_forged_seen_on_an_own_record_stops_the_copy(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    laptop.close()
    path = world.laptop / "changes.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    own = [r for r in rows if r["kind"] == "own"][-1]
    own["record"] = make_record(own["record"]["seq"], "laptop", L, own["record"]["at"],
                                own["record"]["action"], world.keys[L][0], {"cloud": 1})
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                            for r in rows))
    with pytest.raises(GatekeeperError, match="seen"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_seen_is_signed_so_editing_it_in_a_shared_record_is_stopped(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    export_records(cloud, world.shared)
    path = world.shared / "cloud.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    assert rows[-1]["seen"] and rows[-1]["seen"]["laptop"] >= 13
    rows[-1]["seen"] = {"laptop": rows[-1]["seen"]["laptop"] + 1}  # claim to have seen more
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                            for r in rows))
    export_records(laptop, world.shared)
    before = laptop.snapshot()
    outs = pull(laptop, world.shared)
    assert kinds(outs)[-1] == "stopped" and outs[-1].headline.startswith("bad signature")
    assert same_snapshot(laptop.snapshot(), before)
    rows[-1]["seen"] = {}
    path.write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                            for r in rows))
    assert kinds(pull(laptop, world.shared))[-1] == "stopped"


def test_every_record_carries_the_read_positions_at_write_time(world):
    laptop, cloud = seeded_pair(world)
    laptop_seen = [r["seen"] for r in laptop.own_records()]
    assert laptop_seen == [{}] * len(laptop_seen)  # the laptop wrote its seed before reading
    out = edit(laptop, L, "doing")
    assert laptop.own_records()[-1]["seen"] == dict(laptop.positions()) == {
        "cloud": len(cloud.own_records())}
    assert all("cloud" not in r["seen"] for r in cloud.own_records())
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    assert out.seq == laptop.own_records()[-1]["seq"]
    assert laptop.own_records()[-1]["seen"] == {"cloud": 2}  # fixed when it was written
    later = edit(laptop, L, "New title", field="title", last_seen="Add password reset email")
    assert laptop.own_records()[-1]["seq"] == later.seq
    assert laptop.own_records()[-1]["seen"] == {"cloud": cloud.own_records()[-1]["seq"]}


# ---- three copies --------------------------------------------------------------------------

def hidden(world, name):
    """Take `name`'s file out of the shared folder (its copy writes it again on its next sync),
    so a copy that reads the folder only sees the others."""
    path = world.shared / f"{name}.jsonl"
    saved = path.read_bytes()
    path.unlink()
    return lambda: path.write_bytes(saved)


def three(world):
    """The laptop and the cloud in step, and a third copy that has read the laptop's seed
    records first (it reads files in name order, and the cloud's records build on the laptop's)."""
    laptop, cloud = seeded_pair(world)
    third = world.open(world.make_copy("third"))
    restore = hidden(world, "cloud")
    pull(third, world.shared)
    restore()
    pull(third, world.shared)
    return laptop, cloud, third


def test_a_third_copy_never_clashes_with_its_own_sender_earlier_record(world):
    """The laptop edits, the cloud builds on that edit, the laptop builds on the cloud's, and
    the third copy reads the laptop's two edits before the cloud's. The second edit cannot
    clash with the first: it saw it (it is the same copy's earlier record)."""
    laptop, cloud, third = three(world)
    same_everything(laptop, third)
    edit(laptop, L, "doing")
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    edit(cloud, C, "done", last_seen="doing")
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    assert status(laptop) == "done"
    edit(laptop, L, "blocked", last_seen="done")
    sync(laptop, world.shared)
    restore = hidden(world, "cloud")
    outs = [o for o in pull(third, world.shared) if o.outcome != "skipped"]
    restore()
    assert kinds(outs) == ["received", "stale"]  # the second edit does not fit the third's graph
    assert not clash_parts(third.snapshot())[0]
    assert "clash" not in log_kinds(world.tmp / "third")


def test_a_third_copy_updates_a_side_when_one_sender_edits_twice(world):
    laptop, cloud, third = three(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    edit(cloud, C, "blocked", last_seen="done")
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    outs = pull(third, world.shared)
    assert "clash_update" in kinds(outs) or "clash" in kinds(outs)
    assert len(clash_parts(third.snapshot())[0]) == 3  # one Clash, two ClashValues


def test_a_settlement_that_reaches_a_third_copy_before_its_clash_is_refused(world):
    """Known limit (docs/clashes.md): the third copy has not read the clash's records yet."""
    laptop, cloud, third = three(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    cid = sync(laptop, world.shared)[-1].clash_id
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    export_records(laptop, world.shared)
    restore = hidden(world, "cloud")  # the third copy has not been given the cloud's records
    outs = [o for o in pull(third, world.shared) if o.outcome != "skipped"]
    restore()
    assert kinds(outs)[-1] == "refused" and outs[-1].helper == "owner"
    assert "no clash" in outs[-1].reason


# ---- an item that is removed ---------------------------------------------------------------

def remove_task(gk, helper, item_id="task-12"):
    for link in ("TOUCHES",):
        gk.submit(helper, {"action": "remove_link", "link": link, "from_id": item_id,
                           "to_id": "area-auth"})
    return gk.submit(helper, {"action": "remove_item", "item_id": item_id})


def test_a_clash_on_a_removed_item_can_still_be_settled(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    cid = sync(laptop, world.shared)[-1].clash_id
    assert remove_task(laptop, L).outcome == "accepted"  # a removal is allowed while waiting
    assert item(laptop, "task-12") is None
    assert [c["id"] for c in waiting(laptop)] == [cid]
    out = laptop.settle(cid, "cloud", world.owner)
    assert out.outcome == "accepted", out
    quiet(world, laptop, cloud)
    assert item(laptop, "task-12") is None and item(cloud, "task-12") is None
    same_everything(laptop, cloud)
    clash = next(i for i in laptop.snapshot()["items"] if i["id"] == cid)
    assert clash["fields"]["status"] == "settled" and clash["fields"]["settled_value"] == "done"
    assert not [x for x in laptop.snapshot()["links"] if x[1] == "ON"]
    assert not waiting(laptop) and not waiting(cloud)


def test_a_removed_item_clash_survives_restart_and_rebuild(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    cid = sync(laptop, world.shared)[-1].clash_id
    remove_task(laptop, L)
    laptop.settle(cid, "laptop", world.owner)
    quiet(world, laptop, cloud)
    before = laptop.snapshot()
    laptop.close()
    again = world.open(world.laptop)
    assert same_snapshot(again.snapshot(), before)
    again.close()
    Gatekeeper.rebuild(world.laptop)
    assert same_snapshot(world.open(world.laptop).snapshot(), before)


def test_the_known_limit_both_copies_settling_apart_leaves_them_different(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    cid = waiting(laptop)[0]["id"]
    sync(cloud, world.shared)
    assert laptop.settle(cid, "laptop", world.owner).outcome == "accepted"
    assert cloud.settle(cid, "cloud", world.owner).outcome == "accepted"
    outs = (sync(laptop, world.shared) + sync(cloud, world.shared)
            + sync(laptop, world.shared))
    assert [o.outcome for o in outs if o.helper == "owner"] == ["refused", "refused"]
    assert not same_snapshot(laptop.snapshot(), cloud.snapshot())
