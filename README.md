# All-Nighter

All-Nighter is a hackathon setup for people who work with AI agents. The agents do the research, practice the judging, build, and draft the demo, so you can keep iterating on the idea the whole time.

Iterating has a catch: agents keep working on the old plan. When I counted my own last month, 21 of my 71 changes of plan landed while an agent was already working on that exact thing.

With All-Nighter, each change you make reaches every agent on every laptop at its next step, with what it means for that agent's own task, and you can see which ones haven't caught up. Calls that need a person, like whether the idea is actually useful, come back to you. When you go to sleep, the agents keep going ([docs/overnight.md](docs/overnight.md)).

A signed change reached a teammate in a median of about 5.6 seconds, and the slowest of 20 took 12.7 seconds; this was measured with both laptops' copies running on one Mac, sending through a private GitHub repo. <!-- stand-in words (picks page) -->

This is an entry in the Relate by Neo4j hackathon.

## Start here

- Watch the film: FILM-LINK
- On a Mac, paste this in Terminal. It builds the app on your own Mac and opens it. Then press "Continue without GitHub" and the blue button "Try this out if you're a Relate judge". It opens the saved example, Clipboard, with a short tour. Nothing leaves your Mac.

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

The problem: when someone changes their mind, a helper keeps building the old thing, and nobody can see who has heard. The story used throughout is a small team: Jonathan, Matthew and Emma are building Clipboard, an app that keeps everything you copy on your iPhone so you can paste it again later. Their agents (Claude Code, Codex, OpenCode) each work on one task. Jonathan changes his mind, and the question is who needs to know, and what it means for each of them.

The relationships that carry the answer: a signed version drops parts; a part sits under or needs another part; a helper's work serves a part; a helper took that work; and a helper heard the version (or has not).

## How it uses Relate

Every laptop keeps its own plan in a Relate graph store, a directory on disk, and one program, the gatekeeper, is the only thing that writes to it. The gatekeeper checks each request from a helper, writes it and keeps a signed record. The app's page reads the same store while the gatekeeper holds it.

- Mode: directory
- Why this mode:
  - The gatekeeper is the only writer (`src/gatekeeper/store.py`). The app's page reads the same store live through Relate's read-only server (`relate serve --mcp stdio --read-only=live`, `src/gatekeeper/pagedata.py`) while the gatekeeper holds it.
  - A reader can open a directory store while its writer holds it. A single-file `.rl` store refuses a reader while a writer holds it: [docs/relate-notes.md](docs/relate-notes.md), "Opening a directory store" (the directory half is checked in [checks/output/a_writer_and_readers.txt](checks/output/a_writer_and_readers.txt)), and Relate's page [choose a store layout](https://relatedb.ai/docs/guides/storage/choose-a-store-layout), which says "a `--read-only` open of a directory works beside its writer, and a `.rl` file refuses it".
  - Each laptop keeps its own store, so there is nothing to host.
- What the graph models: an idea and each signed version of it; the parts a version is made of and the parts it drops; the work agents took, the part each piece serves and the files it changed; who heard which version and what each said back; and the event, with its scoring lines and the demo steps that show each required item. The links that carry the answer are `OF`, `REPLACES`, `SIGNED_BY`, `PART_OF`, `DROPS`, `NEEDS`, `SERVES`, `TOOK`, `CHANGED`, `HEARD`, `SAID`, `STEP_OF`, `SHOWS`, `ANSWERS_EVENT` and `MARK_TARGET`; `kinds/team.toml` lists all 103 link names and every kind of item. The gatekeeper adds its own items for permissions, refusals and clashes (`src/gatekeeper/schema.py`).

## Setup and run

Needs `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo. On a Mac the install line above needs macOS 13 or newer and about 2 GB.

```
git clone https://github.com/youjonathan/relate-hackathon.git
cd relate-hackathon
./setup
./try
```

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. Machines it was run on and the steps: [docs/install.md](docs/install.md).

`./try` plays a saved example session (Jonathan, Matthew and Emma's weekend) into a temporary copy, prints what Jonathan's signed change means for each helper, and removes the copy. It takes a few seconds. The start of its output:

```
Version 2 (the current version of Clipboard), made by Jonathan: "You paste earlier copies from the keyboard, not from an app."
It drops: Account sign-in, Background saver, Copy alerts.

STOP: 2 of 5 helpers
  emma-claude (work: "Copy alerts"): its work serves "Copy alerts", dropped by version 2
    version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
  matthew-codex-1 (work: "Account sign-in", "Sign-in button"): its work serves "Account sign-in", dropped by version 2
    version 2 -DROPS-> part "Account sign-in" <-SERVES- work "Account sign-in" <-TOOK- matthew-codex-1
```

The coverage line reads `5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear`. The whole output, with the warned, carry-on, not-heard, heard-late and said-back answers: [docs/example.md](docs/example.md). `KEEP=1 ./try` leaves the Relate store on disk to query yourself. Other ways to run it: [docs/try-more.md](docs/try-more.md).

### The Mac app

The install line builds `All-Nighter.app` on your own Mac, so macOS shows no warning. It installs git (through Apple's Command Line Tools window, only if missing), uv, Python 3.12, the project's packages, the `relate` program and Node.js for the build, and takes 36 seconds on a fast connection with git already there. It installs the newest release; with no release yet it installs `main` as it stands. It opens the app at the end, on "Sign in with GitHub". Step by step: [docs/desktop.md](docs/desktop.md).

The GitHub sign-in asks for one permission, `write:ssh_signing_key`, the right to add a signing key to your account. It cannot read or change your repositories.

On a Mac with no team copy, the app walks you through setup one screen at a time: it checks that Claude Code is installed and signed in (a "Copy this line" button holds the install line), then the GitHub sign-in, then "Start or join", with the judge's button on top. <!-- pending: app_setup -->

To use All-Nighter on your own project:

- **Owner:** press "Start a project" and pick the project's folder, or "An empty project, walked through". Your owner key lives in the Mac's login Keychain behind Touch ID, with no passphrase to type. <!-- pending: app_setup --> In Terminal instead: `cd` into the project folder and run `~/All-Nighter/start --github LOGIN` (your GitHub user name) within 30 minutes of signing in to the app. It asks for a name, a passphrase twice, and a yes to a fingerprint. If the project has a GitHub remote, the team's records travel through that repo on `all-nighter/records/...` branches (a public repo asks for a typed yes first). With no remote they go through a shared folder that the Macs keep in sync themselves. [docs/start.md](docs/start.md)
- **Invite:** use "Invite a teammate" in the app's side bar, then confirm the teammate in the app window: you compare the key id and the fingerprint with them by voice or video. <!-- pending: app_setup --> In Terminal instead: `~/All-Nighter/join invite --github TEAMMATE --person NAME` in the project folder, then say yes to the key id, compare the fingerprint and type the passphrase.
- **Teammate:** install, sign in with GitHub as the invited login, then paste the owner's line under "Join with a code". Or type the team's repo (OWNER/NAME) and press "Look for my invite". Or paste the install line with `--join CODE --github LOGIN --person NAME`. If the two Macs run different versions, the app says "Your team is on ...: Update" and updates itself. [docs/join.md](docs/join.md)
- **If joining fails** because the teammate is not on the repo or not signed in to git: the owner adds them to the repository on GitHub (the repo's Settings, then Collaborators), and the teammate signs in to git for GitHub on their own Mac. The app's GitHub sign-in only adds a signing key and gives no git access. GitHub's `gh` command ([cli.github.com](https://cli.github.com), then `gh auth login`) is one way to sign in. <!-- pending: join-wording -->
- A teammate who joins with no project folder gets Talk and the research crew on their own Claude plan, on their Mac. The Agents screen's overnight work runs from a project folder.

**Windows:** a one-line PowerShell install exists (`irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex`, [docs/windows.md](docs/windows.md)). It installs the kit and, from release v1.0.0, the Windows app. <!-- pending: release-v1.0.0 --> No person has clicked through Windows yet. Linux and an Intel Mac were not run on real hardware.

### Talk and the Notes assistant

Talk and the Notes assistant use Claude (the model named in `src/gatekeeper/assistant_contract.json`). They need either Claude Code installed and signed in on that laptop (install with `curl -fsSL https://claude.ai/install.sh | bash`, then run `claude` once), or your own Anthropic key. Each answer is one `claude -p` run on your own plan, or one call on your key. The app reads and stores no login or key. Without either, everything else works, and Notes and Talk say they are not connected. To use a key from a terminal (the first line is a placeholder; put your own key in it):

```
export ANTHROPIC_API_KEY="sk-ant-...your key..."
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/jonathan" --person jonathan
```

Then open http://localhost:8770/. `ROOT` must be a new or empty folder. Leave out the `export` line and add `--claude-code` to the last command to use Claude Code. No key is in this repository. Details: [docs/assistant.md](docs/assistant.md).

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

The same store holds one scripted research crew run with its checks and questions, Jonathan's signed answer to one question, and twelve notes about this repository's own entry, each titled "This entry:" and kept apart from the made-up team (what is scripted, made up and real is in [docs/example.md](docs/example.md)). On a real laptop each copy's store is `<copy folder>/graph` ([docs/gatekeeper.md](docs/gatekeeper.md)).

## The app's screens

Seven tabs down the left side. The typeface ships in the repo (`src/gatekeeper/app/fonts/`), so the app needs no network to draw itself. The app's name and mark sit in the top-left corner. <!-- pending: brand-top-left -->

- **Talk:** one conversation with Claude, with one box at the bottom. You make a change here, and the change goes out from the same place. <!-- pending: talk-chat --> <!-- pending: change-in-talk -->
- **Event:** the contest or demo you are building for: its deadline, its scoring lines, its required items, and "Can we demo right now?".
- **Product:** what the team is building, as parts in plain words.
- **Design:** the options for a screen side by side, with a close look at one. <!-- pending: design-closer -->
- **Research:** the notes the research crew found, and which change cites them.
- **Agents:** who heard a change and how fast, and each helper's work. <!-- pending: agents-fill -->
- **Graph:** the change in the middle, a line of light to each helper that has heard it, and a dark line to each that has not. The lines glow. <!-- pending: graph-glow -->

![The page for one change](docs/screens/change.png)

![Agents: each helper, whether it heard, and when](docs/screens/helpers.png)

![Graph: the change and a line of light to each helper that has heard](docs/screens/graph.png)

The app's own screens on the saved example, 48 seconds after Jonathan signed, with `matthew-codex-1` not yet heard. All the pictures and how each was made: [docs/screens/README.md](docs/screens/README.md).

## What only this project does

In the example, Jonathan signs a change of mind, and `./try` reports what it means for each of five agents.

1. **Who has heard, and who heard late.** `./try` has a HEARD LATE section: a helper that heard 30 seconds or more after the signing. In the example `matthew-codex-1` heard six minutes late; the other four heard seven seconds after ([docs/example.md](docs/example.md)).
2. **Which work was built before its helper heard.** Each piece of work is labelled built before the change, built before the helper heard, or built after it heard, worked out from the signed log ([docs/labels.md](docs/labels.md)). In the example "Sign-in button" (taken by matthew-codex-1 after Jonathan signed and before it heard) reads "built before it heard".
3. **Each helper's own reading of the change.** A Claude Code, Codex or OpenCode helper that has heard a version can record one line saying what it means for its task, and the app shows it as `Said back` ([docs/hooks.md](docs/hooks.md)). The example's lines are written by its script (`demo/sessions/make_example.py`). In the real check, real helpers wrote one only when the project's `CLAUDE.md` asked: 0 of 4 without, 4 of 4 with.
4. **A line of light that stays dark.** One helper can be made to miss a change on purpose: its line stays dark while it is down and lights when it comes back and hears ([docs/darkline.md](docs/darkline.md)).
5. **Can we demo right now?** `./try` prints each of the example's demo steps as worked or to run again, and each step as broken by a cut, run it again, or never run, with the reason and the queries ([docs/demo-check.md](docs/demo-check.md)). In the app the Event screen has the same section, where a person signs "I ran it and it worked". In the example those runs are written by the example's script, not by a person.
6. **The contest this entry is for.** `./try` ends with an EVENT section for the saved example's own event, "Relate by Neo4j Hackathon": its deadline, each of its five scoring lines with the parts that answer it, and each of its eleven required items with the demo step that shows it or "nothing in the record shows it yet". `python -m gatekeeper event DIR` reads the same from any copy ([docs/event-check.md](docs/event-check.md)).

In the saved example the helpers are scripted records played through the real gatekeeper, not live AI sessions. One real Claude Code helper was checked for hearing a change, four for saying it back, and one real Codex helper for hearing a change ([docs/evidence.md](docs/evidence.md)).

## What was checked

- **Tests:** the full set ran on Modal at commit `TESTCOUNT`: TESTCOUNT passed, TESTCOUNT skipped, 0 failed. Run it again with `modal run checks/modal_tests.py`. <!-- pending: TESTCOUNT -->
- **A fresh clone** was checked on macOS arm64 and in Linux containers (amd64 and arm64), with `./try` identical to the main checkout's (`checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`).
- **Real helpers:** one real Claude Code helper heard a signed change in about 5 seconds; four real helpers said it back; one real Codex helper heard a change at its next step and stopped its task; real OpenCode ran the plugin's six cases with a stand-in model. Every claim and its evidence: [docs/evidence.md](docs/evidence.md).
- **Relate itself:** what was checked about it is in [docs/relate-notes.md](docs/relate-notes.md) and [checks/README.md](checks/README.md). The page's read-only server is checked in [checks/output/f_readonly_server_writes-mac.txt](checks/output/f_readonly_server_writes-mac.txt).

## Not yet

The full table, with where each item is stated: [docs/evidence.md](docs/evidence.md).

- Two real laptops have never been run together; the tests run several copies on one Mac.
- No person has clicked through Windows. An Intel Mac and Linux on real hardware were not run.
- Signing with a real fingerprint reader: only software passkeys and Chromium's virtual authenticator are tested.
- The Mac app has no icon of its own yet.
- OpenCode's plugin has limits of its own ([docs/limits.md](docs/limits.md)). An idle Codex helper hears at its next prompt unless the switch `wake` is on ([docs/always-on.md](docs/always-on.md)).
- The relay (a Cloudflare Worker that could hold a key for you) is not deployed, and the app does not use it.

## Documents

[How it works](docs/how-it-works.md), [limits](docs/limits.md), [evidence](docs/evidence.md), [gatekeeper](docs/gatekeeper.md), [slips](docs/slips.md), [permissions](docs/permissions.md), [sync](docs/sync.md), [refusals](docs/refusals.md), [clashes](docs/clashes.md), [changes](docs/changes.md), [passkeys](docs/passkeys.md), [hooks](docs/hooks.md), [always on](docs/always-on.md), [labels](docs/labels.md), [dark line](docs/darkline.md), [app screens](docs/app-screens.md), [the Graph's drawing](docs/bloom.md), [judge path](docs/judge-path.md), [Windows](docs/windows.md).

Terms: the gatekeeper is the one program that writes a laptop's graph. A slip is a small signed file saying what one helper may change. Kinds are the file that says what kinds of item exist and which links are allowed between them. A passkey is the key a person signs a change with, held by their device. A copy is one laptop's folder holding its graph, its change log and its keys.

## Outside tools, AI use and licence

- **Outside tools:** Relate (the graph database, run on each laptop), Python packages from PyPI, Node.js to build the app and run its screen tests, Chromium for the tools that take pictures and check signing, and, for Talk and the Notes assistant only, your own Claude Code or Anthropic's API. The assistant sends what a person says or pastes in Talk, with the product's signed state, to Anthropic ([docs/assistant.md](docs/assistant.md)).
- **AI use:** Claude Code (Anthropic) was used to plan, build and review this project. The app also calls Anthropic's Claude at run time, through the person's own Claude Code or their own key, only for the Notes assistant, Talk and the event suggestion. What was and was not reused: [DISCLOSURES.md](DISCLOSURES.md).
- **Licence:** MIT ([LICENSE](LICENSE)).
