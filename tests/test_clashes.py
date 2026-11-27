import json

import pytest

from gatekeeper import clashes, keys
from gatekeeper.actions import AddItem, RemoveItem
from gatekeeper.demo_seed import seed
from gatekeeper.permissions import project_permissions
from gatekeeper.records import make_record
from gatekeeper.schema import ITEM_ID
from gatekeeper.slips import OWNER, SlipBook, sign_slip, slip_views
from gatekeeper.store import (ClashError, ClashItem, DuplicateClash, clash_id_for,
                              clash_value_id_for, same_snapshot)

CLOUD = ("cloud", 5, "cloud-helper", "done")
LAPTOP = ("laptop", 16, "laptop-helper", "doing")
KEY_ID = "0123456789abcdef"
AT = "2026-11-26T12:00:00Z"


def make_item(sides=(CLOUD, LAPTOP), item_id="task-12", field="status"):
    return ClashItem(item_id, field, tuple(sides))


@pytest.fixture
def seeded(store):
    seed(store)
    return store


def node(snap, item_id):
    return next((i for i in snap["items"] if i["id"] == item_id), None)


def links(snap, *types):
    return [l for l in snap["links"] if l[1] in types]


def settle_action(clash_id, winner=CLOUD, item_id="task-12", field="status", value=None):
    return {"action": "settle_clash", "clash_id": clash_id, "item_id": item_id,
            "field": field, "value": winner[3] if value is None else value,
            "winner_copy": winner[0], "winner_seq": winner[1]}


def settle(store, action, seq=1):
    store.apply_settlement(action, KEY_ID, "cloud", seq, AT)


# ---- ids -------------------------------------------------------------------

def test_clash_id_is_order_independent_and_fits():
    a = clash_id_for(("cloud", 5), ("laptop", 16))
    assert a == clash_id_for(("laptop", 16), ("cloud", 5))
    assert a.startswith("clash-") and len(a) == len("clash-") + 16
    assert ITEM_ID.fullmatch(a)
    assert a != clash_id_for(("cloud", 5), ("laptop", 17))


def test_clash_value_id():
    assert clash_value_id_for("cloud", 5) == "clashvalue-cloud-5"
    long = clash_value_id_for("c" * 60, 12345)
    assert ITEM_ID.fullmatch(long) and len(long) == 64


# ---- writing a clash -------------------------------------------------------

def test_clash_items_and_links(seeded):
    before = seeded.snapshot()
    item = make_item()
    seeded.apply_clash(item)
    snap = seeded.snapshot()
    cid = item.clash_id
    assert node(snap, cid) == {"labels": ["Clash"], "id": cid, "fields": {
        "item_id": "task-12", "field": "status", "status": "waiting"}}
    assert node(snap, "clashvalue-cloud-5")["fields"] == {
        "value": "done", "copy": "cloud", "seq": 5, "helper": "cloud-helper"}
    assert node(snap, "clashvalue-laptop-16")["fields"]["value"] == "doing"
    assert sorted(links(snap, "OFFERS", "WRITTEN_BY", "ON", "WON")) == sorted([
        [cid, "OFFERS", "clashvalue-cloud-5"], [cid, "OFFERS", "clashvalue-laptop-16"],
        ["clashvalue-cloud-5", "WRITTEN_BY", "helper-cloud-helper"],
        ["clashvalue-laptop-16", "WRITTEN_BY", "helper-laptop-helper"],
        [cid, "ON", "task-12"]])
    # the item keeps its own value
    assert node(snap, "task-12") == node(before, "task-12")


def test_item_that_is_gone_gets_no_on_link(seeded):
    seeded.apply_clash(make_item(item_id="task-99"))
    snap = seeded.snapshot()
    assert not links(snap, "ON")
    ex = seeded.explain_clash(make_item(item_id="task-99").clash_id)
    assert ex["item_id"] == "task-99" and ex["item_kind"] is None and ex["item_title"] is None


def test_duplicate_clash_raises_and_writes_nothing(seeded):
    seeded.apply_clash(make_item())
    before = seeded.snapshot()
    with pytest.raises(DuplicateClash):
        seeded.apply_clash(make_item(sides=(LAPTOP, CLOUD)))
    assert same_snapshot(before, seeded.snapshot())


@pytest.mark.parametrize("bad", [
    make_item(field="not a field"),
    make_item(item_id="Task 12"),
    make_item(sides=(CLOUD, ("laptop", 0, "laptop-helper", "doing"))),
    make_item(sides=(CLOUD, ("laptop", 16, "Laptop Helper", "doing"))),
    make_item(sides=(CLOUD, ("laptop", 16, "laptop-helper", None))),
    make_item(sides=(CLOUD, ("laptop", 16, "laptop-helper", float("nan")))),
    make_item(sides=(CLOUD, ("laptop", 16, "laptop-helper", "done"))),
    make_item(sides=(CLOUD, ("cloud", 5, "cloud-helper", "doing"))),
])
def test_bad_clash_raises_and_writes_nothing(seeded, bad):
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_clash(bad)
    assert same_snapshot(before, seeded.snapshot())


def test_a_clash_needs_two_sides():
    with pytest.raises(ValueError):
        ClashItem("task-12", "status", (CLOUD,))


def test_failure_midway_rolls_everything_back(seeded):
    # a Helper id already used by another kind of item fails after the Clash was created
    seeded._conn.execute("CREATE (:Note {id: 'helper-laptop-helper'})")
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_clash(make_item())
    assert same_snapshot(before, seeded.snapshot())


def test_same_record_in_a_second_clash_reuses_its_value(seeded):
    seeded.apply_clash(make_item())
    other = ("laptop", 20, "laptop-helper", "blocked")
    seeded.apply_clash(make_item(sides=(CLOUD, other)))
    snap = seeded.snapshot()
    assert len([i for i in snap["items"] if i["id"] == "clashvalue-cloud-5"]) == 1
    assert len(seeded.clashes()) == 2


def test_clash_value_id_with_different_content_raises(seeded):
    seeded.apply_clash(make_item())
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_clash(make_item(sides=(("cloud", 5, "cloud-helper", "other"),
                                            ("laptop", 20, "laptop-helper", "blocked"))))
    assert same_snapshot(before, seeded.snapshot())


# ---- sides in either order -------------------------------------------------

def test_either_order_gives_same_id_and_snapshot(make_store):
    a, b = make_store(), make_store()
    seed(a)
    seed(b)
    ia, ib = make_item((CLOUD, LAPTOP)), make_item((LAPTOP, CLOUD))
    assert ia.clash_id == ib.clash_id and ia == ib
    a.apply_clash(ia)
    b.apply_clash(ib)
    assert same_snapshot(a.snapshot(), b.snapshot())
    assert json.dumps(a.snapshot(), sort_keys=True) == json.dumps(b.snapshot(), sort_keys=True)


# ---- the questions ---------------------------------------------------------

def test_explain_and_list_while_waiting(seeded):
    item = make_item()
    seeded.apply_clash(item)
    assert seeded.explain_clash(item.clash_id) == {
        "id": item.clash_id, "item_id": "task-12", "item_kind": "Task",
        "item_title": "Add password reset email", "field": "status", "status": "waiting",
        "values": [{"copy": "cloud", "seq": 5, "helper": "cloud-helper", "value": "done"},
                   {"copy": "laptop", "seq": 16, "helper": "laptop-helper", "value": "doing"}],
        "winning_value": None, "winner_copy": None, "winner_seq": None, "settled_by": None}
    assert seeded.clashes() == [{
        "id": item.clash_id, "item_id": "task-12", "field": "status", "status": "waiting",
        "values": [{"copy": "cloud", "seq": 5, "helper": "cloud-helper", "value": "done"},
                   {"copy": "laptop", "seq": 16, "helper": "laptop-helper", "value": "doing"}]}]
    assert seeded.explain_clash("clash-0000000000000000") is None


def test_readers_work_on_a_read_only_connection(seeded, tmp_path):
    import relate
    item = make_item()
    seeded.apply_clash(item)
    seeded._conn.close()
    conn = relate.connect(str(tmp_path / "store"), read_only=True)
    try:
        assert clashes.read_explain_clash(conn, item.clash_id)["status"] == "waiting"
        assert len(clashes.read_clashes(conn)) == 1
    finally:
        conn.close()
    seeded._conn = relate.connect(str(tmp_path / "store"))  # so the fixture can close it


def test_explain_is_one_constant_statement():
    assert clashes.EXPLAIN_CLASH.count("RETURN") == 1
    assert "$id" in clashes.EXPLAIN_CLASH
    assert "waiting_only" in clashes.LIST_CLASHES


# ---- settling --------------------------------------------------------------

def test_settle_with_the_cloud_side(seeded):
    item = make_item()
    seeded.apply_clash(item)
    seeded.apply_settlement(settle_action(item.clash_id), KEY_ID, "cloud", 9, AT)
    snap = seeded.snapshot()
    assert node(snap, "task-12")["fields"]["status"] == "done"
    assert node(snap, item.clash_id)["fields"] == {
        "item_id": "task-12", "field": "status", "status": "settled", "settled_value": "done",
        "winner_copy": "cloud", "winner_seq": 5, "settled_by": KEY_ID, "settle_copy": "cloud",
        "settle_seq": 9, "settled_at": AT}
    assert links(snap, "WON") == [[item.clash_id, "WON", "clashvalue-cloud-5"]]
    ex = seeded.explain_clash(item.clash_id)
    assert (ex["status"], ex["winning_value"], ex["winner_copy"], ex["winner_seq"],
            ex["settled_by"]) == ("settled", "done", "cloud", 5, KEY_ID)
    assert len(ex["values"]) == 2
    assert seeded.clashes() == []
    assert [c["id"] for c in seeded.clashes(waiting_only=False)] == [item.clash_id]


def test_settle_with_the_other_side_overwrites_directly(seeded):
    item = make_item()
    seeded.apply_clash(item)
    seeded.apply_settlement(settle_action(item.clash_id, LAPTOP), KEY_ID, "cloud", 9, AT)
    assert node(seeded.snapshot(), "task-12")["fields"]["status"] == "doing"


def test_settle_a_non_text_value(seeded):
    one = ("cloud", 5, "cloud-helper", 1)
    item = make_item(sides=(one, ("laptop", 16, "laptop-helper", True)))
    seeded.apply_clash(item)
    # 1 and True are different values: the winner's value is the number 1, not true
    with pytest.raises(ClashError):
        settle(seeded, settle_action(item.clash_id, one, value=True))
    settle(seeded, settle_action(item.clash_id, one))
    assert node(seeded.snapshot(), "task-12")["fields"]["status"] == 1


@pytest.fixture
def waiting(seeded):
    item = make_item()
    seeded.apply_clash(item)
    return seeded, item.clash_id


BAD = {
    "unknown clash": lambda cid: settle_action("clash-0000000000000000"),
    "side not offered": lambda cid: settle_action(cid, ("laptop", 99, "laptop-helper", "doing")),
    "copy not offered": lambda cid: settle_action(cid, ("other", 5, "cloud-helper", "done")),
    "value not the winner's": lambda cid: settle_action(cid, CLOUD, value="doing"),
    "value not offered": lambda cid: settle_action(cid, CLOUD, value="blocked"),
    "item mismatch": lambda cid: settle_action(cid, item_id="task-7"),
    "field mismatch": lambda cid: settle_action(cid, field="title"),
    "not a settlement": lambda cid: {"action": "remove_item", "item_id": "task-12"},
    "extra key": lambda cid: {**settle_action(cid), "extra": 1},
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_bad_settlement_raises_and_writes_nothing(waiting, name):
    store, cid = waiting
    before = store.snapshot()
    with pytest.raises(ClashError):
        settle(store, BAD[name](cid))
    assert same_snapshot(before, store.snapshot())


def test_settling_twice_raises(waiting):
    store, cid = waiting
    settle(store, settle_action(cid))
    before = store.snapshot()
    with pytest.raises(ClashError, match="already settled"):
        settle(store, settle_action(cid, LAPTOP))
    assert same_snapshot(before, store.snapshot())


def test_item_removed_before_settlement_raises(waiting):
    store, cid = waiting
    assert store.apply(RemoveItem("task-12"), "cloud-helper").outcome == "applied"
    before = store.snapshot()
    with pytest.raises(ClashError, match="does not exist"):
        settle(store, settle_action(cid))
    assert same_snapshot(before, store.snapshot())


def test_bad_settlement_details_raise(waiting):
    store, cid = waiting
    for args in [("", "cloud", 1, AT), (KEY_ID, "Cloud", 1, AT), (KEY_ID, "cloud", 0, AT),
                 (KEY_ID, "cloud", 1, "yesterday")]:
        with pytest.raises(ClashError):
            store.apply_settlement(settle_action(cid), *args)
    assert node(store.snapshot(), cid)["fields"]["status"] == "waiting"


def test_two_stores_same_records_identical_snapshots(make_store):
    a, b = make_store(), make_store()
    for s in (a, b):
        seed(s)
    ia, ib = make_item((CLOUD, LAPTOP)), make_item((LAPTOP, CLOUD))
    a.apply_clash(ia)
    b.apply_clash(ib)
    for s in (a, b):
        s.apply_settlement(settle_action(ia.clash_id), KEY_ID, "laptop", 3, AT)
    assert same_snapshot(a.snapshot(), b.snapshot())
    assert a.explain_clash(ia.clash_id) == b.explain_clash(ia.clash_id)


def test_hostile_text_is_stored_literally(seeded):
    evil = "x'}) DETACH DELETE n // $id \" \\ \n`"
    item = make_item(sides=(("cloud", 5, "cloud-helper", evil), LAPTOP))
    seeded.apply_clash(item)
    assert node(seeded.snapshot(), "clashvalue-cloud-5")["fields"]["value"] == evil
    assert seeded.explain_clash(item.clash_id)["values"][0]["value"] == evil
    settle(seeded, settle_action(item.clash_id, ("cloud", 5, "cloud-helper", evil)))
    assert node(seeded.snapshot(), "task-12")["fields"]["status"] == evil
    assert node(seeded.snapshot(), "task-7") is not None


# ---- a Clash is history: it never blocks, the projection never touches it --

def test_a_clash_never_blocks_removing_its_item(waiting):
    store, cid = waiting
    facts = store.facts_for(RemoveItem("task-12"))
    assert not [a for a in facts.attached_links if a.link == "ON"]
    assert all(a.other_id != cid for a in facts.attached_links)
    assert store.apply(RemoveItem("task-12"), "cloud-helper").outcome == "applied"
    assert store.explain_clash(cid)["status"] == "waiting"


def test_item_with_only_a_clash_attached_is_removable(seeded):
    seeded.apply(AddItem("Note", "note-1", {"text": "t"}), "cloud-helper")
    seeded.apply_clash(ClashItem("note-1", "text", (CLOUD, LAPTOP)))
    assert [l for l in seeded.snapshot()["links"] if l[1] == "ON"]
    r = seeded.apply(RemoveItem("note-1"), "cloud-helper")
    assert r.outcome == "applied", r
    ex = seeded.explain_clash(ClashItem("note-1", "text", (CLOUD, LAPTOP)).clash_id)
    assert ex["item_id"] == "note-1" and ex["item_kind"] is None


def test_projecting_permissions_leaves_the_clash_alone(waiting, tmp_path):
    store, cid = waiting
    priv, pub = keys.generate_keypair()
    book = SlipBook(pub)
    p = tmp_path / "h.toml"
    p.write_text('helper = "cloud-helper"\nversion = 1\nallow = ["add Note (text)"]\n')
    sign_slip(p, priv)
    book.add(p)

    def mine(snap):
        ids = {i["id"] for i in snap["items"]
               if set(i["labels"]) & {"Clash", "ClashValue"}}
        return ([i for i in snap["items"] if i["id"] in ids],
                [l for l in snap["links"] if l[1] in ("ON", "OFFERS", "WON", "WRITTEN_BY")])

    before = mine(store.snapshot())
    assert before[0] and before[1]
    project_permissions(store._conn, slip_views(book))
    project_permissions(store._conn, [])
    assert mine(store.snapshot()) == before


def test_settlement_record_is_signed_by_the_owner_name(tmp_path):
    # the pieces fit: a settlement record for this clash parses and verifies
    from gatekeeper.records import is_settlement, parse_record, verify_record
    priv, pub = keys.generate_keypair()
    rec = make_record(1, "cloud", OWNER, AT, settle_action(make_item().clash_id), priv)
    assert parse_record(rec) is rec and is_settlement(rec) and verify_record(rec, pub)
