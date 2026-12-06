# The gatekeeper that stays running

Opening a copy replays its whole change log (about 12 seconds at 2,033 entries, 107 seconds at 11,646), so a program that opens the copy for each request is too slow for a hook. `up` opens the copy once, holds the copy lock for its whole life, and answers on a local socket. There is one `up` per laptop copy.

```
python -m gatekeeper up DIR --shared SHARED --helper NAME [--every SECONDS]
```
`--every` is the seconds between syncs (default 5). `DIR` is made absolute at start. One plain line on stderr says the copy, helper, socket, timer and process id. A second `up` (or a `serve`, `sync` or `rebuild`) on a copy `up` holds is refused: another gatekeeper is using it.

## What `up` does
- Starts in this order: open the copy (`docs/gatekeeper.md`, start order, with crash recovery), take in any notes (below), make the socket, write `state.json`, then start syncing and answering.
- Syncs on the timer: `sync.sync` exports this copy's own records and pulls everyone else's through the shared folder, going round the files again until a round brings nothing new (`docs/sync.md`). A record that waits for one this copy has not read is counted under `waiting` in the sync's `brought` and listed in `state.json`; the next sync reads it again. A sync that fails (a full disk, a bad shared folder) is warned about on stderr, shown in `state.json` and tried again at the next round.
- Syncs straight after any accepted person's change or demo statement, so it reaches the other copy without waiting for the timer. Helper records wait for the timer.
- On `SIGTERM` or Ctrl-C it stops taking new requests, finishes the ones in hand, closes the gatekeeper cleanly (which removes the marker), removes the socket, writes `state.json` once more with `"up": false` and exits 0.

## The one helper identity
`--helper NAME` is the laptop's one helper: the slip and the key in `keys/NAME.key` that this copy signs helper records with. A caller on the socket never names the signer. Every `submit` is signed as NAME, whatever else the request or the JSON around it says; a request that carries a `helper` key is invalid, as everywhere. A person's signed change is a different operation (`change`) checked against that person's own slip and passkey, as `Gatekeeper.submit_change` does, and a person's signed demo steps or demo run another (`person_statement`, `Gatekeeper.submit_person_statement`). A helper request whose action is `change_of_mind` or `person_statement` is refused on the socket (and in a note) and written to `refusals.jsonl`.

## The socket
`DIR/gatekeeper.sock` is a Unix socket made with mode 0600. A socket left by a killed run is replaced at start (it is only ever removed while `up` holds the copy lock); a file of another kind in that place stops the start. One JSON object per line in, one JSON object per line out, as many lines on one connection as the caller likes. Many callers at once are fine: each connection has its own thread and every call goes through the gatekeeper's one writer thread, one at a time. The reads (`unheard`, `start`, `choice`, `option`, `heard`, `rights`) run there too, on the store's own connection, so a read never overlaps a write; one takes about 2 to 3 milliseconds on the example, and waits in line with writes.

Every answer has `"ok"`. A failed answer is `{"ok": false, "error": "<plain reason>"}`. A line that is not JSON, not an object with a text `op`, longer than 1 MB, or has an unknown `op` gets such an answer and the channel carries on. A connection silent for 5 minutes is closed.

| `op` | other keys | answer |
|---|---|---|
| `ping` | | `{"ok": true, "pong": true, "copy": NAME}` |
| `status` | | `{"ok": true, "status": <the state file's content>}` |
| `submit` | `request`: a helper request, as `serve` takes it | `{"ok": true, "outcome": <Outcome.to_dict()>}`, the same outcome `serve` prints |
| `change` | `person`, `statement`, `assertion`, `credential` | `{"ok": true, "outcome": ...}` from `Gatekeeper.submit_change` |
| `person_statement` | `person`, `statement`, `assertion`, `credential` | `{"ok": true, "outcome": ...}` from `Gatekeeper.submit_person_statement`: a person's signed demo steps or demo run (`docs/demo.md`), checked as a change is; after an accepted one `up` syncs straight away, as after a change. A separate op from `change`, so a demo statement sent to `change` (or a change sent here) is `invalid` |
| `check_statement` | `statement` | `{"ok": true, "checked": {"what": "demo steps" or "demo run", "item": the new item's id}}` from `Gatekeeper.check_person_statement`: whether a draft demo statement fits this copy (kinds, parse, graph, size), saving nothing and checking no signature, for the app to call before it asks for a passkey; a statement that does not fit is `ok: false` with the reason |
| `preview` | `statement` | `{"ok": true, "preview": ...}` from `Gatekeeper.preview_change`; saves nothing; a statement that does not fit is `ok: false` |
| `unheard` | `agent`: the Agent's item id; optional `person` (item id), `all` (true: every current version is sorted, as stop mode needs), `since` (a change number) | `{"ok": true, "last_change": N, "say_back": true or false, "sessions": true or false, "decided": true or false, "view": {...}}`: `decided` is whether this gatekeeper, with the kinds in force and the slip it holds now, would take a helper's choice (a `Decided` item with its `DECIDED` and `ABOUT` links, `docs/decided.md`): the kinds have them and the helper's newest slip grants `add Decided (chose, why, over, type, at)`, `link Agent DECIDED Decided` and `link Decided ABOUT Work`; the hooks state the `decide` command only when it is true (the unchanged answer carries it too). `sessions` is whether this gatekeeper, with the kinds in force and the slip it holds now, would take a session's `Session` and `Ended` records (`docs/sessions.md`); the hooks write them only when it is true (the unchanged answer below carries it too). `say_back` is whether this laptop's helper identity may record a line with the say-back command (`docs/hooks.md`): the copy's kinds have `SaidBack` with its `SAID` and `OF` links, and the helper's newest slip grants `add SaidBack (line, at)`, `link Agent SAID SaidBack` and `link SaidBack OF Version`; the hooks state the command only when it is true. `notes` is the same for the note command (`docs/research.md`): the copy's kinds have `ResearchNote` with `NOTED` from an Agent and `SUPPORTS` to a Choice, and the helper's newest slip grants `add ResearchNote (...)` and `link Agent NOTED ResearchNote`; the hooks state the command only when it is true. `raise` is present, and true, only with the `questions` switch on in `up`'s own process when the copy's kinds have `Raised` with `RAISES` to a `SaidBack` and the helper's newest slip grants `add Raised (options, at)` and `link Raised RAISES SaidBack`; the hooks tell the `--clash` sentence only when it is true. `agent_exists`, `person` (the Person is in the graph), and `versions`: each current version with `id`, `signer`, `at`, `sentence`, `heard`, and, for an unheard one (every one with `all`), the sorting's `answer` (`stop`, `warning`, `carry on` or none) with its reason fields (`why`) and what the version drops (`dropped`), exactly as `hooks.view_on` builds them. With `since` equal to the last change number: `{"ok": true, "last_change": N, "unchanged": true, "sessions": true or false, "decided": true or false}` and no view (the hook keeps the flag of the view it cached). When the copy holds a Question item, each version also has `asks`, `picks` and `mine`, and the view has `options` and `open_questions`; a copy with no Question has none of these keys (`docs/hooks.md`, "Open questions"). Never writes |
| `start` | as `unheard` | as `unheard` (`say_back`, `notes`, `sessions` and `decided` included), with `live` in the view: the parts that are live, as `[id, title]` pairs. Never writes |
| `choice` | `id` | `{"ok": true, "found": true or false}`: whether a Choice has that id. Never writes |
| `option` | `id`: an item id | `{"ok": true, "found": true or false, "question", "question_title", "option_title", "state", "part", "part_title", "by"}`: whether an Option has that id, its question, and its state: `open` (its question has no pick), `picked` (with `part`, the part it joined the plan as, and `by`, the person who picked) or `set aside` (with `by`). `claim --option` asks before it records a task (`docs/hooks.md`, "Open questions"). Never writes |
| `heard` | `agent`: the Agent's item id; `version`: a version's id | `{"ok": true, "heard": true or false}`: whether a Heard item the Agent HEARD is OF the version (the id `hooks.heard_item_id` works out). Never writes, and never reads a SaidBack item |
| `may_decide` | none | `{"ok": true, "decided": true or false}` (with an optional `agent`, the Agent's item id, also `"agent_exists": true or false`): the `decided` flag above on its own; the `decide` command asks it before it records a choice (`docs/hooks.md`, "Logging a choice"). Never writes |
| `rights` | `agent`: the Agent's item id (text, not empty) | `{"ok": true, "rights": {...}, "answers": [...]}`: `rights` is the rights in force exactly as `rights.in_force` reads them (`docs/rights.md`, "The rights in force"): `source` is `signed` or `starter` and `id` is the Rights' id, or `null` for the starter copy; `at`, `lines` and `classes` as the page gives them. `answers` is the latest answer to each of this Agent's asks, `[{"ask": ASK_ID, "action": CLASS, "match": PATTERN_NAME, "answer": "once" or "always" or "no", "words": TEXT, "at": UTC, "team": true or false}]`: the latest answer to each of this Agent's own asks, plus every current `always` answer in the copy whoever asked; `action` and `match` are copied from the Ask the answer answers, and `team` is true for an `always` (it covers that class and pattern for the whole team), false for `once` and `no`, which stay with the asking Agent by ask id; an unknown Agent gets only the team's `always` answers, and a copy whose kinds have no Ask gives `[]`. Never writes |
| `built` | `agent`: the Agent's item id; optional `since` (a change number); optional `"facts": false` | `{"ok": true, "last_change": N, "record": true or false, "facts": {...}}`: what the team's other helpers built, for this Agent (`builtstate.facts_for`: `dependencies`, `files`, `same_file`, `same_kind`; `docs/already-built.md`), and `record`, whether the copy's kinds in force have `Dependency`, `ADDED` and `CREATED` and this laptop's helper slip grants `add Dependency (name)`, `link Work ADDED Dependency` and `link Work CREATED File`; the hooks record a library or a created file only when it is true. With `"facts": false` (the `record` mode's question): `{"ok": true, "last_change": N, "record": ...}` and the facts unread. With `since` equal to the last change number: `{"ok": true, "last_change": N, "unchanged": true, "record": ...}` and no facts. The hooks ask it only with the `built` switch on. Never writes |
| `sync` | | `{"ok": true, "sync": {"exported": N, "brought": {outcome: count}, "arrivals": [one `ArrivalOutcome` per arrival that was not skipped]}}` after notes are taken in and a sync is done now |

An `up` keeps the code it started with. After updating the code, restart `up`: an older one answers `unheard`, `start`, `choice`, `option`, `heard` and `built` with "unknown op", and the hooks (and `claim` and `say-back`) then read through Relate's read-only server (slow) and say so on stderr. An older `up` that answers `unheard` or `start` without the part names each opening needs is not slow: the helper hears every change, but its opening is the plain sentence, and one line on stderr asks for a restart so helpers hear which task a change touches.

## The client
`src/gatekeeper/client.py` is all a hook uses.
- `call(copy_dir, request, timeout=2.0)` sends one request and returns the answer (a dict). It raises `GatekeeperDown` only when nothing was delivered: the socket is missing, the connection is refused, or it closed before the request was sent. If the request was sent and no answer came within `timeout` seconds (or the answer could not be read) it raises `NoAnswer`: the gatekeeper may have applied the request. A `sync` can take longer than 2 seconds; give it a longer `timeout`.
- Never `note` a request after `NoAnswer`. Ask `status` again, or look for the result, instead.
- An `add_item` with no `item_id` is given one by `call` and by `note` before it is sent or written, in the caller's own request: `<lowercase kind>-<copy name>-<8 hex>`, the copy name read from `copy.toml`. A request that is applied and then repeated is refused the second time (the id is already taken) instead of making a second item.
- `note(copy_dir, request)` is for when `call` raised `GatekeeperDown`: it appends the request to `DIR/pending.jsonl` as one line `{"noted_at": "<UTC time>", "request": <the request>}`, flushed to disk before it returns.

A socket path longer than about 100 bytes is reached through a short-lived link in `/tmp` to the copy folder.

## Notes taken while down
Before `up` serves anything and before every sync it takes in `pending.jsonl`:
1. Under the lock file `.pending.lock` (the same one `note` takes) it renames `pending.jsonl` to `pending.working.jsonl`, so a note being written is never lost.
2. It reads the lines in order. A note is taken in only if it is `{"op": "submit", "request": ...}`: the request goes through `submit` as the `--helper` identity, with every check a live request gets. A refused or invalid one is written to `refusals.jsonl` like any refusal. Any other note (a `change`, a `person_statement`, a `preview`, a request that is a `change_of_mind` or a `person_statement`) is refused and written there too: a person's signed change or demo statement is never taken from a note, because it needs the person present.
3. A line that cannot be parsed is counted as unreadable and stays, as it was, in the file set aside.
4. The file is moved aside as `pending.done-<UTC time>.jsonl` and never deleted. The counts (`taken`, `refused`, `unreadable`) are in `state.json` under `notes`.

`pending.working.progress` holds how many lines of the file in hand are done. It is written after each note is applied and before the next one is, so a run killed half way carries on from the next line. Only the one note in hand when the kill came can be taken in twice, and then a repeat does this for each kind of action:

| action | the second time |
|---|---|
| `add_item` with an `item_id` (every noted one has one) | `invalid`: the id is already taken; no second item, a line in `refusals.jsonl` |
| `add_if_absent` | `accepted` again: "was already there", the graph is unchanged, one extra signed record in the log |
| `add_link` | refused: already linked; a line in `refusals.jsonl` |

## The state file
`DIR/state.json` is written after every submit, every change, every sync and at start and stop, by writing a temporary file in the same folder and `os.replace`, so a reader sees the old text or the new, never half.
```
copy         the copy's name
up           true while running; false after a clean stop
pid          the process id of `up` (see `CLAUDE.md` for how to stop it safely)
helper       the --helper identity
started_at   UTC time
socket       the socket's path
shared       the shared folder
every        the timer's seconds
last_sync    null before the first sync; {"at", "exported", "brought": {outcome: count}, "arrivals"}, or {"at", "error"}
last_change  the number of the last log entry
own_records  how many records this copy has signed
positions    the highest record read from each other copy
slips_held   how many slip pairs the copy's `slips/` folder held at the last sync round
slips_refused the slip files the last rounds refused: [{"file", "in": "shared folder" or "copy", "reason"}]; each is named once and kept until the file is gone or changed (`docs/sync.md`, "Slips")
waiting      the records the last sync left waiting: [{"copy", "seq", "waits_for": {copy: record number}}] (`docs/sync.md`, the waiting rule); empty when none
notes        counts of notes taken in, refused and unreadable since start, rising as each note is taken in
taking_notes true while a pending file is being taken in (the counts above are rising), false otherwise
```
A state file with `"up": true` whose process is gone belongs to a run that was killed; check the process id.

## New slips without a restart
Each sync round begins with the slip exchange (`docs/sync.md`, "Slips"): it publishes the copy's slips to `SHARED/slips/`, installs the ones other copies published (only through `copy.install_slip`'s checks), and, when the copy's `slips/` folder holds a pair the gatekeeper has not read (from the exchange, or put there by `slip-install`, `join` or `add-person` while `up` runs), reloads the slips on the writer thread and remakes the copy's permission layer. The pull follows in the same round, so a record from a just-admitted helper or person, or one stopped earlier for want of its slip, is taken in with no restart. A new slip therefore takes effect within one sync round (5 seconds by default). A slip file that is refused is named once in `up`'s log and in `state.json` (`slips_refused`).

## A crash loses nothing
Every accepted request is in the change log (written and flushed to disk) before its answer is sent. The graph is only checkpointed when it is closed, so a `SIGKILL` can leave it behind or ahead of the log. A marker file `.gatekeeper.running` is written when a gatekeeper has started and removed when it closes cleanly. At the next start, if the marker is there and the graph does not match the log, the graph is rebuilt from the log (the old graph is set aside as `graph.before-rebuild-<UTC time>/`, never deleted), `up` says so in one line and carries on. The log is the truth, and every entry's signature is checked as on any start. Who has heard is a signed Heard record in the change log, so it comes back when the log is replayed; it is never held only in memory. A last log line the kill left unfinished is cut off and kept in `changes.torn-<UTC time>.txt`. With the marker there and `graph/` missing (a kill between the two renames of a rebuild), the start rebuilds from the log too; nothing is deleted, so the half-made `graph.rebuilding-<UTC time>/` and the old `graph.before-rebuild-<UTC time>/` stay. Any command that opens the gatekeeper (`serve`, `sync`, `slip-install`, `settle` and the rest) prints the same one or two lines on stderr when its start recovered from a killed run. Without the marker a difference still refuses the start: someone wrote to the graph behind the gatekeeper's back.
