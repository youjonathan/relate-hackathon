# Claude Code's hooks

A hook is a program Claude Code runs at a fixed moment of a session. `src/gatekeeper/hooks.py` is one program for every moment. It makes each Claude Code session an Agent in the team's graph, records the files a helper changes, lets the helper hear a person's signed change at its next step, and (in one of three settings) stops a helper whose task was dropped. It talks only to the running gatekeeper (`docs/always-on.md`) through `client.call`; it never opens the copy for writing. The team's kinds are in `docs/kinds.md`, the sorting in `docs/sorting.md`, the change in `docs/changes.md`.

```
python -m gatekeeper.hooks run --copy DIR --mode MODE [--person NAME]      (Claude Code runs this; the hook's JSON is on stdin)
python -m gatekeeper.hooks claim --copy DIR --choice PART_ID "title"     (a helper or a person, in the working folder)
python -m gatekeeper.hooks say-back --copy DIR --version VERSION_ID "one line"   (a helper that has heard that version)
python -m gatekeeper.hooks install FOLDER --copy DIR --person NAME --mode MODE
python -m gatekeeper.hooks uninstall FOLDER
python -m gatekeeper.hooks status FOLDER
```

## The helper
Each Claude Code session is one Agent item; each inner helper (a hook input with an `agent_id`) is another. The id is `agent-<copy name>-` and 16 hex characters worked out from the session id (and the inner helper's id), so the same session is always the same item and two copies never share one. Its `tool` is `claude-code` and its name is the working folder's name and the first 8 characters of the session id (an inner helper adds its type). The Agent WORKS_FOR the person named at install; the link is made as soon as that person is in the graph (a person is added by their first signed change, so a helper that starts before that is linked at its next step after it).

The laptop's one helper identity signs everything the hooks record (`docs/always-on.md`). Its slip needs the lines in `hooks.SLIP_LINES`: `add Agent (name, tool)`, `add Work (title)`, `add File (path)`, `add Heard (at)`, `link Agent TOOK Work`, `link Work SERVES Choice`, `link Work CHANGED File`, `link Agent HEARD Heard`, `link Heard OF Version`, `link Agent WORKS_FOR Person`, `add SaidBack (line, at)`, `link Agent SAID SaidBack`, `link SaidBack OF Version`. The owner signs them like any slip (`docs/slips.md`); install never changes a slip.

## Taking a task
`claim` adds a Work with the given title that SERVES the part and that this session's Agent TOOK, as three steps ("3 of 3 steps accepted"). It finds its session from `--session`, else from the `RELATE_HOOKS_SESSION` variable the session-start hook puts in the shell's environment, else the newest session in the working folder. It refuses a part id that is not in the graph and records nothing. A session's current task is its latest claim.

## Saying it back
`say-back` records one line in the helper's own words saying what it thinks a version it has heard means for its own task. A person reads the line in the app. It finds its session the way `claim` does (`--session`, else `RELATE_HOOKS_SESSION`, else the newest session in the working folder) and records under that session's own Agent. In order:

1. The line goes through `hooks.said_line` (control characters and line breaks, `\x85` and the Unicode line and paragraph separators included, become spaces; runs of white space collapse; the ends are cut). A result that is empty or longer than `hooks.SAID_MAX` (200 characters) is refused with one plain line, and nothing is recorded.
2. The gatekeeper must be running: "The gatekeeper is not running, so the line was not recorded." Nothing is noted for the next start (unlike `claim`): a line is for people to read now, and a line recorded long after the version it is about would mislead.
3. The Agent must have heard the version, that is, a Heard item with `hooks.heard_item_id` exists that the Agent HEARD and that is OF the version. The command asks the running gatekeeper (`heard`, `docs/always-on.md`). A running `up` that answers "unknown op" is asked through Relate's read-only server instead, with the same one line on stderr asking for a restart. Not heard: "This helper has not heard <version>, so no line was recorded for it."
4. Three steps through the running gatekeeper, signed as the laptop's helper identity like `claim`'s: a SaidBack item (id `hooks.said_item_id`, field `line`; the gatekeeper sets `at`), a SAID link from the Agent and an OF link to the version. It prints `Recorded for <version>: "<line>" (3 of 3 steps accepted)`.

**One line per version.** The item's id is worked out from the Agent and the version, so a second line for the same version is refused ("A line for <version> is already recorded for this helper; it stays as it was.") and the first stays. A refusal by the slip check (a helper slip without the three SaidBack lines) is printed as the gatekeeper's plain reason; so is an answer that did not come in time, with the advice to check before asking twice.

**Shown to people only.** The line is read in the app. No hook passes it to another helper: the read operations the hooks use (`unheard`, `start`, `heard`, and `read_view`) never read a SaidBack item, so a line never appears in a hook's text or in a deny reason. Only a person's signed sentence travels as a sentence.

**Nothing waits.** No hook refuses, delays or asks for anything because a line is missing; a helper that never writes one works exactly as without it. A helper stopped in `stop` mode is refused every tool call, so it cannot record a line.

A copy made with the earlier team kinds file has no SaidBack kind, and its helper slip lacks the three lines, so its helper gets say-back only when the copy is made again with `copy-init --kinds kinds/team.toml` and a helper slip signed with the lines in `hooks.SLIP_LINES`. Editing a copy's `kinds.toml` in place stops it starting (`docs/kinds.md`).

## What each moment does
Every moment first makes sure the session's Agent exists. All hooks use the session's state file in the working folder (`.claude/relate-hooks/`), kept so that a file or a version is not recorded twice; the graph stays the truth.

| Moment | What it does |
| --- | --- |
| Session start (every source: start, resume, clear, compact, fork) | adds the Agent; in `tell` and `stop`: adds as facts how work is recorded (the `claim` command with the copy) and which parts are live (id and title, cut short, at most 12 shown), then everything the Agent has not heard (below). A helper that comes back hears here, before its first step. |
| Each submitted prompt | gives what the Agent has not heard |
| Before each tool call (`stop` only) | refuses the call if the sorting stops this Agent, or if it would edit the hooks' settings or the copy folder |
| After each tool call | after Write, Edit, MultiEdit or NotebookEdit (and Bash where the input carries `tool_response.bashEditDiff.changedFiles`) records each changed file once; then gives what the Agent has not heard |

**Each file once.** The File item is added with `add_if_absent`, named by its path relative to the working folder (one item per path on every copy), and linked CHANGED from the session's current Work the first time that Work touches it. A path outside the working folder is not recorded. Nothing is recorded before a task is taken, because a file needs a Work to hang from. An inner helper takes the session's current Work too (several Agents may take one Work, each sorted), so its files are recorded under it.

## What "heard" means
A current version is heard by an Agent when a Heard item exists that the Agent HEARD and that is OF the version. The hook asks the sorting for the current versions the Agent has not heard. For each one it adds, to Claude's context, facts only:

- an opening sentence, built by the hooks from the data only. For a stopped helper it names the signer and the parts this change drops that the helper's work serves, for example "Google sign-in was dropped by Maya at 11:02. That was your task. Stop." (a part dropped with the part it belongs to reads "Calendar view was dropped by Maya at 11:02, and Drag-to-swap with it."); when the helper's part is not among the parts this change drops, it names no part: "Priya signed a change at 13:30. The part your task serves is no longer in the product. Stop." For any other answer it reads "<signer> signed a change at <time>." and ends "Your task may be affected." (warning) or "Your task carries on." (carry on). The names in it are only parts this change drops, each a part a person signed away, plain and cut short; a part that is in no signed change never appears in it. Its time is the laptop's local time (HH:MM); the facts below keep the record's own UTC time;
- the version, its signer and time, and on its own marked line the signer's sentence word for word, with its line breaks shown as spaces (a sentence longer than 1,500 characters is cut and says so);
- what the version drops (names, at most 5 shown);
- what it means for this Agent's work, in the sorting's words: `stop`, a warning with its reason (a shared file, or a part it needs that is no longer live), `nothing changes`, or that the Agent has no recorded work so the sorting has no answer;
- one statement that ends the version's block, naming the command that records the helper's own reading, with that version's id and the copy filled in, in the style of the session start's line about a task: "This helper's own reading of this change, one line in its own words for the people on the team, is recorded by running: <the `say-back` command with `--version` filled in and "one line" as the placeholder>". It is a statement, never an order, and it is given once per version. In `record` mode nothing is said, and a stopped helper's refusal in `stop` mode carries no statement.

In the facts that follow the opening sentence, part, file and task names are built into the text by the hooks themselves from the sorting's fields, each as a plain quoted name: one line, control characters and line breaks removed, cut to 40 characters. Only a person's signed sentence travels as a sentence: no title, name or file text a helper or a file wrote is passed on as words. The facts that follow the opening sentence are written as statements, never orders. The whole context a hook adds stays under 9,000 characters: with more unheard versions than fit, the newest are heard first and Heard is recorded only for those given; the rest follow at the next step. The text is built first and then Heard is recorded, so a Heard record that is lost or answered late never takes the text with it (a helper may then hear it twice, never not at all). A stopped helper's refusal carries the signer's sentence, so Heard is recorded for it there. Heard is added (deterministic id, so a repeat adds nothing), the OF link to the version and the HEARD link from the Agent. The Heard record is signed and in the change log, so it survives a restart. The time is the record's own. A new Agent that has heard nothing is given every current version at its first moment.

The hook only reads the graph when the copy's last change number has moved since it last looked. It asks the running gatekeeper in one call (`docs/always-on.md`: `unheard`, or `start` at session start, which adds the live parts) and sends the last change number it has cached; the gatekeeper answers `unchanged` when nothing moved, so a step with nothing new costs one socket call. The gatekeeper answers from the store it holds open, on its own writer thread, so a hook run starts no Relate server and never opens the copy. A task's part is checked the same way (`choice`).

`hooks.read_view` asks the same questions through Relate's live read-only server (`pagedata.ReadOnlyConnection`). A hook uses it only when the running `up` answers "unknown op" (it started before this code was installed): the helper still hears, and one line on stderr asks for a restart. After updating the code, restart `up` (`docs/always-on.md`). `tests/test_fast_hooks.py` compares the two paths on the same graph: the example session and the reviewer cases give the same view, field for field, and so the same text.

## The three modes
One switch, set at install (`--mode`):

| Mode | What the hooks do |
| --- | --- |
| `record` | record the Agent, its task's files and the WORKS_FOR link; say nothing, so no Heard item is made |
| `tell` | record, and give what is not heard yet; never block |
| `stop` | give it, and refuse a stopped Agent's next tool call |

In `stop` mode the pre-tool hook answers with Claude Code's deny (`permissionDecision: "deny"`). The reason holds the signer's sentence word for word, what was dropped and what it means for this Agent. Any tool call of a stopped Agent is refused, a read as well as a write. The Agent is stopped when, for a current version, the sorting says stop: its Work serves a part that is not live. The pre-tool hook is installed only in `stop` mode. A hook that fails or runs out of time lets the call through (Claude Code's default).

**Settings are guarded.** In `stop` mode the pre-tool hook also refuses a tool call that would edit the hooks' own entries or the copy: a Write, Edit, MultiEdit or NotebookEdit of any `settings*.json` in a `.claude` folder, of anything under `.claude/relate-hooks/`, or of anything inside the copy folder; and a Bash command that names the copy folder, `settings.local.json`, `.claude/settings`, `relate-hooks`, `hooks install` or `hooks uninstall`, or `disableAllHooks`. A command that is exactly one `claim` or exactly one `say-back` and nothing else on the line passes this guard (the same form rules for both), but a stopped helper is refused every tool call, a `claim` or `say-back` included: a later task does not clear an earlier stop. `record` and `tell` guard nothing.

## Install
`install FOLDER --copy DIR --person NAME --mode MODE` writes the hook entries into `FOLDER/.claude/settings.local.json`:

- It merges: every other key, event, matcher group and handler stays as it was and in its place; ours are appended as their own groups. Installing again replaces only our entries (a changed mode or copy), so it never doubles them. A settings file that is not a JSON object stops the whole install before anything is written.
- It installs into every working folder of the same repo (`git worktree list`), so a second working folder is covered. A folder that is no repo gets just itself.
- The file is not tracked: `/.claude/settings.local.json` and `/.claude/relate-hooks/` are added to the repo's `.git/info/exclude` (shared by its working folders), and Claude Code's own convention is that this file is for a person's local settings.
- Each of our entries is one command line, `PYTHONPATH=<src> DO_NOT_TRACK=1 RELATE_PROGRAM=<relate> <python> -m gatekeeper.hooks run --copy DIR --mode MODE --person NAME`, with a 30-second limit; the entries for session start and a submitted prompt have no matcher and the others match every tool.

- The command points at the checkout whose `hooks.py` ran the install (`<src>` is that checkout's `src/`), so run install from the repo's main checkout, not from a worktree that may be removed.
- The list of working folders is read when install runs: a working folder added afterwards has no hooks until install is run again.
- The settings file keeps its own indentation when it is rewritten.

`uninstall FOLDER` removes only entries whose command runs this program, in every working folder of the repo. It never deletes the settings file and never touches an entry, group or empty event list that is not ours; a `hooks` entry that install made goes with our last handler, one that was there before stays. `status FOLDER` lists each working folder of the repo with its mode, copy and person, and says how many have the hooks ("2 of 2 working folders have the hooks"). The exclude lines are left in place.

## When the gatekeeper is down
No socket means `client.call` raises `GatekeeperDown`. The hook then lets the work through, says nothing, and notes (`client.note`, `docs/always-on.md`) what it would have recorded, each once: the Agent (once per session, however many steps run while it is down), a claimed task (the Work, its SERVES and TOOK links) and each file once (the File and its CHANGED link). The next `up` takes the notes in before it serves anything, in order, as the helper identity, with every check a live request gets. A version cannot be heard while the gatekeeper is down, so no Heard item is noted. If the request was sent and no answer came (`NoAnswer`) the hook does nothing more and never notes it: it may have been applied. The WORKS_FOR link is not noted (the person may not be in the graph yet); it is made at the first step after the gatekeeper is back.

## What this does not do
- **A guard, not a wall.** A helper determined to get round a hook can: it can run its own tools outside Claude Code, edit files through a path the guard's text checks do not see, or end the hook's process. Hooks make the common path safe and the story of who heard what; they are not a boundary. The gatekeeper's own checks (slips, signatures) are the boundary.
- **Claude Code only.** Other helpers (Codex, OpenCode) have no hooks here and show as Agents only when something else records them.
- A Bash command that changes files is recorded only when Claude Code reports the changed files (`bashEditDiffEnabled`, version 2.1.269 or later; it records them in every permission mode when that setting is on, and in some modes without it). Best effort.
- A change signed after a helper's last step is heard at its next step, not before it. Nothing interrupts a step in progress.
- A helper whose Agent has several Works takes the most serious answer (`docs/sorting.md`), so a later task does not clear an earlier stop.

## How long a hook run takes
Measured on Jonathan's Mac (Apple chip) on 2026-11-28, against a running `up` that holds the example session's graph (`demo/sessions/example/`, played into a copy). Each figure is the median of 10 runs of the whole hook process, from start to exit, each run in a new session and folder. The copy holds no helper key, so the hook's own writes (the Agent, Heard) are refused and logged.

| Moment | Real check of 2026-11-28 (a desktop session, earlier code) | Read-only server path (`read_view`) | Ask `up` (`unheard`, `start`) |
| --- | --- | --- | --- |
| Session start (reads the graph, gives the example's version) | 13.2 s | 1.62 s | 0.11 s |
| After a tool call, news to read | 4.5 s | 1.65 s | 0.10 s |
| After a tool call, nothing new (cached) | not measured | 0.14 s | 0.10 s |

The read-only server path spends about 0.94 s starting Relate's read-only server, 0.11 s loading the `mcp` client library, 0.03 s on the queries and about 0.3 s closing the server. Asking `up` is Python's start (0.03 s), the hook's imports (about 0.06 s) and one or two socket calls; a hook run loads neither `pagedata`, `mcp` nor `sorting`. One `unheard` read took 2.3 ms on the example graph (at most 3 ms in 30 calls). Reads go through the gatekeeper's one writer thread and wait in line with writes, so a read behind a long write waits for it. The real check's figures come from a larger graph in a desktop session.

## Tests
`tests/test_say_back.py` checks the command, the statement, the guard, that a line never reaches another helper and that a line is synced to a second copy and replayed there. `tests/test_fast_hooks.py` checks that asking `up` gives the same view and text as the read-only server on the example and on the reviewer cases, that the read operations change nothing in the graph, and that a hook still gives the helper its words when the running `up` is older than the code. `tests/test_hooks.py` feeds hook JSON to `run` against a real running `up` in temporary folders, with a software passkey for the signed change (it shows the checks work, not that a real passkey protects anyone). `tools/hooks-real-check/run.sh` runs real Claude Code helpers (`claude -p --model haiku`) in two working folders of a throwaway repo and saves its output in `tools/hooks-real-check/output/`; it costs model use and is not part of the suite. `tools/hooks-real-check/desktop_check.py` prepares the same check for a Claude Code session started in the desktop app: `setup ROOT` makes the world, a project folder with the hooks installed, a running `up` and a watcher that signs version 2 once `one.txt` appears, and prints the prompt for the session; `check ROOT` lists the claude-code Agents with what each took, its files and what it heard; `stop ROOT` stops the `up` and the watcher. `tools/hooks-real-check/say_back_check.py ROOT --model MODEL` (through `run_say_back.sh MODEL`) runs two real helpers at once in two working folders, one under a part version 2 drops and one under a part it keeps, with prompts that name only their task, and reports from the graph whether each recorded a `say-back` line unprompted (`output/say-back-<model>.txt`); it costs model use and is not part of the suite.
