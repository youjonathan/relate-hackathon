# The work list

The work list (switch `work_list`, on in the shipped `switches.json`) shows every part of the current plan in one place, one row each, with where it stands. It sits beside the queue's "Your turn" list (the switch `queue`) and never replaces it: "Your turn" is what a person must decide, the work list is where the work is. With the switch off nothing a person sees changes: no side bar row, no address, no route, and the hooks and the runner do nothing new.

## Giving a part back, then carrying on

A helper that cannot finish its part (its sign-in is near its limit, its process ended, or the overnight run stopped it at the cap) gives the part back instead of leaving it stuck (`src/gatekeeper/giveback.py`):

1. A short state note is committed on the part's own branch, at `.all-nighter/given-back/<part id>.md`: what is finished, what is left in order and where the work is. The helper writes it; when the helper is gone first, the program writes it from the record (the branch, its last commit, the last test results), never from a model.
2. A `GiveBack` record says so in the plan: `GIVES_BACK` to the part, `RETURNS` to the hand-off that was in force (which is then no longer in force, so the part is open again) and `GAVE_BACK` from the helper's Agent, or from the laptop's talk-box Agent when the program did it.
3. The part goes out again like any open part. The next hand-off `CARRIES` the give-back, and the helper it goes to hears one fixed line the program makes from the record (`giveback.carry_line`): who handed it, who started it, and where the note is. The note itself reaches that helper only as a file in the repo it works in.

## Sign-ins

Room is read and handed out per sign-in, not per laptop and tool (`src/gatekeeper/signins.py`). A person names each sign-in with a label ("personal", "school"); the laptop's own `signins.json` (never synced, never committed) says which folder the tool keeps it in. The plan holds one `SignIn` item for each (`tool`, `label`), the link `RUNS_UNDER` from a helper's Agent to its sign-in, `READ_ROOM` from the sign-in to its `Room` readings and `TO_SIGNIN` from a hand-off to the sign-in it goes to. No token, key or folder is in the plan.

**Who takes it.** `takenext.next_for` (switch `runner_next`, a run with no `--parts`) hands a given-back part out with the same rule as any open part, `handout.assign`, with each of this laptop's sign-ins as its own taker. Files first still applies: a sign-in whose helpers already changed the part's files gets it first, so when the first sign-in gets room back before another takes the part, the part goes back to it. A sign-in near its limit takes nothing new, and a sign-in that holds as many parts as its `helpers` takes nothing more. Moving a part to a helper a person names is still Talk's tap.

**In the overnight run.** When a helper ends unmerged at the cap (or at Claude's limit) or because its process died, the runner gives its part back: the helper's own note when it committed one, else the program's note from the record. A stop by the person or at the stop time gives nothing back. A part may be given back at most twice in one run (`runner.MAX_GIVE_BACKS`). A carried-on part on the same laptop starts its new worktree from the given-back branch's tip, so the note is a file in the repo the new helper works in; the safety checks still start at the run's own start commit, so every commit of the old branch is checked.

**The helper's own way.** `python -m gatekeeper.hooks give-back --copy DIR --reason near|ended|cap` records a give-back after the helper committed its note at `.all-nighter/given-back/<part id>.md` on its branch; the session's opening facts name it only with the switch on.

## Sign-in setup

```
python -m gatekeeper.signins add --home KIT_HOME --tool claude --label personal --folder /abs/path/to/its/config --helpers 2
python -m gatekeeper.signins list --home KIT_HOME
```

A helper records the sign-in it runs under when its tool's folder variable (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `OPENCODE_DATA_DIR`, or the tool's default folder) matches an entry. The overnight run starts a helper handed to a sign-in with that folder in its environment.

**Room per sign-in, and the `room` switch.** `docs/room.md` gives no reason in words for `room` being off; what it describes is why turning it on is a decision for the team, not a build: with it on, `hooks install --shared` writes a status line into each working folder's `.claude/settings.local.json` on every laptop, `up` starts a reading thread and every laptop's readings go into the shared plan, and the readers have only been checked against stand-in files (a Claude Code status line input and Codex rollout files), not a live sign-in's limits. This build does not turn it on: with `room` off every sign-in reads `unknown`, and `unknown` still takes work, so the work list and the hand-out per sign-in work without it. With both on, `up` also reads each sign-in's own folder (Codex's rollout files; Claude Code's limit-hit entries under `<folder>/projects`, and the status file only when the laptop has one Claude sign-in, since the status line writes one file per copy) and writes a `Room` linked from the `SignIn`.

## The screen

`#/work` (`screen-work.js`, `docs/app-screens.md`, "Work list"). One row for every live part of the plan, in the plan's order, in one of five states, decided in this order (`src/gatekeeper/workstate.py`):

- **Done**: a run on this laptop merged it (the overnight runs' helper records in the kit's home). The graph holds no "finished" mark for a part, so a part another laptop merged shows as done only there.
- **Given back**: a `GiveBack` exists that no hand-off carries on yet. The row shows the reason in the record's words, who gave it back and the note's path and branch as text. There is no link: the app does not know the repository's web address, and a link that opens nothing is worse than the path.
- **Held**: a hand-off in force names a laptop, or a helper's current task serves the part. The row names the helper, the laptop, the sign-in (its label and tool, from the helper's `RUNS_UNDER`, else the hand-off's `TO_SIGNIN`) and since when; a hand-off no helper has claimed yet says it was handed over and not started.
- **Waiting**: a part it `NEEDS` is in the plan and not done; the row names it. A part that needs an undone part is still Held when someone holds it.
- **Ready**: none of the above.

Below the parts, "Sign-ins": one row for each (laptop, tool, label, its newest room reading, and how many parts it holds). The screen reads `GET /api/work` every 5 seconds (`docs/page-data.md`); the read is `workstate.work_list`, read-only, and `workstate.build` is pure.

## What stays off

With `work_list` off: no `Work list` row, `#/work` opens what an unknown address opens, `GET /api/work` answers as an unknown address (404, and 405 for a POST), and the screen never asks for it. The switch is apart from `queue`. A copy whose kinds have no `GiveBack` or `SignIn` shows no give-backs and no sign-ins; every part is still listed.

## What is not built

- The overnight run's Claude helpers sign in with the one stored token, so a Claude sign-in's folder moves Claude Code's own files and transcripts but not its account; separate accounts per sign-in in the overnight run need one stored token per sign-in.
- A carried-on part on another laptop: the given-back branch lives in the first laptop's git folder (the run never pushes), so the second laptop's helper hears where the note is but cannot read it until the branch is pushed.
- Done is read from this laptop's own runs (above).

## Tests

`tests/test_giveback.py`, `tests/test_signins.py`, `tests/test_work_list_handout.py`, `tests/test_work_list_hooks.py`, `tests/test_work_list_room.py`, `tests/test_work_list_runner.py`, and `tests/test_work_list_e2e.py`: one laptop, two Claude sign-ins; one runs out with seven parts in progress, each is given back with a note, the other carries five on until it is full, and the first takes the last two back by files first when its room returns. Stand-in helpers and stand-in room readings only.
`tests/test_work_state.py` (the five states, the sign-ins, the route with the switch off and on) and `tests/test_screen_work.py` (the screen in node through `tests/js/app_harness.cjs`, the switch-off case included).
