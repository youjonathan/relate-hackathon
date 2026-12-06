# The Agents screen

The Agents screen is where a person starts, watches, reviews and merges AI coding agents (Claude Code, and Codex when it is installed) on the parts of the team's plan, and where they "pull an all-nighter" over chosen parts. It is the app's face for the All-Nighter engine (`docs/overnight.md`): every agent here is one of that engine's helpers, in a run, in its own git worktree and branch, and a merge is the engine's own merge (into the run's branch, only when the test command passes).

## Opening it
Go to `#/agents` (the page server's address followed by `#/agents`). There is no side bar row for it yet, so no row is lit; the top bar shows the crumb "Agents" and the button "Pull an all-nighter". The page server must have been started with `--project` (the team's project folder, `docs/app-writes.md`); without one the screen shows one line saying the Agents screen has no project, and the top bar has no button.

The code is `src/gatekeeper/app/screen-agents.js` and `screen-agents.css` (every class starts `ag-`) and, on the server, `src/gatekeeper/agentroutes.py`. The screen reads `GET /api/agents` every 2 seconds on its own and writes only through the three POST routes below. Every text from the server goes into the page as text, never as markup.

## What is on it
The screen has three columns: the parts of the plan (left), the agents grouped by part (middle) and, when open, the run settings panel (right). A strip over them tells how the run stands.

**The run strip.** While a run is going: "All-Nighter is running: stops at HH:MM, cap <cap>", with the newest usage line under it when there is one. When the newest run has ended: the run's one-sentence ending, for example "It stopped at the stop time you set (08:00)." With no run, no strip.

**The parts of the plan.** Each part of the plan's current version, nested under its parent, with its note cut short and a pill: "Can start", or "Cannot start" with the reason (taken, blocked, or a part another picked part must finish first). A part that can start has "Start Claude Code" and, when Codex is installed, "Start Codex". When the idea has two current versions (a fork), nothing can start and one line says a person must pick a version first. With no version signed: "No plan is signed yet."

**The agents, grouped by part.** One group per part (in the plan's order), each with its count and its agents, newest first. An agent's card shows:
- the program, its state in words (green "Working" while it runs; afterwards how it ended, in the morning summary's own words, for example "Finished") and its branch;
- the plan line: "On the current plan" (green), "Still on the old plan: it has not heard "<the sentence>"" (amber), "Its part is no longer in the plan" (amber), or "Not known yet" (grey, when its session is not found yet);
- "Waiting for you": each question the run could not leave to the agent (a refused call, or a line it ended with `NEEDS A PERSON:`), with why it is a person's;
- "Decided": each Decided line the agent logged while it worked (what it chose, over what, and why); a "left out" line has a "Left out" tag;
- its live output, the last 60 lines at most: its words, the tools it called, results and errors, each on one line (the stream is read by `stream_to_output`; the stored Claude token is replaced by "[token]"); the box follows the newest line unless the person scrolls up; "No output yet." before the first line;
- "Review changes" and the merge control.

**Merge.** The button is on when the agent has ended, has a branch, was not merged yet and its run has a test command; the merge runs those tests on the run's branch and keeps the merge only if they pass. It is off with the reason beside it: "It is still working", "It has not been wrapped up yet", "It has no branch" or "This run has no test command, so nothing merges". While it runs the button reads "Merging…"; when it is done the card shows "Merged", or the reason it was not merged (for example, the tests failed) with the button on again. Merging is the person's call even for an agent that stopped to ask something: a card in "Waiting for you" does not turn Merge off, and nothing merges by itself because of a click elsewhere.

**The review.** "Review changes" opens `#/agents/<run>/<n>` (the run's id and the agent's number). The left side has "Back to Agents", the part's title, its note under "The plan part it answers", its "Done when" items (marked "not accepted yet" when they are a draft), and the agent with its state, plan line and waiting questions. The right side has the merge control, the branch "against" the run's branch, the changed files with their added and removed line counts, and the diff, line by line (added, removed, hunk and file lines coloured). A diff over 200,000 bytes is cut and says "The diff is cut here." The diff is asked once on entering and again when the agent's state changes. For an agent already merged, the diff is what its merge brought in.

**The settings panel.** It opens from the top bar's "Pull an all-nighter", or from a part's Start when no run is going. It asks for:
- the parts to work (a tick box for each part that can start);
- the stop time (a time of day, local; the server needs it in the future and at most 24 hours away);
- the cap: helper-hours, all helpers together; when a Claude subscription token is stored, a second choice, a percent of Claude's week (75% or more);
- the test command, optional;
- "Also start Codex helpers" (only when Codex is installed);
- helpers at once, 1 to 4 (the one thing with a starting value, 2).

The stop time and the cap are the person's: the screen never fills them in, and the button ("Pull an all-nighter", or "Start" when the panel was opened from a part's Start) stays off until a part is ticked and the stop time and the cap are typed. The test command is optional: while it is empty the panel says "No test command, so nothing merges tonight: each branch waits for you by name in the morning." After the button is pressed, the panel shows the lines the start printed (the start line, the lid line "Closing the lid puts a Mac to sleep whatever caffeinate does.", and any note, including the no-test line) and a Close button. A refusal (a stop time in the past, a cap below 75%, a run already going) shows as one red line in the panel.

## What a Start asks
- A Start on a part while a run is going adds one agent to that run, at once; the card appears under the part.
- A Start while no run is going cannot start anything alone: the server answers 409 `needs_settings`, and the screen opens the settings panel with that part ticked ("Start Claude Code" or "Start Codex"; Codex also ticks "Also start Codex helpers"). The run starts when the person has filled the stop time and the cap and pressed Start. Another refusal (the part is taken, blocked, or not in the plan) shows under the part as one line.

## States
- Not loaded yet: nothing drawn until the first answer.
- No project: one line, no parts, no button.
- No agents: "No agents yet. Start one on a part, or pull an all-nighter."
- Agents shown are those of the runs of the last 24 hours (at most 5 runs).
- A page reload keeps nothing but what the server holds: the run, its agents and their files.

## The routes
All are on the page server (`src/gatekeeper/pageserver.py`), answer JSON, and need the page server's `--project`; without one each answers 409 with a reason. The project's kit (`docs/overnight.md`) must belong to the page server's own copy, else 409. The reads through Relate (the plan, the sessions, the Decided lines) are kept for 5 seconds; files are read each time.

- `GET /api/agents`: 200 `{"ok", "project", "token_stored", "codex", "plan", "run", "agents"}`. `plan` is `{"version" (id, sentence, signer, at, or null), "fork", "parts" [{"id", "title", "note", "parent", "can_start", "why_not", "done_when" ({"items", "status"} or null)}], "not_live"}`. `run` is the newest run (`id`, `running`, `started_at`, `stopped_at`, `stop_reason`, `ended_line`, `until`, `cap`, `cap_text`, `test`, `helpers`, `parts`, `usage_line`, `integration_branch`, `notes`) or null. Each agent has `key` (`<run>/<n>`), `run`, `n`, `program`, `program_name`, `part`, `state`, `state_text`, `branch`, `started_at`, `ended_at`, `plan` (`on_current`, `line`), `output` (`at`, `kind`, `text`), `waiting`, `decided`, `merge` (`state` running or done, `merged`, `tests_passed`, `reason`, `commit`, `at`, or null), `can_merge` and `merge_why_not`. `plan_error` is added when the plan could not be read.
- `GET /api/agents/<run>/<n>/diff`: 200 `{"ok", "key", "branch", "against", "part" (id, title, note, done_when), "files" [{"path", "added", "removed"}], "diff", "cut"}`; read-only git. 404 for a run id or number that is not a helper here ("no such run or helper") or a helper with no branch; 409 when git cannot read the branch.
- `POST /api/agents/start`, body `{"part": <part id>, "program": "claude" | "codex"}`: starts one agent in the run that is going. 200 `{"ok": true, "agent": <the agent as above>}`; 409 `{"ok": false, "needs_settings": true, "reason"}` when no run is going; 409 `{"ok": false, "reason"}` when the engine refuses (the part is taken, blocked or not in the plan); 400 for a missing `part`/`program` or a program that is not `claude` or `codex`.
- `POST /api/agents/overnight`, body `{"parts": [ids], "until", "cap", "test" (text or null), "codex" (true or false), "helpers" (1 to 4)}`: the same as `./all-nighter start`, detached. `parts`, `until` and `cap` are needed (400 otherwise); `test` and `codex` are optional; `helpers` defaults to 2. 200 `{"ok": true, "run": <run id>, "lines": [the start lines]}`; 409 when a run is already going; 400 with the engine's own reason (a stop time in the past, a cap below 75%, a part that cannot start).
- `POST /api/agents/<run>/<n>/merge`, body `{}`: 202 `{"ok": true, "merging": true}`, and the merge runs in a thread of the server (its tests can take minutes); `merges.jsonl` in the run's folder and the agent's record say how it went, and the next `GET /api/agents` shows it. 409 with the reason when it cannot merge (the same reasons as `merge_why_not`); 404 for an unknown agent.

The page server is single-threaded, so nothing long runs inside a request except the two starts (a worktree, a claim and a detached runner); a merge runs in its own thread.

**The gate.** Like every route of the page server, a request needs `Host` to be `localhost:<port>` or `127.0.0.1:<port>` and, when it carries an `Origin`, `http://localhost:<port>` (else 403). The three POST routes also need that exact `Origin`, a JSON content type and a body under the size limit (`docs/app-writes.md`, "The guards on every write route"). The gate stops other web pages; it does not stop other programs on the laptop.

**The programs come only from the server.** The Claude and Codex commands are the server's own (`claude` and `codex`, or the two test-only settings below); no request carries a command, and an extra field in a body is ignored. The tests the merge runs come from the run (`settings.test`), set when the person started it.

## Test-only settings
- `RELATE_AGENTS_CLAUDE_CMD` and `RELATE_AGENTS_CODEX_CMD`: the command that starts Claude Code or Codex, read as words each time a route runs; they replace `claude` and `codex` (a stand-in whose script is `standin_claude.py`, or whose file name starts `standin_`, runs with no login).
- `RELATE_OVERNIGHT_TICK` (seconds between the run's rounds) and `RELATE_REAL_SESSION_TOKEN_SERVICE` (a made-up Keychain service, so the real token is never read): as in `docs/overnight.md`.

## Tests and the check
- `tests/test_agentroutes.py` (the routes, against a stand-in Claude, temporary folders, no model) and `tests/test_screen_agents.py` (the screen's code, run under Node).
- The check: `/opt/miniconda3/bin/python tools/agents-check/check.py [--out DIR] [--browser PATH] [--keep]` drives the screen in headless Chromium against a throwaway world and the stand-in Claude, prints one PASS or FAIL line per check and a total, and saves `agents-empty.png`, `agents-settings.png`, `agents-running.png`, `agents-done.png`, `agents-review.png` and `agents-overnight.png` (`tools/agents-check/README.md`).
