# What All-Nighter decides for a night

Behind the switch `orchestrator_decides` (on in the shipped file). With the switch on, a person does not fill a form to start a night: All-Nighter decides the settings itself, says what it chose in one line, and a person who wants something else says so in Talk. The code is `src/gatekeeper/overnight/choose.py`; `decide` gathers the inputs on this laptop and returns the choice, and `line` writes the one sentence.

## The six things it decides

1. **Parts.** The runner's own order (`runner_next`, "A run that takes the next part itself" in `docs/overnight.md`): it starts on the plan's next ready part whenever a helper is free.
2. **Stop time** (`stop_time`). The event's deadline is read from this laptop's copy, read-only, through the reader the event screen uses.
   - A deadline more than 75 minutes and at most 24 hours ahead: it stops 60 minutes before it, to land and check the work ("the deadline is 6:00 PM, so it stops an hour before to land and check the work").
   - A deadline more than 15 and at most 75 minutes ahead: it stops 15 minutes before it, and the clause says the deadline is under an hour away.
   - Otherwise (no event, a deadline that has passed or is 15 minutes away or less, or one more than 24 hours ahead): the next 8:00 AM local time that is at least 15 minutes from now ("there is no event deadline tonight, so it stops at 8:00 AM"; "the deadline is Friday 6:00 PM, more than a day away, so ...").
   - A stop time is never more than 24 hours after now. Times are written in words in the local zone.
3. **Spending** (`spending`). A cap of kind `room`: each account keeps a tenth of its usage free (`keep` 10; "half" for 50, else "N%"), with `hours` 6 as the limit for a tool that gives no reading. The readings are Claude's and, when Codex is on, Codex's, from `room.read_claude`, `room.read_codex` and `room.coarse` (`docs/room.md`). A tool with no reading adds "Codex gives no usage reading here, so its helpers stop after 6 helper-hours".
4. **Test command** (`overnight/testcmd.py`). The first of: a Makefile `test` target, a package.json `test` script, Python tests, then a test line of a CI file; the clause names which. A CI line counts only when it starts with the test tool (after an optional `cd <dir> &&` or `X=1 `) and has no word `install`. A Python command is `PYTHONPATH=src <python> -m pytest -q` (`.` when the project has no `src/` folder) with the project's own `.venv/bin/python` by its absolute path, or `python3` when there is no `.venv`, and then the clause says it uses the laptop's python3. The merge runs the command in a fresh copy of the code that has no installed dependencies (no `node_modules`, no `.venv`), so `npm test` and `make test` work only for a project whose tests need none; a project whose tests need them gets its command from a person in Talk ("tests: ..."). With none, the line says so and nothing merges: each branch waits for a person by name.
5. **Helpers at once** (`helpers_at_once`). This laptop's own number (from the laptop's limits, `docs/overnight.md`, "This laptop's limits"; 2 when `laptop_slots` is off). When the best usage left among the tools that give a reading is under 30 percent, one helper at a time ("Claude has 20% of its usage left, so one helper at a time").
6. **Codex** (`codex_choice`). On only when `codex --version` and `codex login status` both succeed here (10 seconds each, no shell): "Codex is installed and signed in here", "Codex is not installed here" or "Codex is installed here but not signed in".

## The one line

`line` says what was chosen in one sentence of at most 300 characters, for example: "Building Groundwork and Texts until 5:00 PM (the deadline is 6:00 PM), on 3 helpers, leaving each of you a tenth of your usage; tests: `pytest -q`." With no parts known it says "the plan's next ready parts"; with Codex it says "on 3 helpers with Codex too"; with no test command it ends "no test command was found, so nothing merges and each branch waits for a person by name." When the line is too long the why clauses are cut before the facts.

## Changing what it chose

A person says so in Talk in words ("Changing what All-Nighter chose" in `docs/talk.md`). The program records it as a `RunChange` (`docs/kinds.md`, "Run changes"), which holds for 24 hours. `decide` applies the rows that rule this laptop:

- `until`: the stop time asked for, held to after now and at most 24 hours ahead.
- `keep`: the percent of usage each account keeps free.
- `helpers`: that many at once, never above this laptop's own number; the clause says so when it was asked for more.
- `codex`: `on` only when Codex is installed and signed in here, else the clause says it cannot; `off` is always allowed.
- `test`: the command given; empty means none.

A changed setting's clause says who asked: "as Jonathan asked in Talk". The choice also lists each changed setting's row under `changed`.

Three rules guard the rows:

- A row stamped later than 5 minutes after now comes from a wrong clock and does not count, so it cannot win for good.
- A `test` row counts on a laptop only when that laptop's own Agent wrote it, because the merge runs the test command and every helper's prompt holds it. A teammate's `test` row is ignored here, and it never hides this laptop's own row. Every other setting counts from any laptop.
- A value with a control character, a bidirectional mark or a line or paragraph separator is refused when recorded; a found test command that holds one is dropped.
