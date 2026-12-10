"""The scripted weekend: Jonathan, Matthew and Emma's Clipboard, as plain actions.

Every item and link uses only the names in `kinds/team.toml`. Every time in this file
is part of the scripted example, not a real clock. The actions have the same form as
`actions.to_dict` gives (`add_item`, `add_link`). `write_example` writes them into any
Relate connection with parameterized statements, because the gatekeeper does not load
the team's kinds file.
"""

from .schema import IDENTIFIER, ITEM_ID

IDEA = "clipboard-app"
IDEA_TITLE = "Clipboard"
VERSION_1 = "version-1"
VERSION_2 = "version-2"
# scripted: Jonathan signs version 2 at 11:02, and the helpers that hear it do so seven seconds later
VERSION_2_AT = "2026-11-28T11:02:00Z"
HEARD_AT = "2026-11-28T11:02:07Z"
VERSION_2_SENTENCE = "You paste earlier copies from the keyboard, not from an app."

PEOPLE = {"jonathan": "Jonathan", "matthew": "Matthew", "emma": "Emma"}

# (item id, name, tool, person)
AGENTS = [
    ("emma-claude-1", "emma-claude", "claude-code", "emma"),
    ("emma-claude-2", "emma-claude-2", "claude-code", "emma"),
    ("matthew-codex-1", "matthew-codex-1", "codex", "matthew"),
    ("matthew-codex-2", "matthew-codex-2", "codex", "matthew"),
    ("jonathan-opencode", "jonathan-opencode", "opencode", "jonathan"),
]

# the helpers a person listed because their program has no hooks (`docs/listed-helpers.md`): agent id -> the person
# who listed it; such a helper has no WORKS_FOR link, no Heard and no file its work changed
LISTED = {"jonathan-opencode": "jonathan"}

# (item id, title)
CHOICES = [
    ("account-sign-in", "Account sign-in"),
    ("background-saver", "Background saver"),
    ("copy-alerts", "Copy alerts"),
    ("history", "History"),
    ("pins", "Pins"),
    ("laptop-link", "Laptop link"),
    ("groundwork", "Groundwork"),
    ("keyboard-row", "Keyboard row"),
]

# (choice, version or choice it is part of)
PART_OF = [
    ("account-sign-in", VERSION_1), ("background-saver", VERSION_1), ("copy-alerts", "background-saver"),
    ("history", VERSION_1), ("pins", VERSION_1), ("laptop-link", VERSION_1),
    ("groundwork", VERSION_1),
    ("history", VERSION_2), ("pins", VERSION_2), ("laptop-link", VERSION_2),
    ("groundwork", VERSION_2), ("keyboard-row", VERSION_2),
]

# (work id, title, agent, choice it serves, files it changed)
WORK = [
    ("work-copy-alerts", "Copy alerts", "emma-claude-1", "copy-alerts",
     ["watcher.swift", "alerts.swift", "notify.swift", "clipboard.py"]),
    ("work-account-sign-in", "Account sign-in", "matthew-codex-1", "account-sign-in", ["account.py", "clipboard.py"]),
    ("work-history", "History", "matthew-codex-2", "history", ["store.py"]),
    ("work-pins", "Pins", "emma-claude-2", "pins", ["pins.py", "clipboard.py"]),
    ("work-laptop-link", "Laptop link", "jonathan-opencode", "laptop-link", []),
]


def _file_id(path: str) -> str:
    return "file-" + path.replace(".", "-")


def _item(kind: str, item_id: str, **fields: str) -> dict:
    return {"action": "add_item", "kind": kind, "item_id": item_id, "fields": dict(fields)}


def _link(link: str, from_id: str, to_id: str) -> dict:
    return {"action": "add_link", "link": link, "from_id": from_id, "to_id": to_id}


def example_actions() -> list[dict]:
    a: list[dict] = []
    a.append(_item("Idea", IDEA, title=IDEA_TITLE))
    for pid, name in PEOPLE.items():
        a.append(_item("Person", pid, name=name))
    a.append(_item("Version", VERSION_1))
    a.append(_item("Version", VERSION_2, sentence=VERSION_2_SENTENCE, at=VERSION_2_AT))
    for v in (VERSION_1, VERSION_2):
        a.append(_link("OF", v, IDEA))
        a.append(_link("SIGNED_BY", v, "jonathan"))
    a.append(_link("REPLACES", VERSION_2, VERSION_1))
    for cid, title in CHOICES:
        a.append(_item("Choice", cid, title=title))
    for child, parent in PART_OF:
        a.append(_link("PART_OF", child, parent))
    for cid in ("background-saver", "account-sign-in"):
        a.append(_link("DROPS", VERSION_2, cid))
    a.append(_link("NEEDS", "laptop-link", "account-sign-in"))
    for aid, name, tool, person in AGENTS:
        a.append(_item("Agent", aid, name=name, tool=tool))
        a.append(_link("LISTED_BY" if aid in LISTED else "WORKS_FOR", aid, person))
    paths: list[str] = []
    for wid, title, agent, choice, files in WORK:
        a.append(_item("Work", wid, title=title))
        a.append(_link("SERVES", wid, choice))
        a.append(_link("TOOK", agent, wid))
        for path in files:
            if path not in paths:
                paths.append(path)
                a.append(_item("File", _file_id(path), path=path))
            a.append(_link("CHANGED", wid, _file_id(path)))
    for aid, *_ in AGENTS:
        if aid in LISTED:  # a listed helper has no hooks, so it never hears a version
            continue
        a.append(_item("Heard", f"heard-{aid}-1"))
        a.append(_link("OF", f"heard-{aid}-1", VERSION_1))
        a.append(_link("HEARD", aid, f"heard-{aid}-1"))
        if aid != "matthew-codex-1":  # the one that hears late
            a.append(_item("Heard", f"heard-{aid}-2", at=HEARD_AT))
            a.append(_link("OF", f"heard-{aid}-2", VERSION_2))
            a.append(_link("HEARD", aid, f"heard-{aid}-2"))
    return a


def write_example(conn, actions: list[dict] | None = None) -> None:
    """Write the actions into a Relate connection, one parameterized statement each."""
    kinds: dict[str, str] = {}
    for act in (example_actions() if actions is None else actions):
        if act["action"] == "add_item":
            kind = act["kind"]
            if not IDENTIFIER.match(kind) or not ITEM_ID.match(act["item_id"]):
                raise ValueError(f"bad item: {act}")
            conn.execute(f"CREATE (n:`{kind}` {{id: $id}}) SET n += $fields",
                         {"id": act["item_id"], "fields": act["fields"]})
            kinds[act["item_id"]] = kind
        elif act["action"] == "add_link":
            link = act["link"]
            if not IDENTIFIER.match(link):
                raise ValueError(f"bad link: {act}")
            cur = conn.execute(
                f"MATCH (a:`{kinds[act['from_id']]}` {{id: $a}}), (b:`{kinds[act['to_id']]}` {{id: $b}}) "
                f"CREATE (a)-[:`{link}`]->(b)", {"a": act["from_id"], "b": act["to_id"]})
            if cur.stats["relationships_created"] != 1:
                raise ValueError(f"link not written: {act}")
        else:
            raise ValueError(f"not an add: {act}")
