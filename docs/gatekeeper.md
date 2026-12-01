# The gatekeeper

The one program that writes to a copy's graph. Helpers never write; they call `Gatekeeper.submit(helper, request)`. One writer thread owns the Relate store for its whole life (a Relate connection belongs to the thread that opened it) and handles requests strictly one at a time.

## Who is asking
The helper's name is an argument to `submit`, set by the channel the helper talks through, never read from the request. A request with a `helper` key is invalid. (A `created_by` field is invalid too: the gatekeeper sets it. On a copy whose kinds are add-only, so is an `at` field: the gatekeeper sets it from the record's own time.)

## Steps per request, in order
0. Local writes only: the copy must hold the helper's private key in `keys/<helper>.key` (only that file is read; `copy.load_helper_key`, so a bad key file for another helper never matters), the newest slip for the helper must carry a key with the same `key_id`, and the slip's `copy` must be this copy's name; otherwise refused ("<helper> cannot sign on this copy").
1. `from_dict` and `validate`: invalid on failure. (For `add_item`, a missing `item_id` is filled with `new_item_id(kind, copy name)` first: `<lowercase kind>-<copy name>-<8 random hex>`; kind names hold at most 20 letters and digits and copy names at most 30 characters, so it always fits an id, `docs/kinds.md`. For `add_if_absent`, `from_dict` works the id out from the kind's `named_by` field.) On an add-only copy `validate` also refuses `edit_field`, `remove_item` and `remove_link` ("team records are only ever added"), an `add_item` whose id is not `<lowercase kind>-<this copy's name>-` and then letters and digits only, an `add_item` for a `named_by` kind, and any `at` field in a request (`docs/kinds.md`).
2. `store.facts_for`.
3. `validate_with_facts`: invalid on failure.
4. `slipbook.check(helper, action, facts)`: refused, with the slip's headline, reason, missing lines and version.
5. An `edit_field` on a field with a waiting clash on this copy is refused (`<item> <field> is waiting for a person`; `docs/clashes.md`, the freeze).
6. `store.apply(action, helper, facts, at, origin)`: stale (with the current value) or invalid, or applied. `at` is the time the record will carry and `origin` is this copy's name; on an add-only copy a new item's `at` field is set to `at`. An `add_if_absent` for an item already there writes nothing and is applied ("<id> was already there"); a new item of a `named_by` kind has no `created_by`.
7. Applied: sign a record with the helper's key and that same `at` (the record's `seen` is this copy's read positions at that moment, `docs/clashes.md`), append it as an `own` log entry and return accepted. An `add_if_absent` that found the item already there is signed and logged too.

A change (`submit_change(person, statement, assertion, credential)`, or the `change_of_mind` action through `submit`) takes a different path after step 0, because no slip line grants it (`docs/changes.md`): `from_dict` and `validate` (the copy's kinds must have the `[signed]` table and the statement must be a change); the signer's newest slip must hold a passkey, the statement must name the signer and this copy, the credential must be the slip's, and the passkey's assertion must verify over the exact statement text (`passkeys.verify_assertion`); the statement must fit this copy's graph (`changes.check_facts`); `store.apply_change` writes the whole change in one transaction; then the record is signed with the person's carrier key from `keys/` and logged as an `own` entry as in step 7. A failure before the write is `refused` (the slip does not back it) or `invalid` (the statement does not fit). `preview_change(statement)` runs `sorting.what_if` and saves nothing.

A helper may not add an item whose id starts `helper-`, `slip-`, `slipline-` or `refusal-` (the gatekeeper's own items; `actions.validate`).

Records from other copies come in through `receive` (see `docs/sync.md`). A record whose writer had read records this copy has not read comes back as `waiting` and is not logged. `label(work_id, version_id)` and `labels(version_id)` work out when work was built against a signed version, from the change log (`docs/labels.md`). The owner settles a clash with `settle(clash_id, winner_copy, owner_private_key)` (see `docs/clashes.md`); no helper channel reaches it, and `owner` is not a valid helper name for `submit`.

Nothing in a request can make `submit` raise; bad input becomes an `invalid` outcome. If a write was applied but the change log could not be written, the gatekeeper stops accepting requests (restart and rebuild).

## The owner's key
The owner's private key signs slips and settles clashes. A helper on the same laptop as the same user can read every file that user can read, so an unencrypted key file protects nothing from it. `owner-init` therefore asks for a passphrase and stores the key encrypted: a 32-byte key from the passphrase with scrypt (n = 2^15, r = 8, p = 1, a random 16-byte salt) and AES-GCM (a random 12-byte nonce, the format name and scrypt settings as associated data). The file is JSON holding the format name (`relate-encrypted-key-v1`), the scrypt settings, the salt, the nonce and the ciphertext; mode 0600; never overwritten. (The library's own PEM encryption is not used: it runs only 2,048 rounds of PBKDF2.) `keys.load_private_key(path, passphrase)` opens it; a wrong passphrase raises `WrongPassphrase`, none at all raises `PassphraseNeeded`, and an unencrypted file loads as it always did.

Every command that loads the key (`slip-sign`, `settle`, and `demo-setup` when the key exists) asks for the passphrase on the terminal when the key is encrypted, and prints one plain line and exits 1 on a wrong one. A passphrase is never printed, logged, written to a file or taken from a command-line argument. A passphrase stops a helper that only reads files; it does not stop one that reads what the owner types, nor guess-proof a weak passphrase.

## Copy folder
```
copy.toml       name = "<copy name>" and kinds_sha256 = "<sha256 of kinds.toml>"
kinds.toml      the kinds file this copy checks by (`docs/kinds.md`); a copy folder made before kinds files has none and uses the shop's kinds
owner.pub       the owner's public key
graph/          the Relate store
keys/           (mode 0700) <helper>.key: the private keys of the helpers (and the people's carrier keys) this copy signs for; the helper never holds one
slips/          <helper>.v<version>.<12 hex of sha256>.toml and .toml.sig, never overwritten
changes.jsonl   the change log: signed entries (see below)
refusals.jsonl  every request that was not accepted
.gatekeeper.lock  the copy lock (see below); the file stays, the lock does not
.gatekeeper.running  the marker: written once a start has succeeded, removed when the gatekeeper closes cleanly (see "Start order")
gatekeeper.sock the local command channel of a running `up` (mode 0600, removed on a clean exit; `docs/always-on.md`)
state.json      what a running or last `up` is doing, written atomically (`docs/always-on.md`)
pending.jsonl   requests noted while `up` was down, one JSON line each; set aside as pending.done-<UTC time>.jsonl once taken in
changes.torn-<UTC time>.txt  an unfinished last line of the change log cut off after a killed run (never deleted)
graph.before-rebuild-<UTC time>/  an old graph set aside by a rebuild (never deleted)
```
A slip is verified and parsed before anything is written. Every received slip is kept, so two different signed slips at the same version clash again on every load until a higher version is installed. A running gatekeeper (`up`) loads the slips once, when it starts; `Gatekeeper.reload_slips()` reloads the slip files and remakes the permission layer in the graph, but no command calls it, so after `slip-install` a running `up` is restarted (`docs/slips.md`). The `slip-install` command remakes the layer itself when no gatekeeper holds the copy (it opens and closes one).

## Replay
Start and `rebuild` replay the log in order. A change is checked again: its assertion must verify against the passkey, credential and origin of some owner-signed slip this copy holds for the signer (a newer slip that changes them does not stop earlier changes replaying), and its statement must fit the graph at that point. A log holding one that fails (a changed statement or assertion, or a helper's change) stops the copy starting, and `rebuild` refuses it; the message does not advise rebuilding.

## Record size
Before a local request is applied, signed or logged, the gatekeeper works out the line `sync` would write for the record (`records.export_size`). A record whose line would be longer than `records.MAX_RECORD_LINE` (1,000,000 bytes, the most `sync` reads in a line) is `invalid` ("the record is too big to share"): no other copy could read it, and it would block every later record from this copy.

## Log formats
`changes.jsonl` is a list of log entries (the formats are in `records.py`), one per line, written after the store commit and fsynced. `n` is the entry number, from 1 with no gaps. The kinds:
- `own`: `{"n", "kind", "record"}`, a change this copy accepted from a helper. The record is `{"seq", "copy", "helper", "at", "action", "seen", "sig"}` (`action` for an `add_if_absent` is `{"action": "add_if_absent", "kind", "fields"}`, with no id: every copy works the id out from the named field), signed with the helper's private key (the signature covers `seen`); `seq` counts this copy's own records from 1; `seen` is `{other copy: highest seq of that copy read when the record was written}`, never naming this copy.
- `received`: `{"n", "kind", "at", "record"}`, another copy's record that was checked and replayed, kept exactly as received (never re-signed).
- `refused`: `{"n", "kind", "at", "record", "verdict"}`, a received record with a valid signature that failed the validity, slip or (for a change) passkey check; it becomes a Refusal item in the graph. (A record whose signature or copy binding fails is never logged.)
- `stale`: `{"n", "kind", "at", "record", "current_value"}`, a received record whose edit no longer fits and is not a clash (this copy holds the same value, or the edit's last-seen value no longer matches although its sender had seen every write here, or a clash on the field is waiting between two other copies); the record still counts as a write of the field; nothing is changed.
- `clash`: `{"n", "kind", "at", "record", "clash_id", "base"}`, a received edit whose sender had not seen one of this copy's writes of the field; `base` is the base vector, a sorted list of `[copy, seq]`: for each copy, the newest write of the field that both sides had seen. It becomes a Clash item with two sides worked out from the log (`docs/clashes.md`); no value is stored in the entry.
- `clash_update`: `{"n", "kind", "at", "record", "clash_id"}`, a received edit that moves its copy's side of a waiting clash; the item's own field does not change.
- `superseded`: `{"n", "kind", "at", "record", "clash_id"}`, a received edit the owner's settlement `clash_id` overtook; nothing is changed.

The record in a `clash`, `clash_update` or `superseded` entry is always a helper's `edit_field`, never a settlement.

A settlement is an `own` or `received` entry whose record has helper `owner` and a `settle_clash` action, signed with the owner's key.

`at` is UTC, e.g. `2026-11-26T17:00:00Z`; `action` is the `actions.to_dict` form.

`refusals.jsonl`: if a refusal cannot be written the gatekeeper carries on and counts it in `Gatekeeper.refusal_log_failures`; `serve` prints a warning line on stderr. Each line is `{"at", "helper", "outcome", "headline", "reason", "missing", "slip_version", "request"}`. `request` is the request as received; if it is not JSON-safe it is `{"unreadable": true}`, and if its JSON is over 10,000 characters it is `{"truncated": true, "start": <first 2,000 characters>}`.

## The copy lock
A file `.gatekeeper.lock` in the copy folder, held with `fcntl.flock` (exclusive, non-blocking, retried with `lock_attempts`/`lock_wait`) for the whole life of a gatekeeper and for the whole of a `rebuild`. A gatekeeper or rebuild that cannot get it raises `GatekeeperError`: another gatekeeper or rebuild is using the copy. It is released on `close()` and when a start fails, even if closing the store raises (`close()` then raises `GatekeeperError` after releasing it; a failed start still raises its own error and never hangs). A failed start also removes a `graph/` folder it made itself. Because it is taken before anything is read, a second gatekeeper never reads the log while the first is still writing to it.

## Start order
0. Open the copy folder: load `kinds.toml` and check it against `kinds_sha256` in `copy.toml`. A kinds file that changed, or one that breaks a format rule, refuses the start with one plain line. Every check below, the replay and the permission layer use this copy's kinds.
1. Take the copy lock. Note whether the marker `.gatekeeper.running` is there: if it is, the last run was killed (a clean close removes it). Then a last log line that was not finished is cut off the log and kept in `changes.torn-<UTC time>.txt` (nobody was told that write happened), before the log is read.
2. Note whether `graph/` existed (opening the store creates the folder).
3. Open the store (the "storage locked" retry below). After a killed run a graph that cannot be opened counts as a graph that differs (step 7).
4. Read and verify the log (structure and signatures).
5. Replay the log into a temporary store.
6. Project the permission layer from this copy's slip files (`slip_views(SlipBook)`) into that temporary store, then into the real store (one transaction, on the writer thread; a projection that cannot run, such as an id clash, fails the start with the same "does not match the change log" line). See `docs/permissions.md`.
7. Compare the two snapshots. If they differ and the marker was there, the graph is rebuilt from the log as `rebuild` does (the old graph is set aside as `graph.before-rebuild-<UTC time>/`, never deleted), the store is opened again and compared again; `Gatekeeper.crashed`, `rebuilt`, `rebuilt_aside` and `torn_tail` say what happened, and `recovery_lines()` gives it as one or two plain lines (the cut line, the rebuild, or both) that every command that opens a gatekeeper prints on stderr. A missing `graph/` with the marker there (a kill between the two renames of a rebuild) is rebuilt the same way; without the marker it still refuses to start. If they still differ, or differ with no marker, the start is refused. Then write the marker and ready (next `seq` is the log's length plus one).

The log is the truth in a crash: every entry's signature and structure are checked as on any start, and only what was logged is kept. A write that reached the graph but was never logged was never answered, so nobody was told it was accepted. A marker without a difference changes nothing. With no marker, a difference means someone wrote to `graph/` behind the gatekeeper's back, and the start is refused.

Step 6 comes before the comparison on purpose (so a refused start has already remade the layer, see `docs/permissions.md`): the layer is a copy of the signed slip files, so it is remade from them whenever the two differ. A hand edit to a projection-owned link, `Kind` item or `Field` item is undone at every start. Anything else that differs from the log (an extra Task, an extra `Helper`, `Slip` or `SlipLine` item, a changed property) still stops the start.

## The log is the truth
On open, the gatekeeper first checks the log, then replays it.

Structure (a break refuses to start, naming the line): `n` has no gaps; `own` records name this copy and their `seq` has no gaps from 1; `received`, `refused`, `stale`, `clash`, `clash_update` and `superseded` records name another copy, and for each other copy their `seq` values have no gaps from 1 in log order.

Signatures: every entry's record (every kind) must verify with the key in the newest slip this copy knows for `record.helper`, and that slip's `copy` must equal `record.copy`. A record whose helper is `owner` (a settlement) must verify with the copy's owner public key; no slip is involved. No slip, no key, a bad signature or another copy refuses to start, naming the entry; this is how a hand-edited log is caught. (Only records with a valid signature are ever logged, refused ones included.) A newer slip with a different key or copy line would stop older records verifying, so a helper's key and copy are meant to stay fixed.

The permission layer is not in the change log, so it is projected into the replay copy too (start order, step 6). Replay, in log order, into a temporary store: `own` and `received` entries are applied (each must apply; a settlement with `apply_settlement`), `refused` entries write their Refusal item exactly as at arrival. Each applied entry is replayed with its record's `at` and copy, so an item's `at` and the check of its id are the same as when it was first applied. Every `stale`, `clash`, `clash_update` and `superseded` entry is checked against what the ledger (`ledger.py`) decides about its record at that point in the log: the classification, the clash id, the base and the sides are recomputed, and an entry that disagrees stops the replay (`log entry N cannot be replayed: ...`). A `clash` writes its Clash with `apply_clash`, a `clash_update` moves a side with `apply_clash_update`, `stale` and `superseded` change nothing. An own record's `seen` must equal the read positions at that point in the log. The ledger the replay ends with is the one the running gatekeeper uses. The gatekeeper compares its snapshot with the real graph. If they differ (something wrote to `graph/` behind its back, a write was not logged, a value the replayed log can never hold such as a date, or `graph/` is missing while the log has entries), or any log line is malformed (including a last line that was not finished) or out of sequence, it refuses to start and says to rebuild.

The snapshot (`Store.snapshot()`) holds every node (one with no `id` is kept and marked `"no_id": true`), all its labels sorted, every property, and every link with its properties (a link with properties has them as a fourth element). Two snapshots are equal only if their canonical JSON (`json.dumps(..., sort_keys=True)`) is equal, so `true` and `1` differ (`same_snapshot`).

`Gatekeeper.rebuild(copy_dir)`, with no gatekeeper running: takes the copy lock, builds a new graph from the log, moves the old `graph/` to `graph.before-rebuild-<UTC timestamp>/` (never deleted) and puts the new one in place. It returns the set-aside folder (None if there was no `graph/`). It refuses a log that fails the structure or signature rules, and replays refusal items too. Slips are not re-checked: each entry was checked when it was accepted or arrived. The permission layer is made in the new graph after the replay, so a rebuilt copy has it.

## Lock retry
Relate allows one writing connection per store. Opening retries while Relate says "storage locked" (matched by its text, since Relate marks the error not retryable), waiting `lock_wait` seconds, up to `lock_attempts` times, then raises `GatekeeperError` saying another program holds the store. Any other open error is raised at once.

## Commands
`python -m gatekeeper <command>` (run with `PYTHONPATH=src`). Exit 0 on success, 1 on a handled error (one plain line on stderr, never a traceback for an expected error).
- `owner-init [--key PATH] [--no-passphrase]`: new owner key pair; private key mode 0600 (default `~/.config/<product name>/owner.key`, folder mode 0700), public key beside it as `owner.pub`. Refuses to overwrite (before it asks for anything). It asks for a passphrase twice on the terminal without showing it and stores the private key encrypted (next section); `--no-passphrase` keeps an unencrypted key, for tests and the demo. Prints paths and key id only.
- `copy-init DIR --name NAME --owner-pub PATH [--kinds PATH]`: `init_copy`; the kinds file (default `kinds/shop.toml`) is copied in as `kinds.toml`. A copy name longer than 30 characters is refused.
- `slip-sign FILE... [--key PATH] [--kinds PATH]`: writes `FILE.sig` for each slip; each slip must parse against the kinds file (default `kinds/shop.toml`). Asks for the owner key's passphrase if the key is encrypted. For each person's slip it prints the passkey's fingerprint.
- `person-slip DIR NAME --passkey=B64URL --credential=B64URL --origin ORIGIN OUT` (or `--from FILE`): admit a person (`docs/slips.md`): makes NAME's carrier key in the copy's `keys/` and writes the unsigned person slip to OUT.
- `slip-install DIR FILE...`: each FILE needs `FILE.sig`; prints where each was stored; non-zero exit if any failed. Then remakes the permission layer by opening and closing a gatekeeper (a short wait for the copy lock); if a gatekeeper holds the copy it prints one line saying that gatekeeper reads slips only when it starts, so it must be restarted for the new slip to take effect and show in the graph.
- `serve DIR --helper NAME`: JSON lines (a warning goes to stderr if a refusal could not be recorded). Each non-blank stdin line is one request; each gets exactly one stdout line, `Outcome.to_dict()` as JSON, flushed. The helper comes only from `--helper`. A line that is not JSON or not an object gives an `invalid` line and the loop goes on. End of input closes the gatekeeper and exits 0. Status goes to stderr only.
- `up DIR --shared SHARED --helper NAME [--every SECONDS]`: the gatekeeper that stays running (`docs/always-on.md`).
- `labels DIR VERSION`: when each piece of work was built against a signed version; read-only, reads the change log (`docs/labels.md`).
- `rebuild DIR`: `Gatekeeper.rebuild`; prints the set-aside folder.
- `status DIR`: (a last line in the change log that lacks its newline is a one-line error, exit 1, the same rule as the gatekeeper's log reader; lines are split on `\n` only, exactly as the log reader does, because the log writes U+2028, U+2029 and U+0085 raw) copy name, its kinds file (name, how many kinds and links), items by kind and links (read-only open of `graph/`; what the projection owns is left out and counted on one `permission layer: N items, M links` line, see `docs/permissions.md`; refusal items stay in the main counts), last own change number, log entry counts by kind, read positions by origin copy, `refused on arrival (items in the graph)` (the number of Refusal items), each helper's slip version, slip conflicts and errors, `local refusals` (the number of lines in `refusals.jsonl`).
- `why DIR [REFUSAL_ID] [--show-query]`, `may DIR HELPER [--show-query]` and `who-may DIR ITEM_ID [--show-query]`: read-only opens of `graph/`; the last two are in `docs/permissions.md`.
- `clashes DIR [--all]`: the waiting clashes (all with `--all`), one line each: id, item, field, the two values with copy and helper. Read-only.
- `clash DIR CLASH_ID [--show-query]`: one clash in plain lines: item and title, field, each value with its helper, copy and record, waiting or settled (and then the winning value and the owner key id). Read-only.
- `settle DIR CLASH_ID --pick COPY [--key PATH]`: the owner settles a clash (`Gatekeeper.settle`; key default as `owner-init`; asks for the passphrase if the key is encrypted); prints the outcome as JSON; one plain error line and exit 1 if not settled.
- `compare DIR1 DIR2`: opens both graphs read-only; exit 0 and `identical` if the snapshots are equal, else exit 1 with how many items and links differ and a short list.
- `demo-setup ROOT [--key PATH]`: creates the owner key if missing (with no passphrase, and says so on one stderr line; an existing encrypted key asks for its passphrase), then makes two copies, `ROOT/laptop` and `ROOT/cloud`, and the shared folder `ROOT/shared`. Each copy gets a key for its own helper only (`laptop-helper` in `laptop`, `cloud-helper` in `cloud`), never the other's. Each helper's public key goes as a `key = "..."` line and its copy name as a `copy = "..."` line (after `version`) in a temporary copy of its `demo/slips/` slip; both signed slips are installed in both copies. The demo data (`demo_seed.seed_actions()`) is then seeded through sync: each copy submits its own helper's entries, the copies swap records, and the command fails unless every write is accepted, every arrival is received and the two graphs end up equal. Refuses if ROOT exists.
