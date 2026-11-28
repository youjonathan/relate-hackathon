"""The permission layer: every slip a copy knows, copied into its graph.

The signed slip files stay the only thing a permission decision reads. This layer is a
copy made from them, written only by the gatekeeper, so "what may this helper change?" and
"who may change this item?" are each one query (see `docs/permissions.md`). Nothing a
helper sends and no slip line can touch it; editing it by hand changes no decision.
"""

from . import store  # ids and the Store; used only inside functions (store imports this module)
from .kinds import Kinds
from .schema import SHOP, SYSTEM_KINDS, SYSTEM_LINKS
from .slips import SlipError, SlipView, parse_grant

# Labels the layer and the refusal items share (`status` tells them apart with
# LAYER_NODE_COUNTS; tests use these to set both aside from the helpers' items).
LAYER_LABELS = ("Helper", "Slip", "SlipLine", "Kind", "Field")

# Links this layer owns; step 1 of a projection deletes them all and step 2 to 4 remake them.
PROJECTED_LINKS = ("ALLOWS", "CURRENT_SLIP", "COVERS", "FROM", "TO", "FIELD", "HAS_FIELD")

# Every link type that belongs to the layer or to the refusal items around it.
LAYER_LINKS = PROJECTED_LINKS + ("HAS_SLIP", "LACKS")

# What `status` counts as "permission layer": only what the projection owns. A Slip with
# `blocked` set exists because of a known slip (a refusal never sets it); a SlipLine with an
# ALLOWS link and a Helper with such a Slip likewise. Items and links that only a refusal
# made stay in the main counts.
LAYER_NODE_COUNTS = (
    "MATCH (n) RETURN labels(n)[0] AS kind, CASE "
    "WHEN n:Kind OR n:Field THEN true "
    "WHEN n:Slip THEN n.blocked IS NOT NULL "
    "WHEN n:SlipLine THEN EXISTS { MATCH ()-[:ALLOWS]->(n) } "
    "WHEN n:Helper THEN EXISTS { MATCH (n)-[:HAS_SLIP]->(s:Slip) WHERE s.blocked IS NOT NULL } "
    "ELSE false END AS layer, count(n) AS c"
)
LAYER_LINK_COUNTS = (
    "MATCH (a)-[r]->(b) RETURN CASE "
    "WHEN type(r) IN ['ALLOWS', 'CURRENT_SLIP', 'HAS_FIELD'] THEN true "
    "WHEN type(r) IN ['COVERS', 'FROM', 'TO', 'FIELD'] THEN EXISTS { MATCH ()-[:ALLOWS]->(a) } "
    "WHEN type(r) = 'HAS_SLIP' THEN b.blocked IS NOT NULL "
    "ELSE false END AS layer, count(r) AS c"
)

_DELETE_LINK = {
    "ALLOWS": "MATCH ()-[r:ALLOWS]->() DELETE r",
    "CURRENT_SLIP": "MATCH ()-[r:CURRENT_SLIP]->() DELETE r",
    "COVERS": "MATCH ()-[r:COVERS]->() DELETE r",
    "FROM": "MATCH ()-[r:FROM]->() DELETE r",
    "TO": "MATCH ()-[r:TO]->() DELETE r",
    "FIELD": "MATCH ()-[r:FIELD]->() DELETE r",
    "HAS_FIELD": "MATCH ()-[r:HAS_FIELD]->() DELETE r",
}

# Each answer is one statement; they walk links to Kind and Field, never parse text.
WHAT_MAY_CHANGE = (
    "MATCH (h:Helper {name: $helper}) "
    "OPTIONAL MATCH (h)-[:CURRENT_SLIP]->(s:Slip) "
    "OPTIONAL MATCH (s)-[:ALLOWS]->(l:SlipLine) "
    "OPTIONAL MATCH (l)-[:COVERS]->(k:Kind) "
    "OPTIONAL MATCH (l)-[:FROM]->(fk:Kind) "
    "OPTIONAL MATCH (l)-[:TO]->(tk:Kind) "
    "OPTIONAL MATCH (l)-[:FIELD]->(f:Field) "
    "RETURN s.version AS slip_version, l.text AS text, l.verb AS verb, k.name AS kind, "
    "collect(DISTINCT f.name) AS fields, l.own AS own, l.link AS link, "
    "fk.name AS from_kind, tk.name AS to_kind"
)

# The links attached to an item, as the real check counts them (`Store.facts_for`): any link
# whose type is not a system link and whose other end is not a system kind. History links
# (a Refusal's TOUCHED, say) do not count.
_SYSTEM_LINKS = "[" + ", ".join(f"'{n}'" for n in sorted(SYSTEM_LINKS)) + "]"
_SYSTEM_KINDS = "[" + ", ".join(f"'{n}'" for n in sorted(SYSTEM_KINDS)) + "]"

# A remove line counts only when the same slip also has an unlink line for every link attached
# to the item, in both directions (`slips._needs`, RemoveItem); that is the NOT EXISTS pair.
WHO_MAY_CHANGE = (
    "MATCH (i {id: $id}) "
    "OPTIONAL MATCH (ik:Kind {name: labels(i)[0]}) "
    "OPTIONAL MATCH (h:Helper)-[:CURRENT_SLIP]->(s:Slip)-[:ALLOWS]->(l:SlipLine) "
    "WHERE (l.verb IN ['edit', 'remove'] AND (l)-[:COVERS]->(ik) "
    "AND (NOT l.own OR i.created_by = h.name) "
    "AND (l.verb = 'edit' OR NOT EXISTS { "
    f"MATCH (i)-[r]-(m) WHERE NOT type(r) IN {_SYSTEM_LINKS} "
    f"AND NOT labels(m)[0] IN {_SYSTEM_KINDS} "
    "AND NOT EXISTS { "
    "MATCH (s)-[:ALLOWS]->(u:SlipLine {verb: 'unlink', link: type(r)}), "
    "(u)-[:FROM]->(uf:Kind), (u)-[:TO]->(ut:Kind) "
    "WHERE uf.name = CASE WHEN startNode(r) = i THEN labels(i)[0] ELSE labels(m)[0] END "
    "AND ut.name = CASE WHEN startNode(r) = i THEN labels(m)[0] ELSE labels(i)[0] END } })) "
    "OR (l.verb IN ['link', 'unlink'] AND ((l)-[:FROM]->(ik) OR (l)-[:TO]->(ik))) "
    "OPTIONAL MATCH (l)-[:COVERS]->(ck:Kind) "
    "OPTIONAL MATCH (l)-[:FROM]->(fk:Kind) "
    "OPTIONAL MATCH (l)-[:TO]->(tk:Kind) "
    "OPTIONAL MATCH (l)-[:FIELD]->(f:Field) "
    "RETURN labels(i)[0] AS item_kind, i.title AS item_title, i.created_by AS created_by, "
    "h.name AS helper, s.version AS slip_version, l.text AS text, l.verb AS verb, "
    "ck.name AS kind, collect(DISTINCT f.name) AS fields, l.own AS own, l.link AS link, "
    "fk.name AS from_kind, tk.name AS to_kind"
)


# ---- one slip line as structured fields ------------------------------------

def line_props(text: str, kinds: Kinds = SHOP) -> dict:
    """The structured SlipLine fields for one canonical slip line.

    Only the canonical form `Grant.line()` writes is accepted, so a line that parses but
    is not canonical (extra spaces, unsorted fields) raises SlipError like a bad one.
    """
    grant = parse_grant(text, kinds)
    if grant.line() != text:
        raise SlipError(f'not a canonical slip line: "{text}"')
    props: dict = {"text": text, "verb": grant.verb, "fields": sorted(grant.fields),
                   "own": grant.own}
    if grant.verb in ("link", "unlink"):
        props.update(link=grant.link, from_kind=grant.from_kind, to_kind=grant.to_kind)
    else:
        props["kind"] = grant.kind
    return props


def safe_line_props(text: str, kinds: Kinds = SHOP) -> dict:
    """`line_props`, or just `{"text": text}` for a line that is not a canonical grant."""
    try:
        return line_props(text, kinds)
    except SlipError:
        return {"text": text}


# ---- writing ---------------------------------------------------------------

_COVERS = ("MATCH (l:SlipLine {id: $l}), (k:Kind {id: $k}) MERGE (l)-[:COVERS]->(k)")
_FROM = ("MATCH (l:SlipLine {id: $l}), (k:Kind {id: $k}) MERGE (l)-[:FROM]->(k)")
_TO = ("MATCH (l:SlipLine {id: $l}), (k:Kind {id: $k}) MERGE (l)-[:TO]->(k)")
_FIELD = ("MATCH (l:SlipLine {id: $l}), (f:Field {id: $f}) MERGE (l)-[:FIELD]->(f)")


def link_line(conn, line_id: str, props: dict) -> None:
    """Link one SlipLine to its Kind and Field items from its structured fields.

    A Kind or Field that is not in the graph yet is skipped (nothing is created); the next
    projection links every line. Runs inside the caller's transaction.
    """
    kind = props.get("kind")
    if kind is not None:
        conn.execute(_COVERS, {"l": line_id, "k": store.kind_item_id(kind)})
        for name in props.get("fields") or ():
            conn.execute(_FIELD, {"l": line_id, "f": store.field_item_id(kind, name)})
    if props.get("from_kind") is not None:
        conn.execute(_FROM, {"l": line_id, "k": store.kind_item_id(props["from_kind"])})
    if props.get("to_kind") is not None:
        conn.execute(_TO, {"l": line_id, "k": store.kind_item_id(props["to_kind"])})


def _check_ids(conn, wanted: dict[str, str]) -> None:
    """Raise if an id is already used by another kind of item (ids share one namespace)."""
    rows = conn.execute("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels",
                        {"ids": sorted(wanted)}).fetchall()
    for r in rows:
        if r["labels"][0] != wanted[r["id"]]:
            raise ValueError(f"id {r['id']} is already used by another kind of item")


def project_permissions(conn, views: list[SlipView], kinds: Kinds = SHOP) -> None:
    """Remake the permission layer from slip views, in one transaction (rolled back on error).

    Deterministic and idempotent: the same views, in any order, give the same graph.
    Helper, Slip and SlipLine items are never deleted (refusals point at them). Every value
    is a parameter; only fixed labels appear in the statements.
    """
    views = sorted(views, key=lambda v: (v.helper, v.version))
    wanted: dict[str, str] = {}
    for kind, fields in kinds.fields.items():
        wanted[store.kind_item_id(kind)] = "Kind"
        for name in fields:
            wanted[store.field_item_id(kind, name)] = "Field"
    for v in views:
        wanted[store.helper_item_id(v.helper)] = "Helper"
        wanted[store.slip_item_id(v.helper, v.version)] = "Slip"
        for line in v.lines:
            wanted[store.slipline_item_id(v.helper, v.version, line)] = "SlipLine"
    parsed = {line: line_props(line, kinds) for v in views for line in v.lines}  # before any write

    conn.autocommit = False
    try:
        # 1. forget the old layer (the Kind and Field items go with their links)
        for link in PROJECTED_LINKS:
            conn.execute(_DELETE_LINK[link])
        conn.execute("MATCH (n:Kind) DETACH DELETE n")
        conn.execute("MATCH (n:Field) DETACH DELETE n")
        _check_ids(conn, wanted)
        # 2. one Kind per kind of item, one Field per field
        for kind in sorted(kinds.fields):
            conn.execute("CREATE (k:Kind {id: $id, name: $name})",
                         {"id": store.kind_item_id(kind), "name": kind})
            for name in sorted(kinds.fields[kind]):
                conn.execute("CREATE (f:Field {id: $id, kind: $kind, name: $name})",
                             {"id": store.field_item_id(kind, name), "kind": kind, "name": name})
                conn.execute("MATCH (k:Kind {id: $k}), (f:Field {id: $f}) "
                             "CREATE (k)-[:HAS_FIELD]->(f)",
                             {"k": store.kind_item_id(kind), "f": store.field_item_id(kind, name)})
        # 3. every helper, slip and slip line the views name
        for v in views:
            helper_id = store.helper_item_id(v.helper)
            slip_id = store.slip_item_id(v.helper, v.version)
            conn.execute("MERGE (h:Helper {id: $id}) SET h.name = $name",
                         {"id": helper_id, "name": v.helper})
            conn.execute(
                "MATCH (h:Helper {id: $h}) MERGE (s:Slip {id: $id}) "
                "SET s.helper = $helper, s.version = $version, s.blocked = $blocked "
                "MERGE (h)-[:HAS_SLIP]->(s)",
                {"h": helper_id, "id": slip_id, "helper": v.helper, "version": v.version,
                 "blocked": v.blocked})
            if v.current:
                conn.execute("MATCH (h:Helper {id: $h}), (s:Slip {id: $s}) "
                             "MERGE (h)-[:CURRENT_SLIP]->(s)", {"h": helper_id, "s": slip_id})
            for line in v.lines:
                conn.execute(
                    "MATCH (s:Slip {id: $s}) MERGE (l:SlipLine {id: $id}) "
                    "SET l += $props MERGE (s)-[:ALLOWS]->(l)",
                    {"s": slip_id, "id": store.slipline_item_id(v.helper, v.version, line),
                     "props": parsed[line]})
        # 4. every slip line in the graph, refusals' included, to its Kind and Fields
        rows = conn.execute(
            "MATCH (l:SlipLine) RETURN l.id AS id, l.text AS text, l.verb AS verb, "
            "l.kind AS kind, l.fields AS fields, l.own AS own, l.link AS link, "
            "l.from_kind AS from_kind, l.to_kind AS to_kind").fetchall()
        for r in sorted(rows, key=lambda r: r["id"]):
            if r["verb"] is None:  # made by an older build with only `text`
                props = safe_line_props(r["text"], kinds)
                if "verb" not in props:
                    continue
                conn.execute("MATCH (l:SlipLine {id: $id}) SET l += $props",
                             {"id": r["id"], "props": props})
            else:
                props = {k: r[k] for k in ("kind", "fields", "from_kind", "to_kind")}
            link_line(conn, r["id"], props)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True


# ---- reading ---------------------------------------------------------------

def read_what_may_change(conn, helper: str) -> dict:
    """Run WHAT_MAY_CHANGE on any Relate connection: the helper's current slip version and
    every line it allows, as plain JSON-safe data. `note` is set when the answer is empty."""
    rows = conn.execute(WHAT_MAY_CHANGE, {"helper": helper}).fetchall()
    out: dict = {"helper": helper, "slip_version": None, "lines": []}
    if not rows:
        out["note"] = f"{helper} is not in this graph, so it has no current slip"
        return out
    out["slip_version"] = rows[0]["slip_version"]
    if out["slip_version"] is None:
        out["note"] = (f"{helper} has no current slip (no slip is known, or two different "
                       "signed slips clash)")
        return out
    for r in rows:
        if r["text"] is None:
            continue
        out["lines"].append({
            "text": r["text"], "verb": r["verb"], "kind": r["kind"],
            "fields": sorted(r["fields"]), "own": bool(r["own"]), "link": r["link"],
            "from_kind": r["from_kind"], "to_kind": r["to_kind"]})
    out["lines"].sort(key=lambda line: line["text"])
    if not out["lines"]:
        out["note"] = f"{helper}'s current slip (version {out['slip_version']}) allows nothing"
    return out


def read_who_may_change(conn, item_id: str, kinds: Kinds = SHOP) -> dict:
    """Run WHO_MAY_CHANGE on any Relate connection: every helper whose current slip allows a
    line that could change the item. `note` is set when the answer is empty."""
    rows = conn.execute(WHO_MAY_CHANGE, {"id": item_id}).fetchall()
    out: dict = {"id": item_id, "kind": None, "title": None, "created_by": None, "grants": []}
    if not rows:
        out["note"] = f"there is no item with id {item_id}"
        return out
    out["kind"], out["created_by"] = rows[0]["item_kind"], rows[0]["created_by"]
    out["title"] = rows[0]["item_title"]
    for r in rows:
        if r["helper"] is None:
            continue
        out["grants"].append({
            "helper": r["helper"], "slip_version": r["slip_version"], "verb": r["verb"],
            "kind": r["kind"], "fields": sorted(r["fields"]), "own": bool(r["own"]),
            "link": r["link"], "from_kind": r["from_kind"], "to_kind": r["to_kind"],
            "text": r["text"]})
    out["grants"].sort(key=lambda g: (g["helper"], g["text"]))
    if not out["grants"]:
        out["note"] = (f"{item_id} is not an item helpers can change" if out["kind"] not in kinds.fields
                       else "no helper's current slip allows changing it")
    return out


# ---- plain English ---------------------------------------------------------

_PLURAL = {"Decision": "decisions", "Rule": "rules", "Task": "tasks", "Note": "notes",
           "CodeArea": "code areas", "Work": "pieces of work", "Heard": "heard records",
           "Person": "people"}


def _plural(kind: str | None) -> str:
    return _PLURAL.get(kind, f"{(kind or '?').lower()}s")


def describe_line(props: dict) -> str:
    """One slip line in plain English, from its structured fields (or a WHAT_MAY_CHANGE line)."""
    verb = props.get("verb")
    fields = ", ".join(props.get("fields") or ())
    own = bool(props.get("own"))
    kind = _plural(props.get("kind"))
    match verb:
        case "add":
            return f"add {kind} ({fields})"
        case "edit":
            return f"edit {fields} on {kind}" + (" it created" if own else "")
        case "remove":
            return f"remove {kind}" + (" it created" if own else "")
        case "link":
            return (f"link {_plural(props.get('from_kind'))} to "
                    f"{_plural(props.get('to_kind'))} ({props.get('link')})")
        case "unlink":
            return (f"unlink {_plural(props.get('from_kind'))} from "
                    f"{_plural(props.get('to_kind'))} ({props.get('link')})")
    return str(props.get("text", ""))
