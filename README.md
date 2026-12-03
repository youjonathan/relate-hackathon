# relate-hackathon

When a person signs a change, every AI helper on every laptop hears at its next step what it means for its own task, and the graph shows who has heard, who has not, and which work was built before each helper heard, even after a crash.

It is for a team of 3-4 people who each have their own AI agents, or one person with many, where working that way is not optimized for prototyping and iterating quickly while still building efficiently.

This is an entry in the Relate by Neo4j hackathon. It is built on Relate, the embedded graph database: every laptop keeps its own graph store, and one program, the gatekeeper, is the only thing that writes to it.

**Two things to know first.** In the saved example the helpers are scripted records played through the real gatekeeper, not live AI sessions; one real Claude Code helper was checked separately ([evidence](docs/evidence.md)). And the app's page loads its typeface from Google Fonts over the network.

## Use case

The story used throughout is a small team: Maya, Theo and Priya are building Shift Match, which a food bank uses to fill its volunteer shifts. Their AI helpers (Claude Code, Codex, OpenCode) each work on one task. Maya changes her mind, and the question is who needs to know, and what it means for each of them.

The problem: when someone changes their mind, a helper keeps building the old thing, and nobody can see who has heard. The relationships that carry the answer: a signed version drops parts; a part sits under or needs another part; a helper's work serves a part; a helper took that work; and a helper heard the version (or has not).

## How it uses Relate

- Mode: directory
- Why this mode:
  - One program, the gatekeeper, is the only thing that writes the store (`src/gatekeeper/store.py`); everything else only reads it.
  - A reader can open a directory store while its writer holds it, and a single-file `.rl` store refuses a reader while a writer holds it: [docs/relate-notes.md](docs/relate-notes.md), "Opening a directory store" (the directory half checked in [checks/output/a_writer_and_readers.txt](checks/output/a_writer_and_readers.txt)), and Relate's page [choose a store layout](https://relatedb.ai/docs/guides/storage/choose-a-store-layout), which says "a `--read-only` open of a directory works beside its writer, and a `.rl` file refuses it". Following a store live (`--read-only=live`) is the command-line program's option; the app's page uses it ([docs/relate-notes.md](docs/relate-notes.md), [checks/output/c_mcp_follows_writer.txt](checks/output/c_mcp_follows_writer.txt)).
- What the graph models: the team's ideas and each signed version of one (who signed it and what it replaces); the parts (`Choice`) a version is made of, which part sits under or needs which, and which parts a version drops; the work a helper (`Agent`) took, which part it serves and which files it changed; and each helper's `Heard` record and `SaidBack` line for a version. The links are `OF`, `REPLACES`, `SIGNED_BY`, `PART_OF`, `DROPS`, `NEEDS`, `SERVES`, `TOOK`, `CHANGED`, `HEARD`, `SAID` and `WORKS_FOR` (`kinds/team.toml`). The gatekeeper adds its own items for permissions, refusals and clashes (`src/gatekeeper/schema.py`).

## Setup and run

Needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo.

```
./setup
./try
```

The first result is the report of what Maya's signed change means for each helper: its first section is `STOP: 2 of 5 helpers`, and it ends `5 of 5 helpers with work sorted; 5 of 5 have heard version 2`. More under "Try it" below.

## Where the data lives

`demo/store/graph` is the played example's Relate store, committed in this repo. `demo/store/make_store.py` makes it again, and a test keeps it in step with the saved example. After `./setup`, the first query of "Look at the graph" runs on it:

```
export DO_NOT_TRACK=1
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (v:Version {id: 'version-maya-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+------------------------------------------------------+------------------+
| sentence                                             | dropped          |
+------------------------------------------------------+------------------+
| "Volunteers sign up by text message, not in an app." | "Calendar view"  |
| "Volunteers sign up by text message, not in an app." | "Google sign-in" |
+------------------------------------------------------+------------------+
```

On a real laptop each copy's store is `<copy folder>/graph` ([docs/gatekeeper.md](docs/gatekeeper.md)).

## Words used here

- **Gatekeeper:** the one program that writes to a laptop's graph. Helpers ask it; it checks, writes and keeps a signed record.
- **Slip:** a permission slip, a small signed file saying what one helper may change.
- **Kinds:** a file that says what kinds of item exist (parts, work, helpers), their fields and which links are allowed between them.
- **Passkey:** the key a person signs a change with, held by their device (a fingerprint reader, a PIN). In the example it is a software key made for the example.
- **Copy:** one laptop's folder holding its graph, its change log and its keys. Copies swap signed records through a shared folder.

## What you will see

- `./try` prints who must stop, who is warned, who carries on and who has not heard Maya's signed change, with the path the change travels and the Cypher query behind each answer. It also prints each helper's own line about the change (SAID BACK), then the demo check (DEMO): for the example's four demo steps, which work, which need running again and which a cut broke.
- `KEEP=1 ./try` leaves the Relate store on disk, so you can open it yourself and ask the same questions with the `relate` program.
- The app, on a played example, has a screen for the product, each change, the AI helpers, notes, the demo check ("Can we demo right now?": each demo step as worked, run it again, never run or broken by a cut) and the graph with a line of light from the change to each helper that has heard it. AI helpers and the page for one change show a helper's own line as `Said back: “…”`. In the example the two lines, from Priya's two Claude Code helpers, are written by the example's script (`demo/sessions/make_example.py`), not by a real helper.

## For reviewers: two minutes

1. `./setup`, then `./try` (`./try` took 0.66 s on a Mac with the files cached and 2.4 s in a fresh clone, at commit `318e520`: [checks/output/try-timing-2026-12-03.txt](checks/output/try-timing-2026-12-03.txt)).
2. `KEEP=1 ./try`, then the five `relate` queries under "Look at the graph" below: the same answers, from the store.
3. `.venv/bin/python -m pytest -m quick` (1007 passed in 118.07 s at commit `17733e8`: [checks/output/quick-2026-12-03.txt](checks/output/quick-2026-12-03.txt)).
4. Open the app on the played example ([docs/try-more.md](docs/try-more.md)) and look at Product, AI helpers and Graph.
5. What was not done is in "Not yet" below and in [docs/evidence.md](docs/evidence.md).

## Try it

```
./setup
./try
```

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. It needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo, nothing system-wide. Machines it was run on and the steps: [docs/install.md](docs/install.md).

`./try` plays a saved example session (Maya, Theo and Priya's weekend) into a fresh temporary copy, prints what Maya's signed change means for each helper, and removes the copy. It took 0.66 seconds on a Mac with the files cached and 2.4 seconds in a fresh clone, at commit `318e520` ([checks/output/try-timing-2026-12-03.txt](checks/output/try-timing-2026-12-03.txt)). The start of its output:

```
Version 2 (the current version of Shift Match), signed by Maya: "Volunteers sign up by text message, not in an app."
It drops: Calendar view, Drag-to-swap, Google sign-in.

STOP: 2 of 5 helpers
  priya-claude (work: "Drag-to-swap"): its work serves "Drag-to-swap", dropped by version 2
    version 2 -DROPS-> part "Calendar view" <-PART_OF- part "Drag-to-swap" <-SERVES- work "Drag-to-swap" <-TOOK- priya-claude
  theo-codex-1 (work: "Google sign-in"): its work serves "Google sign-in", dropped by version 2
    version 2 -DROPS-> part "Google sign-in" <-SERVES- work "Google sign-in" <-TOOK- theo-codex-1
```

The whole example, with the warned, carry-on, not-heard and heard-late answers: [docs/example.md](docs/example.md). Other ways to run it (`./try whatif`, `./try --pace 20`, the app): [docs/try-more.md](docs/try-more.md).

### The Notes assistant needs your own Anthropic key

The assistant on the Notes screen calls Anthropic's API; the provider is Anthropic and the model is `claude-opus-5-5` (named in `src/gatekeeper/assistant_contract.json`). Enter your key in the terminal, before you start the page server, in the same terminal (the first line is a placeholder; put your own key in it):

```
export ANTHROPIC_API_KEY="sk-ant-...your key..."
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/maya" --person maya
```

`ROOT` must be a new or empty folder (`play` refuses a folder that holds anything it did not make). Then open http://localhost:8770/ (add `--port N` if 8770 is busy). The key stays on your laptop: only the page server reads it, it is never sent to the browser and never saved in a file. Each suggestion is one call to Claude, paid on your key. Without a key everything else works, and Notes says the assistant is not connected. The relay (a Cloudflare Worker that could hold a key for you) is switched off: it is not deployed and the app does not use it. No key is in this repository. No real call to the model has been made yet; the pictures below marked "stand-in" come from a stand-in for Anthropic. Details: [docs/assistant.md](docs/assistant.md).

### Use it on your own project

After `./setup`, stand in your project's folder (the one your AI helpers work in) and run the repo's `start` by its path, for example `~/Projects/relate-hackathon/start`. In one run it:

- makes your owner key, protected by a passphrase you type, and your own copy of the kit, kept outside your project;
- opens the app, where you make your passkey, and shows the same fingerprint on the terminal for you to compare with the page's;
- admits that passkey only after you confirm its fingerprint with `yes` (with several requests for your name, after you also type the first four characters of the one your page shows), starts the page server and the always-on gatekeeper, and puts the hooks in every working folder of your project.
- offers, once, to add one sentence to your project's `CLAUDE.md`, because a helper records its own reading of a signed change (`say-back`) only when the project's instructions ask: 0 of 4 real helpers did without it, 4 of 4 with it (`docs/evidence.md`, "Real helpers and saying it back", commit `7aead88`). It adds it only on `yes` or `y`; to add it by hand, paste this as its own paragraph and commit it: "When the hooks tell you about a signed change, record in one line, with the say-back command they name, what the change means for your task."

It signs nothing for you: the first version of your idea is yours to write and sign in the app, with your fingerprint. Running it again is safe: it asks nothing and changes nothing that is already in place. To stop everything it started, run it again with `--stop`. All of it: [docs/start.md](docs/start.md). It was run end to end on a MacBook (Apple M5, macOS 26.6.2) on 2026-12-03, at commit `336724a`, with `tools/start-check/start_check.py` (every check passed), which uses Chromium's virtual authenticator, not a real fingerprint reader; what was not tested is in [docs/install.md](docs/install.md).

## Look at the graph

`./try` keeps nothing, so keep a copy and open its Relate store with the `relate` program that `./setup` put in `.tools/`.

```
KEEP=1 ./try
```

It prints one line, `kept: <folder>`, on the error stream before the report (for example `kept: /var/folders/fp/.../T/try-mglndxut`). The copy is `<folder>/maya` and its Relate store is `<folder>/maya/graph`. Set it, and open it read-only:

```
COPY="<folder>/maya"       # the folder after "kept:", then /maya
export DO_NOT_TRACK=1      # the relate program sends usage metrics otherwise
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (v:Version {id: 'version-maya-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+------------------------------------------------------+------------------+
| sentence                                             | dropped          |
+------------------------------------------------------+------------------+
| "Volunteers sign up by text message, not in an app." | "Calendar view"  |
| "Volunteers sign up by text message, not in an app." | "Google sign-in" |
+------------------------------------------------------+------------------+
```

That is one link followed: from Maya's signed version to the parts it drops. (A third dropped part, "Drag-to-swap", sits under "Calendar view" and is dropped through a second link, `PART_OF`.) The next three queries follow the links to the helpers. Each is a simplified form of a query in `src/gatekeeper/sorting.py`; `./try` prints the full ones.

**Who stops:** helpers whose work serves a dropped part or a part under one (`DROPS`, then `PART_OF` any number of steps down, `SERVES`, `TOOK`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-maya-2'})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, w.title AS work ORDER BY helper"
```

```
+-----------------------+------------------+
| helper                | work             |
+-----------------------+------------------+
| "agent-priya-claude1" | "Drag-to-swap"   |
| "agent-theo-codex1"   | "Google sign-in" |
+-----------------------+------------------+
```

**Who is warned:** helpers whose work serves a part that needs a dropped part (`NEEDS`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-maya-2'})-[:DROPS]->(d:Choice)<-[:NEEDS]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, c.title AS needs, d.title AS dropped ORDER BY helper"
```

```
+-----------------------+-------------+------------------+
| helper                | needs       | dropped          |
+-----------------------+-------------+------------------+
| "agent-maya-opencode" | "Reminders" | "Google sign-in" |
+-----------------------+-------------+------------------+
```

(`./try` also warns a second helper, because its work changed a file that dropped work also changed: that uses the `CHANGED` link and is in the full query.)

**Who has heard, and when:** a helper hears when a `Heard` record points `OF` the version.

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: 'version-maya-2'}) RETURN a.id AS helper, h.at AS heard_at ORDER BY heard_at, helper"
```

```
+-----------------------+------------------------+
| helper                | heard_at               |
+-----------------------+------------------------+
| "agent-maya-opencode" | "2026-11-28T11:02:07Z" |
| "agent-priya-claude1" | "2026-11-28T11:02:07Z" |
| "agent-priya-claude2" | "2026-11-28T11:02:07Z" |
| "agent-theo-codex2"   | "2026-11-28T11:02:07Z" |
| "agent-theo-codex1"   | "2026-11-28T11:08:00Z" |
+-----------------------+------------------------+
```

Maya signed at 11:02:00 (UTC, as all the example's times are), so `agent-theo-codex1` heard six minutes late. (The store's ids are `agent-priya-claude1`; `./try` prints them as `priya-claude`.) **What the helpers said back:** a Claude Code helper that has heard a version may record one line in its own words, a `SaidBack` item (`docs/hooks.md`, "Saying it back").

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(:Version {id: 'version-maya-2'}) RETURN a.id AS helper, s.at AS said_at, s.line AS line ORDER BY said_at"
```

```
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
| helper                | said_at                | line                                                                                                                                   |
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
| "agent-priya-claude1" | "2026-11-28T11:02:19Z" | "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are."                           |
| "agent-priya-claude2" | "2026-11-28T11:02:24Z" | "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py and listing volunteers by phone number." |
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
```

The two lines are written by the example's script, not by a real helper. When you are done, remove the folder that `KEEP=1` kept: `rm -rf "<folder>"`.

The same queries run on the committed `demo/store/graph` without `KEEP=1` (set `COPY` aside and use `--database demo/store/graph`). The commands as written above, and the first query of "Where the data lives", run on `demo/store/graph` at commit `c737674`, with their output: [checks/output/look-at-the-graph-store-2026-12-03.txt](checks/output/look-at-the-graph-store-2026-12-03.txt). The five commands run on a `KEEP=1` copy, as run at commit `da05e1a`: [checks/output/look-at-the-graph-2026-12-03.txt](checks/output/look-at-the-graph-2026-12-03.txt).

## 1. Relate and connected context

The graph is the product, not a store beside it. What a signed change means for a helper is a path through links (`DROPS`, `PART_OF`, `NEEDS`, `SERVES`, `TOOK`, `CHANGED`, `HEARD`), found by read-only Cypher queries that `./try` prints beside each answer.

- **An embedded store on each laptop,** written only by the gatekeeper, which opens it with `relate.connect` (`src/gatekeeper/store.py`); other commands open it read-only (`src/gatekeeper/cli.py`, `src/gatekeeper/trycmd.py`).
- **Cypher for the answers:** the sorting is a set of read-only queries in `src/gatekeeper/sorting.py` ([docs/sorting.md](docs/sorting.md)).
- **Relate's live read-only server** (`relate serve --mcp stdio --read-only=live`) feeds the app's page, so the page never opens the store for writing (`src/gatekeeper/pagedata.py`, [docs/page-data.md](docs/page-data.md)). Checked: [checks/output/f_readonly_server_writes-mac.txt](checks/output/f_readonly_server_writes-mac.txt).
- **Kinds read from a file:** the graph's item and link kinds come from a TOML file ([docs/kinds.md](docs/kinds.md)).
- **An index** on `id` for each kind (the measured effect of one lookup by id is in [docs/sync.md](docs/sync.md)).
- What was checked about Relate itself: [docs/relate-notes.md](docs/relate-notes.md), [checks/README.md](checks/README.md). More on how the pieces work: [docs/how-it-works.md](docs/how-it-works.md).

## 2. Functionality and completeness

What works, each with its evidence in [docs/evidence.md](docs/evidence.md):

- **The sorting:** stop, warned, carry on, not heard, heard late, with the path and query for each (`tests/test_sorting.py`, `tests/test_try.py`).
- **The gatekeeper:** permission slips, signed records, refusals that become items in the graph, syncing between copies in any order, clashes the owner settles (`tests/test_gatekeeper.py`, `tests/test_sync.py`, `tests/test_clashes.py`).
- **A signed change:** one exact statement, signed with a passkey and checked on every copy (`tests/test_changes.py`, `tests/test_passkeys.py`, with software passkeys).
- **Hooks for Claude Code,** a gatekeeper that stays running, and the dark line (one helper made to miss a signed change on purpose): `tests/test_hooks.py`, `tests/test_always_on.py`, `tests/test_darkline.py`. One real Claude Code helper heard a signed change in about 5 seconds (signed at 22:18:27 UTC, `Heard` record at 22:18:32 UTC; `checks/output/hooks-real-check-2026-11-28/`, saved at commit `9f96a83`). Saying it back, checked on 2026-12-03 with 4 real helpers (2 haiku, 2 sonnet): from the hooks' statement alone 0 of 4 recorded a line; with one standing line in the project's `CLAUDE.md`, 4 of 4 did (`tools/hooks-real-check/output/say-back-*.txt`, saved at commit `691cf6f`; [docs/evidence.md](docs/evidence.md)).
- **The app:** Product, a change, AI helpers, New change (with signing), Notes and the Graph, checked in `node` and in headless Chromium (`tools/app-check/`, `tools/screen-stills/`).
- **The tests:** quick set: 1007 passed in 118.07 seconds on the Mac at commit `17733e8` (`.venv/bin/python -m pytest -m quick`; [checks/output/quick-2026-12-03.txt](checks/output/quick-2026-12-03.txt)). Whole set on Modal at commit `e94b852`: 1612 passed, 245 skipped (they need `node`, which Modal's machines lack; they run on the Mac), 0 failed, 52 test files, 118 seconds wall clock (`checks/output/full-suite-modal-2026-12-03-171632Z.txt`). All figures and files: [docs/evidence.md](docs/evidence.md).

### Pictures of the app

The example's times are recorded in UTC (Maya signs at 11:02 UTC). The app shows each time in the browser's own time zone, so a judge in California sees 03:02, not 11:02; the pictures were taken with the time zone set to UTC.

Taken by `tools/screen-stills/stills.py` on the saved example, 48 seconds after Maya signed version 2, with theo-codex-1 not yet heard (how each was made: [docs/screens/README.md](docs/screens/README.md)). The first six are made with no model; the last two come from a stand-in for Anthropic, and no real model call has been made yet.

![Product: what the team is building, as signed](docs/screens/product.png)

Product.

![The page for one change](docs/screens/change.png)

The page for one change; under priya-claude and priya-claude-2 in its AI helpers list, each helper's `Said back` line.

![AI helpers: each helper, whether it heard, and when](docs/screens/helpers.png)

AI helpers, with theo-codex-1 selected: Priya's two Claude Code helpers show their own `Said back` lines (written by the example's script); the helpers with no line show nothing.

![Graph: the change and a line of light to each helper that has heard](docs/screens/graph.png)

The Graph.

![Notes](docs/screens/notes.png)

Notes.

![New change](docs/screens/new-change.png)

New change.

![Notes with a suggestion coming back](docs/screens/notes-assistant-standin.png)

Notes with the team's chat in the paste box, before Send. From a stand-in for Anthropic; no real model call has been made yet.

![New change filled in from a suggestion](docs/screens/new-suggested-standin.png)

New change filled from a suggestion, one row accepted. From a stand-in for Anthropic; no real model call has been made yet.

### Not yet

The full table, with where each item is stated: [docs/evidence.md](docs/evidence.md).

- A real model call: the Notes assistant has only answered through a stand-in; the relay is not deployed.
- Windows; an Intel Mac and Linux on real hardware were not run.
- Two real laptops: the tests and scenes run several copies on one Mac.
- Signing with a real fingerprint reader: only software passkeys and Chromium's virtual authenticator are tested.
- Codex's and OpenCode's hooks: there are none; hooks cover Claude Code only.
- A real Claude Code helper in the `stop` setting.
- Many things the app draws do nothing yet when pressed (search, filter chips, "Show me around" and others): listed in [docs/app-screens.md](docs/app-screens.md), "Drawn but does nothing yet".

## 3. Usefulness

The problem: on a hackathon team some people write code and some do not, and each person's AI helper builds from the last thing it was told. When someone changes their mind, a helper keeps building the old thing, and nobody can see who has heard.

It leans toward the people who do not write code: what the team is building is shown as parts in plain words, a change is a sentence a person signs, and each AI helper's screen says whether it has heard and what it heard. A helper cannot sign a change for a person. The example above is that story with five helpers. How the signing is protected, and what it does not protect against: [docs/limits.md](docs/limits.md).

## 4. Documentation and reproducibility

- **Install and run:** "Try it" above; every platform and what was not tried: [docs/install.md](docs/install.md). A fresh clone was checked at commit `edfabf0` on macOS arm64 and in Linux containers (amd64 and arm64), `./try` identical to the main checkout's (`checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`).
- **Tests:** quick set `.venv/bin/python -m pytest -m quick` (1007 tests, 118.07 seconds at commit `17733e8`, [checks/output/quick-2026-12-03.txt](checks/output/quick-2026-12-03.txt)); every test `.venv/bin/python -m pytest`, or on Modal `modal run checks/modal_tests.py` (118 seconds at commit `e94b852`, [checks/output/full-suite-modal-2026-12-03-171632Z.txt](checks/output/full-suite-modal-2026-12-03-171632Z.txt)).
- **Every claim and its evidence:** [docs/evidence.md](docs/evidence.md). Limits: [docs/limits.md](docs/limits.md).
- **One document for each part:** [gatekeeper](docs/gatekeeper.md), [slips](docs/slips.md), [permissions](docs/permissions.md), [sync](docs/sync.md), [refusals](docs/refusals.md), [clashes](docs/clashes.md), [changes](docs/changes.md), [passkeys](docs/passkeys.md), [hooks](docs/hooks.md), [always on](docs/always-on.md), [labels](docs/labels.md), [dark line](docs/darkline.md), [replay](docs/replay.md), [app screens](docs/app-screens.md), [the Graph's drawing](docs/bloom.md), [app writes](docs/app-writes.md).
- **Outside tools:** Relate (the graph database, run on each laptop), Python packages from PyPI, Node for the app's screen tests, Chromium for the tools that take pictures and check signing, and, for the Notes assistant only, Anthropic's API (the model named in `src/gatekeeper/assistant_contract.json`) and Cloudflare Workers for the relay (switched off: not deployed and not used by the app). The assistant sends what a person pastes, with the product's signed state, to Anthropic. [docs/assistant.md](docs/assistant.md).
- **Licence:** MIT ([LICENSE](LICENSE)).
- **AI use and reused code:** Claude Code (Anthropic) was used to plan, build and review this project; the app also calls Anthropic's Claude at run time, only for the Notes assistant's suggestions. Details, and what was and was not reused: [DISCLOSURES.md](DISCLOSURES.md).

## 5. Creativity

A signed human decision travels through a graph as reachability: from the change to every helper whose work it reaches, by the links the team's own kinds file allows. Three ideas follow from it. "Heard late" marks a helper that heard 30 seconds or more after the signing. Each piece of work is labelled built before the change, built before the helper heard, or built after it heard, worked out from the signed log. And the dark line: one helper is made to miss a signed change on purpose, its line of light stays dark in the Graph, and the work it does meanwhile is labelled ([docs/darkline.md](docs/darkline.md), [docs/labels.md](docs/labels.md)).
