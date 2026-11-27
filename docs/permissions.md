# The permissions graph

Every slip a copy knows is also written into that copy's graph, so anyone can see what a helper may change before it runs. It is a copy made from the signed slip files. The files decide: the gatekeeper's permission check reads only the signed slip files (`SlipBook`), never this layer. Only the gatekeeper writes the layer; no helper action and no slip line can touch it, and editing it by hand changes no decision (the next remake overwrites it).

## What is in it
All of these are system kinds and links (`schema.SYSTEM_KINDS`, `SYSTEM_LINKS`), outside `KINDS` and `LINKS`.

- `Helper` (name), `Slip` (helper, version, blocked), `SlipLine` (text, verb, kind, fields, own, link, from_kind, to_kind): the same kinds and ids as the refusal items (`docs/refusals.md`).
- `Kind` (name): one per kind of item (`Decision`, `Rule`, `Task`, `Note`, `CodeArea`). `Field` (kind, name): one per field of a kind.
- `ALLOWS` Slip to SlipLine; `CURRENT_SLIP` Helper to Slip; `COVERS` SlipLine to Kind (add, edit and remove lines); `FROM` and `TO` SlipLine to Kind (link and unlink lines); `FIELD` SlipLine to Field; `HAS_FIELD` Kind to Field. `HAS_SLIP` and `LACKS` work as before.

## Ids
- Kind `kind-<lowercase name>`, for example `kind-codearea`.
- Field `field-<lowercase kind>-<field>`, for example `field-task-status`.
- Helper, Slip and SlipLine ids are unchanged. All go through the same id-fitting rule (`docs/refusals.md`), and a helper may not add an item whose id starts `kind-` or `field-`.

## Current and history
Every valid slip version a copy has seen is in the graph. The Slip that the copy decides by (the newest valid version, `SlipBook.current`) has a `CURRENT_SLIP` link from its Helper. Older versions keep their Slip and their `ALLOWS` lines as history and have no `CURRENT_SLIP`. The two queries use only the current slip.

## Blocked slips
If two different signed slips claim the same version, that version is one Slip with `blocked` true, no `ALLOWS` lines and no `CURRENT_SLIP`: the helper is refused everything until a higher version arrives, and the graph says so (`what_may_change` answers that the helper has no current slip).

## The two queries
Each is one statement (`read_who_may_change` also returns the item `title`); they walk links to `Kind` and `Field` and never parse text. `permissions.read_what_may_change(conn, helper)` and `read_who_may_change(conn, item_id)` run them on any Relate connection (a read-only one too) and return plain dicts; `Store.what_may_change` and `Store.who_may_change` wrap them. `describe_line` turns a line into plain English (`edit status on tasks it created`).

`permissions.WHAT_MAY_CHANGE` (`$helper`):
```
MATCH (h:Helper {name: $helper}) OPTIONAL MATCH (h)-[:CURRENT_SLIP]->(s:Slip) OPTIONAL MATCH (s)-[:ALLOWS]->(l:SlipLine) OPTIONAL MATCH (l)-[:COVERS]->(k:Kind) OPTIONAL MATCH (l)-[:FROM]->(fk:Kind) OPTIONAL MATCH (l)-[:TO]->(tk:Kind) OPTIONAL MATCH (l)-[:FIELD]->(f:Field) RETURN s.version AS slip_version, l.text AS text, l.verb AS verb, k.name AS kind, collect(DISTINCT f.name) AS fields, l.own AS own, l.link AS link, fk.name AS from_kind, tk.name AS to_kind
```

`permissions.WHO_MAY_CHANGE` (`$id`):
```
MATCH (i {id: $id}) OPTIONAL MATCH (k:Kind {name: labels(i)[0]}) OPTIONAL MATCH (h:Helper)-[:CURRENT_SLIP]->(s:Slip)-[:ALLOWS]->(l:SlipLine) WHERE (l.verb IN ['edit', 'remove'] AND (l)-[:COVERS]->(k) AND (NOT l.own OR i.created_by = h.name)) OR (l.verb IN ['link', 'unlink'] AND ((l)-[:FROM]->(k) OR (l)-[:TO]->(k))) OPTIONAL MATCH (l)-[:FIELD]->(f:Field) RETURN labels(i)[0] AS item_kind, i.title AS item_title, i.created_by AS created_by, h.name AS helper, s.version AS slip_version, l.verb AS verb, collect(DISTINCT f.name) AS fields, l.own AS own, l.text AS text
```
An `edit` or `remove` line counts if it covers the item's kind and, when it is an `own` line, the item's `created_by` is that helper. A `link` or `unlink` line counts if its from or to kind is the item's kind. `add` lines never count. An unknown id, or the id of a system item, gives an empty answer with a `note`.

## Making the layer
`permissions.project_permissions(conn, views)` remakes it from `slips.slip_views(book)` in one transaction (rolled back on any error): it deletes every projected link and every Kind and Field, creates the Kinds and Fields, MERGEs each view's Helper, Slip and lines, then links every SlipLine in the graph, including those only a refusal made, to its Kind and Field items. Helper, Slip and SlipLine items are never deleted, because refusals point at them. The same views in any order give the same graph. A refusal written later sets the same fields and links, so the order of refusal and projection does not matter. 
## When the layer is remade
- Every start: after the log is replayed into the temporary check store, the layer is projected into that store and then into the real store, before the two snapshots are compared (`docs/gatekeeper.md`, start order). A fresh copy gets the layer at its first start.
- `Gatekeeper.reload_slips()`: reloads the slip files, then projects into the real store on the writer thread.
- `Gatekeeper.rebuild`: projects into the new graph after the replay.

The layer is not in the change log, so the replay copy gets the same projection; that is how the startup check passes with it.

## What a hand edit does
Nothing to any decision: those read only the `SlipBook`. At the next start the layer is remade from the files, so a hand edit to a projection-owned link (`ALLOWS`, `CURRENT_SLIP`, `COVERS`, `FROM`, `TO`, `FIELD`, `HAS_FIELD`) or to a `Kind` or `Field` item is undone. An extra `Helper`, `Slip` or `SlipLine` item, or any other difference from the log, is not remade: the projection never deletes those, so the start stops and says to rebuild.

## The two commands
Both open the copy's graph read-only and close it after, like `why`; `--show-query` prints the Cypher first. A bad copy folder, or an item that does not exist or is not one helpers can change, is one plain line on stderr and exit 1.
- `may DIR HELPER`: `cloud-helper (slip version 1) may:` then one plain-English line each (`add` lines first, then `edit`, `remove`, `link`, `unlink`; the graph does not keep the slip's own line order). A helper with no current slip (unknown, or blocked) gets one plain line and exit 0.
- `who-may DIR ITEM_ID`: names the item (id, kind, title if it has one), then each helper with its slip version and what it may do (edit and remove lines first, then link and unlink), then either `Helpers that may remove it: ...` or `No helper may remove it.`
