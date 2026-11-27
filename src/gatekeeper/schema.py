"""The made-up demo project's schema: the kinds of items, the links between them.

Later pieces (the action checks, the permission checks, the store writer) read this;
nothing here talks to Relate.
"""

import math
import re

IDENTIFIER = re.compile(r"\A[A-Za-z][A-Za-z0-9_]*\Z")
ITEM_ID = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")

KINDS: dict[str, frozenset[str]] = {
    "Decision": frozenset({"title", "text", "status"}),
    "Rule": frozenset({"title", "text"}),
    "Task": frozenset({"title", "status", "assignee"}),
    "Note": frozenset({"text"}),
    "CodeArea": frozenset({"path", "summary"}),
}

LINKS: dict[str, frozenset[tuple[str, str]]] = {
    "APPLIES_TO": frozenset({("Decision", "CodeArea"), ("Rule", "CodeArea")}),
    "TOUCHES": frozenset({("Task", "CodeArea")}),
    "ABOUT": frozenset(
        {("Note", "Task"), ("Note", "Decision"), ("Note", "Rule"), ("Note", "CodeArea")}
    ),
    "REPLACES": frozenset({("Decision", "Decision")}),
}

# Kinds and links only the gatekeeper writes (refusals and what they point at). They stay
# out of KINDS and LINKS, so no slip line can ever name them and no helper action can
# touch them.
SYSTEM_KINDS: dict[str, frozenset[str]] = {
    "Helper": frozenset({"name"}),
    "Slip": frozenset({"helper", "version", "blocked"}),
    "SlipLine": frozenset({"text", "verb", "kind", "fields", "own", "link", "from_kind",
                           "to_kind"}),
    "Kind": frozenset({"name"}),
    "Field": frozenset({"kind", "name"}),
    "Refusal": frozenset({"headline", "reason", "step", "origin_copy", "origin_seq",
                          "slip_version", "action", "target_id", "at"}),
    # a clash: two copies changed the same field while apart (docs/clashes.md). No arrival
    # times, so both copies hold identical Clash items.
    "Clash": frozenset({"item_id", "field", "status", "settled_value", "winner_copy",
                        "winner_seq", "settled_by", "settle_copy", "settle_seq",
                        "settled_at", "note"}),
    "ClashValue": frozenset({"value", "copy", "seq", "helper"}),
}

SYSTEM_LINKS: dict[str, frozenset[tuple[str, str]]] = {
    "HAS_SLIP": frozenset({("Helper", "Slip")}),
    "LACKS": frozenset({("Slip", "SlipLine")}),
    "BY": frozenset({("Refusal", "Helper")}),
    "UNDER": frozenset({("Refusal", "Slip")}),
    "NEEDED": frozenset({("Refusal", "SlipLine")}),
    "TOUCHED": frozenset(("Refusal", k) for k in KINDS),
    # the permission layer, a copy of the signed slips made by the gatekeeper
    # (docs/permissions.md)
    "ALLOWS": frozenset({("Slip", "SlipLine")}),
    "CURRENT_SLIP": frozenset({("Helper", "Slip")}),
    "COVERS": frozenset({("SlipLine", "Kind")}),
    "FROM": frozenset({("SlipLine", "Kind")}),
    "TO": frozenset({("SlipLine", "Kind")}),
    "FIELD": frozenset({("SlipLine", "Field")}),
    "HAS_FIELD": frozenset({("Kind", "Field")}),
    # clashes
    "ON": frozenset(("Clash", k) for k in KINDS),
    "OFFERS": frozenset({("Clash", "ClashValue")}),
    "WRITTEN_BY": frozenset({("ClashValue", "Helper")}),
    "WON": frozenset({("Clash", "ClashValue")}),
}

# Set only by the gatekeeper, never by a helper.
RESERVED_FIELDS = frozenset({"id", "created_by"})

MAX_TEXT = 2000

# Relate stores integers as signed 64-bit; anything outside raises DataError.
INT_MIN, INT_MAX = -(2**63), 2**63 - 1


def is_value(v: object) -> bool:
    """True for a str (up to MAX_TEXT long, valid UTF-8), bool, signed 64-bit int or finite float."""
    if isinstance(v, str):
        if len(v) > MAX_TEXT:
            return False
        try:
            v.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True
    if isinstance(v, bool):
        return True
    if isinstance(v, int):
        return INT_MIN <= v <= INT_MAX
    if isinstance(v, float):
        return math.isfinite(v)
    return False
