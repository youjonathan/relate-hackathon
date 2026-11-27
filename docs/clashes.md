# Clashes

A clash is two copies changing the same field of the same item while they were apart. Each copy keeps its own value; the clash is its own item in the graph, holding both values, until the owner settles it with one command.

A clash is not:
- the same value on both sides (nothing to settle; `apply_clash` refuses it);
- edits to different fields of one item (those never clash);
- a refusal. A refused record is a `Refusal` (`docs/refusals.md`); a stale one is only logged, and a clash is the stale case made into an item.

No helper can settle a clash. The kinds and links are system ones: no slip line can name them and every helper action on them is invalid.

## Items and links

Kinds (`schema.SYSTEM_KINDS`):
- `Clash`: `item_id`, `field`, `status` (`waiting` or `settled`). Once settled also `settled_value`, `winner_copy`, `winner_seq`, `settled_by` (the owner key id), `settle_copy`, `settle_seq` (the settlement record), `settled_at`.
- `ClashValue`: `value`, `copy`, `seq`, `helper`: the record on a copy that set the value.

Links (`schema.SYSTEM_LINKS`):
- `ON`: Clash to the item, if it exists and is a helper kind. History only: `facts_for` skips it, so a clash never blocks removing its item. A removed item leaves the Clash with its `item_id`.
- `OFFERS`: Clash to each of its two ClashValues.
- `WRITTEN_BY`: ClashValue to the Helper that set it.
- `WON`: Clash to the winning ClashValue, once settled.

The permission projection (`docs/permissions.md`) never touches these.

## Ids

- Clash: `clash-<first 16 hex of sha256 of the canonical JSON of the two (copy, seq) pairs, sorted>` (`store.clash_id_for`). Either order gives the same id.
- ClashValue: `clashvalue-<copy>-<seq>` through the id-fitting rule in `docs/refusals.md` (`store.clash_value_id_for`). A record that clashes twice (two different partners) is one ClashValue offered by both Clashes; `apply_clash` reuses it if identical and raises if the id holds something else.
- Both prefixes are reserved (`actions.SYSTEM_ID_PREFIXES`).

## Why a Clash holds no arrival time

Both copies must end with identical Clash items, and the two copies see the clash arrive at different times (one sees the other's record, the other sees this one's). Everything in a Clash comes from the two records themselves, so the same clash is the same item on both copies, and two copies that apply the same clash and the same settlement have identical snapshots. The time the clash arrived is in the receiving copy's own log (the `clash` log entry), not in the graph.

## Writing

- `Store.apply_clash(ClashItem)`: one transaction. Creates the Clash (`waiting`), merges each Helper, creates each ClashValue, links `OFFERS`, `WRITTEN_BY`, `ON`. The item's own field is not changed. An existing Clash id raises `DuplicateClash`, nothing written.
- `Store.apply_settlement(action, settled_by_key_id, settle_copy, settle_seq, settled_at)`: one transaction. The Clash must exist and be waiting; the item must exist; `item_id` and `field` must match the Clash; `(winner_copy, winner_seq)` must be one of the two ClashValues and its value must equal the action's `value` (a number 1 is not `true`). Then it sets the item's field directly (not a compare-and-set), marks the Clash settled and links `WON`. Anything wrong raises `ClashError`, nothing written.

## The settlement record

A settlement is a signed change record (`records.py`) like any other, so the other copy re-checks it on arrival:

- `helper` is the reserved name `owner` (`slips.OWNER`; a slip naming a helper `owner` is rejected). It is signed with the owner's key, the same key that signs slips; the receiving copy verifies it against the owner public key it already holds.
- `action` is exactly `{"action": "settle_clash", "clash_id", "item_id", "field", "value", "winner_copy", "winner_seq"}`.
- `parse_record` accepts a `settle_clash` only from `owner`, and `owner` only for a `settle_clash`. `records.is_settlement(record)` tells them apart. No helper's signature can make a settlement, whatever its slip says.
- The log entry for a clash arriving is kind `clash`: `{"n", "kind": "clash", "at", "record", "local"}`, where `local` is `{"copy", "seq", "helper", "value"}` for the record on this copy that last set the field.

## The query

`clashes.EXPLAIN_CLASH`, run by `Store.explain_clash(clash_id)` (or `clashes.read_explain_clash(conn, id)` on any Relate connection, read-only too), with `$id`. It returns the item (id, kind, title if any), the field, the status, each offered value with its copy, seq and helper (sorted by copy, seq), and, if settled, the winning value, winner copy and seq and who settled it (key id). `None` for an unknown id.

`Store.clashes(waiting_only=True)` / `clashes.read_clashes(conn, waiting_only)` lists clashes: id, item, field, status, the two values.

## TODO for the next builder

TODO: say when the gatekeeper creates a clash (on a stale arrival), how a person runs the settle command, and how the receiving copy replays a settlement record. Not written yet.
