# All-Nighter

Remember your last hackathon? Everyone had their own AI agents, and half the night went to getting them to agree.

All-Nighter is one app where your team's agents work from one plan, kept in a Relate graph on every laptop. It takes care of the logistics of building with a team, so you can bring a bigger idea.

Watch the two-minute film: FILM-LINK <!-- waits on landing: the film link, once Jonathan uploads it -->

The pictures below are of an example team: Jonathan, Matthew and Emma are building Clipboard, an iPhone app that keeps what you copy, made of parts such as History, Pins and Keyboard row.

**Research and the rubric.** The Event screen holds the deadline and the judging rubric. Paste the contest's rules page and Claude fills in the scoring lines and required items for a person to check. Research agents read sources, challenge your idea and draft which part answers each rubric line, for a person to sign. Once signed, the Event screen shows those parts under each scoring line.

![The Event screen: the deadline and the scoring lines, each with the parts that answer it](docs/screens/readme-event.png)

**Building, with the work split up.** Each agent takes a part of the plan, and the Agents screen lists each agent with its task. <!-- waits on landing: the Agents panels -->

**Design.** On the Design screen you point at a spot in your product, and the agent that owns that part builds three or four versions in real code, side by side, and names its pick. Click a version to see it up close. <!-- waits on landing: the Design close-up --> Press "Use this" and the agent builds that one. <!-- waits on landing: the Design tab switched on, about 3:15 PM, and your own run with a real model -->

![The Design screen: four versions of one spot side by side, the agent's pick outlined](docs/screens/readme-design.png)

**Is the demo ready?** "Can we demo right now?" on the Event screen walks your demo step by step, with each step's own test result: what works, what to run again, what a change broke.

**Teammates.** Teammates join with the owner's join code, a GitHub sign-in or one Terminal line, and bring the agents they already pay for (Claude Code, Codex or OpenCode). Your designers' and writers' subscriptions get used too.

**When the plan changes.** In the example, Jonathan signs a new plan: "You paste earlier copies from the keyboard, not from an app." iPhone apps can't read the clipboard in the background, so the change drops Background saver and Account sign-in. Each agent hears it at its next step without anyone telling it, with what it means for its own task.

The two agents on dropped parts stop and the others carry on. The Graph screen puts the change in the middle and draws a line to every agent it reaches: red for stopped, white for warned, green for carried on, dashed for not heard yet. In a month of my own builds, 21 of my 71 changes of plan landed while an agent was already working on that exact thing.

![The Graph screen a moment after the change: 3 of 5 agents have heard, and matthew-codex-1 has not heard yet](docs/screens/readme-graph.png)

![The Agents screen a little later: 4 of 5 have heard, matthew-codex-1 has stopped, and each agent's row says what it heard and what it did](docs/screens/readme-agents.png)

**You stay in charge.** Talk is the app's chat with Claude. You talk a change through there, Talk drafts it, and only a person signs it. <!-- waits on landing: Talk as plain chat, with New change inside it --> When something needs a person, such as an agent's question to the team, it arrives in Talk as one message, and you answer by typing. <!-- waits on landing: build/talk-chat, Talk as one place to type with no buttons -->

![Talk, the chat with Claude, with the box where a person writes a change](docs/screens/readme-talk.png)

**While you sleep.** Overnight, Claude Code or Codex agents work through the plan's next parts, write the tests for what they build, and stop at the time you set. <!-- waits on landing: the overnight prompt asks agents to write tests --> All-Nighter merges their work only when the tests pass, and the morning summary says what waits for you.

This is an entry in the Relate by Neo4j hackathon.

## Try it

![The first screen, with the button "Try this out if you're a Relate judge"](docs/screens/readme-signin.png)

On a Mac (macOS 13 or newer, about 2 GB free), paste this into Terminal and press Return. It builds and opens the app in about a minute (if macOS offers its developer tools, press Install and wait a few minutes more).

```
curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
```

Then press "Try this out if you're a Relate judge" on the first screen. You need no GitHub sign-in. The app saves the example team to a folder you pick and opens it with a short tour. Nothing leaves your Mac.

On any Mac or Linux with git, curl, and uv or Python 3.11 to 3.13, `./try` prints in Terminal what the change means for each of the five agents; on Linux that is all you get:

```
git clone https://github.com/youjonathan/relate-hackathon.git
cd relate-hackathon
./setup
./try
```

## Use case

A hackathon team of three or four, each person with their own AI agents, building fast and changing the plan often. Every time the plan changes, someone has to work out which agents it touches, what it means for each, and which of them have heard. All-Nighter answers that from the graph. The example used throughout is the Clipboard team above: five agents, one change of plan, two agents that must stop.

## How it uses Relate

**Mode: directory.** Relate keeps a store either as one file or as a folder (directory mode), and only the folder lets the app read the store while the gatekeeper writes to it. Every laptop keeps the team's plan in its own Relate store, so there is nothing to host. One program, the gatekeeper, is the only writer: it checks each agent's request before writing it and keeps a signed record. A person signs a change by approving it with a passkey or with a signing key the app adds to their GitHub account. The app reads the same store live through Relate's read-only server.

What a change means for an agent is a path. Version 2 of the plan DROPS the part "Background saver"; "Copy alerts" is PART_OF it; emma-claude's work SERVES "Copy alerts"; so emma-claude stops, however deep the dropped part sits:

```
version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
```

This query returns each agent a dropped part reaches, with the part, the work and the agent. After `./setup`, run it on the example's store with `.tools/relate --database demo/store/graph --read-only --mode table "<query>"`:

```
MATCH (v:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice)
      <-[:PART_OF*0..]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent)
RETURN d.title AS dropped, c.title AS part, w.title AS work, a.name AS agent
ORDER BY agent, work
```

```
+--------------------+-------------------+-------------------+-------------------+
| dropped            | part              | work              | agent             |
+--------------------+-------------------+-------------------+-------------------+
| "Background saver" | "Copy alerts"     | "Copy alerts"     | "emma-claude"     |
| "Account sign-in"  | "Account sign-in" | "Account sign-in" | "matthew-codex-1" |
| "Account sign-in"  | "Account sign-in" | "Sign-in button"  | "matthew-codex-1" |
+--------------------+-------------------+-------------------+-------------------+
```

Every link kind, two more queries and the checks on Relate itself: [docs/relate-in-detail.md](docs/relate-in-detail.md).

## Setup and run

Needs git, `curl`, and either `uv` or a Python from 3.11 to 3.13. No sudo.

```
git clone https://github.com/youjonathan/relate-hackathon.git
cd relate-hackathon
./setup
./try
```

`./setup` installs the pinned Python packages and the `relate` 1.3.0 program inside the clone. `./try` plays the example team's weekend into a temporary copy, prints what Jonathan's signed change means for each of the five agents with the graph path beside each answer, and removes the copy. It takes a few seconds.

Your own Anthropic key is optional. A key, or Claude Code signed in on that laptop, runs Talk, drafting a change, the news lines and the Event fill-in. The Research screen needs Claude Code signed in on that laptop, and the Design versions and the overnight run need Claude Code or Codex on that laptop. To keep the key off the screen and out of your shell history, open a new Terminal window and type the line below.

In the Mac's Terminal:

```
read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY
```

Then start the app's pages from that same window, with the commands in Setup in detail (linked below).

For your own team, the owner starts the team and finishes each invite in Terminal.
<!-- if setup screens land by 16:30: For your own team, the owner starts the team and invites teammates from the app's own setup screens. -->

The Mac app, the start and invite steps, Windows, and the commands for the key: [docs/setup-in-detail.md](docs/setup-in-detail.md).

## Where the data lives

The example team's Relate store is committed in this repo at [demo/store/graph](demo/store/graph), and a test keeps it in step with the saved example. On a real laptop each person's store is the `graph` folder inside their team folder, written only by the gatekeeper. The research notes, the event and every signed change sit in the same store.

## What has not been tested

- Two real laptops have never run together. The tests run several copies on one Mac.
- The example team's five agents follow a script. Live Claude Code and Codex agents were checked one at a time.
- No person has clicked through Windows, and an Intel Mac and Linux on real hardware were not run.
- Signing with a real fingerprint reader. Passkeys were tested in software only.
- The owner still starts a team and finishes each invite in Terminal.
<!-- if setup screens land by 16:30: in place of the line above: The overnight run has its own tests, and no real night is recorded yet. -->

## Outside tools, AI use and licence

- **Outside tools:** Relate on each laptop, Python packages from PyPI, Node.js and Electron for the Mac app, Chromium for the picture and signing checks, and your own Claude Code, Codex or Anthropic key for the parts that call a model.
- **AI use:** Claude Code planned, built and reviewed this project with me. At run time the app calls Claude through the person's own key or Claude Code.
- **Licence:** MIT ([LICENSE](LICENSE)).

## More

- [Evidence and checks](docs/evidence-and-checks.md): what was measured, the test runs, the fresh clone, the real agents, and what is not done yet.
- [Every screen in detail](docs/screens-in-detail.md)
- [Setup in detail](docs/setup-in-detail.md): the Mac app, your own team, Windows, Talk and the key.
- [Relate in detail](docs/relate-in-detail.md): the mode, every link kind, the queries and their output.
- [More queries, and a copy of the store of your own to query](docs/look-at-the-graph.md)
- [What was and was not reused](DISCLOSURES.md)
- [The example, whole](docs/example.md), [how it works](docs/how-it-works.md), [the judge path](docs/judge-path.md), [hooks](docs/hooks.md), [sync](docs/sync.md) and [overnight](docs/overnight.md). The rest are in `docs/`.
