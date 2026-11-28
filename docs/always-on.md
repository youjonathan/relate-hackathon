# The gatekeeper that stays running

Opening a copy replays its whole change log (about 12 seconds at 2,033 entries, 107 seconds at 11,646), so a program that opens the copy for each request is too slow for a hook. `up` opens the copy once, holds the copy lock for its whole life, and answers on a local socket. There is one `up` per laptop copy.

```
python -m gatekeeper up DIR --shared SHARED --helper NAME [--every SECONDS]
```
`--every` is the seconds between syncs (default 5). `DIR` is made absolute at start. One plain line on stderr says the copy, helper, socket, timer and process id. A second `up` (or a `serve`, `sync` or `rebuild`) on a copy `up` holds is refused: another gatekeeper is using it.

## What `up` does
- Starts in this order: open the copy (`docs/gatekeeper.md`, start order, with crash recovery), take in any notes (below), make the socket, write `state.json`, then start syncing and answering.
- Syncs on the timer: `sync.sync` exports this copy's own records and pulls everyone else's through the shared folder (`docs/sync.md`). A sync that fails (a full disk, a bad shared folder) is warned about on stderr, shown in `state.json` and tried again at the next round.
- Syncs straight after any accepted person's change, so it reaches the other copy without waiting for the timer. Helper records wait for the timer.
- On `SIGTERM` or Ctrl-C it stops taking new requests, finishes the ones in hand, closes the gatekeeper cleanly (which removes the marker), removes the socket, writes `state.json` once more with `"up": false` and exits 0.

## The one helper identity
`--helper NAME` is the laptop's one helper: the slip and the key in `keys/NAME.key` that this copy signs helper records with. A caller on the socket never names the signer. Every `submit` is signed as NAME, whatever else the request or the JSON around it says; a request that carries a `helper` key is invalid, as everywhere. A person's signed change is a different operation (`change`) checked against that person's own slip and passkey, as `Gatekeeper.submit_change` does. A helper request whose action is `change_of_mind` is refused on the socket (and in a note) and written to `refusals.jsonl`.

## The socket
`DIR/gatekeeper.sock` is a Unix socket made with mode 0600. A socket left by a killed run is replaced at start (it is only ever removed while `up` holds the copy lock); a file of another kind in that place stops the start. One JSON object per line in, one JSON object per line out, as many lines on one connection as the caller likes. Many callers at once are fine: each connection has its own thread and every call goes through the gatekeeper's one writer thread, one at a time.

Every answer has `"ok"`. A failed answer is `{"ok": false, "error": "<plain reason>"}`. A line that is not JSON, not an object with a text `op`, longer than 1 MB, or has an unknown `op` gets such an answer and the channel carries on. A connection silent for 5 minutes is closed.

| `op` | other keys | answer |
|---|---|---|
| `ping` | | `{"ok": true, "pong": true, "copy": NAME}` |
| `status` | | `{"ok": true, "status": <the state file's content>}` |
| `submit` | `request`: a helper request, as `serve` takes it | `{"ok": true, "outcome": <Outcome.to_dict()>}`, the same outcome `serve` prints |
| `change` | `person`, `statement`, `assertion`, `credential` | `{"ok": true, "outcome": ...}` from `Gatekeeper.submit_change` |
| `preview` | `statement` | `{"ok": true, "preview": ...}` from `Gatekeeper.preview_change`; saves nothing; a statement that does not fit is `ok: false` |
| `sync` | | `{"ok": true, "sync": {"exported": N, "brought": {outcome: count}, "arrivals": [one `ArrivalOutcome` per arrival that was not skipped]}}` after notes are taken in and a sync is done now |

## The client
`src/gatekeeper/client.py` is all a hook uses.
- `call(copy_dir, request, timeout=2.0)` sends one request and returns the answer (a dict). It raises `GatekeeperDown` when the socket is missing, refuses the connection or does not answer within `timeout` seconds. A `sync` can take longer than 2 seconds; give it a longer `timeout`.
- `note(copy_dir, request)` is for when `call` raised `GatekeeperDown`: it appends the request to `DIR/pending.jsonl` as one line `{"noted_at": "<UTC time>", "request": <the request>}`, flushed to disk before it returns.

A socket path longer than about 100 bytes is reached through a short-lived link in `/tmp` to the copy folder.

## Notes taken while down
Before `up` serves anything and before every sync it takes in `pending.jsonl`:
1. Under the lock file `.pending.lock` (the same one `note` takes) it renames `pending.jsonl` to `pending.working.jsonl`, so a note being written is never lost.
2. It reads the lines in order. A note is taken in only if it is `{"op": "submit", "request": ...}`: the request goes through `submit` as the `--helper` identity, with every check a live request gets. A refused or invalid one is written to `refusals.jsonl` like any refusal. Any other note (a `change`, a `preview`, a request that is a `change_of_mind`) is refused and written there too: a person's signed change is never taken from a note, because it needs the person present.
3. A line that cannot be parsed is counted as unreadable and stays, as it was, in the file set aside.
4. The file is moved aside as `pending.done-<UTC time>.jsonl` and never deleted. The counts (`taken`, `refused`, `unreadable`) are in `state.json` under `notes`.

`pending.working.progress` holds how many lines of the file in hand are done, so a run killed half way carries on from the next line. At most the one note in hand when it was killed can be taken in twice.

## The state file
`DIR/state.json` is written after every submit, every change, every sync and at start and stop, by writing a temporary file in the same folder and `os.replace`, so a reader sees the old text or the new, never half.
```
copy         the copy's name
up           true while running; false after a clean stop
pid          the process id of `up` (stop it with `kill <pid>`)
helper       the --helper identity
started_at   UTC time
socket       the socket's path
shared       the shared folder
every        the timer's seconds
last_sync    null before the first sync; {"at", "exported", "brought": {outcome: count}, "arrivals"}, or {"at", "error"}
last_change  the number of the last log entry
own_records  how many records this copy has signed
positions    the highest record read from each other copy
notes        counts of notes taken in, refused and unreadable since start
```
A state file with `"up": true` whose process is gone belongs to a run that was killed; check the process id.

## A crash loses nothing
Every accepted request is in the change log (written and flushed to disk) before its answer is sent. The graph is only checkpointed when it is closed, so a `SIGKILL` can leave it behind or ahead of the log. A marker file `.gatekeeper.running` is written when a gatekeeper has started and removed when it closes cleanly. At the next start, if the marker is there and the graph does not match the log, the graph is rebuilt from the log (the old graph is set aside as `graph.before-rebuild-<UTC time>/`, never deleted), `up` says so in one line and carries on. The log is the truth, and every entry's signature is checked as on any start. Who has heard is a signed Heard record in the change log, so it comes back when the log is replayed; it is never held only in memory. A last log line the kill left unfinished is cut off and kept in `changes.torn-<UTC time>.txt`. Without the marker a difference still refuses the start: someone wrote to the graph behind the gatekeeper's back.
