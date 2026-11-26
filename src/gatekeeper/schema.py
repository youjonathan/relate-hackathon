"""The made-up demo project's schema: the kinds of items, the links between them.

Later pieces (the action checks, the permission checks, the store writer) read this;
nothing here talks to Relate.
"""

import math
import re

IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
ITEM_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")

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

# Set only by the gatekeeper, never by a helper.
RESERVED_FIELDS = frozenset({"id", "created_by"})

MAX_TEXT = 2000


def is_value(v: object) -> bool:
    """True for a str (up to MAX_TEXT long), bool, int or finite float."""
    if isinstance(v, str):
        return len(v) <= MAX_TEXT
    if isinstance(v, (bool, int)):
        return True
    if isinstance(v, float):
        return math.isfinite(v)
    return False
