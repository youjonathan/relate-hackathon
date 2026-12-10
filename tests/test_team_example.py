"""The scripted weekend (src/gatekeeper/team_example.py): shape, names and ids."""

import tomllib
from pathlib import Path

import relate

from gatekeeper import team_example
from gatekeeper.actions import AddItem, AddLink, from_dict, to_dict
from gatekeeper.schema import ITEM_ID
from gatekeeper.team_example import example_actions, write_example

TEAM = tomllib.loads((Path(__file__).parent.parent / "kinds" / "team.toml").read_text())


def test_uses_only_team_names():
    kinds, links = TEAM["kinds"], TEAM["links"]
    kind_of = {}
    for a in example_actions():
        if a["action"] == "add_item":
            assert a["kind"] in kinds, a
            assert set(a["fields"]) <= set(kinds[a["kind"]]["fields"]), a
            kind_of[a["item_id"]] = a["kind"]
    for a in example_actions():
        if a["action"] == "add_link":
            assert a["link"] in links, a
            pair = [kind_of[a["from_id"]], kind_of[a["to_id"]]]
            assert pair in links[a["link"]], a


def test_actions_are_the_repo_form_and_ids_fit():
    seen = set()
    for a in example_actions():
        assert to_dict(from_dict(a)) == a
        if a["action"] == "add_item":
            assert ITEM_ID.match(a["item_id"]) and a["item_id"] not in seen
            seen.add(a["item_id"])
            if a["kind"] == "File":
                assert a["fields"]["path"]
    assert any(isinstance(from_dict(a), AddItem) for a in example_actions())
    assert any(isinstance(from_dict(a), AddLink) for a in example_actions())


def test_the_facts():
    acts = example_actions()
    items = {a["item_id"]: a for a in acts if a["action"] == "add_item"}
    links = {(a["link"], a["from_id"], a["to_id"]) for a in acts if a["action"] == "add_link"}
    v2 = items[team_example.VERSION_2]["fields"]
    assert v2["sentence"] == "You paste earlier copies from the keyboard, not from an app."
    assert v2["at"] == "2026-11-28T11:02:00Z"
    assert ("REPLACES", "version-2", "version-1") in links
    assert {t for (k, f, t) in links if k == "DROPS" and f == "version-2"} == {"background-saver", "account-sign-in"}
    assert ("PART_OF", "copy-alerts", "background-saver") in links
    assert ("NEEDS", "laptop-link", "account-sign-in") in links
    assert {i["fields"]["tool"] for i in items.values() if i["kind"] == "Agent"} == {"claude-code", "codex", "opencode"}
    heard2 = {f for (k, f, t) in links if k == "OF" and t == "version-2" and f.startswith("heard-")}
    assert len(heard2) == 3 and all(items[h]["fields"]["at"] == "2026-11-28T11:02:07Z" for h in heard2)
    assert "heard-matthew-codex-1-2" not in items and "heard-jonathan-opencode-2" not in items   # OpenCode has no hooks: it never hears
    assert sum(1 for i in items.values() if i["kind"] == "File") == 7   # the listed helper's work changed no file
    assert ("LISTED_BY", "jonathan-opencode", "jonathan") in links and not any(f == "jonathan-opencode" and k == "WORKS_FOR" for (k, f, t) in links)


def test_write_example_into_relate():
    conn = relate.connect(":memory:")
    try:
        write_example(conn)
        n = conn.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"]
        r = conn.execute("MATCH ()-[r]->() RETURN count(r) AS n").fetchall()[0]["n"]
        acts = example_actions()
        assert n == sum(1 for a in acts if a["action"] == "add_item")
        assert r == sum(1 for a in acts if a["action"] == "add_link")
        row = conn.execute("MATCH (f:File {id: $id}) RETURN f.path AS p", {"id": "file-clipboard-py"}).fetchall()[0]
        assert row["p"] == "clipboard.py"
    finally:
        conn.close()
