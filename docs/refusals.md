# Refusals as items in the graph

A record refused on arrival becomes items in the receiving copy's graph, so "why was this refused?" is one query. Only the gatekeeper writes them; no helper action and no slip line can touch them.

## System kinds and links

These live in `schema.SYSTEM_KINDS` and `schema.SYSTEM_LINKS`, outside `KINDS` and `LINKS`.

- `Helper` (name), `Slip` (helper, version), `SlipLine` (text), `Refusal` (headline, reason, step, origin_copy, origin_seq, slip_version, action, target_id, at).
- `HAS_SLIP` Helper to Slip, `LACKS` Slip to SlipLine, `BY` Refusal to Helper, `UNDER` Refusal to Slip, `NEEDED` Refusal to SlipLine, `TOUCHED` Refusal to any helper kind of item.
- `step` is `slip` or `invalid`. A record whose signature or copy binding fails is never refused into the graph: it is `stopped` on arrival (`docs/sync.md`), so every Refusal item comes from a record with a valid signature. `action` is the refused action as canonical JSON text. `slip_version` is left off when no slip applied.

Any action whose item is of a system kind is invalid ("system items are written only by the gatekeeper").

## Ids

Ids are fixed, so the same refusal on two copies is the same item, and Helper, Slip and SlipLine items are shared (MERGE) between refusals.

- Helper `helper-<name>`
- Slip `slip-<helper>-v<version>`
- SlipLine `slipline-<helper>-v<version>-<first 12 hex of sha256 of the line text>`
- Refusal `refusal-<origin copy>-<origin seq>` (`store.refusal_id_for`)

An id is used as written only if it is a valid item id (64 characters, lowercase letters, digits, hyphens) and the part after the prefix is at most `64 - len(prefix) - 18` characters. Anything else is shortened to exactly 64 characters: what fits of the name (padded with hyphens), a hyphen, then 16 hex characters of the sha256 of the full text. So a plain id is always shorter than a shortened one, and two different names never give the same id (a 57-character name cannot equal the shortened form of a 60-character one). Ids share one namespace with helper items; writing a refusal whose id is already used by another kind of item raises and writes nothing.

## The query

`store.WHY_REFUSED`, run by `Store.why_refused(refusal_id)` with `$id`:

```
MATCH (r:Refusal {id: $id})-[:BY]->(h:Helper) OPTIONAL MATCH (r)-[:UNDER]->(s:Slip) OPTIONAL MATCH (r)-[:NEEDED]->(l:SlipLine) OPTIONAL MATCH (r)-[:TOUCHED]->(t) RETURN r.headline AS headline, r.reason AS reason, r.step AS step, h.name AS helper, s.version AS slip_version, collect(DISTINCT l.text) AS missing_lines, t.id AS touched_id, CASE WHEN t IS NULL THEN null ELSE labels(t)[0] END AS touched_kind
```

`why_refused` sorts `missing_lines` and returns `None` for an unknown id.

## Writing one

`Store.apply_refusal(RefusalItem)` does everything in one transaction (rolled back on any error): MERGE the Helper, the Slip and `HAS_SLIP`, each missing SlipLine and `LACKS`; CREATE the Refusal; link `BY`, `UNDER`, `NEEDED`, and `TOUCHED` if `target_id` names an existing helper-kind item. A duplicate Refusal id raises `DuplicateRefusal`. Every value is a parameter.

## History links never block a removal

A Refusal's `TOUCHED` link to an item is history. If it counted as an attached link, removing the item would need a slip line to unlink it, and no slip can grant unlinking a system link, so the item could never be removed. So `Store.facts_for` leaves out of `attached_links` every link whose type is a system link or whose other end is a system kind. When the item is removed, `DETACH DELETE` drops the `TOUCHED` link, and the Refusal keeps the item's id in its `target_id` field.
