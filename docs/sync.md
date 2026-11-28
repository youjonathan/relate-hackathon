# Syncing copies

Copies swap their changes through a shared folder. Nothing a sender writes is trusted: the receiving copy checks every record itself.

## The shared folder
Each copy writes one file there, `<copy name>.jsonl`, and reads the others. Only files whose name (before `.jsonl`) is a valid copy name, other than this copy's own, are read; anything else is ignored. Only regular files are read: the file is opened without blocking and its type checked on the open file, so a named pipe (or a link to a pipe or a device) in the shared folder cannot hang a sync. Such a file is skipped with a plain warning (`warning: NAME in the shared folder is not a regular file; skipped`, on stderr from the `sync` command).

## Export
`sync.export_records(gatekeeper, shared_dir)` writes this copy's own records, one canonical JSON line each, in seq order, to a temporary file and then swaps it in (`os.replace`), so a reader never sees half a file. Received records are never written, so a record can never travel back to the copy it came from (no echoes). It reads the list on the gatekeeper's writer thread. It returns how many records it wrote.

## Pull
`sync.pull(gatekeeper, shared_dir)` reads the other files in name order and hands each line, in order, to `Gatekeeper.receive`. A line that is not JSON, or is over 1 MB, counts as `stopped`. A line whose `copy` is not the file's name is `stopped` too (nothing logged, position unchanged): a copy writes only its own file, so the line is a forgery, or the file was edited. A file stops at its first `stopped` or `waiting`; the next file is still read. When a round took something in and some record is still waiting, the pull goes round all the files again, and keeps going until a round brings nothing new, so records that arrive in any order are taken in as soon as what they need is there. A record is told once in the returned list (a `skipped` one too); a `stopped` or `waiting` one is told only for the last round. `sync.sync` is export, then pull. If this copy's own file name in the shared folder is taken by something that is not a regular file (a folder, say; any copy can put one there), the export is skipped with a plain warning naming the real file (`warning: laptop.jsonl in the shared folder is not a regular file; this copy's records were not shared`); any other export error is warned about the same way, naming the real file (never the temporary one). No temporary file is left behind, and the pull still runs and returns its arrivals. Slips installed while the gatekeeper runs need `reload_slips()` first; the newest slip the copy knows is the one used.

## Read positions
A copy's read position for another copy is the highest record seq it has handled from it (received, refused, stale, clash, clash update or superseded), worked out from the log, so it survives restarts. Every record this copy writes carries the positions it held at that moment as its signed `seen` field (`docs/clashes.md`): that is what the receiver uses to tell a clash from an ordinary later edit. Only a record with a valid signature, made by a helper bound to that copy, is ever logged, so only such a record can move a position: nobody can use up another copy's record numbers with forged lines. A record at or below the position is `skipped`; one more than position plus one is `stopped` ("record N from <copy> is missing"); nothing after a gap is logged.

## The waiting rule
A record from another copy waits until this copy has read everything its writer had read: every position its signed `seen` names, for every copy other than this one (the copy's own records are always here). The check comes after the signature and the helper's copy have been checked (an unsigned or forged line is `stopped` as before, never `waiting`) and before anything else about the record is looked at. A waiting record is not logged and the read position does not move; it is read again at the next pull, and the records after it from the same copy wait behind it (the pull does not read on in that file). It is never refused for waiting. Because a record's `seen` includes what the writers it had read had themselves read, a record waits for everything that came before it, however many copies lie between.

So a change of mind that replaces a version this copy has not read yet, or an edit, a link or a settlement that builds on a record from a third copy, waits and is taken in once that record has come (`docs/changes.md`). Nothing a copy can send makes another copy refuse a record it only has to wait for. A record whose `seen` names a record of this copy's own beyond the last one this copy wrote ("record N from COPY reads what was never written") is `stopped`: it can never be satisfied, so it is not left to hold back the records that follow it. Like any stop it is not logged and the read position stays put. A record whose `seen` names a record of a third copy that never comes (a writer that signed a `seen` of a record number that copy never wrote) waits for good and shows as waiting; it holds back only the records of its own sender, and a record from another copy that has not read it does not depend on it.

### How waiting shows
- `ArrivalOutcome` has outcome `waiting`, `origin_copy` and `origin_seq` (the record), and `waiting_for`: `(copy, record number)` pairs, each a record this copy has not read (`to_dict` gives them as `{copy: number}`).
- `sync` prints one JSON line for each waiting record and ends its stderr summary with `, waiting N` when N is more than 0.
- `up` shows them in `state.json` under `waiting`: `[{"copy", "seq", "waits_for": {copy: number}}]`, as the last sync left them (`docs/always-on.md`), and counts them in `last_sync.brought`.

## Arrival steps, in order
1. Read the record's shape. Unreadable: `stopped`.
2. Own copy or already handled: `skipped`. A gap: `stopped`.
3. Signature and identity: the newest slip this copy knows for the record's helper must exist, carry a key, and the record must verify with it; and the slip's `copy` line must name the record's `copy` (the owner-signed slip binds each helper to one copy). A settlement (helper `owner`) must instead verify with this copy's owner public key; there is no slip and no binding (its `copy` must still match its file). Otherwise `stopped`: nothing is logged, nothing enters the graph, the read position does not move, and reading that sender stops until the bad line is gone. The outcome says why (headline `bad signature on record N from COPY`, or `forged record N from COPY` for a helper that is bound to another copy); the `sync` command prints it.
3b. Waiting: if the record's `seen` names a record of a third copy that this copy has not read, the outcome is `waiting` (above). Nothing is logged and the position does not move.
4. The action must be valid, and valid against this copy's own store (facts from this copy). Otherwise refused, step `invalid`. On an add-only copy this is where an `edit_field`, `remove_item` or `remove_link` is refused ("team records are only ever added"), as is an `add_item` whose id is not `<lowercase kind>-<the record's copy>-` and then letters and digits only (so the other copy cannot use this one's names, nor a name no copy owns), an `add_item` for a `named_by` kind, and any record that sets `at` itself. An `add_if_absent` is checked the same way as any action: the kind must be named, and the id is worked out here from the named field.
4b. A `change_of_mind` takes its own steps in place of 4 and 5 and then goes to 7 (`docs/changes.md`): the shape and the copy's kinds; the signer's newest slip must hold a passkey (otherwise refused, step `slip`, "a helper cannot sign a change of mind"); the statement must name the signer and the record's copy; the credential must be the slip's; the passkey's assertion must verify over the exact statement text ("the passkey signature does not match this change"); the statement must fit this copy's graph (step `invalid`). Applied in one transaction: `received`.
5. The slip check, with the same newest slip. Otherwise refused, step `slip`, with the slip's headline, reason, missing lines and version.
6. For an `edit_field`, the ledger compares what the sender had seen (`seen`) with this copy's writes of that field (every record in the log that wrote it, whatever became of it) (`docs/clashes.md`): the edit is normal, a same value (`stale`), a field with a waiting clash between two other copies (`stale`), a newer value for a side of a waiting clash (`clash_update`), overtaken by the owner's settlement (`superseded`), or a new clash (`clash`).
7. Apply a normal edit or any other action, with the record's own `at` and copy (an add-only copy sets an item's `at` from the record, so every copy holds the same time). Applied: `received`. An `add_if_absent` whose item is already here is applied and changes nothing; so two copies that each added the same file end with one item whichever record arrives first. Not applicable any more (an edit whose last-seen value changed although its sender had seen every write here): `stale`. Invalid: refused, step `invalid`. A settlement skips steps 4, 5 and 6: the store re-checks it against its own Clash (`apply_settlement`), and a settlement that does not fit is refused, step `invalid`, with the Refusal's helper `owner`.

## What is logged and what changes in the graph
- `received`: a `received` entry; the change is applied.
- `refused`: a `refused` entry (with the verdict) and a Refusal item in the graph (`docs/refusals.md`; ask it with `why_refused`). The change is not applied. The Refusal item is written first, then the entry; if either fails the outcome is `stopped` and nothing is logged.
- `stale`: a `stale` entry with the current value; the graph is unchanged.
- `clash`: a `clash` entry (the record, the clash id and the base) and a Clash item with two ClashValues in the graph (`docs/clashes.md`); this copy keeps its own value until the owner settles.
- `clash_update`: a `clash_update` entry (the record and the clash id); the ClashValue of the record's copy moves to it. The item's field is unchanged.
- `superseded`: a `superseded` entry (the record and the clash id); the graph is unchanged.
- `skipped`, `stopped` and `waiting`: nothing is logged.

## The index on item names
Every item is found by its id: an arriving record asks for the kind of each item it names. Relate 1.3.0 uses an index only when the query names the label, so a question with no label (`MATCH (n {id: $id})`) looks at every item. The graph therefore holds one index on `id` for each kind (the copy's kinds, then the gatekeeper's own), named `item_id_<Kind>`, and the lookup asks each kind in turn in one `UNION ALL` statement. `Store.open` makes them if they are missing (`CREATE INDEX ... IF NOT EXISTS`), so they exist after every start and after `rebuild` (which opens the new graph the same way), and are filled from the items already there. `Store.index_names()` lists them. No item gets a new label, so a graph's items and snapshot are the same as without the index.

Measured on one laptop, Relate 1.3.0, the team's kinds, one lookup of an item by its id, items spread over the eight kinds (the average of 200 lookups; `tests/test_three_copies.py` also checks the indexed lookup is at least three times faster at 10,000 items):

| items in the graph | before (every item looked at) | with the index |
|---|---|---|
| 10,000 | 8.3 ms | 0.34 ms |
| 40,000 | 29.6 ms | 0.45 ms |

## The newest-slip rule
Checks use the newest slip this copy knows, not the one the sender had. If a newer slip takes a right away, records that used it arrive as refused.

## The tampered gatekeeper (demo only)
`tampered.TamperedGatekeeper` skips the slip check on local writes (and, for a change of mind, the person and passkey checks) but still validates, applies and signs. It exists only to show that another copy refuses such a record on arrival; nothing else imports it.

## A hand-edited record
Any change to a record's text breaks its signature. The receiver stops at it (step 3): nothing is logged and the edited value is never applied. When the sender exports again, the bad file is overwritten and the genuine record is received. A hand-edited record in a copy's own log stops that copy opening (every entry's signature and copy binding are checked on open).

## Commands
- `python -m gatekeeper sync DIR --shared SHARED`: opens the copy, runs `sync.sync`, prints one JSON line on stdout for every arrival that was not `skipped`, and a summary on stderr (exported; received, refused, stale, clashes, stopped, clash updates, superseded, and waiting when some record is), and a plain warning for each file in the shared folder that is not a regular file, and for an export that was skipped or failed. Exit 0 even when records are refused, or when this copy's own export was skipped but the pull ran; exit 1 if the copy is in use by a running `serve`.
- `python -m gatekeeper labels DIR VERSION`: read-only; when each piece of work was built against a signed version, from the copy's change log (`docs/labels.md`).
- `python -m gatekeeper tampered-serve DIR --helper NAME`: `serve` with `TamperedGatekeeper` (demo only), after a loud banner on stderr.
- `python -m gatekeeper why DIR [REFUSAL_ID] [--show-query]`: runs `WHY_REFUSED` on a read-only connection and prints a plain answer; with no id, lists the Refusal items.
- `python -m gatekeeper demo-setup ROOT [--key PATH]`: makes the laptop and cloud copies and the shared folder (each copy holds only its own helper's key), installs both signed demo slips (each with the helper's `key` and `copy` lines) in both, and seeds the data through sync. `bash demo/two-copies.sh` runs the whole story.
- `python -m gatekeeper up DIR --shared SHARED --helper NAME [--every SECONDS]`: runs `sync.sync` on a timer (every 5 seconds unless told otherwise) and straight after an accepted person's change, on the one gatekeeper it keeps open (`docs/always-on.md`). A copy held by a running `up` makes the `sync` command exit 1 as it does for `serve`; ask `up` to sync through its socket (`sync` operation) instead.
