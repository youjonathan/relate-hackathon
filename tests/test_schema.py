import math

import pytest

from gatekeeper.schema import (IDENTIFIER, ITEM_ID, KINDS, LINKS, MAX_TEXT,
                               RESERVED_FIELDS, is_value)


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
