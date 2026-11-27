import json

import pytest

from gatekeeper import store as store_mod
from gatekeeper.actions import (AddItem, AddLink, AttachedLink, EditField, RemoveItem,
                                RemoveLink)

H = "laptop-helper"


def item(s, kind, item_id, **fields):
    r = s.apply(AddItem(kind, item_id, fields), H)
    assert r.outcome == "applied", r
    return r


def by_id(snap, item_id):
    return next(i for i in snap["items"] if i["id"] == item_id)


@pytest.fixture
def world(store):
    item(store, "Task", "task-1", title="t", status="todo")
    item(store, "CodeArea", "area-1", path="src/")
    item(store, "Note", "note-1", text="n")
    assert store.apply(AddLink("TOUCHES", "task-1", "area-1"), H).outcome == "applied"
    assert store.apply(AddLink("ABOUT", "note-1", "task-1"), H).outcome == "applied"
    return store


def test_add_item_sets_created_by(store):
    r = store.apply(AddItem("Task", "task-1", {"title": "t"}), "cloud-helper")
    assert r.outcome == "applied" and r.current_value is None
    assert store.snapshot() == {"items": [
        {"labels": ["Task"], "id": "task-1", "fields": {"created_by": "cloud-helper", "title": "t"}}],
        "links": []}
    json.dumps(store.snapshot())


def test_add_item_with_no_fields(store):
    assert store.apply(AddItem("Note", "note-1", {}), H).outcome == "applied"


def test_taken_id_invalid_nothing_written(world):
    before = world.snapshot()
    r = world.apply(AddItem("Note", "task-1", {"text": "x"}), H)
    assert r.outcome == "invalid"
    assert world.snapshot() == before


def test_edit_match_applied(world):
    r = world.apply(EditField("task-1", "status", "done", "todo"), "cloud-helper")
    assert r.outcome == "applied"
    assert by_id(world.snapshot(), "task-1")["fields"]["status"] == "done"


def test_edit_mismatch_stale(world):
    before = world.snapshot()
    r = world.apply(EditField("task-1", "status", "done", "doing"), H)
    assert r.outcome == "stale" and r.current_value == "todo"
    assert world.snapshot() == before


def test_edit_none_on_absent_field_applied_and_then_stale(world):
    assert world.apply(EditField("task-1", "assignee", "ana", None), H).outcome == "applied"
    r = world.apply(EditField("task-1", "assignee", "bo", None), H)
    assert r.outcome == "stale" and r.current_value == "ana"


def test_edit_missing_item_or_wrong_field_invalid(world):
    assert world.apply(EditField("nope-1", "status", "x", None), H).outcome == "invalid"
    assert world.apply(EditField("area-1", "status", "x", None), H).outcome == "invalid"


def test_link_visible(world):
    assert world.snapshot()["links"] == [["note-1", "ABOUT", "task-1"],
                                         ["task-1", "TOUCHES", "area-1"]]


def test_add_link_missing_end_or_bad_pair(world):
    before = world.snapshot()
    assert world.apply(AddLink("TOUCHES", "task-1", "ghost-1"), H).outcome == "invalid"
    assert world.apply(AddLink("TOUCHES", "ghost-1", "area-1"), H).outcome == "invalid"
    assert world.apply(AddLink("TOUCHES", "area-1", "task-1"), H).outcome == "invalid"
    assert world.apply(AddLink("APPLIES_TO", "task-1", "area-1"), H).outcome == "invalid"
    assert world.snapshot() == before


def test_duplicate_link_leaves_one(world):
    before = world.snapshot()
    r = world.apply(AddLink("TOUCHES", "task-1", "area-1"), H)
    assert r.outcome == "invalid" and "already linked" in r.detail
    assert world.snapshot() == before


def test_remove_link(world):
    assert world.apply(RemoveLink("TOUCHES", "task-1", "area-1"), H).outcome == "applied"
    assert world.snapshot()["links"] == [["note-1", "ABOUT", "task-1"]]
    r = world.apply(RemoveLink("TOUCHES", "task-1", "area-1"), H)
    assert r.outcome == "invalid" and r.detail == "no such link"


def test_remove_link_wrong_direction_or_type(world):
    assert world.apply(RemoveLink("TOUCHES", "area-1", "task-1"), H).outcome == "invalid"
    assert world.apply(RemoveLink("APPLIES_TO", "task-1", "area-1"), H).outcome == "invalid"


def test_remove_item_removes_links(world):
    assert world.apply(RemoveItem("task-1"), H).outcome == "applied"
    snap = world.snapshot()
    assert [i["id"] for i in snap["items"]] == ["area-1", "note-1"]
    assert snap["links"] == []


def test_remove_missing_item_invalid(world):
    assert world.apply(RemoveItem("ghost-1"), H).outcome == "invalid"


def test_facts_for_remove_item(world):
    f = world.facts_for(RemoveItem("task-1"))
    assert f.target_kind == "Task" and f.target_created_by == H
    assert set(f.attached_links) == {
        AttachedLink("TOUCHES", "out", "CodeArea", "area-1"),
        AttachedLink("ABOUT", "in", "Note", "note-1")}


def test_facts_for_others(world):
    assert world.facts_for(AddItem("Task", "task-1", {})).target_kind == "Task"
    assert world.facts_for(AddItem("Task", "task-9", {})).target_kind is None
    f = world.facts_for(AddLink("TOUCHES", "task-1", "ghost-1"))
    assert (f.from_kind, f.to_kind) == ("Task", None)
    f = world.facts_for(RemoveItem("ghost-1"))
    assert f.target_kind is None and f.attached_links == ()


def test_hostile_values_stored_literally(world):
    evil = "x'}) DETACH DELETE n //`; MATCH (m) DETACH DELETE m"
    before_ids = [i["id"] for i in world.snapshot()["items"]]
    assert world.apply(AddItem("Note", "note-2", {"text": evil}), H).outcome == "applied"
    assert world.apply(EditField("task-1", "title", evil, "t"), H).outcome == "applied"
    assert world.apply(EditField("task-1", "title", "ok`", evil), H).outcome == "applied"
    assert world.apply(EditField("note-2", "text", evil + "2", evil), H).outcome == "applied"
    snap = world.snapshot()
    assert [i["id"] for i in snap["items"]] == sorted(before_ids + ["note-2"])
    assert by_id(snap, "note-2")["fields"]["text"] == evil + "2"
    assert by_id(snap, "task-1")["fields"]["title"] == "ok`"
    assert len(snap["links"]) == 2


def test_error_inside_apply_leaves_store_unchanged(world, monkeypatch):
    before = world.snapshot()
    monkeypatch.setattr(store_mod, "statement_for",
                        lambda a, h, f: ("THIS IS NOT CYPHER", {}))
    with pytest.raises(Exception):
        world.apply(AddItem("Note", "note-9", {"text": "x"}), H)
    monkeypatch.undo()
    assert world.snapshot() == before
    # the connection is usable again afterwards
    assert world.apply(AddItem("Note", "note-9", {"text": "x"}), H).outcome == "applied"


def test_error_after_write_rolls_back(world, monkeypatch):
    """A write that succeeds but whose result check blows up is not committed."""
    before = world.snapshot()
    monkeypatch.setattr(store_mod.Store, "_judge",
                        staticmethod(lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))))
    with pytest.raises(RuntimeError):
        world.apply(AddItem("Note", "note-9", {"text": "x"}), H)
    monkeypatch.undo()
    assert world.snapshot() == before


def test_replay_gives_identical_snapshots(make_store):
    plan = [
        (H, AddItem("Task", "task-1", {"title": "t", "status": "todo"})),
        (H, AddItem("CodeArea", "area-1", {"path": "src/"})),
        ("cloud-helper", AddItem("Note", "note-1", {"text": "n"})),
        (H, AddLink("TOUCHES", "task-1", "area-1")),
        ("cloud-helper", AddLink("ABOUT", "note-1", "task-1")),
        (H, EditField("task-1", "status", "done", "todo")),
        (H, RemoveLink("TOUCHES", "task-1", "area-1")),
        (H, RemoveItem("note-1")),
    ]
    snaps = []
    for _ in range(2):
        s = make_store()
        for helper, action in plan:
            assert s.apply(action, helper).outcome == "applied"
        snaps.append(json.dumps(s.snapshot(), sort_keys=True))
    assert snaps[0] == snaps[1]


def test_context_manager_and_reopen(tmp_path):
    with store_mod.Store.open(tmp_path / "new" / "s") as s:
        item(s, "Note", "note-1", text="kept")
    with store_mod.Store.open(tmp_path / "new" / "s") as s:
        assert by_id(s.snapshot(), "note-1")["fields"]["text"] == "kept"


# ---- review fixes ----------------------------------------------------------

from gatekeeper.actions import Facts  # noqa: E402


def test_huge_integer_is_invalid_not_a_crash(world):
    before = world.snapshot()
    for big in (2**63, -(2**63) - 1):
        assert world.apply(AddItem("Task", "task-9", {"title": big}), H).outcome == "invalid"
        assert world.apply(EditField("task-1", "title", big, "t"), H).outcome == "invalid"
        assert world.apply(EditField("task-1", "title", "x", big), H).outcome == "invalid"
    assert world.apply(AddItem("Task", "task-9", {"title": 2**63 - 1}), H).outcome == "applied"
    assert world.snapshot() != before


def test_caller_facts_cannot_hide_a_taken_id(world):
    before = world.snapshot()
    r = world.apply(AddItem("Note", "task-1", {"text": "x"}), H, facts=Facts())
    assert r.outcome == "invalid" and "out of date" in r.detail
    assert world.snapshot() == before


def test_correct_caller_facts_still_apply(world):
    action = AddItem("Note", "note-2", {"text": "x"})
    assert world.apply(action, H, facts=world.facts_for(action)).outcome == "applied"
    rm = RemoveItem("task-1")
    assert world.apply(rm, H, facts=world.facts_for(rm)).outcome == "applied"


def test_write_statement_stats_match_the_notes(tmp_path):
    """The facts docs/relate-notes.md lists under 'Write-action shapes'.

    Opens its own Relate connection, so it touches no Store internals.
    """
    import relate
    from gatekeeper.cypher import statement_for
    from gatekeeper.actions import Facts
    conn = relate.connect(str(tmp_path / "own-store"))
    try:
        def run(action, facts=Facts()):
            stmt, params = statement_for(action, H, facts)
            cur = conn.execute(stmt, params)
            cur.fetchall()
            return cur.stats

        run(AddItem("Task", "task-1", {"title": "t"}))
        run(AddItem("CodeArea", "area-1", {"path": "src/"}))
        for action, key, n in (
            (EditField("task-1", "status", "todo", None), "properties_set", 1),
            (EditField("task-1", "status", "todo", "todo"), "properties_set", 1),  # same value still a write
            (AddLink("TOUCHES", "task-1", "area-1"), "relationships_created", 1),
            (AddLink("TOUCHES", "task-1", "area-1"), "relationships_created", 0),
        ):
            stats = run(action, Facts(target_kind="Task", from_kind="Task", to_kind="CodeArea"))
            assert stats[key] == n, (action, stats)
    finally:
        conn.close()


# ---- the snapshot sees every outside change ------------------------------------------

def test_snapshot_records_all_labels_link_properties_and_unkeyed_nodes(world):
    conn = world._conn
    conn.execute("MATCH (n {id: 'task-1'}) SET n:Decision")
    conn.execute("MATCH ()-[r:TOUCHES]->() SET r.planted = 'x'")
    conn.execute("CREATE (n:Note {text: 'no id'})")
    snap = world.snapshot()
    assert by_id(snap, "task-1")["labels"] == ["Decision", "Task"]
    assert ["task-1", "TOUCHES", "area-1", {"planted": "x"}] in snap["links"]
    unkeyed = [i for i in snap["items"] if i.get("no_id")]
    assert unkeyed == [{"labels": ["Note"], "id": None, "fields": {"text": "no id"},
                        "no_id": True}]
    json.dumps(snap)


def test_same_snapshot_tells_true_from_one(make_store):
    snaps = []
    for value in ("true", "1"):
        s = make_store()
        s._conn.execute(f"CREATE (n:Task {{id: 'task-1', done: {value}}})")
        snaps.append(s.snapshot())
    assert not store_mod.same_snapshot(*snaps)
    assert store_mod.same_snapshot(snaps[0], snaps[0])


def test_history_links_never_block_a_removal(world):
    from gatekeeper.store import RefusalItem
    world.apply_refusal(RefusalItem(
        "refusal-c-1", "cloud-helper", 1, ("remove Task",), "h", "r", "slip", "c", 1,
        "{}", "task-1", "2026-11-26T00:00:00Z"))
    snap = world.snapshot()
    assert ["refusal-c-1", "TOUCHED", "task-1"] in snap["links"]
    f = world.facts_for(RemoveItem("task-1"))
    assert f.attached_links == (
        AttachedLink("ABOUT", "in", "Note", "note-1"),
        AttachedLink("TOUCHES", "out", "CodeArea", "area-1"))
    # a helper whose slip allows the removal and the ordinary links can remove it
    from gatekeeper import keys
    from gatekeeper.slips import SlipBook
    priv, pub = keys.generate_keypair()
    book = SlipBook(pub)
    text = ('helper = "cloud-helper"\nversion = 1\nallow = ["remove Task", '
            '"unlink Task TOUCHES CodeArea", "unlink Note ABOUT Task"]\n').encode()
    book.add_bytes(text, keys.sign(priv, text))
    action = RemoveItem("task-1")
    assert book.check("cloud-helper", action, f).allowed
    assert world.apply(action, "cloud-helper", f).outcome == "applied"
    after = world.snapshot()
    assert not any(i["id"] == "task-1" for i in after["items"])
    assert not any("task-1" in (l[0], l[2]) for l in after["links"])
    refusal = by_id(after, "refusal-c-1")
    assert refusal["fields"]["target_id"] == "task-1"


def test_permission_layer_ids():
    from gatekeeper.schema import ITEM_ID
    from gatekeeper.store import field_item_id, kind_item_id
    assert kind_item_id("CodeArea") == "kind-codearea"
    assert field_item_id("Task", "status") == "field-task-status"
    long = field_item_id("Task", "x" * 80)
    assert len(long) == 64 and long.startswith("field-task-") and ITEM_ID.fullmatch(long)
    assert field_item_id("Task", "x" * 80) == long != field_item_id("Task", "x" * 81)
