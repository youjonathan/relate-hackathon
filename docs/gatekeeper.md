# The gatekeeper

The one program that writes to a copy's graph. Helpers never write; they call `Gatekeeper.submit(helper, request)`. One writer thread owns the Relate store for its whole life (a Relate connection belongs to the thread that opened it) and handles requests strictly one at a time.

## Who is asking
The helper's name is an argument to `submit`, set by the channel the helper talks through, never read from the request. A request with a `helper` key is invalid. (A `created_by` field is invalid too: the gatekeeper sets it.)

## Steps per request, in order
1. `from_dict` and `validate`: invalid on failure. (For `add_item`, a missing `item_id` is filled with `new_item_id(kind)` first.)
2. `store.facts_for`.
3. `validate_with_facts`: invalid on failure.
4. `slipbook.check(helper, action, facts)`: refused, with the slip's headline, reason, missing lines and version.
5. `store.apply(action, helper, facts)`: stale (with the current value) or invalid, or applied.
6. Applied: append the change record and return accepted.

Nothing in a request can make `submit` raise; bad input becomes an `invalid` outcome. If a write was applied but the change log could not be written, the gatekeeper stops accepting requests (restart and rebuild).

## Copy folder
```
copy.toml       name = "<copy name>"
owner.pub       the owner's public key
graph/          the Relate store
slips/          <helper>.v<version>.<12 hex of sha256>.toml and .toml.sig, never overwritten
changes.jsonl   the change log
refusals.jsonl  every request that was not accepted
.gatekeeper.lock  the copy lock (see below); the file stays, the lock does not
```
A slip is verified and parsed before anything is written. Every received slip is kept, so two different signed slips at the same version clash again on every load until a higher version is installed. After installing a slip while running, call `reload_slips()`.

## Log formats
`changes.jsonl`, one line per accepted request, written after the store commit and fsynced:
`{"seq", "copy", "helper", "at", "action"}`. `seq` starts at 1 with no gaps and continues across restarts; `at` is UTC, e.g. `2026-11-26T17:00:00Z`; `action` is the `actions.to_dict` form. The reader is strict (no extra keys). `change_record(...)` and `parse_change_record(line)` are the one place a later `sig` field is added.

`refusals.jsonl`: if a refusal cannot be written the gatekeeper carries on and counts it in `Gatekeeper.refusal_log_failures`; `serve` prints a warning line on stderr. Each line is `{"at", "helper", "outcome", "headline", "reason", "missing", "slip_version", "request"}`. `request` is the request as received; if it is not JSON-safe it is `{"unreadable": true}`, and if its JSON is over 10,000 characters it is `{"truncated": true, "start": <first 2,000 characters>}`.

## The copy lock
A file `.gatekeeper.lock` in the copy folder, held with `fcntl.flock` (exclusive, non-blocking, retried with `lock_attempts`/`lock_wait`) for the whole life of a gatekeeper and for the whole of a `rebuild`. A gatekeeper or rebuild that cannot get it raises `GatekeeperError`: another gatekeeper or rebuild is using the copy. It is released on `close()` and when a start fails, even if closing the store raises (`close()` then raises `GatekeeperError` after releasing it; a failed start still raises its own error and never hangs). A failed start also removes a `graph/` folder it made itself. Because it is taken before anything is read, a second gatekeeper never reads the log while the first is still writing to it.

## Start order
1. Take the copy lock.
2. Note whether `graph/` existed (opening the store creates the folder).
3. Open the store (the "storage locked" retry below).
4. Read the log.
5. Check, then ready (next `seq` is the log's length plus one).

## The log is the truth
On open, the gatekeeper replays `changes.jsonl` into a temporary store and compares its snapshot with the real graph. If they differ (something wrote to `graph/` behind its back, a write was not logged, a value the replayed log can never hold such as a date, or `graph/` is missing while the log has entries), or any log line is malformed (including a last line that was not finished) or out of sequence, it refuses to start and says to rebuild.

The snapshot (`Store.snapshot()`) holds every node (one with no `id` is kept and marked `"no_id": true`), all its labels sorted, every property, and every link with its properties (a link with properties has them as a fourth element). Two snapshots are equal only if their canonical JSON (`json.dumps(..., sort_keys=True)`) is equal, so `true` and `1` differ (`same_snapshot`).

`Gatekeeper.rebuild(copy_dir)`, with no gatekeeper running: takes the copy lock, builds a new graph from the log, moves the old `graph/` to `graph.before-rebuild-<UTC timestamp>/` (never deleted) and puts the new one in place. It returns the set-aside folder (None if there was no `graph/`). A replay of the copy's own log does not re-check slips: each entry was checked when it was accepted.

## Lock retry
Relate allows one writing connection per store. Opening retries while Relate says "storage locked" (matched by its text, since Relate marks the error not retryable), waiting `lock_wait` seconds, up to `lock_attempts` times, then raises `GatekeeperError` saying another program holds the store. Any other open error is raised at once.

## Commands
`python -m gatekeeper <command>` (run with `PYTHONPATH=src`). Exit 0 on success, 1 on a handled error (one plain line on stderr, never a traceback for an expected error).
- `owner-init [--key PATH]`: new owner key pair; private key mode 0600 (default `~/.config/<product name>/owner.key`, folder mode 0700), public key beside it as `owner.pub`. Refuses to overwrite. Prints paths and key id only.
- `copy-init DIR --name NAME --owner-pub PATH`: `init_copy`.
- `slip-sign FILE... [--key PATH]`: writes `FILE.sig` for each slip.
- `slip-install DIR FILE...`: each FILE needs `FILE.sig`; prints where each was stored; non-zero exit if any failed.
- `serve DIR --helper NAME`: JSON lines (a warning goes to stderr if a refusal could not be recorded). Each non-blank stdin line is one request; each gets exactly one stdout line, `Outcome.to_dict()` as JSON, flushed. The helper comes only from `--helper`. A line that is not JSON or not an object gives an `invalid` line and the loop goes on. End of input closes the gatekeeper and exits 0. Status goes to stderr only.
- `rebuild DIR`: `Gatekeeper.rebuild`; prints the set-aside folder.
- `status DIR`: (a last line in the change log that lacks its newline is a one-line error, exit 1, the same rule as the gatekeeper's log reader) copy name, items by kind, links (read-only open of `graph/`), last change number, each helper's slip version, slip conflicts and errors, number of refusals.
- `demo-setup DIR --name NAME [--key PATH]`: creates the owner key if missing, makes the copy, signs the two `demo/slips/` slips in a temporary folder and installs them, then submits every `demo_seed.seed_actions()` entry and fails unless all are accepted. Refuses if DIR exists.
