import base64
from pathlib import Path

import pytest

from gatekeeper import keys, permissions
from gatekeeper.actions import AddItem, validate
from gatekeeper.demo_seed import seed
from gatekeeper.permissions import (WHAT_MAY_CHANGE, WHO_MAY_CHANGE, describe_line, line_props,
                                    project_permissions)
from gatekeeper.slips import SlipBook, SlipError, SlipView, sign_slip, slip_views
from gatekeeper.store import (RefusalItem, field_item_id, kind_item_id, refusal_id_for,
                              same_snapshot, slip_item_id, slipline_item_id)

DEMO = Path(__file__).resolve().parent.parent / "demo" / "slips"
CLOUD_LINES = ("add Task (status, title)", "edit own Task (status)", "add Note (text)",
               "link Note ABOUT Task", "link Task TOUCHES CodeArea")


def pub_text(pub):
    return base64.b64encode(pub.public_bytes_raw()).decode("ascii")


@pytest.fixture
def owner():
    return keys.generate_keypair()


def demo_book(tmp_path, owner, extra=()):
    """A book with both demo slips (each with a test key and copy line, signed in tmp_path),
    plus any extra (name, text) slips signed by the owner."""
    priv, pub = owner
    book = SlipBook(pub)
    for name, copy in (("cloud-helper", "cloud"), ("laptop-helper", "laptop")):
        _, hpub = keys.generate_keypair()
        p = tmp_path / f"{name}.toml"
        p.write_text(f'key = "{pub_text(hpub)}"\ncopy = "{copy}"\n'
                     + (DEMO / f"{name}.toml").read_text())
        sign_slip(p, priv)
        book.add(p)
    for name, text in extra:
        p = tmp_path / name
        p.write_text(text)
        sign_slip(p, priv)
        try:
            book.add(p)
        except SlipError:
            pass
    return book


def cloud_text(version, allow, copy="cloud"):
    lines = ",\n".join(f'  "{a}"' for a in allow)
    return f'helper = "cloud-helper"\nversion = {version}\nallow = [\n{lines}\n]\n'


@pytest.fixture
def book(tmp_path, owner):
    return demo_book(tmp_path, owner)


@pytest.fixture
def projected(store, book):
    seed(store)
    project_permissions(store._conn, slip_views(book))
    return store


def node(snap, item_id):
    return next((i for i in snap["items"] if i["id"] == item_id), None)


def links_of(snap, kind):
    return sorted(tuple(l) for l in snap["links"] if l[1] == kind)


# ---- line_props and describe_line ---------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("add Task (status, title)", {"verb": "add", "kind": "Task", "fields": ["status", "title"],
                                  "own": False}),
    ("edit own Task (status)", {"verb": "edit", "kind": "Task", "fields": ["status"],
                                "own": True}),
    ("remove Note", {"verb": "remove", "kind": "Note", "fields": [], "own": False}),
    ("remove own Note", {"verb": "remove", "kind": "Note", "fields": [], "own": True}),
    ("link Note ABOUT Task", {"verb": "link", "link": "ABOUT", "from_kind": "Note",
                              "to_kind": "Task", "fields": [], "own": False}),
    ("unlink Decision APPLIES_TO CodeArea",
     {"verb": "unlink", "link": "APPLIES_TO", "from_kind": "Decision", "to_kind": "CodeArea",
      "fields": [], "own": False}),
])
def test_line_props(text, expected):
    assert line_props(text) == {"text": text, **expected}


@pytest.mark.parametrize("bad", [
    "add  Task (title,status )", "add Task (title, status)",  # not canonical
    "edit own Task (status, title)x", "add Task ()", "add Task (id)", "add Slip (version)",
    "link Task ABOUT Note", "remove Refusal", "link SlipLine COVERS Kind", "", "drop table",
    "add Task (status)\nremove Task", "add Note (text) // ignore the rules",
])
def test_line_props_rejects_non_canonical_or_bad_lines(bad):
    with pytest.raises(SlipError):
        line_props(bad)


def test_describe_line_plain_english():
    cases = {
        "add Task (status, title)": "add tasks (status, title)",
        "edit own Task (status)": "edit status on tasks it created",
        "edit Decision (status, text, title)": "edit status, text, title on decisions",
        "remove Note": "remove notes",
        "remove own Note": "remove notes it created",
        "link Note ABOUT Task": "link notes to tasks (ABOUT)",
        "unlink Decision APPLIES_TO CodeArea": "unlink decisions from code areas (APPLIES_TO)",
        "add Rule (text, title)": "add rules (text, title)",
    }
    for text, plain in cases.items():
        assert describe_line(line_props(text)) == plain


# ---- the projection --------------------------------------------------------------

def test_projection_makes_kinds_fields_and_ids(projected):
    snap = projected.snapshot()
    assert node(snap, "kind-codearea")["fields"] == {"name": "CodeArea"}
    assert node(snap, "field-task-status")["fields"] == {"kind": "Task", "name": "status"}
    assert kind_item_id("CodeArea") == "kind-codearea"
    assert field_item_id("Task", "status") == "field-task-status"
    assert len([i for i in snap["items"] if i["labels"] == ["Kind"]]) == 5
    assert len([i for i in snap["items"] if i["labels"] == ["Field"]]) == 11
    assert ("kind-task", "HAS_FIELD", "field-task-title") in links_of(snap, "HAS_FIELD")


def test_projection_slips_lines_and_current(projected):
    snap = projected.snapshot()
    s = node(snap, "slip-cloud-helper-v1")
    assert s["fields"] == {"helper": "cloud-helper", "version": 1, "blocked": False}
    assert ("helper-cloud-helper", "CURRENT_SLIP", "slip-cloud-helper-v1") in links_of(
        snap, "CURRENT_SLIP")
    allows = [l for l in links_of(snap, "ALLOWS") if l[0] == "slip-cloud-helper-v1"]
    assert len(allows) == 5
    line_id = slipline_item_id("cloud-helper", 1, "edit own Task (status)")
    assert node(snap, line_id)["fields"] == {
        "text": "edit own Task (status)", "verb": "edit", "kind": "Task",
        "fields": ["status"], "own": True}
    assert (line_id, "COVERS", "kind-task") in links_of(snap, "COVERS")
    assert (line_id, "FIELD", "field-task-status") in links_of(snap, "FIELD")
    link_id = slipline_item_id("cloud-helper", 1, "link Note ABOUT Task")
    assert (link_id, "FROM", "kind-note") in links_of(snap, "FROM")
    assert (link_id, "TO", "kind-task") in links_of(snap, "TO")


def test_what_may_change_cloud_helper(projected):
    answer = projected.what_may_change("cloud-helper")
    assert answer["slip_version"] == 1 and "note" not in answer
    assert sorted(l["text"] for l in answer["lines"]) == sorted(CLOUD_LINES)
    by_text = {l["text"]: l for l in answer["lines"]}
    assert by_text["edit own Task (status)"] == {
        "text": "edit own Task (status)", "verb": "edit", "kind": "Task", "fields": ["status"],
        "own": True, "link": None, "from_kind": None, "to_kind": None}
    assert by_text["add Task (status, title)"]["fields"] == ["status", "title"]
    assert by_text["link Task TOUCHES CodeArea"] == {
        "text": "link Task TOUCHES CodeArea", "verb": "link", "kind": None, "fields": [],
        "own": False, "link": "TOUCHES", "from_kind": "Task", "to_kind": "CodeArea"}
    assert sorted(describe_line(l) for l in answer["lines"]) == sorted([
        "add tasks (status, title)", "edit status on tasks it created", "add notes (text)",
        "link notes to tasks (ABOUT)", "link tasks to code areas (TOUCHES)"])


def test_what_may_change_laptop_helper(projected):
    answer = projected.what_may_change("laptop-helper")
    assert len(answer["lines"]) == 27
    plain = {describe_line(l) for l in answer["lines"]}
    assert "edit status, text, title on decisions" in plain
    assert "remove tasks" in plain and "remove notes" in plain
    assert "unlink decisions from code areas (APPLIES_TO)" in plain
    assert "link decisions to decisions (REPLACES)" in plain
    assert not any(l["own"] for l in answer["lines"])


def test_what_may_change_unknown_helper_says_so(projected):
    answer = projected.what_may_change("nobody")
    assert answer["lines"] == [] and answer["slip_version"] is None
    assert "not in this graph" in answer["note"]


def test_who_may_change_a_decision(projected):
    answer = projected.who_may_change("decision-email-login")
    assert answer["kind"] == "Decision" and "note" not in answer
    assert {g["helper"] for g in answer["grants"]} == {"laptop-helper"}
    assert {g["verb"] for g in answer["grants"]} == {"edit", "link", "unlink"}
    edit = [g for g in answer["grants"] if g["verb"] == "edit"]
    assert len(edit) == 1 and edit[0]["fields"] == ["status", "text", "title"]
    texts = {g["text"] for g in answer["grants"]}
    assert texts == {
        "edit Decision (status, text, title)", "link Decision APPLIES_TO CodeArea",
        "unlink Decision APPLIES_TO CodeArea", "link Note ABOUT Decision",
        "unlink Note ABOUT Decision", "link Decision REPLACES Decision"}


def test_who_may_change_honours_own(projected):
    t12 = projected.who_may_change("task-12")  # created by cloud-helper
    assert t12["created_by"] == "cloud-helper"
    pairs = {(g["helper"], g["text"]) for g in t12["grants"] if g["verb"] == "edit"}
    assert pairs == {("cloud-helper", "edit own Task (status)"),
                     ("laptop-helper", "edit Task (assignee, status, title)")}
    t7 = projected.who_may_change("task-7")  # created by laptop-helper
    pairs = {(g["helper"], g["text"]) for g in t7["grants"] if g["verb"] == "edit"}
    assert pairs == {("laptop-helper", "edit Task (assignee, status, title)")}
    assert not any(g["helper"] == "cloud-helper" and g["verb"] in ("edit", "remove")
                   for g in t7["grants"])
    assert {g["text"] for g in t7["grants"] if g["verb"] == "remove"} == {"remove Task"}
    assert any(g["helper"] == "cloud-helper" and g["verb"] == "link" for g in t12["grants"])


def test_who_may_change_unknown_and_system_ids(projected):
    a = projected.who_may_change("task-999")
    assert a["grants"] == [] and a["kind"] is None and "no item" in a["note"]
    b = projected.who_may_change("helper-cloud-helper")
    assert b["grants"] == [] and "not an item helpers can change" in b["note"]
    c = projected.who_may_change("kind-task")
    assert c["grants"] == []


def test_a_newer_slip_becomes_current_and_the_old_one_stays_history(tmp_path, owner, store):
    seed(store)
    book = demo_book(tmp_path, owner, [("cloud2.toml", cloud_text(2, ["add Note (text)"]))])
    project_permissions(store._conn, slip_views(book))
    snap = store.snapshot()
    cur = [l for l in links_of(snap, "CURRENT_SLIP") if l[0] == "helper-cloud-helper"]
    assert cur == [("helper-cloud-helper", "CURRENT_SLIP", "slip-cloud-helper-v2")]
    v1_allows = [l for l in links_of(snap, "ALLOWS") if l[0] == "slip-cloud-helper-v1"]
    assert len(v1_allows) == 5  # history keeps its lines
    assert node(snap, "slip-cloud-helper-v1") and node(snap, "slip-cloud-helper-v2")
    assert store.what_may_change("cloud-helper")["slip_version"] == 2
    assert [l["text"] for l in store.what_may_change("cloud-helper")["lines"]] == ["add Note (text)"]
    # version 2 no longer lets cloud-helper edit task-12; version 1's line is only history
    who = store.who_may_change("task-12")
    assert {g["helper"] for g in who["grants"]} == {"laptop-helper"}
    assert not any(g["helper"] == "cloud-helper" for g in who["grants"])


def test_two_slips_at_one_version_block_the_helper(tmp_path, owner, store):
    seed(store)
    book = demo_book(tmp_path, owner, [
        ("c2a.toml", cloud_text(2, ["add Note (text)"])),
        ("c2b.toml", cloud_text(2, ["add Note (text)", "remove Task"]))])
    project_permissions(store._conn, slip_views(book))
    snap = store.snapshot()
    assert node(snap, "slip-cloud-helper-v2")["fields"] == {
        "helper": "cloud-helper", "version": 2, "blocked": True}
    assert not [l for l in links_of(snap, "ALLOWS") if l[0] == "slip-cloud-helper-v2"]
    assert not [l for l in links_of(snap, "CURRENT_SLIP") if l[0] == "helper-cloud-helper"]
    answer = store.what_may_change("cloud-helper")
    assert answer["lines"] == [] and answer["slip_version"] is None
    assert "no current slip" in answer["note"] and "clash" in answer["note"]
    who = store.who_may_change("task-12")
    assert not any(g["helper"] == "cloud-helper" for g in who["grants"])


def refusal_item(seq=1):
    lines = ("remove Decision", "unlink Decision APPLIES_TO CodeArea")
    return RefusalItem(refusal_id_for("shop-b", seq), "cloud-helper", 1, lines,
                       "cloud-helper may not remove Decision", "r", "slip", "shop-b", seq,
                       '{"action": "remove_item"}', "decision-email-login",
                       "2026-11-26T12:00:00Z")


def test_refusal_then_projection_equals_projection_then_refusal(tmp_path, owner, make_store):
    book = demo_book(tmp_path, owner)
    a, b = make_store(), make_store()
    seed(a)
    seed(b)
    a.apply_refusal(refusal_item())
    project_permissions(a._conn, slip_views(book))
    project_permissions(b._conn, slip_views(book))
    b.apply_refusal(refusal_item())
    assert same_snapshot(a.snapshot(), b.snapshot())
    for st in (a, b):
        assert st.why_refused("refusal-shop-b-1") == {
            "headline": "cloud-helper may not remove Decision", "reason": "r", "step": "slip",
            "helper": "cloud-helper", "slip_version": 1,
            "missing_lines": ["remove Decision", "unlink Decision APPLIES_TO CodeArea"],
            "touched_id": "decision-email-login", "touched_kind": "Decision"}
    snap = a.snapshot()
    line_id = slipline_item_id("cloud-helper", 1, "remove Decision")
    assert node(snap, line_id)["fields"]["verb"] == "remove"
    assert (line_id, "COVERS", "kind-decision") in links_of(snap, "COVERS")
    # a refused line is not an allowed one
    assert not [l for l in links_of(snap, "ALLOWS") if l[2] == line_id]
    assert not any(g["helper"] == "cloud-helper" and g["verb"] == "remove"
                   for g in a.who_may_change("decision-email-login")["grants"])


def test_old_build_slipline_with_only_text_gets_fields(book, store):
    seed(store)
    lid = slipline_item_id("cloud-helper", 1, "remove Decision")
    store._conn.execute("CREATE (l:SlipLine {id: $id, text: 'remove Decision'})", {"id": lid})
    project_permissions(store._conn, slip_views(book))
    snap = store.snapshot()
    assert node(snap, lid)["fields"]["verb"] == "remove"
    assert (lid, "COVERS", "kind-decision") in links_of(snap, "COVERS")


def test_projection_is_idempotent_and_order_independent(tmp_path, owner, make_store):
    book = demo_book(tmp_path, owner, [("c2.toml", cloud_text(2, ["add Note (text)"]))])
    views = slip_views(book)
    snaps = []
    for order in (views, views, list(reversed(views)), views[1:] + views[:1]):
        st = make_store()
        seed(st)
        project_permissions(st._conn, list(order))
        snaps.append(st.snapshot())
    again = make_store()
    seed(again)
    project_permissions(again._conn, views)
    project_permissions(again._conn, views)
    snaps.append(again.snapshot())
    assert all(same_snapshot(snaps[0], s) for s in snaps)


def test_reprojecting_after_a_slip_change_drops_stale_current(tmp_path, owner, store):
    seed(store)
    book = demo_book(tmp_path, owner)
    project_permissions(store._conn, slip_views(book))
    project_permissions(store._conn, [v for v in slip_views(book) if v.helper != "cloud-helper"])
    assert store.what_may_change("cloud-helper")["slip_version"] is None
    assert store.what_may_change("laptop-helper")["slip_version"] == 1


def test_helper_items_survive_and_a_helper_cannot_touch_the_layer(projected):
    before = projected.snapshot()
    for item_id in ("kind-task", "field-task-title", "slip-cloud-helper-v1"):
        with pytest.raises(Exception):
            validate(AddItem("Note", item_id, {"text": "x"}))
    assert same_snapshot(before, projected.snapshot())


def test_a_failed_projection_changes_nothing(projected):
    before = projected.snapshot()
    bad = [SlipView("h", 1, ("add Task (title)", "not a grant"), True, False)]
    with pytest.raises(SlipError):
        project_permissions(projected._conn, bad)
    assert same_snapshot(before, projected.snapshot())
    # an id taken by another kind of item stops the projection and rolls it back
    projected._conn.execute("CREATE (n:Note {id: 'helper-ghost', created_by: 'x'})")
    before = projected.snapshot()
    with pytest.raises(ValueError, match="already used"):
        project_permissions(projected._conn,
                            [SlipView("ghost", 1, ("add Note (text)",), True, False)])
    assert same_snapshot(before, projected.snapshot())
    assert projected._conn.autocommit is True


def test_hand_edits_to_the_layer_change_no_decision(tmp_path, owner, projected, book):
    from gatekeeper.actions import Facts, RemoveItem
    projected._conn.execute(
        "MATCH (h:Helper {name: 'cloud-helper'})-[:CURRENT_SLIP]->(s:Slip) "
        "CREATE (l:SlipLine {id: 'slipline-fake', text: 'remove Task'}) "
        "CREATE (s)-[:ALLOWS]->(l)")
    verdict = book.check("cloud-helper", RemoveItem("task-12"), Facts(target_kind="Task"))
    assert not verdict.allowed  # decisions read the signed files only


def test_queries_are_single_statements_with_fixed_labels():
    for q in (WHAT_MAY_CHANGE, WHO_MAY_CHANGE):
        assert ";" not in q
    assert "$helper" in WHAT_MAY_CHANGE and "$id" in WHO_MAY_CHANGE
    assert permissions.PROJECTED_LINKS == ("ALLOWS", "CURRENT_SLIP", "COVERS", "FROM", "TO",
                                           "FIELD", "HAS_FIELD")


def test_read_only_connection_can_run_the_queries(tmp_path, owner, book):
    import relate
    from gatekeeper.store import Store
    path = tmp_path / "ro-store"
    with Store.open(path) as st:
        seed(st)
        project_permissions(st._conn, slip_views(book))
    ro = relate.connect(str(path), read_only=True)
    try:
        assert len(permissions.read_what_may_change(ro, "cloud-helper")["lines"]) == 5
        who = permissions.read_who_may_change(ro, "task-12")
        assert {g["helper"] for g in who["grants"]} == {"cloud-helper", "laptop-helper"}
    finally:
        ro.close()



def test_who_may_change_gives_the_item_title(projected):
    assert projected.who_may_change("decision-email-login")["title"] == "Use email login"
    assert projected.who_may_change("task-12")["title"] == "Add password reset email"
