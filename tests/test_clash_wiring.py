"""Clashes through the gatekeeper, sync and the command line (docs/clashes.md)."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from gatekeeper import keys
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.records import canonical, make_record
from gatekeeper.slips import SlipError
from gatekeeper.store import clash_value_id_for, same_snapshot
from gatekeeper.sync import export_records, pull, sync
from gatekeeper.tampered import TamperedGatekeeper

from test_cli import REPO, home, outcomes, run, two  # noqa: F401  (fixtures and the CLI runner)
from test_sync import C, L, kinds, log_kinds, memory_only, seeded_pair, world  # noqa: F401

NOW = "2026-11-26T12:00:00Z"
CLASH_PARTS = {"Clash", "ClashValue"}
CLASH_LINKS = {"OFFERS", "ON", "WRITTEN_BY", "WON"}
CLOUD_SEQ, LAPTOP_SEQ = 3, 14  # the clashing edits: the cloud's 3rd own record, the laptop's 14th


def edit(gk, helper, value, item="task-12", field="status", last_seen="todo"):
    out = gk.submit(helper, {"action": "edit_field", "item_id": item, "field": field,
                             "last_seen": last_seen, "value": value})
    assert out.outcome == "accepted", out
    return out


def item(gk, item_id):
    return next((i for i in gk.snapshot()["items"] if i["id"] == item_id), None)


def status(gk, item_id="task-12"):
    return item(gk, item_id)["fields"]["status"]


def clash_parts(snap):
    return ([i for i in snap["items"] if CLASH_PARTS & set(i["labels"])],
            [x for x in snap["links"] if x[1] in CLASH_LINKS])


BASES = {}  # clash id -> the base its clash entry logged (settlements name it)


def clash_pair(world):
    """Both copies set task-12 status while apart (cloud done, laptop doing) and swap notes.
    Returns (laptop, cloud, clash id)."""
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "doing")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    laptop_outs = sync(laptop, world.shared)
    cloud_outs = sync(cloud, world.shared)
    assert kinds(laptop_outs)[-1] == "clash" and kinds(cloud_outs)[-1] == "clash"
    assert laptop_outs[-1].clash_id == cloud_outs[-1].clash_id
    BASES[laptop_outs[-1].clash_id] = json.loads(
        (world.laptop / "changes.jsonl").read_text().splitlines()[-1])["base"]
    assert (laptop_outs[-1].origin_seq, cloud_outs[-1].origin_seq) == (CLOUD_SEQ, LAPTOP_SEQ)
    return laptop, cloud, laptop_outs[-1].clash_id


def settled_pair(world):
    laptop, cloud, cid = clash_pair(world)
    out = laptop.settle(cid, "cloud", world.owner)
    assert out.outcome == "accepted", out
    sync(laptop, world.shared)
    outs = sync(cloud, world.shared)
    assert kinds(outs)[-1] == "received"
    return laptop, cloud, cid


# ---- the clash itself ------------------------------------------------------------------

def test_a_clash_is_the_same_item_on_both_copies_and_each_keeps_its_value(world):
    laptop, cloud, cid = clash_pair(world)
    assert status(laptop) == "doing" and status(cloud) == "done"
    assert clash_parts(laptop.snapshot()) == clash_parts(cloud.snapshot())
    items, links = clash_parts(laptop.snapshot())
    clash = next(i for i in items if i["labels"] == ["Clash"])
    assert clash["id"] == cid and clash["fields"]["status"] == "waiting"
    assert sorted(i["fields"]["value"] for i in items if i["labels"] == ["ClashValue"]) \
        == ["doing", "done"]
    assert sorted(i["id"] for i in items if i["labels"] == ["ClashValue"]) == sorted(
        [clash_value_id_for(cid, "cloud"), clash_value_id_for(cid, "laptop")])
    assert log_kinds(world.laptop)[-1] == "clash" and log_kinds(world.cloud)[-1] == "clash"
    entry = json.loads((world.laptop / "changes.jsonl").read_text().splitlines()[-1])
    assert set(entry) == {"n", "kind", "at", "record", "clash_id", "base"}
    assert entry["clash_id"] == cid and entry["record"]["copy"] == "cloud"
    assert entry["base"]["seq"] >= 1  # the last record both sides had seen


def test_the_same_value_on_both_sides_is_not_a_clash(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "done")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    assert kinds(sync(laptop, world.shared))[-1] == "stale"
    assert kinds(sync(cloud, world.shared))[-1] == "stale"
    assert log_kinds(world.laptop)[-1] == "stale"
    assert clash_parts(laptop.snapshot()) == ([], [])
    assert same_snapshot(laptop.snapshot(), cloud.snapshot())


def test_edits_to_different_fields_are_not_a_clash(world):
    laptop, cloud = seeded_pair(world)
    edit(laptop, L, "Add password reset (v2)", field="title", last_seen="Add password reset email")
    edit(cloud, C, "done")
    sync(cloud, world.shared)
    assert kinds(sync(laptop, world.shared))[-1] == "received"
    assert kinds(sync(cloud, world.shared))[-1] == "received"
    assert clash_parts(laptop.snapshot()) == ([], [])
    assert same_snapshot(laptop.snapshot(), cloud.snapshot())
    assert item(laptop, "task-12")["fields"]["title"] == "Add password reset (v2)"
    assert status(laptop) == "done"


def test_an_edit_arriving_at_a_copy_that_removed_the_item_is_refused_and_a_removal_is_applied(
        world):
    laptop, cloud = seeded_pair(world)
    edit(cloud, C, "done")
    out = laptop.submit(L, {"action": "remove_link", "link": "TOUCHES", "from_id": "task-12",
                            "to_id": "area-auth"})
    assert out.outcome == "accepted", out
    assert laptop.submit(L, {"action": "remove_item", "item_id": "task-12"}).outcome == "accepted"
    sync(cloud, world.shared)
    laptop_outs = sync(laptop, world.shared)
    assert kinds(laptop_outs)[-1] == "refused"
    refusal = laptop.why_refused(laptop_outs[-1].refusal_id)
    assert refusal["step"] == "invalid"
    cloud_outs = sync(cloud, world.shared)
    assert kinds(cloud_outs)[-2:] == ["received", "received"]  # the unlink, then the removal
    assert item(cloud, "task-12") is None and item(laptop, "task-12") is None
    assert clash_parts(laptop.snapshot()) == ([], [])


# ---- settling ----------------------------------------------------------------------------

def test_settle_on_the_laptop_then_the_cloud_receives_it(world):
    laptop, cloud, cid = clash_pair(world)
    out = laptop.settle(cid, "cloud", world.owner)
    assert (out.outcome, out.helper, out.item_id, out.current_value) == (
        "accepted", "owner", "task-12", "done")
    assert status(laptop) == "done" and status(cloud) == "done"
    sync(laptop, world.shared)
    outs = sync(cloud, world.shared)
    assert kinds(outs)[-1] == "received" and outs[-1].helper == "owner"
    assert same_snapshot(laptop.snapshot(), cloud.snapshot())
    items, links = clash_parts(laptop.snapshot())
    clash = next(i for i in items if i["labels"] == ["Clash"])
    owner_id = keys.key_id(keys.load_public_key(world.tmp / "owner.pub"))
    assert clash["fields"]["status"] == "settled" and clash["fields"]["settled_value"] == "done"
    assert clash["fields"]["winner_copy"] == "cloud" and clash["fields"]["settled_by"] == owner_id
    assert [cid, "WON", clash_value_id_for(cid, "cloud")] in links
    last = json.loads((world.laptop / "changes.jsonl").read_text().splitlines()[-1])
    assert last["kind"] == "own" and last["record"]["helper"] == "owner"


def test_settling_for_the_laptop_value_changes_the_cloud(world):
    laptop, cloud, cid = clash_pair(world)
    assert laptop.settle(cid, "laptop", world.owner).outcome == "accepted"
    assert status(laptop) == "doing"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    assert status(cloud) == "doing"
    assert same_snapshot(laptop.snapshot(), cloud.snapshot())


def test_settle_asks_for_the_owner_key_a_waiting_clash_and_an_offered_copy(world):
    laptop, cloud, cid = clash_pair(world)
    stranger, _ = keys.generate_keypair()
    helper_key = world.keys[L][0]
    for key in (stranger, helper_key, "not a key", None):
        out = laptop.settle(cid, "cloud", key)
        assert out.outcome == "refused" and out.headline == "not the owner's key", key
    assert laptop.settle("clash-0000000000000000", "cloud", world.owner).outcome == "invalid"
    assert laptop.settle(cid, "mars", world.owner).outcome == "invalid"
    assert laptop.settle(cid, 5, world.owner).outcome == "invalid"
    assert status(laptop) == "doing"
    assert len(laptop.own_records()) == LAPTOP_SEQ  # nothing was signed
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    again = laptop.settle(cid, "laptop", world.owner)
    assert again.outcome == "invalid" and again.headline == "already settled"
    assert status(laptop) == "done"
    refusals = (world.laptop / "refusals.jsonl").read_text()
    assert "not the owner's key" in refusals and "private" not in refusals.lower()


# ---- the other copy re-checks a settlement ----------------------------------------------

def forge_into_shared(world, laptop, record):
    """The laptop's own records plus one extra line, written as laptop.jsonl."""
    records = laptop.own_records() + [record]
    text = "".join(canonical(r).decode() + "\n" for r in records)
    (world.shared / "laptop.jsonl").write_text(text)


def settle_action(cid, **over):
    base = {"action": "settle_clash", "clash_id": cid, "item_id": "task-12", "field": "status",
            "value": "done", "winner_copy": "cloud", "winner_seq": CLOUD_SEQ,
            "loser_copy": "laptop", "loser_seq": LAPTOP_SEQ, "loser_value": "doing",
            "base_copy": "laptop", "base_seq": 2}
    if cid in BASES:
        base.update(base_copy=BASES[cid]["copy"], base_seq=BASES[cid]["seq"])
    return {**base, **over}


def next_laptop_record(world, laptop, action, key, helper="owner", seq_add=1):
    seq = laptop.own_records()[-1]["seq"] + seq_add
    return make_record(seq, "laptop", helper, NOW, action, key)


@pytest.mark.parametrize("who", ["helper key", "wrong owner key"])
def test_a_settlement_with_the_wrong_signature_is_stopped(world, who):
    laptop, cloud, cid = clash_pair(world)
    key = world.keys[L][0] if who == "helper key" else keys.generate_keypair()[0]
    forge_into_shared(world, laptop, next_laptop_record(world, laptop, settle_action(cid), key))
    before = cloud.snapshot()
    outs = pull(cloud, world.shared)
    assert kinds(outs)[-1] == "stopped" and outs[-1].headline.startswith("bad signature")
    assert same_snapshot(cloud.snapshot(), before)
    assert log_kinds(world.cloud)[-1] == "clash"
    assert cloud.positions()["laptop"] == LAPTOP_SEQ  # the bad line did not move the position


def test_a_helper_named_record_with_a_settle_action_is_stopped(world):
    laptop, cloud, cid = clash_pair(world)
    rec = next_laptop_record(world, laptop, settle_action(cid), world.keys[L][0], helper=L)
    forge_into_shared(world, laptop, rec)
    outs = pull(cloud, world.shared)
    assert kinds(outs)[-1] == "stopped" and outs[-1].headline == "not a record"


@pytest.mark.parametrize("why, over, reason", [
    ("unknown clash", {"clash_id": "clash-ffffffffffffffff"}, "no clash"),
    ("a value that was not offered", {"value": "bogus"}, "did not write that value"),
    ("a winner that was not read here", {"winner_seq": 99}, "is not known here"),
    ("a loser that was not read here", {"loser_seq": 99}, "is not known here"),
    ("a copy that was not offered", {"winner_copy": "mars"}, "not one of the clash's two copies"),
    ("another field", {"field": "title", "value": "x"}, "did not write that value"),
])
def test_a_signed_settlement_that_does_not_fit_is_refused_as_invalid(world, why, over, reason):
    laptop, cloud, cid = clash_pair(world)
    action = settle_action(over.get("clash_id", cid), **{k: v for k, v in over.items()
                                                          if k != "clash_id"})
    forge_into_shared(world, laptop, next_laptop_record(world, laptop, action, world.owner))
    before = cloud.snapshot()
    outs = pull(cloud, world.shared)
    assert kinds(outs)[-1] == "refused", why
    assert reason in outs[-1].reason, outs[-1].reason
    refusal = cloud.why_refused(outs[-1].refusal_id)
    assert refusal["step"] == "invalid" and refusal["helper"] == "owner"
    assert status(cloud) == "done"
    clashes = clash_parts(cloud.snapshot())
    assert clashes == clash_parts(before)  # still waiting
    assert log_kinds(world.cloud)[-1] == "refused"


def test_a_second_settlement_of_a_settled_clash_is_refused(world):
    laptop, cloud, cid = settled_pair(world)
    second = next_laptop_record(world, laptop, settle_action(
        cid, value="doing", winner_copy="laptop", winner_seq=LAPTOP_SEQ, loser_copy="cloud",
        loser_seq=CLOUD_SEQ, loser_value="done"), world.owner)
    forge_into_shared(world, laptop, second)
    outs = pull(cloud, world.shared)
    assert kinds(outs)[-1] == "refused" and status(cloud) == "done"
    assert "already settled" in outs[-1].reason


def test_a_hand_edited_settlement_is_stopped_and_the_real_one_arrives_later(world):
    laptop, cloud, cid = clash_pair(world)
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    export_records(laptop, world.shared)
    path = world.shared / "laptop.jsonl"
    genuine = path.read_text()
    assert '"value":"done"' in genuine
    path.write_text(genuine.replace('"value":"done"', '"value":"doing"'))
    outs = pull(cloud, world.shared)
    assert kinds(outs)[-1] == "stopped" and outs[-1].headline.startswith("bad signature")
    path.write_text(genuine)
    assert kinds(pull(cloud, world.shared))[-1] == "received"
    assert same_snapshot(laptop.snapshot(), cloud.snapshot())


# ---- no helper can settle -----------------------------------------------------------------

def test_no_helper_channel_can_settle(world):
    laptop, cloud, cid = clash_pair(world)
    action = settle_action(cid)
    for gk, helper in ((laptop, L), (cloud, C), (laptop, "owner"), (cloud, "owner")):
        out = gk.submit(helper, action)
        assert out.outcome in ("invalid", "refused"), (helper, out)
    tampered = world.open(world.make_copy("third", C), TamperedGatekeeper)
    assert tampered.submit(C, action).outcome in ("invalid", "refused")
    assert tampered.submit("owner", action).outcome == "invalid"
    assert laptop.settle(cid, "cloud", world.keys[L][0]).outcome == "refused"
    assert laptop.settle(cid, "cloud", world.keys[C][0]).outcome == "refused"
    assert status(laptop) == "doing" and status(cloud) == "done"
    assert items_waiting(laptop) == 1 and items_waiting(cloud) == 1


def items_waiting(gk):
    return sum(i["fields"].get("status") == "waiting" for i in gk.snapshot()["items"]
               if i["labels"] == ["Clash"])


def test_a_slip_for_owner_is_rejected(world):
    text = (REPO / "demo" / "slips" / "cloud-helper.toml").read_text().replace(
        'helper = "cloud-helper"', 'helper = "owner"')
    data = text.encode()
    with pytest.raises(SlipError):
        install_slip(Copy.open(world.cloud), data, keys.sign(world.owner, data))


# ---- the log: startup check, restart and rebuild -------------------------------------------

def test_restart_between_the_clash_and_the_settling_keeps_the_clash_waiting(world):
    laptop, cloud, cid = clash_pair(world)
    before = laptop.snapshot()
    laptop.close()
    again = world.open(world.laptop)  # the startup check replays the clash
    assert same_snapshot(again.snapshot(), before)
    assert items_waiting(again) == 1
    assert again.settle(cid, "cloud", world.owner).outcome == "accepted"
    sync(again, world.shared)
    sync(cloud, world.shared)
    assert same_snapshot(again.snapshot(), cloud.snapshot())


def test_the_startup_check_and_rebuild_reproduce_clashes_and_settlements(world):
    laptop, cloud, cid = settled_pair(world)
    before = {"laptop": laptop.snapshot(), "cloud": cloud.snapshot()}
    laptop.close()
    cloud.close()
    for name, root in (("laptop", world.laptop), ("cloud", world.cloud)):
        assert world.open(root).snapshot() == before[name]  # startup check passes
    for gk in list(world._open):
        gk.close()
    world._open.clear()
    for name, root in (("laptop", world.laptop), ("cloud", world.cloud)):
        assert Gatekeeper.rebuild(root) is not None
        again = world.open(root)
        assert again.snapshot() == before[name]
        again.close()
    assert sorted({json.loads(x)["kind"] for x in
                   (world.cloud / "changes.jsonl").read_text().splitlines()}) \
        == ["clash", "own", "received"]


def test_a_hand_edited_own_settlement_stops_the_copy_opening(world):
    laptop, cloud, cid = clash_pair(world)
    assert laptop.settle(cid, "cloud", world.owner).outcome == "accepted"
    laptop.close()
    path = world.laptop / "changes.jsonl"
    rows = path.read_text().splitlines()
    assert sum('"helper":"owner"' in r for r in rows) == 1
    path.write_text("".join(
        (r.replace('"value":"done"', '"value":"doing"') if '"helper":"owner"' in r else r) + "\n"
        for r in rows))
    with pytest.raises(Exception, match="does not verify with the owner's key"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_a_third_copy_clash_uses_the_record_that_last_set_the_field(world):
    """After a settlement the settlement is the local record that last set the field."""
    laptop, cloud, cid = settled_pair(world)
    edit(laptop, L, "blocked", last_seen="done")
    edit(cloud, C, "archived", last_seen="done")
    sync(cloud, world.shared)
    outs = sync(laptop, world.shared)
    assert kinds(outs)[-1] == "clash"
    cloud_outs = sync(cloud, world.shared)
    assert kinds(cloud_outs)[-1] == "clash"
    assert clash_parts(laptop.snapshot()) == clash_parts(cloud.snapshot())


# ---- the command line -----------------------------------------------------------------------

def sync_cmd(home, two, name):
    return run(home, "sync", two / name, "--shared", two / "shared")


def clash_demo(home, two):
    """The demo copies after the honest scene and the two clashing edits, swapped."""
    scenes = REPO / "demo" / "scenes"
    assert run(home, "serve", two / "cloud", "--helper", "cloud-helper",
               stdin=(scenes / "cloud-one-copy.jsonl").read_text()).returncode == 0
    for name in ("cloud", "laptop"):
        assert sync_cmd(home, two, name).returncode == 0
    assert run(home, "serve", two / "cloud", "--helper", "cloud-helper",
               stdin=(scenes / "clash-cloud.jsonl").read_text()).returncode == 0
    assert run(home, "serve", two / "laptop", "--helper", "laptop-helper",
               stdin=(scenes / "clash-laptop.jsonl").read_text()).returncode == 0
    for name in ("cloud", "laptop", "cloud"):
        r = sync_cmd(home, two, name)
        assert r.returncode == 0, r.stderr
    listing = run(home, "clashes", two / "laptop")
    assert listing.returncode == 0, listing.stderr
    return listing.stdout.split(":")[0]


def test_the_clash_commands(two, home, tmp_path):
    cid = clash_demo(home, two)
    assert cid.startswith("clash-")
    key = tmp_path / "k" / "owner.key"
    laptop, cloud = run(home, "clashes", two / "laptop"), run(home, "clashes", two / "cloud")
    assert laptop.stdout == cloud.stdout
    assert laptop.stdout.strip() == (
        f'{cid}: task-13 status: "done" (cloud, cloud-helper) vs "doing" (laptop, laptop-helper)')
    sync_out = sync_cmd(home, two, "cloud")
    assert "clashes 0" in sync_out.stderr
    explained = run(home, "clash", two / "laptop", cid, "--show-query")
    assert explained.returncode == 0, explained.stderr
    assert "MATCH (c:Clash {id: $id})" in explained.stdout
    for line in ('item: task-13 (Task, "Write tests for password reset")', "field: status",
                 'value: "done", written by cloud-helper on copy cloud',
                 'value: "doing", written by laptop-helper on copy laptop', "waiting:"):
        assert line in explained.stdout, line
    assert run(home, "clash", two / "laptop", "clash-nope").returncode == 1
    assert "no clash" in run(home, "clash", two / "laptop", "clash-nope").stderr

    diff = run(home, "compare", two / "laptop", two / "cloud")
    assert diff.returncode == 1 and diff.stdout.startswith("different: ") and diff.stderr == ""
    assert "task-13" in diff.stdout

    # bad settles: wrong key, wrong copy, unknown clash, missing key file
    other = tmp_path / "other" / "owner.key"
    assert run(home, "owner-init", "--key", other).returncode == 0
    bad = run(home, "settle", two / "laptop", cid, "--pick", "cloud", "--key", other)
    assert bad.returncode == 1 and json.loads(bad.stdout)["outcome"] == "refused"
    assert bad.stderr.startswith("error: ") and len(bad.stderr.strip().splitlines()) == 1
    for args in ((cid, "--pick", "mars", "--key", key),
                 ("clash-0000000000000000", "--pick", "cloud", "--key", key),
                 (cid, "--pick", "cloud", "--key", tmp_path / "nokey")):
        r = run(home, "settle", two / "laptop", *args)
        assert r.returncode == 1 and r.stderr.startswith("error: "), args
        assert "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1
    assert run(home, "clashes", two / "laptop").stdout.startswith(cid)  # still waiting

    good = run(home, "settle", two / "laptop", cid, "--pick", "cloud", "--key", key)
    assert good.returncode == 0, good.stderr
    out = json.loads(good.stdout)
    assert out["outcome"] == "accepted" and out["helper"] == "owner" and out["seq"] == 15
    assert "PRIVATE" not in good.stdout + good.stderr
    assert run(home, "clashes", two / "laptop").stdout.strip() == "no clashes waiting"
    all_ = run(home, "clashes", two / "laptop", "--all")
    assert all_.stdout.strip().endswith("[settled]")

    assert run(home, "compare", two / "laptop", two / "cloud").returncode == 1  # not yet swapped
    for name in ("laptop", "cloud"):
        r = sync_cmd(home, two, name)
        assert r.returncode == 0 and "clashes 0" in r.stderr
    same = run(home, "compare", two / "laptop", two / "cloud")
    assert same.returncode == 0 and same.stdout.startswith("identical")
    settled = run(home, "clash", two / "cloud", cid)
    assert 'settled: "done" won (from copy cloud, record 8); settled by the owner key ' \
        in settled.stdout
    status = run(home, "status", two / "cloud")
    assert "clash 1" in status.stdout and "Clash 1, ClashValue 2" in status.stdout


def test_status_counts_clash_entries(two, home):
    clash_demo(home, two)
    r = run(home, "status", two / "laptop")
    assert "stale 0, clash 1" in r.stdout


def test_serve_never_settles(two, home, tmp_path):
    cid = clash_demo(home, two)
    lines = [json.dumps({"action": "settle_clash", "clash_id": cid, "item_id": "task-13",
                         "field": "status", "value": "done", "winner_copy": "cloud",
                         "winner_seq": 8})]
    for helper in ("laptop-helper", "owner"):
        r = run(home, "serve", two / "laptop", "--helper", helper, stdin="\n".join(lines) + "\n")
        assert r.returncode == 0
        assert [o["outcome"] for o in outcomes(r)] in (["invalid"], ["refused"])
    assert run(home, "clashes", two / "laptop").stdout.startswith(cid)


def test_the_demo_script_shows_the_clash_and_its_settling(tmp_path, home):
    tmpdir = tmp_path / "scripttmp"
    tmpdir.mkdir()
    env = {**os.environ, "HOME": str(home), "TMPDIR": str(tmpdir), "DO_NOT_TRACK": "1"}
    env.pop("KEEP", None)
    r = subprocess.run(["bash", str(REPO / "demo" / "two-copies.sh")], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    assert not (home / ".config").exists() and list((REPO / "demo" / "slips").glob("*.sig")) == []
    out = r.stdout
    heads = [ln for ln in out.splitlines() if ln.startswith("== ")]
    assert [h.split(".")[0] for h in heads] == [f"== {n}" for n in range(1, 17)]
    step = lambda n: out.split(f"\n== {n}. ")[1].split("\n== ")[0]
    assert step(8).count('task-13 status: "done" (cloud, cloud-helper) vs "doing" (laptop, '
                         'laptop-helper)') == 2
    assert "waiting:" in step(8)
    assert '"outcome": "accepted", "helper": "owner"' in step(9)
    assert "identical: " in step(11)
    assert 'settled: "done" won (from copy cloud, record 8)' in step(11)
    assert r.stderr.count("clashes 1") == 2 and "received 1" in r.stderr
