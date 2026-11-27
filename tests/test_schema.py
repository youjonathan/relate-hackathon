import math

import pytest

from gatekeeper.schema import (IDENTIFIER, ITEM_ID, KINDS, LINKS, MAX_TEXT,
                               RESERVED_FIELDS, SYSTEM_KINDS, SYSTEM_LINKS, is_value)


def test_every_name_is_an_identifier():
    names = set(KINDS) | set(LINKS)
    for fields in KINDS.values():
        names |= fields
    for pairs in LINKS.values():
        for a, b in pairs:
            names |= {a, b}
    assert names
    for n in names:
        assert IDENTIFIER.match(n), n


def test_no_kind_field_is_reserved():
    for kind, fields in KINDS.items():
        assert not (fields & RESERVED_FIELDS), kind


def test_link_ends_are_known_kinds():
    for pairs in LINKS.values():
        for a, b in pairs:
            assert a in KINDS and b in KINDS


@pytest.mark.parametrize("v", ["x", "", "a" * MAX_TEXT, True, False, 0, 3, 1.5])
def test_is_value_true(v):
    assert is_value(v)


@pytest.mark.parametrize("v", [None, math.nan, math.inf, -math.inf, "a" * (MAX_TEXT + 1),
                               [1], {"a": 1}, b"x", (1,), object()])
def test_is_value_false(v):
    assert not is_value(v)


def test_item_id_pattern():
    for good in ["task-12", "decision-email-login", "note-3f9a2c1b"]:
        assert ITEM_ID.match(good)
    for bad in ["", "Task-1", "1task", "a b", "a" * 65, "-a"]:
        assert not ITEM_ID.match(bad)


def test_system_names_are_disjoint_from_helper_names_and_are_identifiers():
    from gatekeeper.schema import SYSTEM_KINDS, SYSTEM_LINKS
    assert not set(SYSTEM_KINDS) & set(KINDS)
    assert not set(SYSTEM_LINKS) & set(LINKS)
    names = set(SYSTEM_KINDS) | set(SYSTEM_LINKS)
    for fields in SYSTEM_KINDS.values():
        names |= fields
    for pairs in SYSTEM_LINKS.values():
        for a, b in pairs:
            names |= {a, b}
    for n in names:
        assert IDENTIFIER.match(n), n


def test_system_links_join_system_kinds_or_touch_helper_kinds():
    from gatekeeper.schema import SYSTEM_KINDS, SYSTEM_LINKS
    for pairs in SYSTEM_LINKS.values():
        for a, b in pairs:
            assert a in SYSTEM_KINDS and (b in SYSTEM_KINDS or b in KINDS)
    assert SYSTEM_LINKS["TOUCHED"] == {("Refusal", k) for k in KINDS}


def test_permission_layer_names_are_system_names_helpers_cannot_use():
    from gatekeeper.schema import SYSTEM_KINDS, SYSTEM_LINKS
    for kind in ("Kind", "Field"):
        assert kind in SYSTEM_KINDS and kind not in KINDS
    new = {"ALLOWS": ("Slip", "SlipLine"), "CURRENT_SLIP": ("Helper", "Slip"),
           "COVERS": ("SlipLine", "Kind"), "FROM": ("SlipLine", "Kind"),
           "TO": ("SlipLine", "Kind"), "FIELD": ("SlipLine", "Field"),
           "HAS_FIELD": ("Kind", "Field")}
    for link, pair in new.items():
        assert SYSTEM_LINKS[link] == {pair} and link not in LINKS
    assert {"verb", "kind", "fields", "own", "link", "from_kind", "to_kind", "text"} \
        <= SYSTEM_KINDS["SlipLine"]
    assert "blocked" in SYSTEM_KINDS["Slip"]
    assert SYSTEM_KINDS["Kind"] == {"name"} and SYSTEM_KINDS["Field"] == {"kind", "name"}


def test_clash_kinds_and_links():
    assert SYSTEM_KINDS["Clash"] == frozenset({
        "item_id", "field", "status", "settled_value", "winner_copy", "winner_seq",
        "settled_by", "settle_copy", "settle_seq", "settled_at", "note"})
    assert SYSTEM_KINDS["ClashValue"] == frozenset({"value", "copy", "seq", "helper"})
    assert SYSTEM_LINKS["ON"] == frozenset(("Clash", k) for k in KINDS)
    assert SYSTEM_LINKS["OFFERS"] == frozenset({("Clash", "ClashValue")})
    assert SYSTEM_LINKS["WRITTEN_BY"] == frozenset({("ClashValue", "Helper")})
    assert SYSTEM_LINKS["WON"] == frozenset({("Clash", "ClashValue")})


def test_system_names_are_disjoint_from_helper_names():
    assert not set(SYSTEM_KINDS) & set(KINDS)
    assert not set(SYSTEM_LINKS) & set(LINKS)
    for kind in SYSTEM_KINDS.values():
        for f in kind:
            assert IDENTIFIER.match(f)
