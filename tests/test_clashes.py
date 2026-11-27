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
    return ClashItem(clash_id_for(item_id, field, [["laptop", 2]]), item_id, field, tuple(sides))


def cv(clash_id, copy):
    """The id of one side's ClashValue."""
    return clash_value_id_for(clash_id, copy)


@pytest.fixture
def seeded(store):
    seed(store)
    return store


def node(snap, item_id):
    return next((i for i in snap["items"] if i["id"] == item_id), None)


def links(snap, *types):
    return [l for l in snap["links"] if l[1] in types]


def settle_action(clash_id, winner=CLOUD, item_id="task-12", field="status", value=None,
                  loser=None):
    loser = loser or (LAPTOP if winner[0] == "cloud" else CLOUD)
    return {"action": "settle_clash", "clash_id": clash_id, "item_id": item_id,
            "field": field, "value": winner[3] if value is None else value,
            "winner_copy": winner[0], "winner_seq": winner[1],
            "loser_copy": loser[0], "loser_seq": loser[1], "loser_value": loser[3],
            "base": [["laptop", 2]]}


def settle(store, action, seq=1, helpers=None):
    return store.apply_settlement(action, KEY_ID, "cloud", seq, AT, helpers)


# ---- ids -------------------------------------------------------------------

def test_clash_id_comes_from_the_item_field_and_base():
    a = clash_id_for("task-12", "status", [["laptop", 2]])
    assert a.startswith("clash-") and len(a) == len("clash-") + 16 and ITEM_ID.fullmatch(a)
    assert a == clash_id_for("task-12", "status", [["laptop", 2]])
    for other in (clash_id_for("task-13", "status", [["laptop", 2]]),
                  clash_id_for("task-12", "title", [["laptop", 2]]),
                  clash_id_for("task-12", "status", [["cloud", 2]]),
                  clash_id_for("task-12", "status", [["laptop", 3]]),
                  clash_id_for("task-12", "status", [["cloud", 2], ["laptop", 2]])):
        assert other != a


def test_clash_value_id():
    cid = "clash-0123456789abcdef"
    assert clash_value_id_for(cid, "cloud") == f"clashvalue-{cid}-cloud"
    assert clash_value_id_for(cid, "cloud") != clash_value_id_for(cid, "laptop")
    long = clash_value_id_for(cid, "c" * 60)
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
    assert node(snap, cv(cid, "cloud"))["fields"] == {
        "value": "done", "copy": "cloud", "seq": 5, "helper": "cloud-helper"}
    assert node(snap, cv(cid, "laptop"))["fields"]["value"] == "doing"
    assert sorted(links(snap, "OFFERS", "WRITTEN_BY", "ON", "WON")) == sorted([
        [cid, "OFFERS", cv(cid, "cloud")], [cid, "OFFERS", cv(cid, "laptop")],
        [cv(cid, "cloud"), "WRITTEN_BY", "helper-cloud-helper"],
        [cv(cid, "laptop"), "WRITTEN_BY", "helper-laptop-helper"],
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
    make_item(sides=(CLOUD, ("cloud", 6, "cloud-helper", "doing"))),
    make_item(sides=(CLOUD, ("cloud", 5, "cloud-helper", "doing"))),
])
def test_bad_clash_raises_and_writes_nothing(seeded, bad):
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_clash(bad)
    assert same_snapshot(before, seeded.snapshot())


def test_a_clash_needs_two_sides():
    with pytest.raises(ValueError):
        ClashItem("clash-0123456789abcdef", "task-12", "status", (CLOUD,))


def test_failure_midway_rolls_everything_back(seeded):
    # a Helper id already used by another kind of item fails after the Clash was created
    seeded._conn.execute("CREATE (:Note {id: 'helper-laptop-helper'})")
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_clash(make_item())
    assert same_snapshot(before, seeded.snapshot())


def test_a_second_clash_on_other_sides_has_its_own_values(seeded):
    seeded.apply_clash(make_item())
    other = make_item(sides=(CLOUD, ("laptop", 20, "laptop-helper", "blocked")), field="title")
    seeded.apply_clash(other)
    assert len(seeded.clashes()) == 2
    assert len([i for i in seeded.snapshot()["items"] if "ClashValue" in i["labels"]]) == 4


# ---- a side moving to a newer record -----------------------------------------

def test_a_side_moves_to_a_newer_record(seeded):
    item = make_item()
    seeded.apply_clash(item)
    before = seeded.snapshot()
    seeded.apply_clash_update(item.clash_id, ("cloud", 9, "other-helper", "blocked"))
    snap = seeded.snapshot()
    assert node(snap, cv(item.clash_id, "cloud"))["fields"] == {
        "value": "blocked", "copy": "cloud", "seq": 9, "helper": "other-helper"}
    assert node(snap, "task-12") == node(before, "task-12")  # the item's own field is not touched
    assert node(snap, item.clash_id) == node(before, item.clash_id)
    writers = [l for l in links(snap, "WRITTEN_BY") if l[0] == cv(item.clash_id, "cloud")]
    assert writers == [[cv(item.clash_id, "cloud"), "WRITTEN_BY", "helper-other-helper"]]
    assert node(snap, cv(item.clash_id, "laptop")) == node(before, cv(item.clash_id, "laptop"))


@pytest.mark.parametrize("side", [
    ("mars", 9, "cloud-helper", "x"), ("cloud", 0, "cloud-helper", "x"),
    ("cloud", 9, "Cloud Helper", "x"), ("cloud", 9, "cloud-helper", None),
    ("Cloud", 9, "cloud-helper", "x"),
])
def test_a_bad_side_update_writes_nothing(seeded, side):
    item = make_item()
    seeded.apply_clash(item)
    before = seeded.snapshot()
    with pytest.raises(ClashError):
        seeded.apply_clash_update(item.clash_id, side)
    assert same_snapshot(before, seeded.snapshot())


def test_only_a_waiting_can_be_updated(waiting):
    store, cid = waiting
    with pytest.raises(ClashError, match="no clash"):
        store.apply_clash_update("clash-0000000000000000", ("cloud", 9, "cloud-helper", "x"))
    settle(store, settle_action(cid))
    before = store.snapshot()
    with pytest.raises(ClashError, match="already settled"):
        store.apply_clash_update(cid, ("cloud", 9, "cloud-helper", "x"))
    assert same_snapshot(before, store.snapshot())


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
        "winning_value": None, "winner_copy": None, "winner_seq": None, "settled_by": None, "note": None}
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
    assert links(snap, "WON") == [[item.clash_id, "WON", cv(item.clash_id, "cloud")]]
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
    settle(seeded, settle_action(item.clash_id, one, loser=("laptop", 16, "laptop-helper", True)))
    assert node(seeded.snapshot(), "task-12")["fields"]["status"] == 1


@pytest.fixture
def waiting(seeded):
    item = make_item()
    seeded.apply_clash(item)
    return seeded, item.clash_id


BAD = {
    "unknown clash": lambda cid: settle_action("clash-0000000000000000"),
    "record not known here": lambda cid: settle_action(
        cid, ("laptop", 99, "laptop-helper", "doing")),
    "loser record not known here": lambda cid: settle_action(
        cid, CLOUD, loser=("laptop", 99, "laptop-helper", "doing")),
    "loser value is not what the record wrote": lambda cid: settle_action(
        cid, CLOUD, loser=("laptop", 16, "laptop-helper", "blocked")),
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
        settle(store, settle_action(cid, LAPTOP), seq=2)
    assert same_snapshot(before, store.snapshot())


def test_item_removed_before_settlement_still_settles_and_sets_nothing(waiting):
    store, cid = waiting
    assert store.apply(RemoveItem("task-12"), "cloud-helper").outcome == "applied"
    assert settle(store, settle_action(cid)) is False  # the field was not set
    snap = store.snapshot()
    assert node(snap, "task-12") is None
    assert node(snap, cid)["fields"]["status"] == "settled"
    assert links(snap, "WON") == [[cid, "WON", cv(cid, "cloud")]]
    assert not links(snap, "ON")


def test_a_clash_this_copy_never_made_is_made_from_the_settlement(seeded):
    """The settler saw two different values; this copy's latest write agreed with the
    sender's, so it made no clash. The settlement makes the clash, settled."""
    cid = make_item().clash_id
    helpers = {("cloud", 5): "cloud-helper", ("laptop", 16): "laptop-helper"}
    assert settle(seeded, settle_action(cid), helpers=helpers) is True
    snap = seeded.snapshot()
    assert node(snap, "task-12")["fields"]["status"] == "done"
    assert node(snap, cid)["fields"]["status"] == "settled"
    assert node(snap, cv(cid, "laptop"))["fields"] == {
        "value": "doing", "copy": "laptop", "seq": 16, "helper": "laptop-helper"}
    assert links(snap, "WON") == [[cid, "WON", cv(cid, "cloud")]]
    assert [cid, "ON", "task-12"] in links(snap, "ON")


def test_a_missing_clash_is_not_made_if_a_record_is_unknown_or_the_id_is_wrong(seeded):
    cid = make_item().clash_id
    before = seeded.snapshot()
    with pytest.raises(ClashError, match="not known here"):
        settle(seeded, settle_action(cid), helpers={("cloud", 5): "cloud-helper"})
    with pytest.raises(ClashError, match="not known here"):
        settle(seeded, settle_action(cid))
    helpers = {("cloud", 5): "cloud-helper", ("laptop", 16): "laptop-helper"}
    with pytest.raises(ClashError, match="no clash"):
        settle(seeded, {**settle_action(cid), "base": [["laptop", 3]]}, helpers=helpers)
    with pytest.raises(ClashError, match="no clash"):
        settle(seeded, settle_action("clash-0000000000000000"), helpers=helpers)
    assert same_snapshot(before, seeded.snapshot())


def test_a_dissolved_clash_is_deleted_with_its_values(waiting):
    store, cid = waiting
    before = store.snapshot()
    store.apply_clash_update(cid, ("cloud", 9, "cloud-helper", "doing"), dissolve=True)
    snap = store.snapshot()
    assert node(snap, cid) is None and not [i for i in snap["items"]
                                            if i["labels"] == ["ClashValue"]]
    assert not links(snap, "OFFERS", "ON", "WON")
    assert node(snap, "task-12") == node(before, "task-12")


def test_settling_returns_whether_the_field_was_set(waiting):
    store, cid = waiting
    assert settle(store, settle_action(cid)) is True


def test_the_same_settlement_again_is_a_no_op_and_another_is_refused(waiting):
    store, cid = waiting
    settle(store, settle_action(cid), seq=9)
    before = store.snapshot()
    assert settle(store, settle_action(cid), seq=9) is False
    assert same_snapshot(before, store.snapshot())
    with pytest.raises(ClashError, match="already settled"):
        settle(store, settle_action(cid), seq=10)
    assert same_snapshot(before, store.snapshot())


def test_a_settlement_moves_both_sides_to_the_settlers_view(waiting):
    """The copy that reads a settlement may hold newer records for a side; both sides end as
    the settling copy saw them, so the two copies' graphs agree."""
    store, cid = waiting
    store.apply_clash_update(cid, ("cloud", 9, "cloud-helper", "blocked"))  # this copy's view
    newer = ("cloud", 4, "other-helper", "todo")  # the settler saw an older cloud record
    settle(store, settle_action(cid, LAPTOP, loser=newer), helpers={("cloud", 4): "other-helper"})
    snap = store.snapshot()
    assert node(snap, cv(cid, "cloud"))["fields"] == {
        "value": "todo", "copy": "cloud", "seq": 4, "helper": "other-helper"}
    assert node(snap, "task-12")["fields"]["status"] == "doing"
    assert links(snap, "WON") == [[cid, "WON", cv(cid, "laptop")]]
    assert [l for l in links(snap, "WRITTEN_BY") if l[0] == cv(cid, "cloud")] == [
        [cv(cid, "cloud"), "WRITTEN_BY", "helper-other-helper"]]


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
    assert node(seeded.snapshot(), cv(item.clash_id, "cloud"))["fields"]["value"] == evil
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
    note_clash = ClashItem(clash_id_for("note-1", "text", [["laptop", 2]]), "note-1", "text",
                           (CLOUD, LAPTOP))
    seeded.apply_clash(note_clash)
    assert [l for l in seeded.snapshot()["links"] if l[1] == "ON"]
    r = seeded.apply(RemoveItem("note-1"), "cloud-helper")
    assert r.outcome == "applied", r
    ex = seeded.explain_clash(note_clash.clash_id)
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
