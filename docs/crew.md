# The research crew

Jonathan's words (12/5, 03:30): "It shouldn't just be shared research notes I think. It should be a way for AI helpers to do research almost autonomously on validating and adversarially reviewing the project idea. But it should stop like at some point though but yeah."

After the team writes its idea, a small crew of AI helpers researches it on its own and challenges it. Every finding is a research note (`docs/research.md`) that supports, contradicts or is about a part, a scoring line or the idea. The crew stops at a set point and hands the team a short report with at most three suggested changes and a draft of marks. The crew drafts; only people sign: a suggestion or a mark counts only when a person checks it and signs it (later, on a screen). The crew's code is `src/gatekeeper/crew.py`, its prompts are `src/gatekeeper/crew_prompts/`, and it is the command `crew` of `python -m gatekeeper`.

```
python -m gatekeeper crew DIR [--idea ID] [--person NAME] [--minutes N] [--cap-usd X] [--rounds N] [--model M] [--jobs a,b,...] [--project FOLDER] [--claude CMD] [--editor-seconds N] [--detach]
python -m gatekeeper crew DIR --status
python -m gatekeeper crew DIR --stop
```
`DIR` is the copy folder. `--idea` is needed only when the copy has more than one idea. `--person` is the person the run is for (default: the person `start` recorded for this copy in `start.json`, else the one person with a slip in the copy). `--jobs` runs only the jobs named. `--project` is the project's folder, which the judge may read, read-only. `--claude` is the command that runs `claude` (default `claude`). `--editor-seconds` is the editor's own time limit (default 300). `--detach` starts the runner in the background and prints its process id.

## Whose login, and what it costs
Every crew job is a `claude -p` session on this laptop, run by the person who starts the run, on that person's own Claude Code login: Claude Code's own web search and web fetch, no app key and no API key. The run spends that person's Claude Code usage. On a subscription nothing is charged per call; the figure the crew counts against its cap is the `total_cost_usd` Claude Code reports in each call's result line, which is a measure of use, not money charged. A run with the defaults below can use up to about ten dollars of that figure, and all jobs of a round run side by side, so a round can use a good part of it in a few minutes. A teammate's login is never used: each person runs the crew on their own laptop. A call never sees the sign-in variables of the terminal it was started from: the runner removes `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_FOUNDRY_API_KEY`, `CLAUDECODE` and every `CLAUDE_CODE_*` name except `CLAUDE_CODE_OAUTH_TOKEN` (the same list `tools/real-session/helper.py` removes, which a test compares) from the environment of every job call, the editor call, the `claude` checks and the runner itself, so a crew started from a terminal that holds an API key never bills that key.

## The jobs
All jobs run side by side, one `claude -p` call each per round. Each call ends with one line of JSON, `{"done": [...], "left": [...]}`, naming its checklist items; a job whose checklist is done sits out later rounds. Each job has its own prompt in `src/gatekeeper/crew_prompts/` (one per job, written for any event, none naming a contest) and its own checklist.

- `rules`: reads the event's pages (the saved ones from the laptop, else by address), checks whether the rules ask for prompt logs or chat history as evidence and whether the repository must be public, looks up each judge's public work and reads any idea list the organizers published. Checklist: the event's pages read (with those two checks); each judge looked up; any idea list read. It runs only when an event is signed.
- `field`: where the event shows a gallery, the closest rival entries and the ideas nobody took. Checklist: the gallery read (or none found); the five closest named; the untaken ideas named.
- `problem`: first-hand accounts that support or contradict the idea's sentence. Checklist: at least three first-hand accounts; at least one that contradicts, if any exists.
- `review-1` and `review-2`: two independent adversarial reviewers of the idea (its sentence, product statement and live parts). They run the same prompt apart and never see each other's notes. A reviewer's note has its own argument text as its source (fingerprinted, address `crew:review-1`). Checklist: a case made on each live part and on the idea as a whole.
- `judge`: a stand-in judge scoring the idea as it stands against the event's scoring lines ("how would we score right now?"), one note per line with its score in the summary ("Usefulness: 14 of 20 - ...") and a stance: supports for a strong line, contradicts for a weak one. With `--project` it reads the project's files read-only. It also drafts marks: for each scoring line the part that answers it and for each required item the demo step that shows it, with a one-line why (in its closing JSON line, `"marks"`). Checklist: every scoring line scored. It runs only when an event is signed.
- The editor: after the last round, one more call (Read only) reads the run's notes, the idea and the event from a JSON file the runner writes, and writes the report.

A job sees the idea (its sentence, product statement and live parts with their ids), the event if one is signed (its name, deadline, scoring lines and required items with their ids and words, each source's address and, where the page is saved on this laptop, the path of a copy to Read), the ids it may link a note to, how to save a note, its checklist and, from round 2 on, the titles of its own notes so far. It never sees another job's notes.

## What a job may do
A job's call has only these tools: WebSearch, WebFetch, Read, Grep, Glob, and Bash for `./note` and `./note-link` only (`--tools` and `--allowedTools`, with `--permission-mode dontAsk` and `--permission-prompts none`, so anything else is refused without asking; the permission checks are never bypassed). Every call also gets `--restricted`, which confines the file tools to the call's working directory and its `--add-dir` folders, and makes Claude Code ignore the folder's settings files (the job's hooks are given with `--settings <job folder>/.claude/settings.local.json`). A job's working directory is its own folder, so it cannot read the copy (`keys/` included), the user's home, the run's `state.json` (which holds every job's session id) or another job's folder. Only the judge gets `--add-dir PROJECT`, read-only, when `--project` is given. A job saves a finding only through `./note`, a small program in its folder that runs `python -m gatekeeper.hooks note --copy DIR --run RUN_ID --session SESSION ...` (`./note-link` runs `note-link`; `docs/research.md`). `./note` puts its fixed flags (`--copy`, `--run`, `--session`, `--folder`) after the job's own arguments, so a job cannot override them. `./note` also takes `--argument TEXT`, the job's own argument in full: the text is kept in the job's folder and given to the note command as its source, with address `crew:<job>`. Each note is `FOUND_IN` the run.

## The stop rules
The run stops at whichever comes first. These defaults are the build's choice and Jonathan's to change:

| Rule | Default | `stopped_by` |
|---|---|---|
| time box | 30 minutes (`--minutes`) | `time box` |
| usage cap | 10 dollars of Claude Code's own reported cost, summed over the crew's result lines; a result with no cost counts one twentieth of the cap (`--cap-usd`) | `usage cap` |
| saturation | two rounds in a row in which the run's notes gained no new link | `saturation` |
| every job's checklist done | | `checklists done` |
| most rounds | 4 (`--rounds`) | `round limit` |
| a person | `crew DIR --stop` | `stopped by a person` |

A round starts only when the time box has at least ten seconds left (or half of a box shorter than twenty) and the cap leaves every job still running at least one cent; otherwise the run stops with that rule before the round. If no job is left to run (each is done or has failed twice in a row), the run ends with `no job left`. At the time box, the cap or a stop, the jobs still running are stopped by their own process ids: SIGTERM, then SIGKILL after 10 seconds, never by name. What a stopped job already saved stays. The rules in force are written on the run (`ResearchRun.rules`) and printed by `--status`. Each job call of a round gets `--max-budget-usd`: what is left of the cap divided among the jobs still running, rounded down to the cent, so the calls of a round are given no more than what is left in total. The editor's call gets what is left (at least one cent) and a time limit (`--editor-seconds`, default 300): after it the editor is stopped by its process id, `state.json` records `editor_timed_out`, and the report is written without it.

## The report
When the run stops, the editor writes `{"text", "suggestions", "marks"}`. The runner checks every id and drops what does not check out: a suggestion's parts to drop must be top-level parts of the idea's current version (`PART_OF` the version itself: a signed change drops those; a part nested in another part makes the suggestion invalid) and its notes notes of this run, at least one and at most 20 (`changes.MAX_BASED_ON`; more are cut to the first 20); a mark's thing must be a live part (for a scoring line) or a step of the current demo (for a required item) and its target a scoring line or required item of the signed event. It keeps at most three suggestions, and writes the report text (at most 2,000 characters) with a last line counting what it dropped: `Checked by the runner: 3 suggestions and 1 mark kept; 5 dropped (an id not in this run, or not valid).` If the editor gives no marks the judge's own checked marks stand in. The text, the suggestions JSON and the marks JSON are each at most 2,000 characters (`schema.MAX_TEXT`): whole entries are dropped from the end, JSON is never cut. A report is written every time, also when the editor fails (then its text says how the run ended). The report is `report.json` in the run folder and a `ResearchReport` in the graph.

## What a run writes
Through the running `up`, as the laptop's one helper identity (the helper slip needs the crew lines, `research.CREW_SLIP_LINES`; `./start` offers the newer slip with the kinds upgrade):
- `ResearchRun` (`at`, `rules`, `jobs`): `RUN_OF` the idea and its current version, `STARTED_BY` the person. `rules` is the stop rules in force as JSON; `jobs` each job's name and checklist as JSON.
- Each job's notes: `ResearchNote`, `NOTED` by the job's own Agent, `FOUND_IN` the run, and their stance links.
- Each job's Agent, made by the runner before the job starts: id from the job's session (`hooks.agent_item_id`), name `crew <job>`, tool `research.CREW_TOOL` (`crew`), and `WORKS_FOR` the person. The hooks are installed in `record` mode in each job's folder and find the Agent taken.
- `ResearchReport` (`at`, `stopped_by`, `text`, `suggestions`, `marks`): `REPORTS_ON` the run. `suggestions` is a JSON list of `{"sentence", "reason", "goes": [part ids], "based_on": [note ids]}`, `marks` a JSON list of `{"thing", "target", "why"}`.

A run with no report is running while its runner's process lives on this laptop, else it ended without a report. The kinds are in `docs/kinds.md`.

## Where the files live
The team's home is the folder that holds the copy (with `start`, `~/.local/share/<product>/<project>-<8 hex>/`, which also holds `copy/`, `shared/` and `start.json`). A run's folder is `<home>/crew/<run id>/`, outside the copy and outside the project:
- `state.json`: the runner's process id, the rules, each job's round, status (`waiting`, `running`, `done`, `failed`, `stopped`), checklist and process id, the cost so far, the stop reason and the report's id. `crew DIR --status` prints it.
- `<job>/`: the job's working folder, with the hooks in `record` mode (`.claude/settings.local.json`), `note`, `note-link`, the prompt of each round (`prompts/`), its transcript (`transcripts/`, one line per stream-json line), a copy of each saved event page (`pages/`) and any `--argument` text (`arguments/`). A job's session id is fixed for the run; round 1 starts it with `--session-id` and later rounds continue it with `--resume`.
- `editor/`: `input.json` (what the editor reads) and its transcript. `report.json`: the report as written.
- The runner's output, when it is started in the background (`--detach` or the app), goes to `<home>/crew/runner-<time>-<pid>.log`.

## Refusals
Before anything is written, `crew` refuses in one plain line (exit 1) when: no `up` is running for the copy; the copy's kinds have no crew kinds (take the newer kinds file); the laptop's helper slip lacks the crew's lines; the copy has no idea, or the idea has no current version; the person has confirmed nothing on this team; a run of this copy is already running; `claude` is missing or not logged in (`claude --version`, then `claude auth status`); `--jobs` names a job that does not exist or needs an event that is not confirmed; a time box or cap that is not above 0.

## Stopping and status
`crew DIR --stop` stops a running run by the stop rule (`docs/always-on.md`): the runner's process id comes from `state.json` and `ps -p PID -o command=` must show this runner with this copy; it then sends SIGTERM, and the runner stops its jobs, writes the report (`stopped by a person`) and exits. If either check fails, nothing is stopped. A stop that arrives while the editor is writing gives the editor up and writes the report without it.

## From the app
The Research screen starts and stops a run through the page server (`docs/app-writes.md`, "The crew's routes"): `POST /api/research/crew` starts `crew DIR` for the page server's copy, `--person` and `--project`, with only the stop rules the person changed, and answers 202 `{"run": null, "pid": n}` as soon as the runner's process is started, never waiting for the run to appear (the runner's own refusals go to its log and show beforehand as `crew.why_not`; the screen reads the run from `GET /api/research`), and `POST /api/research/crew/stop` stops by the same stop rule as `--stop`. A start spends the person's own Claude Code usage (the figures above), so the app asks once, naming the stop rules and that, before it sends the request. `GET /api/research` carries `crew` (whether a run can start here and why not, in the words of the refusals above; the defaults) and `runs` (each run from the graph, with this laptop's state file over the ones started here: `running`, `here`, `cost_usd`, `round` and each job's state and ticks), described in `docs/page-data.md`. A run made on another copy and synced shows with `here: false` and no live fields: only the laptop that started a run can show or stop it.

## What it cannot do
- It does not change the plan: every note is research, and a person's signed change must cite a note (`BASED_ON`) for the plan to rest on it. A suggestion or a mark is a draft; nothing the crew writes is signed.
- It cannot check that a job read what its note says it read: a note's text is the job's word. The note records prove the laptop, not the session.
- It reads the open web only; it cannot read a page that needs a login, and a job that cannot find something says so in a note or leaves it out.
- It stops by whichever rule comes first, not when the research is "enough": the report says which rule stopped it.
- The cost figure is Claude Code's own report. A job stopped before it reports a result counts one twentieth of the cap.
- A job's tools are limited by Claude Code's own permission rules (`Bash(./note *)` matches commands that start with `./note`); the crew relies on those rules for the limit.
- The runner needs the laptop awake and `up` running for the whole run; a run on a copy whose `up` stops can no longer save notes.
- No real `claude` call is made by the crew's tests: they use a stand-in with the same flags and stream shapes (`tests/crew_standin.py`). The first real run is a separate check and spends the person's usage.

## Tests
`tests/test_crew_routes.py` (the app's routes and data, `docs/app-writes.md`), `tests/test_crew.py` (the prompts, the report's checks, the tool limits, the stop by process id, the wrapper, the `--run` flag, every refusal) and `tests/test_crew_run.py` (whole runs against a real running `up` and the stand-in: every stop rule, a whole run with every job and stance, `--stop`, `--status`, `--detach`, the cap's shares, the editor's time limit, the wrapper's fixed flags, the sign-in names). The stand-in is `tests/crew_standin.py`; it runs the job folder's hooks and `./note` wrapper for real and makes no model call.
