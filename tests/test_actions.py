import json
import math

import pytest

from gatekeeper import permissions
from gatekeeper.actions import (AddItem, AddLink, AttachedLink, EditField, Facts,
                                InvalidAction, RemoveItem, RemoveLink, from_dict,
                                new_item_id, to_dict, validate, validate_with_facts)
from gatekeeper.schema import ITEM_ID

ALL = [
    AddItem("Task", "task-1", {"title": "t", "status": "open"}),
    EditField("task-1", "status", "done", "open"),
    EditField("task-1", "assignee", "ana", None),
    AddLink("TOUCHES", "task-1", "codearea-1"),
    RemoveLink("TOUCHES", "task-1", "codearea-1"),
    RemoveItem("task-1"),
]


@pytest.mark.parametrize("a", ALL)
def test_round_trip(a):
    assert from_dict(to_dict(a)) == a
    assert from_dict(json.loads(json.dumps(to_dict(a)))) == a


def test_dict_shapes():
    assert to_dict(RemoveItem("task-1")) == {"action": "remove_item", "item_id": "task-1"}
    assert to_dict(AddItem("Note", "note-1", {"text": "x"})) == {
        "action": "add_item", "kind": "Note", "item_id": "note-1", "fields": {"text": "x"}}


@pytest.mark.parametrize("d", [
    {"action": "nope"},
    {"item_id": "task-1"},
    "not a dict",
    {"action": "remove_item"},
    {"action": "remove_item", "item_id": "task-1", "extra": 1},
    {"action": "remove_item", "item_id": 5},
    {"action": "add_item", "kind": "Task", "item_id": "task-1", "fields": []},
    {"action": "add_item", "kind": "Task", "item_id": "task-1", "fields": {"title": None}},
    {"action": "edit_field", "item_id": "task-1", "field": "status", "value": None,
     "last_seen": None},
    {"action": "edit_field", "item_id": "task-1", "field": "status", "value": "a",
     "last_seen": [1]},
    {"action": "add_link", "link": "TOUCHES", "from_id": "task-1"},
])
def test_from_dict_rejects(d):
    with pytest.raises(InvalidAction):
        from_dict(d)


def test_new_item_id():
    for kind in ["Task", "CodeArea", "Note"]:
        i = new_item_id(kind, "laptop")
        assert ITEM_ID.match(i) and i.startswith(kind.lower() + "-laptop-")
    assert new_item_id("Task", "laptop") != new_item_id("Task", "laptop")


@pytest.mark.parametrize("a", ALL)
def test_validate_accepts_good(a):
    validate(a)


@pytest.mark.parametrize("a", [
    AddItem("Task", "Bad Id", {}),
    AddItem("Nope", "task-1", {}),
    AddItem("Task", "task-1", {"text": "x"}),
    AddItem("Task", "task-1", {"id": "x"}),
    AddItem("Task", "task-1", {"created_by": "x"}),
    AddItem("Task", "task-1", {"title": None}),
    AddItem("Task", "task-1", {"title": math.nan}),
    AddItem("Task", "task-1", {"title": "a" * 2001}),
    EditField("Bad Id", "status", "x", None),
    EditField("task-1", "id", "x", None),
    EditField("task-1", "created_by", "x", None),
    EditField("task-1", "colour", "x", None),
    EditField("task-1", "status", [1], None),
    EditField("task-1", "status", "x", math.inf),
    AddLink("NOPE", "task-1", "codearea-1"),
    AddLink("TOUCHES", "task-1", "task-1"),
    AddLink("TOUCHES", "Bad", "codearea-1"),
    RemoveLink("NOPE", "task-1", "codearea-1"),
    RemoveLink("TOUCHES", "task-1", "task-1"),
    RemoveItem("Bad Id"),
])
def test_validate_rejects(a):
    with pytest.raises(InvalidAction):
        validate(a)


def test_facts_accept():
    validate_with_facts(AddItem("Task", "task-1", {}), Facts())
    validate_with_facts(EditField("task-1", "status", "x", None), Facts(target_kind="Task"))
    validate_with_facts(AddLink("TOUCHES", "task-1", "codearea-1"),
                        Facts(from_kind="Task", to_kind="CodeArea"))
    validate_with_facts(RemoveLink("TOUCHES", "task-1", "codearea-1"),
                        Facts(from_kind="Task", to_kind="CodeArea"))
    validate_with_facts(RemoveItem("task-1"),
                        Facts(target_kind="Task", attached_links=(
                            AttachedLink("TOUCHES", "out", "CodeArea", "codearea-1"),)))


def test_facts_reject():
    cases = [
        (AddItem("Task", "task-1", {}), Facts(target_kind="Task")),
        (EditField("task-99", "status", "x", None), Facts()),
        (EditField("note-1", "status", "x", None), Facts(target_kind="Note")),
        (AddLink("TOUCHES", "task-1", "codearea-1"), Facts(from_kind="Task")),
        (AddLink("TOUCHES", "task-1", "codearea-1"), Facts(to_kind="CodeArea")),
        (AddLink("TOUCHES", "task-1", "rule-1"), Facts(from_kind="Task", to_kind="Rule")),
        (AddLink("REPLACES", "task-1", "task-2"), Facts(from_kind="Task", to_kind="Task")),
        (RemoveLink("TOUCHES", "task-1", "codearea-1"), Facts(from_kind="Task")),
        (RemoveLink("TOUCHES", "task-1", "codearea-1"), Facts(to_kind="CodeArea")),
        (RemoveItem("task-99"), Facts()),
    ]
    for a, f in cases:
        with pytest.raises(InvalidAction):
            validate_with_facts(a, f)


def test_no_item_message_names_item():
    with pytest.raises(InvalidAction, match="no item task-99"):
        validate_with_facts(RemoveItem("task-99"), Facts())


# ---- review fixes ----------------------------------------------------------

from gatekeeper.schema import ITEM_ID, IDENTIFIER, is_value as _is_value  # noqa: E402


def test_trailing_newline_rejected_everywhere():
    for pat in (ITEM_ID, IDENTIFIER):
        assert pat.match("ok-name\n") is None
    for a in (AddItem("Note", "note-1\n", {}), EditField("note-1\n", "text", "x", None),
              AddLink("ABOUT", "note-1\n", "task-1"), AddLink("ABOUT", "note-1", "task-1\n"),
              RemoveLink("ABOUT", "note-1\n", "task-1"), RemoveItem("note-1\n")):
        with pytest.raises(InvalidAction):
            validate(a)


def test_huge_integers_rejected():
    for big in (2**63, -(2**63) - 1):
        assert not _is_value(big)
        with pytest.raises(InvalidAction):
            validate(AddItem("Task", "task-1", {"title": big}))
        with pytest.raises(InvalidAction):
            validate(EditField("task-1", "title", big, None))
        with pytest.raises(InvalidAction):
            validate(EditField("task-1", "title", "x", big))
    assert _is_value(2**63 - 1) and _is_value(-(2**63)) and _is_value(True)


def test_lone_surrogate_rejected():
    assert not _is_value("\ud800")
    assert _is_value("caf\u00e9")


def test_remove_link_impossible_pair_refused():
    with pytest.raises(InvalidAction):
        validate_with_facts(RemoveLink("APPLIES_TO", "task-12", "area-auth"),
                            Facts(from_kind="Task", to_kind="CodeArea"))
    with pytest.raises(InvalidAction):
        validate_with_facts(RemoveLink("TOUCHES", "area-auth", "task-12"),
                            Facts(from_kind="CodeArea", to_kind="Task"))
    validate_with_facts(RemoveLink("TOUCHES", "task-12", "area-auth"),
                        Facts(from_kind="Task", to_kind="CodeArea"))


SYSTEM_FACTS = [
    (AddItem("Note", "refusal-x-1", {"text": "t"}), Facts(target_kind="Refusal")),
    (AddItem("Refusal", "note-1", {}), Facts()),
    (EditField("helper-h", "name", "x", None), Facts(target_kind="Helper")),
    (AddLink("TOUCHES", "task-1", "slip-h-v1"), Facts(from_kind="Task", to_kind="Slip")),
    (AddLink("ABOUT", "refusal-x-1", "task-1"), Facts(from_kind="Refusal", to_kind="Task")),
    (RemoveLink("ABOUT", "note-1", "refusal-x-1"), Facts(from_kind="Note", to_kind="Refusal")),
    (RemoveLink("ABOUT", "refusal-x-1", "task-1"), Facts(from_kind="Refusal", to_kind="Task")),
    (RemoveItem("slipline-h-v1-abc"), Facts(target_kind="SlipLine")),
    (AddItem("Kind", "note-1", {"name": "x"}), Facts()),
    (AddItem("Field", "note-2", {"name": "x"}), Facts()),
    (EditField("kind-task", "name", "x", None), Facts(target_kind="Kind")),
    (EditField("field-task-title", "name", "x", None), Facts(target_kind="Field")),
    (RemoveItem("kind-task"), Facts(target_kind="Kind")),
    (RemoveItem("field-task-title"), Facts(target_kind="Field")),
    (AddLink("TOUCHES", "task-1", "kind-task"), Facts(from_kind="Task", to_kind="Kind")),
    (RemoveLink("ABOUT", "field-note-text", "task-1"), Facts(from_kind="Field", to_kind="Task")),
    (AddItem("Clash", "note-3", {}), Facts()),
    (AddItem("ClashValue", "note-4", {"value": "x"}), Facts()),
    (EditField("clash-0123456789abcdef", "status", "settled", None), Facts(target_kind="Clash")),
    (EditField("clashvalue-cloud-5", "value", "x", None), Facts(target_kind="ClashValue")),
    (RemoveItem("clash-0123456789abcdef"), Facts(target_kind="Clash")),
    (RemoveItem("clashvalue-cloud-5"), Facts(target_kind="ClashValue")),
    (AddLink("ABOUT", "note-1", "clash-0123456789abcdef"), Facts(from_kind="Note", to_kind="Clash")),
    (AddLink("TOUCHES", "clash-0123456789abcdef", "area-1"),
     Facts(from_kind="Clash", to_kind="CodeArea")),
    (RemoveLink("ABOUT", "note-1", "clash-0123456789abcdef"),
     Facts(from_kind="Note", to_kind="Clash")),
    (RemoveLink("ABOUT", "clashvalue-cloud-5", "task-1"),
     Facts(from_kind="ClashValue", to_kind="Task")),
]


@pytest.mark.parametrize("item_id", ["clash-abc", "clashvalue-cloud-5"])
def test_clash_ids_are_reserved(item_id):
    with pytest.raises(InvalidAction):
        validate(AddItem("Note", item_id, {"text": "t"}))


@pytest.mark.parametrize("action,facts", SYSTEM_FACTS)
def test_system_items_are_never_writable(action, facts):
    with pytest.raises(InvalidAction, match="system items are written only by the gatekeeper"):
        validate_with_facts(action, facts)


def test_every_action_type_is_covered_by_system_cases():
    assert {type(a) for a, _ in SYSTEM_FACTS} == {AddItem, EditField, AddLink, RemoveLink,
                                                  RemoveItem}


@pytest.mark.parametrize("item_id", ["refusal-x", "helper-x", "slip-x", "slipline-x", "kind-x", "field-x"])
def test_gatekeeper_only_id_prefixes_are_rejected(item_id):
    with pytest.raises(InvalidAction, match="only the gatekeeper writes"):
        validate(AddItem("Task", item_id, {"title": "t"}))


def test_similar_ids_are_still_fine():
    for item_id in ("helpers-x", "slipper-1", "refusals", "task-helper-1", "kinds-1", "fields-1"):
        validate(AddItem("Task", item_id, {"title": "t"}))


@pytest.mark.parametrize("link", permissions.PROJECTED_LINKS)
def test_a_helper_cannot_name_a_permission_link(link):
    for action in (AddLink(link, "a-1", "b-1"), RemoveLink(link, "a-1", "b-1")):
        with pytest.raises(InvalidAction):
            validate_with_facts(action, Facts(from_kind="Task", to_kind="CodeArea"))
