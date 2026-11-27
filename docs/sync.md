# Syncing copies

Copies swap their changes through a shared folder. Nothing a sender writes is trusted: the receiving copy checks every record itself.

## The shared folder
Each copy writes one file there, `<copy name>.jsonl`, and reads the others. Only files whose name (before `.jsonl`) is a valid copy name, other than this copy's own, are read; anything else is ignored.

## Export
`sync.export_records(gatekeeper, shared_dir)` writes this copy's own records, one canonical JSON line each, in seq order, to a temporary file and then swaps it in (`os.replace`), so a reader never sees half a file. Received records are never written, so a record can never travel back to the copy it came from (no echoes). It reads the list on the gatekeeper's writer thread. It returns how many records it wrote.

## Pull
`sync.pull(gatekeeper, shared_dir)` reads the other files in name order and hands each line, in order, to `Gatekeeper.receive`. A line that is not JSON, or is over 1 MB, counts as `stopped`. A file stops at its first `stopped`; the next file is still read. `sync.sync` is export, then pull. Slips installed while the gatekeeper runs need `reload_slips()` first; the newest slip the copy knows is the one used.

## Read positions
A copy's read position for another copy is the highest record seq it has handled from it (received, refused or stale), worked out from the log, so it survives restarts. A record at or below the position is `skipped`; one more than position plus one is `stopped` ("record N from <copy> is missing"); nothing after a gap is logged.

## Arrival steps, in order
1. Read the record's shape. Unreadable: `stopped`.
2. Own copy or already handled: `skipped`. A gap: `stopped`.
3. Signature: the newest slip this copy knows for the record's helper must exist, carry a key, and the record must verify with it. Otherwise refused, step `signature`.
4. The action must be valid, and valid against this copy's own store (facts from this copy). Otherwise refused, step `invalid`.
5. The slip check, with the same newest slip. Otherwise refused, step `slip`, with the slip's headline, reason, missing lines and version.
6. Apply. Applied: `received`. Not applicable any more (an edit whose last-seen value changed): `stale`. Invalid: refused, step `invalid`.

## What is logged and what changes in the graph
- `received`: a `received` entry; the change is applied.
- `refused`: a `refused` entry (with the verdict) and a Refusal item in the graph (`docs/refusals.md`; ask it with `why_refused`). The change is not applied. The Refusal item is written first, then the entry; if either fails the outcome is `stopped` and nothing is logged.
- `stale`: a `stale` entry with the current value; the graph is unchanged.
- `skipped` and `stopped`: nothing is logged.

## The newest-slip rule
Checks use the newest slip this copy knows, not the one the sender had. If a newer slip takes a right away, records that used it arrive as refused.

## The tampered gatekeeper (demo only)
`tampered.TamperedGatekeeper` skips the slip check on local writes but still validates, applies and signs. It exists only to show that another copy refuses such a record on arrival; nothing else imports it.

## A hand-edited record
Any change to a record's text breaks its signature. The receiver refuses it at step 3 and keeps a Refusal item. A hand-edited record in a copy's own log stops that copy opening (its signature is checked on open).

## Commands
- `python -m gatekeeper sync DIR --shared SHARED`: opens the copy, runs `sync.sync`, prints one JSON line on stdout for every arrival that was not `skipped`, and a summary on stderr (exported; received, refused, stale, stopped). Exit 0 even when records are refused; exit 1 if the copy is in use by a running `serve`.
- `python -m gatekeeper tampered-serve DIR --helper NAME`: `serve` with `TamperedGatekeeper` (demo only), after a loud banner on stderr.
- `python -m gatekeeper why DIR [REFUSAL_ID] [--show-query]`: runs `WHY_REFUSED` on a read-only connection and prints a plain answer; with no id, lists the Refusal items.
- `python -m gatekeeper demo-setup ROOT [--key PATH]`: makes the laptop and cloud copies and the shared folder, installs both signed demo slips in both, and seeds the data through sync. `bash demo/two-copies.sh` runs the whole story.
