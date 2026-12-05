# Clashes

A clash is two copies changing the same field of the same item while they were apart, each without having heard of the other's change. Each copy keeps its own value; the clash is its own item in the graph, holding both values, until the owner settles it with one command. Once both copies have swapped records they show the same clash, and once the settlement has travelled their graphs are equal.

A clash is not:
- the same value on both sides (nothing to settle; the incoming edit is logged `stale`);
- edits to different fields of one item (those never clash);
- an edit made after the writer had read the other copy's change (it saw it, so it is an ordinary edit);
- a refusal. A refused record is a `Refusal` (`docs/refusals.md`); a stale one is only logged.

No helper can settle a clash. The kinds and links are system ones: no slip line can name them and every helper action on them is invalid.

## What "since it last heard from the sender" means: `seen`

Every record, helper writes and owner settlements alike, carries a signed field `seen`: `{<other copy name>: <highest seq of that copy this copy had read when it wrote the record>}`. It is the copy's read positions (`docs/sync.md`) at write time, never holding the copy's own name; an empty map is allowed. The signature covers it, so nobody can change it in a shared record (the receiver stops at a bad signature).

Record R **saw** record X if `X.copy == R.copy` and `X.seq < R.seq`, or `R.seen[X.copy] >= X.seq` (`records.saw`). This is the whole meaning of "R heard of X": a clash is an incoming edit whose sender had not seen one of this copy's writes of the field. A write is any record in the log that wrote the field, whatever became of it (below).

## Items and links

Kinds (`schema.SYSTEM_KINDS`):
- `Clash`: `item_id`, `field`, `status` (`waiting` or `settled`). A clash closed because its item was removed is `settled` with a `note` and no winner. Once settled by the owner also `settled_value`, `winner_copy`, `winner_seq`, `settled_by` (the owner key id), `settle_copy`, `settle_seq` (the settlement record), `settled_at`.
- `ClashValue`: `value`, `copy`, `seq`, `helper`: one per side, the latest record that side's copy wrote for the field.

Links (`schema.SYSTEM_LINKS`):
- `ON`: Clash to the item, if it exists and is a helper kind. History only: `facts_for` skips it, so a clash never blocks removing its item.
- `OFFERS`: Clash to each of its two ClashValues.
- `WRITTEN_BY`: ClashValue to the Helper that wrote its record.
- `WON`: Clash to the winning ClashValue, once settled.

The permission projection (`docs/permissions.md`) never touches these.

## Ids

- Clash: `clash-<first 16 hex of sha256 of the canonical JSON of [item_id, field, base]>` (`store.clash_id_for`), where the base is a **vector**: a list of `[copy, seq]` pairs sorted by copy name, for each copy the newest write of the field that both sides had seen (below). Both copies work out the same vector, so the same id.
- ClashValue: `clashvalue-<clash id>-<copy>` through the id-fitting rule in `docs/refusals.md` (`store.clash_value_id_for`). It is named by the clash and the side's copy, so it stays the same when the side moves to a newer record.
- Both prefixes are reserved (`actions.SYSTEM_ID_PREFIXES`).

A Clash holds no arrival time: everything in it comes from the records, so the two copies' items are identical. The time a record arrived is in the receiving copy's own log, not in the graph.

## The ledger: writes and changes

`ledger.py` keeps, in plain Python, what the log says. For each (item, field) it keeps two different things.

- The copy's **writes** of the field, in log order: every record in the log whose action wrote that field (an `add_item` that held it, an `edit_field` on it, or a settlement on it), whatever became of it: applied (own or received), logged `stale` (the same value, or not fitting), made or moved a clash side, or overtaken (`superseded`). A refused record is not a write. The two copies list the same records once they have swapped, though possibly in a different order.
- The value the graph holds (the field's **change**): it moves only when a record is applied or a settlement sets the field. A same-value record, a clash side or an overtaken edit is a write but not a change.

The concurrency test looks at writes, not changes. R is concurrent with every write on this copy's list that R did not see (`records.saw`), **except** a write that a settlement R saw has overruled; L is the latest of the writes left. (Looking only at the very last write is not enough: a same-value write of R's own copy can sit after the write R missed, and the copies would then disagree about whether R clashed.) A clash's base comes from where the chains part (below). The gatekeeper feeds the ledger as it logs; the startup check and `rebuild` feed it the same way from the log, so replay makes exactly the decision the arrival made.

## When a record arrives: the decision

For an incoming helper `edit_field` R, after the signature, validation and slip checks (`docs/sync.md`) pass, `Ledger.decide` gives one of, in this order:

1. **A waiting clash is never bypassed.** If a waiting clash exists on (item, field) on this copy, R is never applied directly, whatever R's `seen` says (a false `seen` gets nothing past the freeze). If R's copy is one of the clash's two sides, R moves that side (**update**, next). From any other copy, R is logged `stale` with the current value and nothing changes (**frozen**; known limit 3).
2. **Update.** R becomes its copy's side (value, seq and helper of R): a `clash_update` entry (record, clash id) is logged and the ClashValue moves. The item's own field does not change. This is a sender that wrote again before it knew of the clash. If the newer value equals the other side's value, the two sides agree and there is nothing left to settle: the Clash and its two ClashValues are deleted (the same edit arriving at the other copy is a `same`, which never made a clash, so the copies still agree), and the field is free to edit again.
3. **Normal**, if R saw every write on this copy's list. R is applied as any record. If the store still says stale (its last-seen value no longer fits), a `stale` entry is logged.
4. **Superseded**, if one of the writes R did not see is an owner settlement. R is overtaken by the owner's decision: a `superseded` entry (the record and the settled clash id) is logged and the graph does not change.
5. **Same**, if R's value equals the value the graph holds. Not a clash: a `stale` entry, the graph unchanged. The record is still a write of the field.
6. **Clash** otherwise. This copy's side is the last write by another copy than R's whose value is the one the graph holds (if there is none, it is a `same`). The **base** is a vector made from the point where the two copies' chains of writes part. Two writes are concurrent if neither saw the other. Let X be R's copy and Y the copy of this copy's side. A chain parts at its first write that is concurrent with some write of the other copy: X's first such write is F_X (it may be an earlier write than R: a same-value write counts), Y's is F_Y. Only the writes made after the last settlement (or the adding of the item) that R saw take part (a write made by someone who had read that settlement; a write concurrent with it was overruled and is left out), so a later disagreement never gets the id of an earlier, settled one. The adding of the item counts as written before every field of it, even a field the add left out, so a re-added item's first clash never shares the id of an earlier clash. The base holds, for X and for Y, the highest seq among that copy's writes of the field before its F; a copy with none is left out. Both copies compute the same vector, because both lists hold every write of both chains and a later write cannot move the first concurrent one; the walk is the same whichever of a copy's several concurrent writes happened to arrive first. The clash id comes from `[item_id, field, base]`. Its two sides are R's copy (R's seq, helper and value) and this copy's side. The gatekeeper writes it with `Store.apply_clash` and logs a `clash` entry holding the record, the clash id and the base vector; nothing else is stored in the entry. The item keeps this copy's value until the owner settles.

Worked through the cases the reviewers found:
- (A) The cloud edits a field twice (C1, C2) while the laptop edits it once (L1). The laptop gets C1: clash; the chains part at C1 and L1, so the base is the seeds' writes; then C2: update, so its cloud side is C2. The cloud gets L1: its chain parts at C1 (L1 is concurrent with C1 and C2), the laptop's at L1: the same base. Same vector, same id, sides L1 and C2.
- (B) After the clash a local edit of the field is refused (the freeze, below). A remote edit the sender made before it heard of the clash is an update, so both copies' sides agree.
- (C) The owner settles on the laptop while the cloud, which has not heard yet, made one more edit. On the laptop that edit is superseded; on the cloud it sits in the clash (as the cloud's side) until the settlement arrives and overwrites it. Both copies end with the settlement's value.
- (S1) Both copies set `done` while apart, so each logs the other's record as `stale` (still a write). Then the laptop sets `doing` (it saw both `done` writes) and the cloud `blocked` (it saw both too). The chains part at the two `done` writes on both copies (each is concurrent with the other's), so both bases are the write before them, and the id is the same. Counting only changes, each copy took its own `done` as the last common write and made a different clash.
- (S3) A clash dissolves (its sides come to agree; the dissolving record is a write on both copies). A new round of edits, each written after reading everything, gets its base from the same writes on both copies: one clash.
- (S4) The laptop writes `done` then `doing`; the cloud writes `done`, reads only the laptop's first write, then writes `blocked`. The laptop first meets the cloud's `done` (against `doing`), the cloud meets the laptop's `doing` (against `blocked`): different arriving records, but the chains part at the same two writes, so one id.

Edit meeting removal is not a clash, with one caveat. An incoming edit to an item this copy removed is refused as invalid (the item is gone, so the check against this copy's facts fails; a Refusal item records it), and an incoming removal of an item this copy edited is applied. But the other copy may already have made a clash on that field (both copies edited it while apart) before the removal reached it; the removal then closes that clash there, so a closed Clash exists on that copy only, and the two graphs differ by it. This is a known difference, which is why the randomized test brings the copies in step before every removal or re-add.

### Why both copies agree: rounds

Think of each field as a series of rounds. A round starts when the item is added, when a settlement is made, and when the item is removed. Within a round only the writes made after the round began count: a write that was concurrent with the settlement that began the round was overruled by it (the copy that made the settlement logged it as `superseded`, the other copy had it sit in the clash and overwrote it), so an edit written by someone who had read the settlement does not clash with it, on either copy. A removal wipes every write of the item's fields from the ledger (the item's earlier writes never count again, for concurrency or for a base), and a re-add starts the fields afresh, so a new disagreement can never get the id of a closed one. Both copies reach the same rounds because the settlement, the removal and the add are records that travel, and each record says by `seen` what its writer had read.

## When an item is removed

Applying a removal of an item (own or received, and in replay) **closes** every waiting clash on it: the Clash is marked `settled` with no winner and a `note` (`closed: the item was removed`), and its `ON` link drops as it does for refusals. This is deterministic: the removal record travels, so both copies close the same clashes. A closed clash freezes nothing, and a settlement for it (a local `settle`, or a signed one that arrives) is refused as invalid (already settled). When the item is added again under the same id its fields start free: the old clash neither freezes them nor writes its old winning value into the new item. The removal wipes the earlier item's writes from the ledger, so they never count again.

## The freeze

While a waiting clash exists on (item, field) on this copy, a local helper edit of that field is refused with a plain headline (for example `task-13 status is waiting for a person`; 60 characters at most). The gatekeeper checks it after the slip check, so it holds for `tampered-serve` too. A local removal of the item is still allowed.

## Writing

- `Store.apply_clash(ClashItem)`: one transaction. Creates the Clash (`waiting`), merges each Helper, creates each ClashValue, links `OFFERS`, `WRITTEN_BY`, `ON`. The item's own field is not changed. An existing Clash id raises `DuplicateClash`, nothing written. The two sides must come from different copies and hold different values.
- `Store.apply_clash_update(clash_id, side)`: one transaction. The Clash must exist and be waiting; the side's ClashValue takes the new `(copy, seq, helper, value)` and its `WRITTEN_BY` link follows the helper.
- `Store.apply_settlement(action, settled_by_key_id, settle_copy, settle_seq, settled_at, helpers)`: see Settling.

## The settlement record

A settlement is a signed change record (`records.py`) like any other, so the other copy re-checks it on arrival:

- `helper` is the reserved name `owner` (`slips.OWNER`; a slip naming a helper `owner` is rejected). It is signed with the owner's key, the same key that signs slips; the receiving copy verifies it against the owner public key it already holds. It carries `seen` like every record.
- `action` is exactly `{"action": "settle_clash", "clash_id", "item_id", "field", "value", "winner_copy", "winner_seq", "loser_copy", "loser_seq", "loser_value", "base"}`: both sides of the clash as the settling copy saw them (the winner's value is `value`) and the clash's base vector (a sorted list of `[copy, seq]`), so a copy that has no such clash can check the id.
- `parse_record` accepts a `settle_clash` only from `owner`, and `owner` only for a `settle_clash` or an `upgrade_kinds` (`docs/kinds.md`, "Taking a newer kinds file"). `records.is_settlement(record)` tells them apart. No helper's signature can make a settlement, whatever its slip says.

## Settling

A person runs `python -m gatekeeper settle DIR CLASH_ID --pick COPY [--key PATH]` (the key defaults as `owner-init`; `clashes DIR` lists the waiting clashes and `clash DIR CLASH_ID` explains one). The command opens the copy, calls `Gatekeeper.settle(clash_id, winner_copy, owner_private_key)` and prints the outcome as JSON. That method (a plain method on the writer thread, so a viewer page can call it from Python later):
- refuses a key whose id is not the id of this copy's `owner.pub` (`not the owner's key`);
- finds the Clash and requires it to exist and be waiting, and `winner_copy` to be the copy of one of its two sides (otherwise `invalid`);
- builds the action from this copy's clash (the winning side's copy, latest seq and value, and the other side the same way), applies it, then signs a record from `owner` with the owner key and appends it as an `own` entry (fsynced).

On every copy, local and on arrival, applying a settlement to a waiting clash does the same, and is deterministic:
- SET the item's field to the settlement's value, if the item exists (a direct set, not a compare-and-set). If the item was removed, nothing is set and the clash is still marked settled.
- SET both ClashValues to exactly the settlement's sides (copy, seq, value; the helper comes from the record this copy read, found through the ledger), so two copies that read different records meanwhile still hold identical ClashValues. A record the settlement names that this copy did not read, or that did not write the stated value, is refused as invalid.
- If this copy has no such clash (its own latest write for the field agreed with the sender's, so it made no clash, while the settling copy saw two different values), the settlement makes the clash and settles it in the same step, provided the clash id is the one the settlement's base vector gives and both records it names were read here and wrote the stated values; otherwise it is refused as invalid. This is what keeps the graphs equal when the two copies knew different intermediate values.
- Mark the Clash settled (winner, value, owner key id, the settlement's copy and seq, and its `at`) and link `WON`.
- A clash already settled by the same settlement record is left alone; by a different one, the settlement is refused as invalid (known limit 1).

Nothing a helper can reach calls it: `serve`, `tampered-serve` and `submit` never settle (a `settle_clash` request is invalid, and the name `owner` as the helper is invalid), and a slip naming `owner` is rejected.

## What the other copy checks

The settlement travels in the settling copy's shared file like any own record. On arrival the receiving copy does steps 1 and 2 as for any record, then, for a settlement (`records.is_settlement`):
- step 3: the signature must verify with this copy's own `owner.pub` (not a slip key, no slip-copy binding; the record's `copy` must still match the file it was read from). A helper's signature, or any other key, is `stopped`: nothing logged, the position does not move.
- then `apply_settlement` as above. A settlement for an unknown or already settled clash, for another item or field than the clash, or naming a side this copy cannot match, is refused as invalid (a Refusal item whose helper is `owner`). The settlement never goes through the slip check or `actions.from_dict`.
- applied: a `received` entry.

After the settlement has travelled both graphs are equal (`python -m gatekeeper compare DIR1 DIR2` says so) and the clash reads as settled, with the winning value and the owner key id that settled it.

## Replay is the check

The startup check and `rebuild` replay the log in order and recompute, for every `stale`, `clash`, `clash_update` and `superseded` entry, what the gatekeeper would have decided from the log up to that entry: the classification, the clash id, the base, the sides, the move. If an entry disagrees the copy refuses to start with a plain error naming the entry (`log entry N cannot be replayed: ...`), and `rebuild` refuses the same way. A `clash`, `clash_update` or `superseded` entry must hold a helper `edit_field` record (`parse_entry` refuses a settlement or any other action in one), and carries no unsigned values: the sides are recomputed, never read. An own record's `seen` must equal the copy's read positions at that point, and an own edit of a field must not fall inside a waiting clash on it. So a hand-edited `clash` entry (a changed base, an extra `local` value, a settlement inside) stops the copy; nothing in the log can make the owner sign a value nobody wrote.

## Known limits

1. If two copies each settle the same clash while apart (possibly with different picks), each refuses the other's settlement as already settled and the graphs stay different. A clash is meant to be settled on one copy, then swapped. The owner key lives on one machine, so this is expected to be rare.
2. If one copy removes an item while the other settles a waiting clash on it, both while apart, the copy that removed it refuses the settlement (the clash is already closed there) and keeps a Refusal item, while the other copy shows the clash settled with a winner; the graphs stay different. This is limit 1's case seen from another angle (one clash ended twice while apart). In the demo only the laptop helper may remove tasks and the owner key is on the laptop, so it needs the owner to settle on the other copy.
3. With three or more copies, a settlement that reaches a copy before the records it names (the copy has not read the clash's records yet) waits: it is not logged, the read position does not move, and it is taken in once those records have come (`docs/sync.md`, the waiting rule). A clash has exactly two sides; while one is waiting, a third copy's edit of that field is never applied and never moved into it: it is logged `stale` with no change to the graph (so that copy's edit is lost on this copy until it writes again after the settlement). Records are taken in by cause: a record waits until this copy has read everything its writer had read, so a copy that reads one sender's edit before the record it was built on from another sender holds the edit back until that record has come, and ends the same as the others. (A copy can no longer clash with its own earlier record: a record always saw its own copy's earlier records.)
