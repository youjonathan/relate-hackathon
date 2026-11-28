"""The schema: names, limits and the gatekeeper's own kinds and links.

The made-up shop's kinds and links load from `kinds/shop.toml` (`kinds.py`); a copy has its
own kinds file. The action checks, the permission checks and the store writer read this;
nothing here talks to Relate.
"""

import math
import re

IDENTIFIER = re.compile(r"\A[A-Za-z][A-Za-z0-9_]*\Z")
ITEM_ID = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")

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

FIXED_SYSTEM_LINKS: dict[str, frozenset[tuple[str, str]]] = {
    "HAS_SLIP": frozenset({("Helper", "Slip")}),
    "LACKS": frozenset({("Slip", "SlipLine")}),
    "BY": frozenset({("Refusal", "Helper")}),
    "UNDER": frozenset({("Refusal", "Slip")}),
    "NEEDED": frozenset({("Refusal", "SlipLine")}),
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
    "OFFERS": frozenset({("Clash", "ClashValue")}),
    "WRITTEN_BY": frozenset({("ClashValue", "Helper")}),
    "WON": frozenset({("Clash", "ClashValue")}),
}

# ids of items only the gatekeeper writes (docs/refusals.md); a helper item with one of
# these could make a later refusal fail
SYSTEM_ID_PREFIXES = ("helper-", "slip-", "slipline-", "refusal-", "kind-", "field-",
                      "clash-", "clashvalue-")

# The most a kind name and a copy name may hold, so `<kind>-<copy>-<8 hex>` fits an id's 64.
KIND_NAME_MAX = 20
COPY_NAME_MAX = 30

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


# The made-up shop's kinds (`kinds/shop.toml`), the default wherever no copy's kinds are given.
# Loaded last: the loader reads the names above.
from . import kinds as _kinds  # noqa: E402

SHOP = _kinds.shop()
KINDS = SHOP.fields
LINKS = SHOP.links

# FIXED_SYSTEM_LINKS plus TOUCHED and ON for the shop's kinds. The gatekeeper's own links
# are told apart by name, so any copy's links use these names too.
SYSTEM_LINKS = {**FIXED_SYSTEM_LINKS, **SHOP.system_links()}
