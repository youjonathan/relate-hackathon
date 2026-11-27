import json

import pytest

from gatekeeper.demo_seed import seed
from gatekeeper.schema import ITEM_ID
from gatekeeper.store import (WHY_REFUSED, DuplicateRefusal, RefusalItem, helper_item_id,
                              refusal_id_for, same_snapshot, slip_item_id, slipline_item_id)

LINES = ("remove Decision", "unlink Decision APPLIES_TO CodeArea")
TARGET = "decision-email-login"


def refusal(seq=1, *, helper="cloud-helper", slip_version=1, missing=LINES, step="slip",
            target=TARGET, reason="r", action_json='{"action": "remove_item"}', copy="shop-b"):
    return RefusalItem(refusal_id_for(copy, seq), helper, slip_version, tuple(missing),
                       "cloud-helper may not remove Decision", reason, step, copy, seq,
                       action_json, target, "2026-11-26T12:00:00Z")


@pytest.fixture
def seeded(store):
    seed(store)
    return store


def node(snap, item_id):
    return next((i for i in snap["items"] if i["id"] == item_id), None)


def test_slip_refusal_full_pattern(seeded):
    before = seeded.snapshot()
    r = refusal()
    seeded.apply_refusal(r)
    snap = seeded.snapshot()
    sl = [slipline_item_id("cloud-helper", 1, t) for t in LINES]
    assert node(snap, "helper-cloud-helper")["labels"] == ["Helper"]
    assert node(snap, "helper-cloud-helper")["fields"] == {"name": "cloud-helper"}
    assert node(snap, "slip-cloud-helper-v1")["fields"] == {"helper": "cloud-helper", "version": 1}
    assert {node(snap, i)["fields"]["text"] for i in sl} == set(LINES)
    fields = node(snap, "refusal-shop-b-1")["fields"]
    assert fields == {
        "headline": "cloud-helper may not remove Decision", "reason": "r", "step": "slip",
        "origin_copy": "shop-b", "origin_seq": 1, "slip_version": 1,
        "action": '{"action": "remove_item"}', "target_id": TARGET,
        "at": "2026-11-26T12:00:00Z"}
    expected = {
        ("helper-cloud-helper", "HAS_SLIP", "slip-cloud-helper-v1"),
        ("slip-cloud-helper-v1", "LACKS", sl[0]), ("slip-cloud-helper-v1", "LACKS", sl[1]),
        ("refusal-shop-b-1", "BY", "helper-cloud-helper"),
        ("refusal-shop-b-1", "UNDER", "slip-cloud-helper-v1"),
        ("refusal-shop-b-1", "NEEDED", sl[0]), ("refusal-shop-b-1", "NEEDED", sl[1]),
        ("refusal-shop-b-1", "TOUCHED", TARGET)}
    new = {tuple(l) for l in snap["links"]} - {tuple(l) for l in before["links"]}
    assert new == expected
    # nothing else about the existing items changed
    assert len(snap["items"]) == len(before["items"]) + 1 + 1 + 1 + 2
    assert node(snap, TARGET) == node(before, TARGET)
    assert seeded.why_refused("refusal-shop-b-1") == {
        "headline": "cloud-helper may not remove Decision", "reason": "r", "step": "slip",
        "helper": "cloud-helper", "slip_version": 1, "missing_lines": sorted(LINES),
        "touched_id": TARGET, "touched_kind": "Decision"}


def test_why_refused_is_the_constant_query(seeded):
    seeded.apply_refusal(refusal())
    rows = seeded._conn.execute(WHY_REFUSED, {"id": "refusal-shop-b-1"}).fetchall()
    assert len(rows) == 1 and rows[0]["touched_kind"] == "Decision"
    assert seeded.why_refused("refusal-nobody-9") is None


def test_refusal_without_a_slip_links_by_and_touched_only(seeded):
    seeded.apply_refusal(refusal(2, slip_version=None, missing=(), step="invalid"))
    snap = seeded.snapshot()
    mine = {tuple(l) for l in snap["links"] if l[0] == "refusal-shop-b-2"}
    assert mine == {("refusal-shop-b-2", "BY", "helper-cloud-helper"),
                    ("refusal-shop-b-2", "TOUCHED", TARGET)}
    assert node(snap, "refusal-shop-b-2")["labels"] == ["Refusal"]
    assert "slip_version" not in node(snap, "refusal-shop-b-2")["fields"]
    assert not any(i["labels"] in (["Slip"], ["SlipLine"]) for i in snap["items"])
    assert seeded.why_refused("refusal-shop-b-2") == {
        "headline": "cloud-helper may not remove Decision", "reason": "r",
        "step": "invalid", "helper": "cloud-helper", "slip_version": None,
        "missing_lines": [], "touched_id": TARGET, "touched_kind": "Decision"}


def test_two_refusals_share_helper_slip_and_lines(seeded):
    seeded.apply_refusal(refusal(1))
    seeded.apply_refusal(refusal(2, target="task-12"))
    snap = seeded.snapshot()
    for kind, n in (("Helper", 1), ("Slip", 1), ("SlipLine", 2), ("Refusal", 2)):
        assert len([i for i in snap["items"] if i["labels"] == [kind]]) == n, kind
    links = [tuple(l) for l in snap["links"]]
    assert len(links) == len(set(links))
    assert links.count(("helper-cloud-helper", "HAS_SLIP", "slip-cloud-helper-v1")) == 1
    assert seeded.why_refused("refusal-shop-b-2")["touched_id"] == "task-12"


def test_missing_target_gives_no_touched_link_but_keeps_target_id(seeded):
    seeded.apply_refusal(refusal(3, target="decision-ghost"))
    snap = seeded.snapshot()
    assert not any(l[1] == "TOUCHED" for l in snap["links"])
    assert node(snap, "refusal-shop-b-3")["fields"]["target_id"] == "decision-ghost"
    why = seeded.why_refused("refusal-shop-b-3")
    assert why["touched_id"] is None and why["touched_kind"] is None


def test_system_items_are_never_a_touched_target(seeded):
    seeded.apply_refusal(refusal(1))
    seeded.apply_refusal(refusal(2, target="refusal-shop-b-1"))
    assert not any(l[0] == "refusal-shop-b-2" and l[1] == "TOUCHED"
                   for l in seeded.snapshot()["links"])


def test_duplicate_refusal_id_raises_and_writes_nothing(seeded):
    seeded.apply_refusal(refusal(1))
    before = seeded.snapshot()
    with pytest.raises(DuplicateRefusal):
        seeded.apply_refusal(refusal(1, helper="laptop-helper", missing=("remove Task",)))
    assert same_snapshot(before, seeded.snapshot())


def test_refusal_id_taken_by_another_kind_raises_and_writes_nothing(seeded):
    # AddItem now rejects these ids, so plant the squatter with a direct statement
    seeded._conn.execute("CREATE (n:Note {id: 'refusal-shop-b-1', text: 'x'})")
    before = seeded.snapshot()
    with pytest.raises(DuplicateRefusal):
        seeded.apply_refusal(refusal(1))
    assert same_snapshot(before, seeded.snapshot())


def test_a_failure_midway_rolls_everything_back(seeded):
    # a Note squatting on the SlipLine id: the failure comes after the Helper was merged
    # (AddItem rejects such ids now, so plant it with a direct statement)
    squat = slipline_item_id("cloud-helper", 1, LINES[1])
    seeded._conn.execute("CREATE (n:Note {id: $id, text: 'x'})", {"id": squat})
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_refusal(refusal(1))
    assert same_snapshot(before, seeded.snapshot())


@pytest.mark.parametrize("bad", [
    {"step": "other"}, {"missing": ("x",), "slip_version": None},
])
def test_bad_refusal_values_raise(seeded, bad):
    before = seeded.snapshot()
    with pytest.raises(ValueError):
        seeded.apply_refusal(refusal(**bad))
    assert same_snapshot(before, seeded.snapshot())


HOSTILE = "x'}) DETACH DELETE n //  MATCH (n) DETACH DELETE n; \" ` $id {id: 1}"


def test_hostile_text_is_stored_literally(seeded):
    before = seeded.snapshot()
    seeded.apply_refusal(refusal(1, reason=HOSTILE, action_json=HOSTILE))
    snap = seeded.snapshot()
    fields = node(snap, "refusal-shop-b-1")["fields"]
    assert fields["reason"] == HOSTILE and fields["action"] == HOSTILE
    assert seeded.why_refused("refusal-shop-b-1")["reason"] == HOSTILE
    assert len(snap["items"]) == len(before["items"]) + 5


def test_hostile_missing_line_and_helper_name_are_stored_literally(seeded):
    line = "remove Decision'}) DETACH DELETE n //"
    seeded.apply_refusal(refusal(1, helper="we'ird", missing=(line,)))
    why = seeded.why_refused("refusal-shop-b-1")
    assert why["missing_lines"] == [line] and why["helper"] == "we'ird"
    assert node(seeded.snapshot(), TARGET) is not None


def test_same_refusals_same_order_give_identical_snapshots(make_store):
    a, b = make_store(), make_store()
    for s in (a, b):
        seed(s)
        s.apply_refusal(refusal(1))
        s.apply_refusal(refusal(2, slip_version=None, missing=(), step="invalid"))
        s.apply_refusal(refusal(3, helper="laptop-helper", slip_version=2,
                                missing=("add Note (text)",), target="task-12"))
    assert same_snapshot(a.snapshot(), b.snapshot())
    json.dumps(a.snapshot())


# ---- ids -------------------------------------------------------------------

def test_id_rules_for_ordinary_names():
    assert helper_item_id("cloud-helper") == "helper-cloud-helper"
    assert slip_item_id("cloud-helper", 3) == "slip-cloud-helper-v3"
    assert slipline_item_id("cloud-helper", 1, "remove Decision").startswith(
        "slipline-cloud-helper-v1-")
    assert len(slipline_item_id("cloud-helper", 1, "x").rsplit("-", 1)[1]) == 12
    assert refusal_id_for("shop-b", 7) == "refusal-shop-b-7"


def test_ids_fit_even_for_the_longest_helper_name():
    longest = "a" * 64
    other = "a" * 63 + "b"
    ids = [helper_item_id(longest), slip_item_id(longest, 1),
           slipline_item_id(longest, 1, "remove Decision"),
           refusal_id_for(longest, 123456789), slip_item_id(longest, 10**30)]
    for i in ids:
        assert ITEM_ID.fullmatch(i), i
    assert helper_item_id(longest) != helper_item_id(other)
    assert slip_item_id(longest, 1) != slip_item_id(other, 1)
    assert slipline_item_id(longest, 1, "a") != slipline_item_id(longest, 1, "b")
    assert helper_item_id(longest) == helper_item_id(longest)  # deterministic


def test_odd_origin_copy_names_still_give_valid_ids():
    for copy in ("Shop B", "x" * 100, "ünï"):
        assert ITEM_ID.fullmatch(refusal_id_for(copy, 5))
    assert refusal_id_for("Shop B", 5) != refusal_id_for("Shop-B", 5)


def test_long_helper_refusal_round_trips(seeded):
    longest = "a" * 64
    seeded.apply_refusal(refusal(1, helper=longest))
    assert seeded.why_refused("refusal-shop-b-1")["helper"] == longest


def test_a_long_name_and_the_shortened_form_of_another_never_share_an_id():
    long_name = "a" * 60  # its Helper id is shortened: 40 characters of it, then a digest
    shortened = helper_item_id(long_name).removeprefix("helper-")
    assert len(shortened) == 57  # the reviewer's pair: a 57-character name that looks the same
    assert helper_item_id(shortened) != helper_item_id(long_name)
    assert ITEM_ID.fullmatch(helper_item_id(shortened))
    # the same holds for every kind of id built from a helper name
    assert slip_item_id(long_name, 1) != slip_item_id(
        slip_item_id(long_name, 1).removeprefix("slip-"), 1)
    # plain ids stay shorter than any shortened id, so they cannot collide with one
    assert len(helper_item_id("a" * 40)) < len(helper_item_id("a" * 41)) == 64
    assert helper_item_id("a" * 40) == "helper-" + "a" * 40


def test_refusal_slip_lines_carry_structured_fields(seeded):
    seeded.apply_refusal(refusal())
    snap = seeded.snapshot()
    one = node(snap, slipline_item_id("cloud-helper", 1, "remove Decision"))
    assert one["fields"] == {"text": "remove Decision", "verb": "remove", "kind": "Decision",
                             "fields": [], "own": False}
    two = node(snap, slipline_item_id("cloud-helper", 1, "unlink Decision APPLIES_TO CodeArea"))
    assert two["fields"]["from_kind"] == "Decision" and two["fields"]["to_kind"] == "CodeArea"
    assert two["fields"]["link"] == "APPLIES_TO"
    # no projection has run, so there is no Kind to link to yet and nothing is invented
    assert not [l for l in snap["links"] if l[1] in ("COVERS", "FROM", "TO", "FIELD")]


def test_refusal_line_that_is_not_a_canonical_grant_keeps_only_its_text(seeded):
    seeded.apply_refusal(refusal(missing=("add  Task (title)", "whatever")))
    snap = seeded.snapshot()
    for text in ("add  Task (title)", "whatever"):
        assert node(snap, slipline_item_id("cloud-helper", 1, text))["fields"] == {"text": text}
