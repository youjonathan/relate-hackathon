# All-Nighter: AI helpers work through the plan while you sleep

All-Nighter is a command, `./all-nighter`, that starts AI coding helpers (Claude Code and, if you ask, Codex) on parts of your team's plan, each in its own copy of your project, and stops at a time you chose. In the morning it prints a summary of what got done, what the helpers chose, and what waits for you. It works only on the plan's parts you name, and it never picks a part, a stop time or a usage cap for you. The laptop is left open and plugged in; nothing else needs setting up.

The code is the package `gatekeeper.overnight` (`src/gatekeeper/overnight/`). Nothing here changes how `start`, `join` or the hooks work; All-Nighter calls them as they are.

## The three settings only a person picks
1. **Parts.** Which open parts of the plan the helpers may work on (`--parts`, by id or exact title). A part you did not name never runs. `./all-nighter parts` lists what could be picked.
2. **Stop time.** When the helpers stop (`--until`). Two forms: a time of day such as `08:00` (the next time it comes, local time) or a full date and time such as `2026-12-06T08:00` (no zone means local time). It must be in the future and at most 24 hours away.
3. **Cap.** How much usage the night may spend (`--cap`): `80%` of the Claude account's week as Claude reports it, or `6h` of helper time (both programs together).

A fourth, optional setting is the test command (`--test "CMD"`): without it nothing is merged and every branch waits for you by name in the morning.

## The commands
Run them in your project's folder, or give `--project DIR` (the project's folder) and `--home DIR` (the kit home, normally found from the project's kit file).

| Command | What it does |
| --- | --- |
| `./all-nighter parts [--idea ID] [--json]` | lists every part of the current plan with `can start` or the reason it cannot (taken, blocked); parts that left the plan are named after the list |
| `./all-nighter start --parts P... --until TIME --cap CAP [--test CMD] [--test-timeout MIN] [--codex] [--helpers N] [--model M] [--idea ID] [--claude CMD] [--codex-cmd CMD] [--modal] [--foreground]` | starts a run and, unless `--foreground`, lets it go on without the terminal |
| `./all-nighter status [RUN] [--json]` | says how a run stands (default: the latest): running, ended with its reason, or not running with no stop record; the start and stop times, the cap, the newest usage reading, one line per helper, and the number of cards waiting |
| `./all-nighter stop [RUN]` | asks the run's process to stop and waits up to 60 seconds for it to stop its helpers and write the summary; when the process is not running it writes `stop-request.json` and says there is nothing to stop |
| `./all-nighter done-when PART [--add ITEM ...] [--accept] [--show] [--idea ID]` | the part's "done when" list (see below): `--add` writes it, `--accept` accepts a helper's draft, with neither (or `--show`) it prints the list and its status |
| `./all-nighter summary [RUN] [--json]` | prints the morning summary, built from the run's folder, so a run that died with the laptop still gets one |

Options of `start`:
- `--test-timeout MIN`: minutes the test command may take (default 20).
- `--codex`: also start Codex helpers. Without it only Claude helpers run.
- `--helpers N`: helpers at once, 1 to 4 (default 2).
- `--model M`: the Claude model (default `claude-sonnet-5-5`).
- `--claude CMD`: the command that starts Claude Code, read as words (default `claude`). A command with `standin_claude` in it is a stand-in: no login is checked and no token is used, for example `--claude "python3 tools/real-session/standin_claude.py"`.
- `--codex-cmd CMD`: the command that starts Codex, read as words, with `exec` and its flags added after it (default `codex`). A stand-in is the real `codex` with its settings in front, as `tools/overnight-check/check.py` builds it: `env CODEX_HOME=<scratch folder> OPENAI_API_KEY=dummy codex -c model_provider="standin" -c ...`.
- `--modal`: refused at start with one line, "running helpers on a Modal machine is not built yet" (see the end of this page).
- `--foreground`: run in this terminal, as the process that started. `status`, `stop` and `summary` see it as running like a detached run.

An error is one line, `error: ...`, on the error output, and the exit code is 1. Success is exit 0.

A detached `start` returns 0 as soon as the runner says it is alive; the run goes on without it. A `--foreground` `start` returns when the run ends: 0 after any normal stop (the stop time, the cap, no parts left, or `stop`), 1 when the run ended with an error. After a normal stop `run.json` holds `stopped_at` and `stop_reason` (`stop-time`, `cap`, `no-parts` or `stopped`; `error` for an error), and `runner_pid` still names the ended process. A percent cap below 75% is refused at start (see the cap).

## What happens overnight
- **Helpers.** At most 2 at once by default (`--helpers`, up to 4). Each works on one part in its own git worktree and its own branch, `overnight/<run id>/<part>`, and the kit's hooks cover that folder (claim, say-back, the Decided lines, in `docs/hooks.md`). When a helper finishes, the next open part starts. A part that needs another picked part waits until that part has finished and merged tonight.
- **Which parts are open.** The plan is read again before each new helper. A part is skipped when it was dropped, when it needs a part that is no longer in the plan (blocked), or when a session that is still running has taken it. If the idea has two current versions (a fork), nothing starts: a person must pick a version first.
- **Merging.** A helper's part must first pass its "done when" list when it has one (see below). The run, not the helper, commits each helper's work, merges its branch into the run's own branch `overnight/<run id>/merged`, runs the test command there, and keeps the merge only if the tests pass; otherwise it undoes the merge and names the branch. The run never touches your working folder or `main`; the summary gives the one line that brings the merged branch in.
- **Stopping.** The run stops at the stop time, at the cap, or when no open part is left, and stops what it started by process id, never by name. Work in progress is committed.

## What a person must decide, and how code catches it
A helper does not judge what needs a person; code catches it.
- **Refused calls.** A Claude helper runs with a deny-list: pushing, remotes, `gh`, deploy and cloud commands, mail, `ssh` and `scp`, `sudo`, `security`, `open` and `osascript`, publishing a package, deleting outside its folder. A Codex helper runs in Codex's `workspace-write` sandbox with no network. Each refused call becomes a card.
- **`NEEDS A PERSON:`.** A helper may end with one line `NEEDS A PERSON: <one question>` (its prompt carries the person-judgment review's list of fourteen in short). That can add a card and never removes one.
- **Left-out lines.** Every Decided line of the type "left out" (something made smaller than asked) shows as a card at the top of the summary.
- **Cards.** A card is a file in the run's folder: the part, one question, the evidence, which line of the list made it a person's, and the refused call if there was one. The same question on the same part is one card.
- **The limit.** A judgment call that needs no refused action, such as rewording the README, is not caught by code. The summary lists every part's Decided lines so you can see such calls.

## The "done when" list
A part may have a list of things that must be true before its work counts as finished.
- **Where it lives.** One file per part, `<kit home>/overnight/done-when/<part id>.json`: the items, whether the list is `accepted` or a `draft`, and whether a person or a helper wrote it. It is outside the project and outside the run folders.
- **A person writes it.** `./all-nighter done-when PART --add "the page loads" "its test passes"` writes the list and accepts it at once; a second `--add` replaces it. At most 12 items, each cut to 200 characters. `done-when PART` prints it.
- **A helper may propose one.** A helper whose part has no accepted list may end with lines `DONE-WHEN DRAFT: <item>`. The run saves them as a draft, and never over an accepted list. A draft is never enforced. The summary shows a card in "Waiting for you" with the command that accepts it, `all-nighter done-when PART --accept`, once.
- **A helper meets it.** At start, each picked part's accepted items go into the run's `settings.done_when` and into the helper's prompt. Before it ends, the helper checks each item and writes one line per item in its last message: `DONE-WHEN <k>: PASS - <proof>` or `DONE-WHEN <k>: FAIL - <what is missing>`. The proof is a command and its output, a file, or a test. The run does not run the proof again.
- **When an item fails.** A helper that finished with an item failed or not reported ends with the reason `checklist-failed`: its branch is not merged, the part is not tried again that night, and the log and the summary say which items failed and give the proof each line carried (cut to 160 characters). The verdict is in the helper's `record.json` as `done_when`.
- **The merge rule.** Passing tests stays the rule for a merge. A part with no accepted list merges on its tests alone.

## The cap
- `--cap 80%` follows the Claude account's week as Claude Code reports it in its own `rate_limit_event` lines. Claude reports its week only past 75%, so a percent cap below 75% is refused at start with one line pointing to an hours cap (`6h`); until Claude reports, the summary says no reading came. Whether Claude reports at all under a stored token is shown by the real check (below).
- `--cap 6h` counts helper-hours across Claude and Codex.
- Codex reports tokens only, so it counts toward an hours cap and not a percent cap; a Codex usage-limit error stops the Codex helpers.
- At the cap: no new helper starts, running helpers are stopped, and work in progress is committed.

## Codex unattended
Codex runs a project's hooks only after a person trusts them in `/hooks`. Overnight no one is there, so the run passes `--dangerously-bypass-hook-trust` (and trusts the one folder inline) only after checking that the worktree's `.codex/hooks.json` holds exactly the kit's entries and `.relate-hook` exactly the launcher's text. If either differs, no Codex helper runs and one line says why. Codex plugins are off, since their hooks would be trusted too. Codex helpers start only with `--codex`.

## Power
At start the run prints one line, "Closing the lid puts a Mac to sleep whatever caffeinate does." The summary does not repeat it.

While the run lasts it keeps the Mac awake with `caffeinate`. On battery it prints one more line before it, "plugged in is safer overnight", and carries on; it never refuses to start. A heartbeat line every 30 seconds goes into the run's folder. If the laptop slept, restarted or died, the morning summary says so and says where each helper stopped (its last output line, its last commit, the files left uncommitted in its folder). Waking after the stop time starts nothing: the helpers are stopped and work in progress is committed.

## The morning summary
`./all-nighter summary` prints, in plain words:
- what each helper did, its branch, and whether it merged (and the test result); for a part with a "done when" list, which items passed and which failed, with the proof given;
- the branches that did not merge and why;
- each helper's Decided lines, grouped by part. **To undo a part:** each part is one merge commit, so `git revert -m 1 <merge commit>` on `overnight/<run id>/merged` takes it out. Overturning a single Decided line is not built (`docs/decided.md`), and the summary says so. A copy made before the Decided kinds were added logs none, and the summary says that too;
- what waits for you, the cards, first the left-out ones, then the "done when" drafts to accept;
- the demo check, read again (`docs/demo-check.md`): the steps whose state changed, and the steps to run again as your morning list. It never runs a demo step; "I ran it and it worked" is a person's signed record.

## The demo check
The run reads the demo check, read-only, at the start and at the end and saves both in the run's folder. The summary compares them.

## Where the files are
One folder per run, `<kit home>/overnight/<run id>/` (the run id is the UTC start time):
`run.json` (settings and state), `heartbeat.jsonl`, `log.txt`, `merges.jsonl`, `usage.jsonl`, `cards/`, `helpers/<nn>/` (the helper's record, its stamped output, its prompt), `worktrees/` (one per helper and the merged branch's), `summary.txt` and `summary.json`, `demo-start.json`, `demo-end.json`. The kit home is where `start` keeps this project's copy (`docs/start.md`). The "done when" lists are in `<kit home>/overnight/done-when/`. Tests and checks use temporary homes; nothing reads or writes your own copy, and port 8770 is never used.

## Not built
- Overturning one Decided line (`docs/decided.md`).
- Helpers on a Modal machine (`--modal`).
- The Agents screen in the app (start, watch, review and merge helpers from a screen).

## Tests and the check
- Tests: `tests/test_overnight_seam.py`, `_plan`, `_claude`, `_codex`, `_power`, `_workspace`, `_merge`, `_usage`, `_cards`, `_summary`, `_run`, `_donewhen` and `_check`. They use temporary folders and homes and a stand-in `claude`; the Keychain is never read and no model is called.
- The check: `.venv/bin/python tools/overnight-check/check.py ROOT` makes a throwaway world in a new empty folder ROOT and runs a short whole night (two small parts, a stop time 6 minutes away, the stand-in Claude), then prints one PASS or FAIL line for each thing it checks and a total (exit 1 on any FAIL). `--dry` prints every step and makes nothing; `--codex` adds Codex helpers (against a stand-in model unless `--real`); `--keep` removes nothing at the end. Its console is saved in `ROOT/check.txt`. See `tools/overnight-check/README.md`.
- The real check: `--real` runs real Claude helpers under the token kept in the macOS login Keychain (`tools/real-session/claude_token.py`). It waits until a token is stored and costs model use; it is also what shows whether Claude reports its week under that token.

The design comes from the overnight build brief and the person-judgment review.
