# All-Nighter

All-Nighter is a hackathon setup for people who work with AI agents. The agents do the research, practice the judging, build, and draft the demo, so you can keep iterating on the idea the whole time.

Iterating has a catch: agents keep working on the old plan. When I counted my own last month, 21 of my 71 changes of plan landed while an agent was already working on that exact thing.

With All-Nighter, each change you make reaches every agent on every laptop at its next step, with what it means for that agent's own task, and you can see which ones haven't caught up. Calls that need a person, like whether the idea is actually useful, come back to you. When you go to sleep, the agents keep going ([docs/overnight.md](docs/overnight.md)).

A signed change reached a teammate in a median of about 5.6 seconds, and the slowest of 20 took 12.7 seconds; this was measured with both laptops' copies running on one Mac, sending through a private GitHub repo. <!-- stand-in words (picks page) -->

The plan lives in Relate, the embedded graph database, on every laptop, with nothing to host. Each change is linked to the parts it drops, the work on those parts, the agents doing that work, and when each one heard.

This is an entry in the Relate by Neo4j hackathon. It is built on Relate, the embedded graph database: every laptop keeps its own graph store, and one program, the gatekeeper (defined just below), is the only thing that writes to it.

**Two things to know first.** In the saved example the helpers are scripted records played through the real gatekeeper, not live AI sessions; one real Claude Code helper was checked for hearing a change, and four for saying it back, and one real Codex helper for hearing a change ([evidence](docs/evidence.md)). On the web page the shared agent's replies are scripted recordings, with no model and no key. And the app's page loads its typeface from Google Fonts over the network.

## Words used here

- **Gatekeeper:** the one program that writes to a laptop's graph. Helpers ask it; it checks, writes and keeps a signed record.
- **Slip:** a permission slip, a small signed file saying what one helper may change.
- **Kinds:** a file that says what kinds of item exist (parts, work, helpers), their fields and which links are allowed between them.
- **Passkey:** the key a person signs a change with, held by their device (a fingerprint reader, a PIN). In the example it is a software key made for the example.
- **Copy:** one laptop's folder holding its graph, its change log and its keys. Copies swap signed records through a shared folder.

## What only this project does

In the example (the team is in "Use case"), Jonathan signs a change of mind, and `./try` reports what it means for each of five agents.

1. **Who has heard, and who heard late.** `./try` has a HEARD LATE section: a helper that heard 30 seconds or more after the signing. In the example `matthew-codex-1` heard six minutes late; the other four heard seven seconds after ([docs/example.md](docs/example.md)).
2. **Which work was built before its helper heard.** Each piece of work is labelled built before the change, built before the helper heard, or built after it heard, worked out from the signed log ([docs/labels.md](docs/labels.md)). In the saved example four of the seven pieces were written before Jonathan signed, so they read "built before the change"; "Sign-in button" (taken by matthew-codex-1 at 11:04, after Jonathan signed and before it heard) reads "built before it heard"; "Pin search" (taken by emma-claude-2 at 11:26, after it heard) reads "built after it heard".
3. **Each helper's own reading of the change.** A Claude Code, Codex or OpenCode helper that has heard a version can record one line saying what it means for its task, and the app shows it as `Said back` ([docs/hooks.md](docs/hooks.md), "Saying it back"). The example's lines are written by its script (`demo/sessions/make_example.py`); in the real check, real helpers wrote one only when the project's `CLAUDE.md` asked (0 of 4 without, 4 of 4 with), files under `tools/hooks-real-check/output/`.
4. **A line of light that stays dark.** In the Graph a line of light runs from the change to each helper that has heard it. One helper can be made to miss a change on purpose: its line stays dark while it is down and lights when it comes back and hears ([docs/darkline.md](docs/darkline.md)).
5. **Can we demo right now?** `./try` also prints a DEMO section: each of the example's demo steps as worked, which to run again, and each step as broken by a cut, run it again, never run or worked, with the reason and the queries ([docs/demo-check.md](docs/demo-check.md)). With the switch `tabs_seven` on (it ships on), the app has a Demo section on the Event screen ("Can we demo right now?"; `#/demo` opens it) where a person signs "I ran it and it worked" with their passkey; in the example the demo steps and their runs are written by the example's script (`demo/sessions/make_example.py`), not by a person.
6. **The contest this entry is for.** `./try` ends with an EVENT section for the saved example's own event, "Relate by Neo4j Hackathon": its deadline in the page's words, each of its five scoring lines with the parts that answer it (every line has a live part marked by Jonathan; the 20 point line also keeps a mark on a part Jonathan cut), and each of its eleven required items with the demo step that shows it or "nothing in the record shows it yet". `python -m gatekeeper event DIR` reads the same from any copy ([docs/event-check.md](docs/event-check.md), [docs/example.md](docs/example.md)).

## Use case

The problem: when someone changes their mind, a helper keeps building the old thing, and nobody can see who has heard. The story used throughout is a small team: Jonathan, Matthew and Emma are building Clipboard, an app that keeps everything you copy on your iPhone so you can paste it again later. Their agents (Claude Code, Codex, OpenCode) each work on one task. Jonathan changes his mind, and the question is who needs to know, and what it means for each of them.

The relationships that carry the answer: a signed version drops parts; a part sits under or needs another part; a helper's work serves a part; a helper took that work; and a helper heard the version (or has not).

## How it uses Relate

- Mode: directory
- Why this mode:
  - One program, the gatekeeper, is the only thing that writes the store (`src/gatekeeper/store.py`); everything else only reads it.
  - A reader can open a directory store while its writer holds it, and a single-file `.rl` store refuses a reader while a writer holds it: [docs/relate-notes.md](docs/relate-notes.md), "Opening a directory store" (the directory half checked in [checks/output/a_writer_and_readers.txt](checks/output/a_writer_and_readers.txt)), and Relate's page [choose a store layout](https://relatedb.ai/docs/guides/storage/choose-a-store-layout), which says "a `--read-only` open of a directory works beside its writer, and a `.rl` file refuses it". Following a store live (`--read-only=live`) is the command-line program's option; the app's page uses it ([docs/relate-notes.md](docs/relate-notes.md), [checks/output/c_mcp_follows_writer.txt](checks/output/c_mcp_follows_writer.txt)).
- The page for judges ([docs/web-page.md](docs/web-page.md)) uses Relate's WebAssembly build in memory, filled by replaying the signed records of a saved session.
- What the graph models: the team's ideas and each signed version of one (who signed it and what it replaces); the parts (`Choice`) a version is made of, which part sits under or needs which, and which parts a version drops; the work a helper (`Agent`) took, which part it serves and which files it changed; and each helper's `Heard` record and `SaidBack` line for a version; and an event a person signs (its deadline, its scoring lines with their points and its required submission items, each in its page's own words) with the marks that say which part answers which scoring line and which demo step shows which required item. The links are `OF`, `REPLACES`, `SIGNED_BY`, `PART_OF`, `DROPS`, `NEEDS`, `SERVES`, `TOOK`, `CHANGED`, `HEARD`, `SAID`, `WORKS_FOR`, `STEP_OF`, `SHOWS`, `SUPERSEDES`, `RECORDED_BY`, `LISTED_IN`, `ANSWERS_IDEA`, `ANSWERS_EVENT`, `MARK_IN`, `MARK_THING` and `MARK_TARGET` (`kinds/team.toml`). The gatekeeper adds its own items for permissions, refusals and clashes (`src/gatekeeper/schema.py`).

## Setup and run

Needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo.

```
./setup
./try
```

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. Machines it was run on and the steps: [docs/install.md](docs/install.md). `./try` prints the report of what Jonathan's signed change means for each helper: its first section is `STOP: 2 of 5 helpers`, and its coverage line reads `5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear`, after which the DEMO section (see "Can we demo right now?") follows. More under "Try it".

### The desktop app (optional)

A Mac app that shows the team's page in its own window, built on your own Mac from this repo (so macOS shows no warning); paste this in Terminal, and [docs/desktop.md](docs/desktop.md) says what you will see, step by step:

```
curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
```

(Once the repository is public; until then run `bash install.sh` in a clone, and for way 3 below `bash install.sh --join CODE [--github LOGIN --person NAME]`.)

After installing: the owner of a project runs `~/All-Nighter/start --github LOGIN` (their own GitHub user name) in the project's folder, and makes an invite for a teammate with `~/All-Nighter/join invite --github LOGIN --person NAME` (the teammate's GitHub login and the name the team knows them by). A teammate on their own Mac then starts in any of three ways, each complete by itself: **(1) a code in the app:** paste the line the owner sent under "Join with a code" in the app (no Terminal), then press "Join"; **(2) GitHub sign-in alone:** sign in to the app with GitHub, and the app finds the owner's invite for that login in the shared folder ("An invite for you"; nothing is sent or typed), then press "Join"; **(3) the install line:** `curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --join CODE --github LOGIN --person NAME`, which installs the kit and the app and then joins (in the project folder it was run from, else with no project). Each ends in the same owner confirmation: the owner hears the joining Mac's key id and says yes, compares the GitHub key's fingerprint with the teammate by voice, video or in person, and types the owner key's passphrase in Terminal; in way 2 the teammate presses "It matches" only after the owner says the key id is the same. [docs/join.md](docs/join.md) ("Three ways to start") says what each needs. From then on a change is confirmed with one click in the app's Confirm window, after scrolling to its end. Signing in with GitHub (an 8-character code typed at github.com/login/device) works in the app only once the project's OAuth app client id is in `desktop/github-oauth.json` (empty until the repo's owner registers it); until then the browser page and passkeys work as before. [docs/desktop.md](docs/desktop.md) has the steps for someone who has never opened Terminal.

Each laptop's copy swaps its signed records with the others through the shared folder (`shared/` in the kit's home folder, beside the copy; `~/.local/share/relate-hackathon/no-project/shared/` on a Mac that joined with no project folder), which the laptops keep in sync: any folder the laptops already sync works, or the bridge in `tools/shared-bridge/` (rsync over ssh); [docs/join.md](docs/join.md) lists what goes in it.

Judges need nothing beyond the browser way above.

## Where the data lives

`demo/store/graph` is the played example's Relate store, committed in this repo. `demo/store/make_store.py` makes it again, and a test keeps it in step with the saved example. After `./setup`, this runs on it (the other queries, one of them on the research notes, and a copy of your own: [docs/look-at-the-graph.md](docs/look-at-the-graph.md)):

```
export DO_NOT_TRACK=1
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (v:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+----------------------------------------------------------------+--------------------+
| sentence                                                       | dropped            |
+----------------------------------------------------------------+--------------------+
| "You paste earlier copies from the keyboard, not from an app." | "Account sign-in"  |
| "You paste earlier copies from the keyboard, not from an app." | "Background saver" |
+----------------------------------------------------------------+--------------------+
```

That is one link followed, from Jonathan's signed version to the parts it drops (a third dropped part, "Copy alerts", sits under "Background saver" and is dropped through `PART_OF`).

The research notes are in the same store. This query lists the notes a signed change cites and the notes that back a part some version dropped (in the saved example only the first kind exists: the note about Background saver argues against it):

```
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (n:ResearchNote) OPTIONAL MATCH (v:Version)-[:BASED_ON]->(n) OPTIONAL MATCH (n)-[:SUPPORTS]->(c:Choice)<-[:DROPS]-(d:Version) WITH n, v, c, d WHERE v IS NOT NULL OR c IS NOT NULL RETURN n.title AS note, v.id AS cited_by, c.title AS backs_dropped_part, d.id AS dropped_by ORDER BY note"
```

```
+----------------------------------------------------------+----------------------+--------------------+------------+
| note                                                     | cited_by             | backs_dropped_part | dropped_by |
+----------------------------------------------------------+----------------------+--------------------+------------+
| "iPhone apps can't read the clipboard in the background" | "version-jonathan-2" | <null>             | <null>     |
+----------------------------------------------------------+----------------------+--------------------+------------+
```

The same store holds one scripted research crew run with its checks and questions, Jonathan's signed answer to one question, and twelve notes about this repository's own entry, each titled "This entry:" and kept apart from the made-up team (what is scripted, made up and real is in [docs/example.md](docs/example.md)).

On a real laptop each copy's store is `<copy folder>/graph` ([docs/gatekeeper.md](docs/gatekeeper.md)). The browser page replays the same session from `web/sessions/`, one file of Cypher statements per saved session, into an in-memory database.

## Try it

### Open it in your browser, nothing to install

[https://youjonathan.github.io/relate-hackathon/web/](https://youjonathan.github.io/relate-hackathon/web/) opens once the repo is public and GitHub Pages is switched on. It replays the saved example in the page: Relate's WebAssembly build runs in your browser, and you watch Jonathan's change run out on the Graph, each helper light up as it hears, and run the five queries yourself. To open it from a clone, run `python3 -m http.server 8000` in the repo's top folder and open `http://localhost:8000/web/`. The same page has Try it yourself at `?try` (`web/?try`): you play Jonathan, tell the shared agent a decision, confirm it and tap who takes the new part. How it works and what it leaves out: [docs/web-page.md](docs/web-page.md).

### In the terminal

`./try` plays a saved example session (Jonathan, Matthew and Emma's weekend) into a fresh temporary copy, prints what Jonathan's signed change means for each helper, and removes the copy. It took 0.66 seconds on a Mac with the files cached and 2.4 seconds in a fresh clone, at commit `318e520` ([checks/output/try-timing-2026-12-03.txt](checks/output/try-timing-2026-12-03.txt)). The start of its output:

```
Version 2 (the current version of Clipboard), made by Jonathan: "You paste earlier copies from the keyboard, not from an app."
It drops: Account sign-in, Background saver, Copy alerts.

STOP: 2 of 5 helpers
  emma-claude (work: "Copy alerts"): its work serves "Copy alerts", dropped by version 2
    version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
  matthew-codex-1 (work: "Account sign-in", "Sign-in button"): its work serves "Account sign-in", dropped by version 2
    version 2 -DROPS-> part "Account sign-in" <-SERVES- work "Account sign-in" <-TOOK- matthew-codex-1
```

The whole example, with the warned, carry-on, not-heard, heard-late and said-back answers: [docs/example.md](docs/example.md). `KEEP=1 ./try` leaves the Relate store on disk to query yourself. Other ways to run it (`./try whatif`, `./try --pace 20`, and the app, with a screen for the product, each change, the Agents screen, notes, the demo check and the graph): [docs/try-more.md](docs/try-more.md).

### The Notes assistant and Talk need your own Claude Code, or your own Anthropic key

The assistant that writes Notes from what the team says in Talk, and Talk itself, use Anthropic's Claude; the provider is Anthropic and the model is `claude-opus-5-5` (named in `src/gatekeeper/assistant_contract.json`). They get it one of two ways. Either your own Claude Code, installed on this laptop and signed in once (open Terminal, run `claude` and sign in), with the page server started with `--claude-code` (`./start` and the desktop app do this for you); each answer is one `claude -p` run of your Claude Code, on your plan or the key you signed in with. Or your own Anthropic key, entered in the terminal before you start the page server, in the same terminal (the first line is a placeholder; put your own key in it). A key in `ANTHROPIC_API_KEY` wins over Claude Code:

```
export ANTHROPIC_API_KEY="sk-ant-...your key..."
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/jonathan" --person jonathan
```

To use your Claude Code instead of a key, leave out the `export` line and add `--claude-code` to the last command. `ROOT` must be a new or empty folder (`play` refuses a folder that holds anything it did not make). Then open http://localhost:8770/ (add `--port N` if 8770 is busy). A key stays on your laptop: only the page server reads it, it is never sent to the browser and never saved in a file; each answer is one call to Claude, paid on your key. Through Claude Code, the app reads and stores no login or key: Claude Code uses its own. Without either, everything else works, and Notes and Talk say they are not connected. The relay (a Cloudflare Worker that could hold a key for you) is switched off: it is not deployed and the app does not use it. No key is in this repository. One real call to the model was made on 2026-12-05 with the author's own key and recorded for the demo video; the pictures marked "stand-in" in [docs/screens/README.md](docs/screens/README.md) are older and come from a stand-in for Anthropic. Details: [docs/assistant.md](docs/assistant.md).

### Use it on your own project

After `./setup`, stand in your project's folder (the one your agents work in) and run the repo's `start` by its path, for example `~/Projects/relate-hackathon/start`. In one run it:

- makes your owner key, protected by a passphrase you type, and your own copy of the kit, kept outside your project;
- opens the app, where you make your passkey, and shows the same fingerprint on the terminal for you to compare with the page's;
- admits that passkey only after you confirm its fingerprint with `yes` (with several requests for your name, after you also type the first four characters of the one your page shows), starts the page server and the always-on gatekeeper, and puts the hooks in your project as files for you to commit (`.relate-hook`, `.claude/settings.json`; every working folder made from a commit that has them is covered, later ones too, and `start` names any folder not covered yet; if it finds Codex there it asks once whether to add Codex's hooks too, in `.codex/hooks.json`; Codex then asks you to trust the folder and the hooks once in `/hooks`; if it finds OpenCode there it asks once whether to add OpenCode's plugin too, `.opencode/plugins/relate.ts`, which OpenCode loads with no approval in a session started after the file is there; `docs/hooks.md`).
- offers, once, to add three sentences to your project's `CLAUDE.md` (and to its `AGENTS.md` when you said yes to Codex, or to OpenCode and the project already has one), because a helper records its own reading of a signed change (`say-back`) only when the project's instructions ask: 0 of 4 real helpers did without it, 4 of 4 with it (`docs/evidence.md`, "Real helpers and saying it back", commit `7aead88`); the second sentence asks it to log its choices (`decide`, `docs/decided.md`) and the third to save what it read as a research note (`docs/research.md`). It adds them only on `yes` or `y`, and keeps each answer so a second run asks nothing; with no terminal it asks nothing and prints the sentences, and `join` (a second laptop) makes the same offers. To add them by hand, paste this as its own paragraph and commit it: "When the hooks tell you about a signed change, record in one line, with the say-back command they name, what the change means for your task. When you make a choice or leave out part of what was asked, record it in one line, with the decide command the hooks name: what you chose, why, and what over."

Codex runs the hooks only after you approve them once: open Codex in the project, type `/hooks` and choose "Trust all"; until then a Codex helper hears nothing ([docs/hooks.md](docs/hooks.md), "Codex").

It signs nothing for you: the first version of your idea is yours to write and sign in the app, with your fingerprint. Running it again is safe: it asks nothing and changes nothing that is already in place. To stop everything it started, run it again with `--stop`. All of it: [docs/start.md](docs/start.md). It was run end to end on a MacBook (Apple M5, macOS 26.6.2) on 2026-12-03, at commit `6835e69`, with `tools/start-check/start_check.py` (every check passed: 27 lines of `ok:`, exit 0; output in `checks/output/start-check-2026-12-03.txt`), which uses Chromium's virtual authenticator, not a real fingerprint reader; what was not tested is in [docs/install.md](docs/install.md).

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

- **The sorting:** stop, warned, carry on, not heard, cannot hear (a helper whose program has no hooks, listed by a person: `docs/listed-helpers.md`), heard late, with the path and query for each (`tests/test_sorting.py`, `tests/test_try.py`).
- **The gatekeeper:** permission slips, signed records, refusals that become items in the graph, syncing between copies in any order, clashes the owner settles (`tests/test_gatekeeper.py`, `tests/test_sync.py`, `tests/test_clashes.py`).
- **A signed change:** one exact statement, signed with a passkey and checked on every copy (`tests/test_changes.py`, `tests/test_passkeys.py`, with software passkeys).
- **Hooks for Claude Code, Codex and OpenCode,** a gatekeeper that stays running, and the dark line: `tests/test_hooks.py`, `tests/test_codex_hooks.py`, `tests/test_opencode_hooks.py`, `tests/test_start_codex.py`, `tests/test_always_on.py`, `tests/test_darkline.py`. One real Claude Code helper heard a signed change in about 5 seconds (signed at 22:18:27 UTC, `Heard` record at 22:18:32 UTC; `checks/output/hooks-real-check-2026-11-28/`, saved at commit `9f96a83`). Saying it back was checked on 2026-12-03 with 4 real helpers (2 haiku, 2 sonnet), saved at commit `691cf6f` ([docs/evidence.md](docs/evidence.md)). On 2026-12-05 one real Codex helper (Codex 0.172.0, OpenAI's `gpt-6-luna`, on the owner's own Codex login, in Codex's default sandbox) heard a signed change at its next step and stopped its task, with the hooks at commit `1657317` (before the later file and text limits; the whole test set at `6de0976` passed on Modal, 2,444 passed, 0 failed); the evidence is in the owner's own notes, not in this repo, and `tools/codex-check/real_check.py` repeats it ([docs/hooks.md](docs/hooks.md), "Codex"; [docs/evidence.md](docs/evidence.md)). On 2026-12-09, with a stand-in model on Modal, real Claude Code 2.1.314 woke an idle session with no keystroke in all three cases with `wake` on (`tools/claude-wake-check/`), and real OpenCode 2.5.0 with the real plugin passed six cases: `tell`, `wake`, `stop`, `sayback`, `files`, `record` (`tools/opencode-check/`); that evidence is kept outside the repo ([docs/evidence.md](docs/evidence.md)).
- **The app:** with the switch `tabs_seven` on (it ships on): Event (with its Demo section), Product, Design, Agents, Settings, New change, the Graph, checked in `node` and in headless Chromium (`tools/app-check/`, `tools/screen-stills/`).
- **Demo tests:** each step of a demo can have a real test that runs on each laptop's own checkout; its result is shared with the team and shown in the Demo section of Event ([docs/demo-tests.md](docs/demo-tests.md)).
- **Pins (switch `pins`, on by default):** a person drops a numbered note on a picture of a screen, a demo step or a video frame; the helper working on that part hears it with the picture, can reply, and the team sees it on the Design screen, in Talk and as a count on the part in the Graph ([docs/pins.md](docs/pins.md)).
- **The tests:** under section 4.

### Pictures of the app

![The page for one change](docs/screens/change.png)

![Agents: each helper, whether it heard, and when](docs/screens/helpers.png)

![Graph: the change and a line of light to each helper that has heard](docs/screens/graph.png)

These are the app's own screens on the saved example, 48 seconds after Jonathan signed, with `matthew-codex-1` not yet heard. All eight, including the two marked "stand-in", with how each was made and the time-zone note: [docs/screens/README.md](docs/screens/README.md).

### Not yet

The full table, with where each item is stated: [docs/evidence.md](docs/evidence.md).

- The relay is not deployed. (The Notes assistant itself made one real call on 2026-12-05, recorded for the demo video; the README's pictures marked "stand-in" predate it.)
- Windows: Windows is built and tested by GitHub's Windows machines; no person has clicked through it on a real Windows computer yet. See [docs/windows.md](docs/windows.md); install with one PowerShell line, `irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex`. An Intel Mac and Linux on real hardware were not run.
- Two real laptops: the tests and scenes run several copies on one Mac.
- Signing with a real fingerprint reader: only software passkeys and Chromium's virtual authenticator are tested.
- OpenCode's plugin has limits of its own (a refused call reaches the model inside OpenCode's error wrapper, and more: [docs/limits.md](docs/limits.md), [src/gatekeeper/opencode/README.md](src/gatekeeper/opencode/README.md)); it was run on real OpenCode 2.5.0 with a stand-in model, not a real model. Two limits of Codex's: an idle Codex helper hears at its next prompt unless the switch `wake` is on, when `up` wakes it with `codex queue` (on by default; [docs/always-on.md](docs/always-on.md), "The wake (Codex)"), and a local model run through Ollama is most likely not told (Codex passes the words, but Ollama's template most likely drops them; read from its template and source, not run) ([docs/hooks.md](docs/hooks.md), "Codex").
- A real Claude Code helper in the `stop` setting.
- Many things the app draws do nothing yet when pressed (search, filter chips, "Show me around" and others): listed in [docs/app-screens.md](docs/app-screens.md), "Drawn but does nothing yet".

## 3. Usefulness

On a hackathon team some people write code and some do not, and each person's agent builds from the last thing it was told. The product leans toward the people who do not write code: what the team is building is shown as parts in plain words, a change is a sentence a person signs, and each agent's screen says whether it has heard and what it heard. A helper cannot sign a change for a person. The example above is that story with five helpers. How the signing is protected, and what it does not protect against: [docs/limits.md](docs/limits.md).

## 4. Documentation and reproducibility

- **Install and run:** "Setup and run" above; every platform and what was not tried: [docs/install.md](docs/install.md). A fresh clone was checked at commit `edfabf0` on macOS arm64 and in Linux containers (amd64 and arm64), `./try` identical to the main checkout's (`checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`).
- **Tests:** quick set `.venv/bin/python -m pytest -m quick` (1007 tests, 118.07 seconds at commit `17733e8`, [checks/output/quick-2026-12-03.txt](checks/output/quick-2026-12-03.txt)); every test `.venv/bin/python -m pytest`, or on Modal `modal run checks/modal_tests.py` (1612 passed, 245 skipped (they need `node`; they run on the Mac), 0 failed, 118 seconds at commit `e94b852`, [checks/output/full-suite-modal-2026-12-03-171632Z.txt](checks/output/full-suite-modal-2026-12-03-171632Z.txt)).
- **Every claim and its evidence:** [docs/evidence.md](docs/evidence.md). Limits: [docs/limits.md](docs/limits.md).
- **One document for each part:** [gatekeeper](docs/gatekeeper.md), [slips](docs/slips.md), [permissions](docs/permissions.md), [sync](docs/sync.md), [refusals](docs/refusals.md), [clashes](docs/clashes.md), [changes](docs/changes.md), [passkeys](docs/passkeys.md), [hooks](docs/hooks.md), [a listed helper](docs/listed-helpers.md), [always on](docs/always-on.md), [labels](docs/labels.md), [dark line](docs/darkline.md), [replay](docs/replay.md), [app screens](docs/app-screens.md), [the Graph's drawing](docs/bloom.md), [app writes](docs/app-writes.md).
- **Outside tools:** Relate (the graph database, run on each laptop, and its WebAssembly build `@relate/relate-wasm` 1.3.0, copied unmodified into `web/vendor/relate-wasm/` for the browser page), Python packages from PyPI, Node for the app's screen tests, Chromium for the tools that take pictures and check signing, and, for the Notes assistant and Talk only, your own Claude Code or Anthropic's API (the model named in `src/gatekeeper/assistant_contract.json`) and Cloudflare Workers for the relay (switched off: not deployed and not used by the app). The assistant sends what a person says or pastes in Talk, with the product's signed state, to Anthropic. [docs/assistant.md](docs/assistant.md).
- **Licence:** MIT ([LICENSE](LICENSE)). `web/vendor/relate-wasm/` is Apache-2.0 ([LICENSE](web/vendor/relate-wasm/LICENSE)).
- **AI use and reused code:** Claude Code (Anthropic) was used to plan, build and review this project; the app also calls Anthropic's Claude at run time (through the person's own Claude Code, or their own key), only for the Notes assistant, Talk and the event suggestion. Details, and what was and was not reused (one vendored package, Apache-2.0): [DISCLOSURES.md](DISCLOSURES.md).


## 5. Creativity

A signed human decision travels through a graph as reachability: from the change to every helper whose work it reaches, by the links the team's own kinds file allows. Heard late, the labels, the said-back line and the dark line (all under "What only this project does") follow from it.
