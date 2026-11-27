"""Reading clashes back out of the graph (docs/clashes.md).

A clash is two copies' values for one field, kept side by side until the owner settles it.
These readers take any Relate connection (a writer or a read-only one); the writing is in
`store.Store.apply_clash` and `store.Store.apply_settlement`.
"""

# The one question "what is this clash?": the item it is on (null if the item was removed),
# the field, the status, every offered value with its copy, seq and helper, and, once
# settled, the winning value, the winner's copy and seq, and the owner key id that settled it.
EXPLAIN_CLASH = (
    "MATCH (c:Clash {id: $id})-[:OFFERS]->(v:ClashValue)-[:WRITTEN_BY]->(h:Helper) "
    "OPTIONAL MATCH (c)-[:ON]->(i) "
    "OPTIONAL MATCH (c)-[:WON]->(w:ClashValue) "
    "RETURN c.id AS id, c.item_id AS item_id, labels(i)[0] AS item_kind, i.title AS item_title, "
    "c.field AS field, c.status AS status, "
    "collect({copy: v.copy, seq: v.seq, helper: h.name, value: v.value}) AS values, "
    "w.value AS winning_value, w.copy AS winner_copy, w.seq AS winner_seq, "
    "c.settled_by AS settled_by, c.note AS note"
)

# Every clash (or only the waiting ones) with its offered values.
LIST_CLASHES = (
    "MATCH (c:Clash)-[:OFFERS]->(v:ClashValue)-[:WRITTEN_BY]->(h:Helper) "
    "WHERE NOT $waiting_only OR c.status = 'waiting' "
    "RETURN c.id AS id, c.item_id AS item_id, c.field AS field, c.status AS status, "
    "collect({copy: v.copy, seq: v.seq, helper: h.name, value: v.value}) AS values"
)


def _sorted_values(values: list) -> list[dict]:
    return sorted((dict(v) for v in values), key=lambda v: (v["copy"], v["seq"]))


def _plain(row) -> dict:
    return dict(row.data() if hasattr(row, "data") else row)


def read_explain_clash(conn, clash_id: str) -> dict | None:
    """Run EXPLAIN_CLASH; the answer as a dict (values sorted by copy, seq), or None."""
    rows = conn.execute(EXPLAIN_CLASH, {"id": clash_id}).fetchall()
    if not rows:
        return None
    out = _plain(rows[0])
    out["values"] = _sorted_values(out["values"])
    return out


def read_clashes(conn, waiting_only: bool = True) -> list[dict]:
    """Run LIST_CLASHES; one dict per clash, sorted by id, its values sorted by copy, seq."""
    rows = conn.execute(LIST_CLASHES, {"waiting_only": bool(waiting_only)}).fetchall()
    out = []
    for r in rows:
        d = _plain(r)
        d["values"] = _sorted_values(d["values"])
        out.append(d)
    return sorted(out, key=lambda d: d["id"])
