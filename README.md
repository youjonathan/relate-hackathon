# All-Nighter

Remember your last hackathon? Everyone had their own AI agents, and half the night went to getting them to agree.

All-Nighter is one app where your team's agents work from one plan, kept in a Relate graph on every laptop. It takes care of the logistics of building with a team, so you can bring a bigger idea.

Watch the two-minute film: FILM-LINK <!-- waits on landing: the film link, once Jonathan uploads it -->

The pictures show an example team: Jonathan, Matthew and Emma are building Clipboard, an iPhone app that keeps what you copy.

**Research and the rubric.** The Event screen holds the deadline and the judging rubric. Paste the contest's rules page and Claude fills in the scoring lines and required items for a person to check. Research agents read sources, challenge your idea and draft which part answers each rubric line, shown under that line once a person signs.

![The Event screen: the deadline and the scoring lines, each with the parts that answer it](docs/screens/readme-event.png)

**Building, with the work split up.** Each agent takes a part of the plan; the Agents screen lists each agent's task. Type "pull an all-nighter" or "start the night" in Talk, and agents start on the plan's next ready parts. Or a person runs `claude` in the project folder, and that agent appears when it starts.

**Design.** Point at a spot in your product, and the agent that owns that part builds three or four versions in real code and names its pick. Click one to see it up close; "Use this" builds it.

![The Design screen: four versions of one spot side by side, the agent's pick outlined](docs/screens/readme-design.png)

**Is the demo ready?** "Can we demo right now?" on the Event screen walks your demo step by step with each step's test result: what works and what a change broke.

**Teammates.** Teammates join with the owner's code, a GitHub sign-in or one Terminal line, and bring the agents they already pay for (Claude Code, Codex or OpenCode). A signed change reached a teammate in a median of about 5.6 seconds, and the slowest of 20 took 12.7 seconds; this was measured with both laptops' copies running on one Mac, sending through a private GitHub repo.

**When the plan changes.** In the example, Jonathan signs a new plan: "You paste earlier copies from the keyboard, not from an app." iPhone apps can't read the clipboard in the background, so the change drops Background saver. Copies now go only between your own phone and laptop, so it drops Account sign-in too. Each agent with hooks hears it at its next step without anyone telling it, with what it means for its own task. jonathan-opencode, added by a person, cannot hear it.

The two agents on dropped parts stop, two are warned, and one carries on. The Graph screen draws a line from the change to every agent: red for stopped, white for warned, green for carried on, dashed for not heard yet. In a month of my own builds, 21 of my 71 changes of plan landed while an agent was already working on that exact thing.

![The Graph screen a moment after the change: 3 of 5 agents have heard, and matthew-codex-1 has not heard yet](docs/screens/readme-graph.png)

![The Agents screen a little later: 4 of 5 have heard, matthew-codex-1 has stopped, and each agent's row says what it heard and what it did](docs/screens/readme-agents.png)

**You stay in charge.** Talk is the app's chat with Claude. You talk a change through, Talk drafts it, and only a person signs it. When an agent has a question for the team, it arrives in Talk as one message.

![Talk, the chat with Claude, with the box where a person writes a change](docs/screens/readme-talk.png)

**While you sleep.** Overnight, agents work through the plan's next parts, write tests for what they build, and stop at a time All-Nighter picks. Work merges only when its tests pass, and the morning summary says what waits for you. An idle Claude Code or Codex session is woken for any signed change it hasn't heard.

This is an entry in the Relate by Neo4j hackathon.

## Try it

![The welcome screen, with the button "Try the example"](docs/screens/readme-signin.png)

On a Mac with macOS 13.5 or newer (13.0 to 13.4 need Node.js 22.12 installed first), paste this into Terminal and press Return. It builds the app and opens it. If macOS opens a window for its developer tools, click Install, then Agree, and wait a few minutes more.

```
curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
```

The app opens on its welcome screen. Sign in with GitHub before you press "Try the example", because only a copy made while you are signed in lets you confirm changes. To sign in, press "Start a project", then "Open github.com/login/device", type the code it shows and click Authorize on GitHub; the app comes back to Start a project, where you press Back. "Try the example" with no sign-in is for looking around. The app puts the example's Clipboard project in a folder you pick, plays the example team's weekend into a copy of its own, and opens it on Product with a short tour. When you press "Try the example", macOS asks once for Touch ID (where the Mac has it) and then your Mac login password, to keep the example's signing key in your Keychain. Choose Allow, not Always Allow. Deny gives you a copy to look at only. Making the example can take a minute or two.

On any Mac or Linux with git, curl and Python 3.11 to 3.13 (uv is optional), `./try` prints in Terminal what the change means for each of the five agents:

```
git clone https://github.com/youjonathan/relate-hackathon.git
cd relate-hackathon
./setup
./try
```

On Linux there is no Mac app. `./start` opens the app's pages in your browser.

## Use case

A hackathon team of three or four, each person with their own AI agents, building fast and changing the plan often. Every time the plan changes, someone has to work out which agents it touches, what it means for each, and which of them have heard. All-Nighter answers that from the graph. The example used throughout is the Clipboard team above: five agents, one change of plan, two agents that must stop.

## How it uses Relate

**Mode: directory.** Relate keeps a store either as one file or as a folder (directory mode), and only the folder lets the app read the store while the gatekeeper writes to it. Every laptop keeps the team's plan in its own Relate store, so there is nothing to host. One program, the gatekeeper, is the only writer: it checks each agent's request before writing it and keeps a signed record. A person signs a change by approving it with a passkey or with a signing key the app adds to their GitHub account. The gatekeeper writes to the folder store while the app reads it live through `relate serve --read-only=live`.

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

Needs git, `curl` and Python 3.11 to 3.13 (`uv` is optional). No sudo.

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

Then quit All-Nighter if it is open, and start it from that same window. Opening it from the Dock or Finder does not pass the key on.

```
"/Applications/All-Nighter.app/Contents/MacOS/All-Nighter"
```

Leave that window open while you use the app. Talk then says "Answering: your Anthropic key". A key is used before Claude Code. For the app's pages without the Mac app, use the commands in Setup in detail (linked below).

For your own team, the owner starts the team with "Start a project" on the app's welcome screen and invites teammates with the Invite button on the team page.

The Mac app, the start and invite steps, Windows, and the commands for the key: [docs/setup-in-detail.md](docs/setup-in-detail.md).

## Where the data lives

The example team's Relate store is committed in this repo at [demo/store/graph](demo/store/graph), and a test keeps it in step with the saved example. On a real laptop each person's store is the `graph` folder inside their team folder, written only by the gatekeeper. The research notes, the event and every signed change sit in the same store.

## What has not been tested

- Two real laptops have never run together. The tests run several copies on one Mac.
- The example team's five agents follow a script. Live Claude Code and Codex agents were checked one at a time.
- No person has clicked through Windows, and an Intel Mac and Linux on real hardware were not run.
- Signing with a real fingerprint reader. Passkeys were tested in software only.
- The overnight run has its own tests, and no real night is recorded yet.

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
