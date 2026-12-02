# relate-hackathon <!-- the name is Jonathan's to choose -->

When a person signs a change, every AI helper on every laptop hears at its next step what it means for its own task, and the graph shows who has heard, who has not, and which work was built before each helper heard, even after a crash. <!-- final wording is Jonathan's -->

This is an entry in the Relate by Neo4j hackathon. It is built on Relate, the embedded graph database: every laptop keeps its own graph store, and one program, the gatekeeper, is the only thing that writes to it.

The story used throughout is a small team: Maya, Theo and Priya are building Shift Match, which a food bank uses to fill its volunteer shifts. Their AI helpers (Claude Code, Codex, OpenCode) each work on one task. In the saved example these helpers are scripted records, not live AI sessions. Maya changes her mind, and the question is who needs to know, and what it means for each of them.

## Who it is for

Teams at a hackathon where some people write code and some do not. It leans toward the people who do not: what the team is building is shown as parts in plain words, a change is a sentence a person signs, and each AI helper's screen says whether it has heard the change and what it heard, so no one has to read code or a database to know.

## Try it

```
./setup
./try
```

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. It needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo, nothing system-wide. Details and the machines it was run on: [docs/install.md](docs/install.md).

`./try` plays a saved example session (Maya, Theo and Priya's weekend) into a fresh temporary copy, then prints what Maya's signed change means for each helper, with the Cypher query behind each answer. On a Mac on 2026-11-28 it took 1.6 seconds (a reviewer's run measured 0.88 seconds) and removes its copy at the end (`KEEP=1 ./try` keeps it).

```
./try whatif
```

Asks which of the current version's parts would be dropped and for a draft sentence, then shows what that draft would mean for each helper. Nothing is saved: the draft is added in a batch of changes and thrown away. To give the answers on the command line:

```
./try whatif --drop reminders --sentence "no reminders in the first release"
```

```
./try --pace 20
```

Shows each saved record arriving, 20 times faster than it was first written (the saved records span 8 minutes, so 24 seconds in all), then the same report as `./try`. `--pace` also takes `instant` (the default) and stretches such as `"20x until 11:01:30, 1x"`; see [docs/replay.md](docs/replay.md).

```
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/maya" --person maya
```

Opens the app on the played example: the first command plays the saved records into a new folder (`ROOT` must be new or empty), the second serves that copy, and you open http://localhost:8770/ in a browser (add `--port N` if 8770 is busy; on some Macs the system's file sharing holds it). Product, the page for one change, AI helpers, New change, Notes and the Graph are in [docs/app-screens.md](docs/app-screens.md). A played copy holds no private key, so the example can be looked at but not signed on. Stop the server with Ctrl-C.

**The assistant on Notes needs your own Anthropic key.** It calls Anthropic's API with the model `claude-opus-5-5` (named in `src/gatekeeper/assistant_contract.json`). To use it, set your key in the terminal before you start the page server (the first line is a placeholder; put your own key in it):

```
export ANTHROPIC_API_KEY="sk-ant-...your key..."
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/maya" --person maya
```

The key stays on your laptop: only the page server reads it, it is never sent to the browser and never saved in a file. Each suggestion is one call to Claude, paid on your key. Without a key everything else works, and Notes says the assistant is not connected. No key is in this repository. [docs/assistant.md](docs/assistant.md).

The start of `./try`'s output (the full report also lists the queries for warnings, carry on, not heard and heard late):

```
Version 2 (the current version of Shift Match), signed by Maya: "Volunteers sign up by text message, not in an app."
It drops: Calendar view, Drag-to-swap, Google sign-in.

STOP: 2 of 5 helpers
  priya-claude (work: "Drag-to-swap"): its work serves "Drag-to-swap", dropped by version 2
    version 2 -DROPS-> part "Calendar view" <-PART_OF- part "Drag-to-swap" <-SERVES- work "Drag-to-swap" <-TOOK- priya-claude
  theo-codex-1 (work: "Google sign-in"): its work serves "Google sign-in", dropped by version 2
    version 2 -DROPS-> part "Google sign-in" <-SERVES- work "Google sign-in" <-TOOK- theo-codex-1
  The query (with $v = 'version-maya-2', $frontier = the parts just found):
    MATCH (c:Choice)-[:PART_OF]->(p)
    ...
```

and its last lines:

```
HEARD LATE version 2: 1 of 5 helpers
  theo-codex-1: heard at 11:08:00, 6 min after the change
  The query (with $v = 'version-maya-2'):
    ...

5 of 5 helpers with work sorted; 5 of 5 have heard version 2
```

## What happens in the example

Maya first signed "Volunteers pick food-bank shifts on a calendar, in an app." Then she signs version 2: "Volunteers sign up by text message, not in an app." It drops Calendar view, "Drag-to-swap" (which sits under Calendar view) and Google sign-in. `./try` sorts the five helpers:

- **Stop (2 of 5):** priya-claude, working on "Drag-to-swap", and theo-codex-1, working on "Google sign-in". Their tasks no longer exist in version 2.
- **Warned (2 of 5):** maya-opencode, because "Reminders" needs "Google sign-in", which is dropped; and priya-claude-2, because its "Dashboard" work changed `app.py`, a file that the dropped "Drag-to-swap" and "Google sign-in" work also changed.
- **Carries on (1 of 5):** theo-codex-2, working on "Shift tables", which version 2 keeps.
- **Has not heard (0 of 5):** all five have heard version 2 by the end of the example.
- **Heard late (1 of 5):** theo-codex-1 heard version 2 at 11:08:00, six minutes after Maya signed it at 11:02:00; the other four heard seven seconds after. A hearing 30 seconds or more after the signing counts as late. The example ends with that one helper hearing six minutes late.

For each answer the report prints the path the change travels, from the version to the helper, and the Cypher query that found it. Stop, warned, carry on, not heard and heard late overlap (one helper can be in two of them), so the counts add to more than 5; each count is "of 5 helpers".

The example's records are saved and scripted: they are real signed records played through the real gatekeeper, but the helpers are not live AI sessions, and Maya's passkey is a software key made for the example. The times in it are scripted.

## How it uses Relate

- **An embedded store on each laptop.** Each copy folder holds a Relate directory store (`graph/`) opened through `relate.connect`. The gatekeeper is the only program that opens it for writing. Code: `src/gatekeeper/store.py`; notes on what was checked about Relate: [docs/relate-notes.md](docs/relate-notes.md) and [checks/README.md](checks/README.md).
- **Cypher for the answers.** The sorting (who stops, who is warned, who carries on, who has heard) is a set of read-only Cypher queries, each starting with `MATCH`, in `src/gatekeeper/sorting.py`. The light's path (the path a signed change travels from the version to a helper, which lights once that helper has heard) is rebuilt by asking one link at a time. Every answer `./try` prints shows the query behind it. The list of queries: [docs/sorting.md](docs/sorting.md).
- **Relate's live read-only server for the page's data.** `src/gatekeeper/pagedata.py` starts `relate serve --mcp stdio --read-only=live` as a child process and sends every read through it, so the page's data layer never opens the store for writing and follows the gatekeeper's writes a fraction of a second behind. `src/gatekeeper/pageserver.py` serves the answers as JSON on `127.0.0.1`. See [docs/page-data.md](docs/page-data.md).
- **Kinds read from a file.** What kinds of item exist, their fields and the links allowed between them are read from a TOML file (`kinds/team.toml` for the example team, `kinds/shop.toml` for a made-up shop). Each copy keeps its own and checks everything by it. See [docs/kinds.md](docs/kinds.md).
- **The index.** The graph holds one index on `id` for each kind, so finding an item by its id does not look at every item. [docs/sync.md](docs/sync.md) records the measured effect (8.3 ms against 0.34 ms for one lookup among 10,000 items, on one laptop).

## How it works

Each part below is short; the doc has the full rules.

- **The gatekeeper is the only writer.** Helpers never write. They ask the gatekeeper, which checks the helper's permission slip, applies the write and keeps it as a signed record in a change log. [docs/gatekeeper.md](docs/gatekeeper.md), [docs/slips.md](docs/slips.md), [docs/permissions.md](docs/permissions.md).
- **Signed records, synced between copies.** Each laptop writes its own records to a shared folder and reads the others'. A receiving copy checks every record's signature and permission again before it replays it, and a record whose signature fails is stopped on arrival and never kept. Only a record with a valid signature that fails its permission slip becomes a Refusal item in the graph, so "why was this refused?" is a query. [docs/sync.md](docs/sync.md), [docs/refusals.md](docs/refusals.md). Two copies that change the same field while apart produce a clash that waits for the owner: [docs/clashes.md](docs/clashes.md).
- **The waiting rule.** A record waits until the copy has read everything its writer had read, so records that arrive in any order end the same. Nothing is refused for arriving early. [docs/sync.md](docs/sync.md).
- **A signed change, with a passkey.** A person's change is one exact statement, signed with their passkey. Every copy checks the signature against the key in the person's owner-signed slip, and a helper cannot sign one. [docs/changes.md](docs/changes.md), [docs/passkeys.md](docs/passkeys.md).
- **The hooks and the one switch with three settings.** For Claude Code, `src/gatekeeper/hooks.py` makes each session an Agent in the graph, records the files it changes, and lets it hear a signed change at its next step. The switch is set at install: `record` (record only), `tell` (record and tell, never block) or `stop` (also refuse a stopped helper's next tool call). Only a person's signed words travel to a helper as sentences; file names and task titles are shown as plain names, cut short. [docs/hooks.md](docs/hooks.md).
- **The gatekeeper that stays running.** `up` opens the copy once, holds it, syncs every 5 seconds and answers the hooks on a local socket. If it is down, the hooks let work through and note what they would have recorded; `up` takes the notes in when it is back. After a crash it rebuilds the graph from the signed log. [docs/always-on.md](docs/always-on.md).
- **The three labels.** For each piece of work under a signed version: built before the change, built before the helper heard, or built after it heard. They are worked out from the change log when asked, never decided on arrival. [docs/labels.md](docs/labels.md).
- **The dark line.** The failure in the demo is made on purpose with `gatekeeper.darkline`; the rest is the product as it runs. One helper misses a signed change (its own program is ended, or its laptop's gatekeeper is killed), its line of light stays dark in the page's data (`pagedata.py` marks each helper's line dark or lit) and in the app's Graph screen, and the work it does meanwhile is labelled "built before it heard". [docs/darkline.md](docs/darkline.md).
- **Reset and replay.** A session's signed records can be saved, played again into a fresh copy at a chosen pace, and put back to the start. That is how `./try` works. [docs/replay.md](docs/replay.md).

## Tested by us, and not yet

"Tested by us" holds only what a test or a recorded check shows, with where the evidence is. "Not yet" holds what is not built or has not been tested.

### Tested by us

| What | Evidence |
| --- | --- |
| `./setup` then `./try` from a fresh `git clone`: on macOS arm64 and in `python:3.12-slim` containers (Linux x86_64 and Linux arm64), all on 2026-11-28; a second `./setup` changed nothing; `./try` output identical to the main checkout's | `checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`, `docs/install.md` |
| A wrong download is caught: a wrong SHA256 leaves no `.tools/relate` | `tests/test_setup_script.py` |
| Relate: a reader beside the writer, a second writer's "storage locked" error, a read-only live server that follows a writer (within about 0.25 s), the seven write shapes in Cypher (relate-db and `relate` 1.3.0) | `checks/output/a_writer_and_readers.txt`, `b_write_conflict.txt`, `c_mcp_follows_writer.txt`, `e_cypher_shapes.txt` (`checks/README.md`) |
| `./try`, `./try whatif` (saves nothing), `./try --pace` | `tests/test_try.py` (the message), `tests/test_sorting.py::test_what_if_leaves_the_graph_exactly_as_it_was` (the store is unchanged), `tests/test_session.py`; each command was also run by hand on 2026-11-28 |
| The sorting: stop, warned, carry on, heard, with the path for each | `tests/test_sorting.py`, `tests/test_try.py` |
| The signed change: every check on the laptop, on arrival and on replay; a helper cannot sign one | `tests/test_changes.py` (with software passkeys) |
| The passkey signature check: each step of `verify_assertion`, with one changed character refused | `tests/test_passkeys.py` (software passkeys) |
| Syncing, the waiting rule, three copies reaching the same graph and the same labels in 24 arrival orders | `tests/test_sync.py`, `tests/test_three_copies.py` |
| Clashes and settling | `tests/test_clashes.py`, `tests/test_clash_convergence.py`, `tests/test_clash_wiring.py` |
| The three labels | `tests/test_labels.py` |
| `up`: serving the hooks, heard records surviving a kill (5 times), a graph that differs after a kill rebuilt from the log | `tests/test_always_on.py` |
| The hooks, fed Claude Code's hook JSON against a real running `up`: `record`, `tell` and `stop` settings, guarded settings, work noted while the gatekeeper is down | `tests/test_hooks.py` |
| The dark line, both kinds (a helper's program ended, the gatekeeper killed), five runs each in fresh folders, with every process the scene started gone afterwards | `tests/test_darkline.py` |
| The page's data layer and server, answering through Relate's real read-only server | `tests/test_pagedata.py`, `tests/test_pageserver.py` |
| The app's write routes, with a software passkey: draft, preview, challenge, sign, admission, each refusal, and that the page server holds no key and no file open for writing | `tests/test_app_writes.py` |
| The Notes assistant's suggestions, with a stand-in for Anthropic: the rules every suggestion must pass (on shared fixtures), the request's shape, each failure ending as one plain line without the key, the page server's four routes and the suggestions folder, the key, relay and none sources, and that the relay's copy of the contract is byte-identical. No real model is called | `tests/test_assistant.py`, `tests/fixtures/assistant/`, `docs/assistant.md` |
| The relay (`relay/`), run locally in `node` with a stand-in for Anthropic and a fake Cloudflare environment: what it accepts and refuses, its limits (100 a day, 10 an hour per address), the same rules on the same fixtures, and that no key reaches a log or an answer. It needs `node`; it is not part of pytest or Modal | `relay/test/relay.test.mjs` (`node --test relay/test/*.test.mjs`), `relay/README.md` |
| The app's frame, five screens (Product, the page for one change, AI helpers, New change, Notes) and the Graph's links to other screens, run in `node` against made-up answers that hold the saved example's values. They need `node` and skip without it, so they run on the Mac, not on Modal | `tests/test_pageserver.py` (the frame), `tests/test_screen_product.py`, `tests/test_screen_change.py`, `tests/test_screen_helpers.py`, `tests/test_screen_new.py`, `tests/test_screen_notes.py`, `tests/test_screen_graph_links.py` |
| Writing and signing in the app, in headless Chromium with Chromium's virtual authenticator in place of a fingerprint reader: a passkey made through the page, the owner's three commands, three versions signed in New change, and `/api/changes` agreeing with what was written. The tool prints one `ok:` line for each check and exits 0 only when all pass. The run on `main` at e933d85 on 2026-12-01 passed every check and exited 0 | `tools/app-check/sign_check.py` (`tools/app-check/README.md`), `checks/output/app-check-2026-12-01.txt` |
| A still picture of each screen on the saved example, 48 seconds after the signing (Product, a part, a change, AI helpers, Graph, Notes, New change, and Product before the change), taken by the app's own pages in headless Chromium; the tool exits 0 only when all eight are taken and the page console has no error. It does not compare them with the design; no saved pictures are in the repo. The run on `main` at e933d85 on 2026-12-01 took the first seven (New change was added after it), had no page console error, exited 0 and left nothing running | `tools/screen-stills/stills.py` (`tools/screen-stills/README.md`), `checks/output/screen-stills-2026-12-01.txt` |
| **A real Claude Code helper heard a signed change.** Claude Code in the desktop app, Haiku model, one helper in one working folder on one Mac, hooks in the `tell` setting, on 2026-11-28. The helper took a task, wrote `one.txt`, and a watcher script (not a person) signed version 2 in Maya's name, with a software passkey held in memory, the moment `one.txt` appeared (`tools/hooks-real-check/desktop_check.py`). The helper heard Maya's sentence word for word and its Heard record was made. | The saved files `check.txt`, `session-events.txt`, `signed.json` and `settings.local.json` in `checks/output/hooks-real-check-2026-11-28/`. `tools/hooks-real-check/desktop_check.py` makes the same check again. |
| Time in that real check: **about 5 seconds** from signing (22:18:27 UTC; `signed.json` shows the same moment as 14:18:27 Pacific time) to the Heard record (22:18:32 UTC). Of the 5 seconds, 4.5 were the hook itself running. The hooks themselves took 13.2 seconds at the session's start and 4.5 seconds after a tool call. | `checks/output/hooks-real-check-2026-11-28/` |

How much each covers: the real hooks check covers 1 helper, in the `tell` setting, so the helper heard and chose to stop; the hooks did not block it. The `stop` setting, which refuses a tool call, is tested with hook JSON in `tests/test_hooks.py`, not with a real Claude Code session. The tests of the whole example use scripted helpers.

The tests above are in `tests/`; run them with `.venv/bin/python -m pytest -q`. That run leaves out the `realtime` tests, which measure the real clock (`.venv/bin/python -m pytest -m realtime`, on a quiet machine). The whole suite was run on Modal (Linux x86_64, 6 containers, each with `./setup` and the real Linux `relate` program) at commit `0706f87`: 1302 passed, 1 deselected (the one `realtime` test), in `checks/output/full-suite-modal-2026-11-29-021831Z.txt`; the same count passed on the Mac (1302 passed, 1 deselected). `checks/README.md` lists the Linux differences the first Modal runs found. The `realtime` test was not run on Modal.

### Not yet

| What | Where it is stated |
| --- | --- |
| Windows | `docs/install.md` |
| An Intel Mac (macOS x86_64): the release file is listed in `./setup` but was never run | `docs/install.md` |
| Linux on real hardware (the Linux runs were in containers on an Apple silicon Mac); Linux other than Debian | `docs/install.md` |
| The release's signature file (`SHA256SUMS.sig`) is not checked: `SHA256SUMS` catches a damaged or swapped download, not who published the release | `docs/install.md` |
| Codex's and OpenCode's hooks: there are none here; those helpers show as Agents only when something else records them | `docs/hooks.md` |
| Syncing through a private git repository: the copies swap records through a shared folder | `docs/sync.md` |
| Two real laptops: the tests and the scene run several copies on one Mac | `tests/test_three_copies.py`, `tests/test_darkline.py` |
| Signing in the app with a real fingerprint reader: a run on one is not recorded; the app has been checked only with Chromium's virtual authenticator | `tools/app-check/README.md`, `docs/passkeys.md` |
| A real model call: no Anthropic key was on the build Mac, so the assistant has only answered through a stand-in. How Claude answers (quality, whether its quotes are exact, time, cost) and the request against the real service are untested | `docs/assistant.md` |
| The relay deployed: it has run only in tests; nothing has touched Cloudflare. The steps are written for the owner | `relay/README.md`, `docs/assistant.md` |
| Notes' own unsigned sections ("Who it is for", "Not decided yet"), a suggestion's edits shown as added lines like a code editor, the assistant's chat and "Add a picture": not built. Notes shows what has been signed | `docs/app-screens.md` |
| Pictures on Product: the screen draws none | `docs/app-screens.md` |
| The Graph with a part pressed (pressing a part draws nothing different) and the Graph before a change is signed (it shows only "No change signed yet.") | `docs/app-screens.md` |
| A picture of the AI helpers screen six minutes after the signing, when theo-codex-1 hears: no picture is taken then. `tests/test_screen_helpers.py` runs the screen on made-up answers in which every helper has heard (theo-codex-1 at 360 seconds) and checks the Not heard chip is then empty | `tests/test_screen_helpers.py` |
| Everything the app draws that does nothing when pressed: search (the box and the side bar's button), the side bar's pencil button, the braces button, the Graph's filter chips and zoom box, "Show me around", "Command menu", "Copy a message for ...", "See how it came to this version", "See what it reaches", the change page's three-dot button, Parts tab and "All N parts", and the keyboard labels ("C" on every "New change" button, "↵" on "Open <helper>" and on the Graph's "Open change" and "Open helper", "G G" on "See it in the Graph") | `docs/app-screens.md`, "Drawn but does nothing yet" |
| A real Touch ID (or other device) passkey: only software passkeys are tested. The device check page `tools/passkey-check/` exists but a run on a real fingerprint reader is not recorded | `docs/passkeys.md` |
| A real Claude Code helper in the `stop` setting, and real helpers on two laptops | `checks/README.md` row (g) |
| `tools/hooks-real-check/run.sh` (the `claude -p` version): its last run failed at login before any helper ran a step, so it shows nothing | `tools/hooks-real-check/output/real-check.txt` |
| A run with no network after the first `./setup` | `docs/install.md` |

## What signing stops and does not stop

A person signs a change with a passkey. This is what that does and does not protect against (from [docs/passkeys.md](docs/passkeys.md)).

### What it stops

**Stops:** a helper signing a change on its own (every copy accepts one only with a signature from the person's passkey, checked against the key in their owner-signed slip; the passkey's private key is in no file on the laptop, and each use needs the person's fingerprint, device password or PIN); moving or reusing a signature (it covers the exact change; sending it twice changes nothing); a changed record (one changed character and every copy refuses it); use from other websites (the passkey works only on pages at `localhost`).

### What it does not stop

**Does not stop:** a helper that changes what the person sees or signs, by editing the page or the program that serves it, or by running its own page on any localhost port (the fingerprint prompt does not show the sentence, and the result carries a real signature every copy accepts); a helper on a laptop that holds the owner's key as a plain file (it can admit a made-up person and sign as them, and settle clashes); a helper running while a person is admitted (the slip may hold the helper's key instead of the passkey; nothing in a passkey proves it is in a fingerprint reader); anyone else who can pass the person's device check (someone else enrolled on the device, the device password, or the person's other devices if the passkey syncs); on a laptop where a helper changed the gatekeeper, that laptop's page and helpers can be shown changes nobody signed (other laptops refuse them); a copied passkey (the counter inside each record's authenticator data is never read); the example team's passkeys are software keys made for the example; a helper stopping the copy from working.

## Limits

- **One passkey per person for now.** A person's slip holds one `passkey`, one `credential` and one `origin`. [docs/slips.md](docs/slips.md).
- **The hooks cover Claude Code only.** [docs/hooks.md](docs/hooks.md).
- **Hooks are a guard, not a wall.** A helper determined to get round a hook can run its own tools outside Claude Code, edit files through a path the guard's text checks do not see, or end the hook's process. The gatekeeper's own checks (slips, signatures) are the boundary. [docs/hooks.md](docs/hooks.md).
- **A change is heard at the next step.** A change signed after a helper's last step is heard at its next step; nothing interrupts a step in progress. A helper with several tasks takes the most serious answer, so a later task does not clear an earlier stop. [docs/hooks.md](docs/hooks.md).
- **Changed files made by Bash are recorded on a best-effort basis**, only when Claude Code reports the changed files. [docs/hooks.md](docs/hooks.md).
- **Hooks are installed into the working folders that exist when `install` runs**; a working folder added later has none until `install` is run again. [docs/hooks.md](docs/hooks.md).
- **The owner's key.** Settling clashes and signing slips use the owner's private key, kept encrypted with a passphrase. A passphrase stops a helper that only reads files, not one that reads what the owner types. People are admitted while no helper runs. [docs/gatekeeper.md](docs/gatekeeper.md), [docs/slips.md](docs/slips.md).
- **Clashes.** If two copies each settle the same clash while apart, the graphs stay different; a clash is meant to be settled on one copy and swapped. The other known limits are in [docs/clashes.md](docs/clashes.md).
- **Starting takes as long as the log.** Opening a copy replays its whole change log: about 12 seconds at 2,033 entries and 107 seconds at 11,646, which is why `up` opens the copy once. [docs/always-on.md](docs/always-on.md).
- **Relate's own limits.** A directory store is for one writing process (read-only opens are the exception) and the whole graph must fit in memory. [docs/relate-notes.md](docs/relate-notes.md).
- **Record size.** A record whose line would be over 1,000,000 bytes is refused, because no other copy could read it. [docs/gatekeeper.md](docs/gatekeeper.md).
- **The page servers** (`tools/passkey-check/` and `pageserver`) refuse requests from other websites; they do not stop other programs on the laptop, which can send any header. [docs/page-data.md](docs/page-data.md), [docs/passkeys.md](docs/passkeys.md).
- **Install:** the limits in "Not yet" above, with their detail, are in [docs/install.md](docs/install.md).

The sorting report, the labels and the page's data answers say how much they cover (not every line the product prints does), for example "5 of 5 helpers with work sorted; 5 of 5 have heard version 2".

## Outside tools

Relate (the graph database, run on each laptop), Python packages from PyPI, Node for the app's screen tests, Chromium for the tools that take pictures and check signing, and, for the Notes assistant only, Anthropic's API (the model named in `src/gatekeeper/assistant_contract.json`) and Cloudflare Workers for the relay (switched off: not deployed and not used by the app; a judge uses their own Anthropic key). The assistant sends what a person pastes, with the product's signed state, to Anthropic. [docs/assistant.md](docs/assistant.md).

## AI use and reused code

Claude Code (Anthropic) was used to plan, build and review this project; the app also calls Anthropic's Claude at run time, only for the Notes assistant's suggestions; the details, and what was and was not reused, are in [DISCLOSURES.md](DISCLOSURES.md).

## Licence

No licence has been chosen yet.
