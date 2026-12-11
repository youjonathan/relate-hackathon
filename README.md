# All-Nighter

All-Nighter is a hackathon setup for people who work with AI agents. The agents do the research, practice the judging, build, and draft the demo, so you can keep iterating on the idea the whole time.

Iterating has a catch: agents keep working on the old plan. When I counted my own last month, [21 of my 71](docs/evidence.md#the-authors-own-count-the-readmes-21-of-my-71) changes of plan landed while an agent was already working on that exact thing.

With All-Nighter, each change you make reaches every agent on every laptop at its next step, with what it means for that agent's own task, and you can see which ones haven't caught up. Decisions that need a person, like whether the idea is useful, come back to you. When you go to sleep, the agents keep going ([docs/overnight.md](docs/overnight.md)).

A signed change reached a teammate in a median of about 5.6 seconds, and the slowest of 20 took 12.7 seconds; this was measured with both laptops' copies running on one Mac, sending through a private GitHub repo ([Speed in docs/sync.md](docs/sync.md#speed)). <!-- stand-in words (picks page) -->

This is an entry in the Relate by Neo4j hackathon.

## Start here

- Watch the film: FILM-LINK
- On a Mac, paste this in Terminal. It builds the app on your own Mac and opens it. Then press "Continue without GitHub" and the blue button "Try this out if you're a Relate judge". The app asks where to save the example (the default, `~/All-Nighter Clipboard`, is fine), then opens it with a short tour. Nothing leaves your Mac.

  ```
  curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
  ```

  That line installs the newest release. To install exactly release v1.0.0: <!-- pending: release-v1.0.0 -->

  ```
  curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/v1.0.0/install.sh | bash -s -- --release v1.0.0
  ```
  <!-- pending: release-v1.0.0 -->

- On any Mac or Linux, in a terminal:

  ```
  git clone https://github.com/youjonathan/relate-hackathon.git
  cd relate-hackathon
  ./setup
  ./try
  ```

Stuck? Open an issue on this repo's GitHub page.

## Use case

The problem: when someone changes their mind, an agent keeps building the old thing, and nobody can see who has heard. The story used throughout is a small team: Jonathan, Matthew and Emma are building Clipboard, an app that keeps everything you copy on your iPhone so you can paste it again later. Their agents (Claude Code, Codex, OpenCode) each work on one task. Jonathan changes his mind, and the question is who needs to know, and what it means for each of them.

The relationships that carry the answer: a signed version drops parts; a part sits under or needs another part; an agent's work serves a part; an agent took that work; and an agent heard the version (or has not).

Words used below:

- **Signed:** a person approved a change with their own key (a passkey), so the record shows who made it.
- **Version:** one signed statement of the plan. A new version can replace an earlier one.
- **Part:** one piece of the product, such as "Background saver".
- **Copy:** one laptop's folder holding its graph, its change log and its keys.
- **Slip:** a small signed file saying what one agent may change.
- **Kinds:** the file (`kinds/team.toml`) that says what kinds of item exist and which links are allowed between them.
- **Gatekeeper:** the one program that writes a laptop's graph.
- **Switch:** an on/off setting in `src/gatekeeper/app/switches.json`.
- **Kit:** the project folder the install puts in `~/All-Nighter`, with the commands (`start`, `join`, `try`) and the hooks that tell agents.
- **Talk:** the app's one conversation with Claude, where you ask about the plan and make a change.
- **Notes assistant:** drafts a change from text you paste.
- **Research crew:** agents that read sources and save notes for the team.

## How it uses Relate

Why a graph: each answer is a path through the graph, such as `version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude`, found by a read-only Cypher query that `./try` prints beside each answer. A part dropped deep in the tree still reaches the right agent, because the query follows `PART_OF`.

Every laptop keeps its own plan in a Relate graph store, a directory on disk, and one program, the gatekeeper, is the only thing that writes to it. The gatekeeper checks each request from an agent, writes it and keeps a signed record. The app's page reads the same store while the gatekeeper holds it.

- Mode: directory
- Why this mode:
  - The gatekeeper is the only writer (`src/gatekeeper/store.py`). The app's page reads the same store live through Relate's read-only server (`relate serve --mcp stdio --read-only=live`, `src/gatekeeper/pagedata.py`) while the gatekeeper holds it.
  - A reader can open a directory store while its writer holds it. A single-file `.rl` store refuses a reader while a writer holds it: [docs/relate-notes.md](docs/relate-notes.md), "Opening a directory store" (the directory half is checked in [checks/output/a_writer_and_readers.txt](checks/output/a_writer_and_readers.txt)), and Relate's page [choose a store layout](https://relatedb.ai/docs/guides/storage/choose-a-store-layout), which says "a `--read-only` open of a directory works beside its writer, and a `.rl` file refuses it".
  - Each laptop keeps its own store, so there is nothing to host.
- What the graph models: the links on that path (`DROPS`, `PART_OF`, `SERVES`, `TOOK`), plus `NEEDS` (a part needs another), `REPLACES` (a version replaces an earlier one), `SIGNED_BY`, `CHANGED` (a file the work changed), `HEARD` (an agent heard a version), `SAID` (what it said back), and `BASED_ON` and `SUPPORTS` (research notes). The rest (103 links, 62 kinds) are in `kinds/team.toml`.

## Setup and run

Needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo. On a Mac the install line above needs macOS 13 or newer and about 2 GB.

```
git clone https://github.com/youjonathan/relate-hackathon.git
cd relate-hackathon
./setup
./try
```

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. Machines it was run on and the steps: [docs/install.md](docs/install.md).

`./try` plays a saved example session (Jonathan, Matthew and Emma's weekend) into a temporary copy, prints what Jonathan's signed change means for each agent, and removes the copy. It takes a few seconds. The start of its output:

```
Version 2 (the current version of Clipboard), made by Jonathan: "You paste earlier copies from the keyboard, not from an app."
It drops: Account sign-in, Background saver, Copy alerts.

STOP: 2 of 5 helpers
  emma-claude (work: "Copy alerts"): its work serves "Copy alerts", dropped by version 2
    version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
  matthew-codex-1 (work: "Account sign-in", "Sign-in button"): its work serves "Account sign-in", dropped by version 2
    version 2 -DROPS-> part "Account sign-in" <-SERVES- work "Account sign-in" <-TOOK- matthew-codex-1
```

The coverage line reads `5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear`. The one that cannot hear is jonathan-opencode: it is listed by hand, and its laptop has no OpenCode plugin ([docs/listed-helpers.md](docs/listed-helpers.md)). The whole output, with the warned, carry-on, not-heard, heard-late and said-back answers: [docs/example.md](docs/example.md). `KEEP=1 ./try` leaves the Relate store on disk to query yourself. Other ways to run it: [docs/try-more.md](docs/try-more.md).

### The Mac app

The install line builds `All-Nighter.app` on your own Mac, so macOS shows no warning. It installs git (through Apple's Command Line Tools window, only if missing), uv, Python 3.12, the project's packages, the `relate` program and Node.js for the build, and takes [36 seconds](docs/desktop.md#how-long-it-takes) on a fast connection with git already there. It installs the newest release; with no release yet it installs `main` as it stands. It opens the app at the end, on "Sign in with GitHub". Step by step: [docs/desktop.md](docs/desktop.md).

The app's GitHub sign-in asks for one permission, `write:ssh_signing_key`, the right to add a signing key to your account. It gives git no access and cannot read or change your repositories.

The app opens on "Sign in with GitHub"; "Continue without GitHub" is below it, and the blue judge's button follows. The judge's copy is a viewer of the saved example: nothing can be signed in it.

To use All-Nighter on your own project, the owner starts the team in Terminal: `cd` into the project folder and run `~/All-Nighter/start --github LOGIN` (your GitHub user name) within 30 minutes of signing in to the app. To invite a teammate, run `~/All-Nighter/join invite --github TEAMMATE --person NAME` in the project folder, say yes to the key id, compare the fingerprint with them by voice or video, and type your passphrase. The teammate joins with the owner's line (or the team's repo). The invite is finished in Terminal. [docs/start.md](docs/start.md) and [docs/join.md](docs/join.md) have the steps.

If joining fails, the owner adds the teammate to the repository on GitHub, and the teammate signs in to git on their Mac once, with GitHub Desktop ([desktop.github.com](https://desktop.github.com)) or `gh` ([cli.github.com](https://cli.github.com)). The app's GitHub sign-in only adds a signing key, so it does not do this.

**Windows:** a one-line PowerShell install exists (`irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex`, [docs/windows.md](docs/windows.md)). It installs the kit and, from release v1.0.0, the Windows app. <!-- pending: release-v1.0.0 --> No person has clicked through Windows yet. Linux and an Intel Mac were not run on real hardware.

### Talk and the Notes assistant

Talk and the Notes assistant use Claude. They need Claude Code installed and signed in on that laptop (install with `curl -fsSL https://claude.ai/install.sh | bash`, then run `claude` once), or your own Anthropic key. The app reads and stores no login or key. Without either, everything else works. To run them with your own key from a terminal, see [docs/assistant.md](docs/assistant.md).

## Where the data lives

`demo/store/graph` is the played example's Relate store, committed in this repo. `demo/store/make_store.py` makes it again, and a test keeps it in step with the saved example. After `./setup`, this runs on it (more queries, and a copy of your own: [docs/look-at-the-graph.md](docs/look-at-the-graph.md)):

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

The research notes are in the same store. This query lists the notes a signed change cites and the notes that back a part some version dropped (in the saved example the table has one row: the note that version 2 cites. No note backs a dropped part):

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

The same store holds one scripted research crew run with its checks and questions, Jonathan's signed answer to one question, and twelve notes about this repository's own entry, each titled "This entry:" and kept apart from the made-up team (what is scripted, made up and real is in [docs/example.md](docs/example.md)). On a real laptop each copy's store is `<copy folder>/graph` ([docs/gatekeeper.md](docs/gatekeeper.md)).

## The app's screens

Seven tabs down the left side. The typeface ships in the repo (`src/gatekeeper/app/fonts/`), so the app needs no network to draw itself. The app's name and mark sit in the top-left corner. <!-- pending: brand-top-left -->

- **Talk:** one conversation with Claude, with one box at the bottom. You make a change here, and the change goes out from the same place. <!-- pending: talk-chat --> <!-- pending: change-in-talk -->
- **Event:** the contest or demo you are building for: its deadline, its scoring lines, its required items, and "Can we demo right now?".
- **Product:** what the team is building, as parts in plain words.
- **Design:** the options for a screen side by side, with a close look at one. <!-- pending: design-closer -->
- **Research:** the notes the research crew found, and which change cites them.
- **Agents:** who heard a change and how fast, and each agent's work. <!-- pending: agents-fill -->
- **Graph:** the change in the middle, a line of light to each agent that has heard it, and a dark line to each that has not. The glow marks the lines of agents that have heard. <!-- pending: graph-glow -->

![The page for one change](docs/screens/change.png)

![Agents: each agent, whether it heard, and when](docs/screens/helpers.png)

![Graph: the change and a line of light to each agent that has heard](docs/screens/graph.png)

The app's own screens on the saved example, 48 seconds after Jonathan signed, with `matthew-codex-1` not yet heard. All the pictures and how each was made: [docs/screens/README.md](docs/screens/README.md).

## What it shows

In the example, Jonathan signs a change of mind, and `./try` reports what it means for each of five agents.

1. **Who has heard, and who heard late.** `./try` has a HEARD LATE section: an agent that heard 30 seconds or more after the signing. In the example `matthew-codex-1` heard six minutes late; the other three agents that can hear heard seven seconds after. jonathan-opencode cannot hear, so it is listed as "Cannot hear" ([docs/example.md](docs/example.md)).
2. **Which work was built before its agent heard.** Each piece of work is labelled built before the change, built before the agent heard, or built after it heard, worked out from the signed log ([docs/labels.md](docs/labels.md)). In the example "Sign-in button" (taken by matthew-codex-1 after Jonathan signed and before it heard) reads "built before it heard".
3. **Each agent's own reading of the change.** A Claude Code, Codex or OpenCode agent that has heard a version can record one line saying what it means for its task, and the app shows it as `Said back` ([docs/hooks.md](docs/hooks.md)). The example's lines are written by its script (`demo/sessions/make_example.py`). In the real check, real agents wrote one only when the project's `CLAUDE.md` asked: 0 of 4 without, 4 of 4 with.
4. **An agent that misses a change shows as unheard.** One agent can be made to miss a change on purpose: its line stays dark while it is down and lights when it comes back and hears ([docs/darkline.md](docs/darkline.md)).
5. **Can we demo right now?** `./try` prints each of the example's demo steps as worked or to run again, and each step as broken by a cut, run it again, or never run, with the reason and the queries ([docs/demo-check.md](docs/demo-check.md)). In the app the Event screen has the same section, where a person signs "I ran it and it worked". In the example those runs are written by the example's script, not by a person.
6. **The contest this entry is for.** `./try` ends with an EVENT section for the saved example's own event, "Relate by Neo4j Hackathon": its deadline, each of its five scoring lines with the parts that answer it, and each of its eleven required items with the demo step that shows it or "nothing in the record shows it yet". `python -m gatekeeper event DIR` reads the same from any copy ([docs/event-check.md](docs/event-check.md)).

In the saved example the agents are scripted records played through the real gatekeeper, not live AI sessions. One real Claude Code agent was checked for hearing a change, four for saying it back, and one real Codex agent for hearing a change ([docs/evidence.md](docs/evidence.md)).

## What was checked

- **Tests:** the full set ran on Modal at commit `TESTCOUNT`: TESTCOUNT passed, TESTCOUNT skipped, 0 failed. Run it again with `modal run checks/modal_tests.py`. <!-- pending: TESTCOUNT -->
- **A fresh clone** was checked on 12/3 at commit `edfabf0`, on the earlier example story, on macOS arm64 and in Linux containers (amd64 and arm64), with `./try` identical to the main checkout's (`checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`).
- **Real agents:** one real Claude Code agent heard a signed change in about 5 seconds; four real agents said it back; one real Codex agent heard a change at its next step and stopped its task; real OpenCode ran the plugin's six cases with a stand-in model. Every claim and its evidence: [docs/evidence.md](docs/evidence.md).
- **Relate itself:** what was checked about it is in [docs/relate-notes.md](docs/relate-notes.md) and [checks/README.md](checks/README.md). The page's read-only server is checked in [checks/output/f_readonly_server_writes-mac.txt](checks/output/f_readonly_server_writes-mac.txt).

## Not yet

The full table, with where each item is stated: [docs/evidence.md](docs/evidence.md).

- Two real laptops have never been run together; the tests run several copies on one Mac.
- No person has clicked through Windows. An Intel Mac and Linux on real hardware were not run.
- Signing with a real fingerprint reader: only software passkeys and Chromium's virtual authenticator are tested.
- The owner still finishes starting a team and every invite in Terminal; the app's setup screens are not on.
- The Mac app has no icon of its own yet.
- OpenCode's plugin has limits of its own ([docs/limits.md](docs/limits.md)). The switch `wake` (on by default) wakes an idle Codex agent; it was tested only with a stand-in model ([docs/always-on.md](docs/always-on.md)).
- The relay (a Cloudflare Worker that could hold a key for you) is not deployed, and the app does not use it.

## Documents

The ones a judge would open: [how it works](docs/how-it-works.md), [the example](docs/example.md), [judge path](docs/judge-path.md), [evidence](docs/evidence.md), [limits](docs/limits.md), [hooks](docs/hooks.md), [sync](docs/sync.md) and [overnight](docs/overnight.md). The rest are in `docs/`.

## Outside tools, AI use and licence

- **Outside tools:** Relate (the graph database, run on each laptop), Python packages from PyPI, Node.js to build the app and run its screen tests, Chromium for the tools that take pictures and check signing, and, for Talk and the Notes assistant only, your own Claude Code or Anthropic's API. The assistant sends what a person says or pastes in Talk, with the product's signed state, to Anthropic ([docs/assistant.md](docs/assistant.md)).
- **AI use:** Claude Code (Anthropic) was used to plan, build and review this project. The app also calls Anthropic's Claude at run time, through the person's own Claude Code or their own key, only for the Notes assistant, Talk and the event suggestion. What was and was not reused: [DISCLOSURES.md](DISCLOSURES.md).
- **Licence:** MIT ([LICENSE](LICENSE)).
