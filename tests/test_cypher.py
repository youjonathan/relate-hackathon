import pytest

from gatekeeper.actions import (AddItem, AddLink, AttachedLink, EditField, Facts,
                                InvalidAction, RemoveItem, RemoveLink)
from gatekeeper.cypher import statement_for

H = "laptop-helper"


def test_add_item():
    a = AddItem("Task", "task-1", {"title": "Evil 'x'", "status": "todo"})
    stmt, params = statement_for(a, H, Facts())
    assert stmt == "CREATE (n:`Task` {id: $id, created_by: $created_by}) SET n += $fields"
    assert params == {"id": "task-1", "created_by": H,
                      "fields": {"title": "Evil 'x'", "status": "todo"}}


def test_edit_field_with_last_seen():
    a = EditField("task-1", "status", "done", "todo")
    stmt, params = statement_for(a, H, Facts(target_kind="Task"))
    assert stmt == ("MATCH (n:`Task` {id: $id}) WHERE n.`status` = $last_seen "
                    "SET n.`status` = $value RETURN count(n) AS c")
    assert params == {"id": "task-1", "value": "done", "last_seen": "todo"}


def test_edit_field_last_seen_none():
    a = EditField("task-1", "assignee", "ana", None)
    stmt, params = statement_for(a, H, Facts(target_kind="Task"))
    assert stmt == ("MATCH (n:`Task` {id: $id}) WHERE n.`assignee` IS NULL "
                    "SET n.`assignee` = $value RETURN count(n) AS c")
    assert params == {"id": "task-1", "value": "ana"}


def test_add_link():
    a = AddLink("TOUCHES", "task-1", "area-1")
    stmt, params = statement_for(a, H, Facts(from_kind="Task", to_kind="CodeArea"))
    assert stmt == ("MATCH (a:`Task` {id: $from_id}), (b:`CodeArea` {id: $to_id}) "
                    "MERGE (a)-[r:`TOUCHES`]->(b)")
    assert params == {"from_id": "task-1", "to_id": "area-1"}


def test_remove_link():
    a = RemoveLink("TOUCHES", "task-1", "area-1")
    stmt, params = statement_for(a, H, Facts(from_kind="Task", to_kind="CodeArea"))
    assert stmt == ("MATCH (a:`Task` {id: $from_id})-[r:`TOUCHES`]->(b:`CodeArea` "
                    "{id: $to_id}) DELETE r")
    assert params == {"from_id": "task-1", "to_id": "area-1"}


def test_remove_item():
    stmt, params = statement_for(
        RemoveItem("task-1"), H,
        Facts(target_kind="Task", attached_links=(AttachedLink("TOUCHES", "out", "CodeArea", "a"),)))
    assert stmt == "MATCH (n:`Task` {id: $id}) DETACH DELETE n"
    assert params == {"id": "task-1"}


CASES = [
    (AddItem("Note", "note-77", {"text": "zebra-text-123"}), Facts(), ["note-77", "zebra-text-123", H]),
    (EditField("note-77", "text", "new-zebra-9", "old-zebra-8"), Facts(target_kind="Note"),
     ["note-77", "new-zebra-9", "old-zebra-8"]),
    (AddLink("ABOUT", "note-77", "task-55"), Facts(from_kind="Note", to_kind="Task"),
     ["note-77", "task-55"]),
    (RemoveLink("ABOUT", "note-77", "task-55"), Facts(from_kind="Note", to_kind="Task"),
     ["note-77", "task-55"]),
    (RemoveItem("note-77"), Facts(target_kind="Note"), ["note-77"]),
]


@pytest.mark.parametrize("action,facts,values", CASES)
def test_no_value_in_statement_text(action, facts, values):
    stmt, params = statement_for(action, "helper-zz", facts)
    flat = [v for v in params.values() if not isinstance(v, dict)]
    for d in params.values():
        if isinstance(d, dict):
            flat += list(d.values())
    for v in values:
        v = "helper-zz" if v == H else v
        assert v not in stmt
        assert v in flat


def test_helper_name_never_in_text():
    stmt, params = statement_for(AddItem("Note", "note-1", {}), "bob'; DROP", Facts())
    assert "bob" not in stmt and params["created_by"] == "bob'; DROP"


def test_bad_kind_from_facts_refused():
    bad = "Task` DETACH DELETE n //"
    with pytest.raises(InvalidAction):
        statement_for(RemoveItem("task-1"), H, Facts(target_kind=bad))
    with pytest.raises(InvalidAction):
        statement_for(EditField("task-1", "status", "x", None), H, Facts(target_kind=bad))
    with pytest.raises(InvalidAction):
        statement_for(AddLink("TOUCHES", "a-1", "b-1"), H, Facts(from_kind=bad, to_kind="CodeArea"))


def test_bad_names_in_action_refused():
    with pytest.raises(InvalidAction):
        statement_for(AddItem("Task` DETACH DELETE n //", "task-1", {}), H, Facts())
    with pytest.raises(InvalidAction):
        statement_for(AddItem("Task", "task-1", {"x` = 1 //": "v"}), H, Facts())
    with pytest.raises(InvalidAction):
        statement_for(EditField("task-1", "status` = 1 //", "v", None), H,
                      Facts(target_kind="Task"))
    with pytest.raises(InvalidAction):
        statement_for(AddLink("TOUCHES` //", "a-1", "b-1"), H,
                      Facts(from_kind="Task", to_kind="CodeArea"))


def test_facts_checked():
    with pytest.raises(InvalidAction):
        statement_for(AddItem("Task", "task-1", {}), H, Facts(target_kind="Task"))
    with pytest.raises(InvalidAction):
        statement_for(AddLink("TOUCHES", "a-1", "b-1"), H, Facts(from_kind="Note", to_kind="Task"))


def test_deterministic():
    a = AddItem("Task", "task-1", {"status": "todo", "title": "t"})
    assert statement_for(a, H, Facts()) == statement_for(a, H, Facts())
