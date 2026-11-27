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

## When the gatekeeper makes a clash

On arrival (`docs/sync.md`, step 6), an incoming `edit_field` that comes back stale (its `last_seen` no longer matches this copy's value) is one of three things:
- This copy holds the same value as the incoming edit: not a clash. A `stale` entry is logged and the graph is unchanged.
- No record on this copy is known to have set that field: a `stale` entry, as before.
- Otherwise both copies changed the field while apart. The gatekeeper finds the LOCAL record that last set that field of that item on this copy (the latest applied entry, own, received or a settlement, whose action was an `edit_field` on it, an `add_item` that included it, or a `settle_clash` on it; the gatekeeper keeps this as it logs and rebuilds it from the log at start). It builds the Clash from the incoming record's side and the local side (this copy's current value), writes it with `apply_clash`, appends a `clash` entry (fsynced) and returns the arrival outcome `clash` with the clash id (`ArrivalOutcome.clash_id`; the `sync` command counts them). This copy keeps its own value until the clash is settled. A duplicate clash or any other write error is `stopped`: nothing is logged.

Both copies end with the same Clash, ClashValues and links once both have swapped records (the cloud sees the laptop's record clash with its own, and the laptop sees the cloud's).

Edit meeting removal is not a clash and behaves as before: an incoming edit to an item this copy removed is refused as invalid (the item is gone, so the check against this copy's facts fails; a Refusal item records it), and an incoming removal of an item this copy edited is applied.

## Settling

A person runs `python -m gatekeeper settle DIR CLASH_ID --pick COPY [--key PATH]` (the key defaults as `owner-init`; `clashes DIR` lists the waiting clashes and `clash DIR CLASH_ID` explains one). The command opens the copy, calls `Gatekeeper.settle(clash_id, winner_copy, owner_private_key)` and prints the outcome as JSON. That method (a plain method on the writer thread, so a viewer page can call it from Python later):
- refuses a key whose id is not the id of this copy's `owner.pub` (`not the owner's key`);
- finds the Clash and requires it to exist and be waiting, and `winner_copy` to be the copy of one of its two values (otherwise `invalid`);
- applies `apply_settlement` with this record's own copy and next own seq, then signs a record from `owner` with the owner key and appends it as an `own` entry (fsynced). The item's field now holds the picked value on this copy.

Nothing a helper can reach calls it: `serve`, `tampered-serve` and `submit` never settle (a `settle_clash` request is invalid, and the name `owner` as the helper is invalid), and a slip naming `owner` is rejected.

## What the other copy checks

The settlement travels in the settling copy's shared file like any own record. On arrival the receiving copy does steps 1 and 2 as for any record, then, for a settlement (`records.is_settlement`):
- step 3: the signature must verify with this copy's own `owner.pub` (not a slip key, no slip-copy binding; the record's `copy` must still match the file it was read from). A helper's signature, or any other key, is `stopped`: nothing logged, the position does not move.
- steps 4 to 6: `apply_settlement` with the owner key id, the record's copy, seq and `at`. A settlement for an unknown or already settled clash, for another item or field than the clash, or naming a value or winner the clash did not offer, is refused as invalid (a Refusal item whose helper is `owner`). The settlement never goes through the slip check or `actions.from_dict`.
- applied: a `received` entry.

Replay (the startup check and `rebuild`) applies `clash` entries with `apply_clash` and settlement records with `apply_settlement`, with the arguments they had at the time, so both reproduce clashes and settlements exactly. Every `owner` record in the log is verified with the owner public key at start.

After the settlement has travelled both graphs are equal (`python -m gatekeeper compare DIR1 DIR2` says so) and the clash reads as settled, with the winning value and the owner key id that settled it.

## Known limit

If two copies each settle the same clash while apart (possibly with different picks), each refuses the other's settlement as already settled and the graphs stay different. A clash is meant to be settled on one copy, then swapped.
