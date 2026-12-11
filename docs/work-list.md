# The work list

The work list (switch `work_list`, on in the shipped `switches.json`) shows every part of the current plan in one place, one row each, with where it stands. It sits beside the queue's "Your turn" list and never replaces it: "Your turn" is what a person must decide, the work list is where the work is. With the switch off nothing a person sees changes: no side bar row, no address, no route, and the hooks and the runner do nothing new.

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

**What a give-back changes, exactly.** Returning a hand-off only reopens the part: the returned Handout is out of force, and so is any other Handout of that part made before the give-back (a runner-up the winner had out-ranked), so it never comes back by itself; a Handout made at or after the give-back's time is a new hand-off and counts. A helper whose part was given back (by itself, or by the program from the record when its process died with no `Ended` record) no longer holds that part: the plan's `taken_by` still names its session, but `takenext.released` drops the hold when a give-back of the part is at or after the helper's newest Work on it (a program give-back by the laptop's talk box releases that laptop's other helpers whose Work on it is strictly older), and a claim made after the give-back holds the part again. Every hand-off of a part with an open give-back carries it (`handout.record` finds it by itself with the switch on): the runner with or without sign-ins, Talk's, a person's. With the switch off `handout.current` is exactly what it was before the work list.

**Who counts as a taker, on every laptop.** A sign-in's `helpers` is in its laptop's own `signins.json` only, so the rule uses what every laptop can read: a sign-in of a laptop taking work is a taker when it holds no part, or when its laptop's newest live `Taking` says `free` is above 0. A laptop with no live `Taking` is seen by no other laptop, so only for its own sign-ins `helpers` decides then. A sign-in of this laptop that is a taker by that rule yet holds as many parts as its own `helpers` stays in the list (so all laptops agree who is ahead) and the part it is given is simply not taken here: a part can wait a round, and no part is handed to two laptops. This laptop is always counted for itself, as before; its own `Taking` is the one published fact, so a stale `free` of 0 can still differ between the laptops until the next refresh (a few seconds).

## Lines per sign-in

Switch `signin_lines` (off in the shipped `switches.json`; `RELATE_SWITCHES_ON=signin_lines` turns it on for one run). It builds on the work list (`work_list`, on) and on room readings (`room`, off), and changes nothing a person sees or a helper hears while it is off.

1. **Three numbers a person sets for each sign-in**, in the laptop's own `signins.json` and nowhere else (they never leave the laptop and are never in the plan): `stop_new_at` (default 85: at or above this percent used, the sign-in takes no new part), `give_back_at` (default 95: at or above it, its helpers finish their step and give their parts back) and `starts` (default 2: at most this many new helpers are handed to the sign-in in any 10 minutes, `signins.STAGGER_MINUTES`). A file with older entries keeps working: a missing number is the default. `1 <= stop_new_at < give_back_at <= 100` and `1 <= starts <= 8`, whole numbers. They are set with `python -m gatekeeper.signins add ... --stop-new-at N --give-back-at N --starts N`, or changed on an entry already there with `python -m gatekeeper.signins set --home KIT_HOME --tool claude --label personal --stop-new-at 80 --give-back-at 90 --starts 1`; `list` shows each sign-in's lines. Percent used is 100 minus `left` of the sign-in's precise local reading (before `room.coarse` rounds it).
2. **Other laptops learn of a crossed line through the plan's existing reading.** With the lines on, `up` writes the sign-in's `Room` reading as `near` once its use is at or above `stop_new_at` (`left` stays the coarse value), so every laptop's `handout.assign` already passes the sign-in over. The numbers themselves are never written.
3. **A sign-in with no reading has no lines.** With `room` off, or a reading of `unknown`, the lines do not apply and the run's cap of helper-hours holds the sign-in instead; the run says so in one note line for each such sign-in.
4. **Staggered start.** A sign-in of this laptop that was handed `starts` (its own entry's value) or more Handouts (every Handout with a `TO_SIGNIN` link to it, a carried-on or returned part too, read through `takenext.started_lately`) in the `STAGGER_MINUTES` (10) minutes before the run's `now` takes no new part this round: like a full sign-in (`full_here`) it stays in the takers list, so every laptop agrees who is ahead, and a part `assign` gives it is not taken here this round.
5. **The reset.** When a sign-in's reading drops after its window resets, the parts it gave back that no one took go back to it by files first (already built). When the open give-back's helper ran under the same sign-in the part is now handed to (`RUNS_UNDER`), the Handout's `why` is one line saying the sign-in has room again after its reset and the part goes back to it because its helpers changed these files (`takenext.BACK_AFTER_RESET`); a part another sign-in gave back keeps its usual `why`.
6. **The give-back line.** At `give_back_at`, each helper running under the sign-in is told once, at its next hook, to finish its step, commit its state note and give the part back. The runner waits up to `GIVE_BACK_GRACE_MINUTES` (10) for it, then stops the helper and gives the part back the program's way, with reason `near`.
7. **The screen.** The work list shows this laptop's own sign-ins' lines beside each reading (`GET /api/work` carries them for this laptop's sign-ins only).

## Sign-in setup

```
python -m gatekeeper.signins add --home KIT_HOME --tool claude --label personal --folder /abs/path/to/its/config --helpers 2
python -m gatekeeper.signins list --home KIT_HOME
```

A helper records the sign-in it runs under when its tool's folder variable (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `OPENCODE_DATA_DIR`, or the tool's default folder) matches an entry. The overnight run starts a helper handed to a sign-in with that folder in its environment.

**Room per sign-in, and the `room` switch.** `docs/room.md` gives no reason in words for `room` being off; what it describes is why turning it on is a decision for the team, not a build: with it on, `hooks install --shared` writes a status line into each working folder's `.claude/settings.local.json` on every laptop, `up` starts a reading thread and every laptop's readings go into the shared plan, and the readers have only been checked against stand-in files (a Claude Code status line input and Codex rollout files), not a live sign-in's limits. This build does not turn it on: with `room` off every sign-in reads `unknown`, and `unknown` still takes work, so the work list and the hand-out per sign-in work without it. With both on, `up` also reads each sign-in's own folder (Codex's rollout files; Claude Code's limit-hit entries under `<folder>/projects`, and the status file only when the laptop has one Claude sign-in, since the status line writes one file per copy) and writes a `Room` linked from the `SignIn`.

## Sign-ins in the overnight run

A part handed to a Claude sign-in starts a helper with `CLAUDE_CONFIG_DIR` set to that sign-in's folder and without the stored token: `CLAUDE_CODE_OAUTH_TOKEN` beats `CLAUDE_CONFIG_DIR`, so a helper that carried it would spend the stored token's account whatever the sign-in. Claude Code then uses the folder's own login. Every sign-in's folder (`signins.json`), the helper's own included, is kept from the model's tools and shell (the sandbox's `denyRead` and `Read`, `Grep` and `Glob` rules) and from the merge's test command, as the kit's key folders are; Claude Code's own process still reads its folder. A helper under no sign-in gets the stored token as before. Because the week reading belongs to the stored sign-in only, a percent cap (`80%`) is refused at start, in a run that takes parts itself with the work list on, when `signins.json` holds a Claude sign-in; give helper-hours. A file that cannot be read names no folder and no sign-in; its error line names it as `signins.json`, never the folder it is in. A part given back twice in one run is not started a third time that night.

## The screen

`#/work` (`screen-work.js`, `docs/app-screens.md`, "Work list"). One row for every live part of the plan, in the plan's order, in one of five states, decided in this order (`src/gatekeeper/workstate.py`):

- **Done**: a run on this laptop merged it (the overnight runs' helper records in the kit's home). The graph holds no "finished" mark for a part, so a part another laptop merged shows as done only there.
- **Given back**: a `GiveBack` exists that no hand-off carries on yet. The row shows the reason in the record's words, who gave it back and the note's path and branch as text. There is no link: the app does not know the repository's web address, and a link that opens nothing is worse than the path.
- **Held**: a hand-off in force names a laptop, or a helper's current task serves the part. The row names the helper, the laptop, the sign-in (its label and tool, from the helper's `RUNS_UNDER`, else the hand-off's `TO_SIGNIN`) and since when; a hand-off no helper has claimed yet says it was handed over and not started.
- **Waiting**: a part it `NEEDS` is in the plan and not done; the row names it. A part that needs an undone part is still Held when someone holds it.
- **Ready**: none of the above.

Below the parts, "Sign-ins": one row for each (laptop, tool, label, its newest room reading, and how many parts it holds). The screen reads `GET /api/work` every 5 seconds (`docs/page-data.md`); the read is `workstate.work_list`, read-only, and `workstate.build` is pure.

## What stays off

With `work_list` off: no `Work list` row, `#/work` opens what an unknown address opens, `GET /api/work` answers as an unknown address (404, and 405 for a POST), and the screen never asks for it. A part whose give-back is older than a Handout in force made after it, or a claim after it, shows as Held, not Given back. A copy whose kinds have no `GiveBack` or `SignIn` shows no give-backs and no sign-ins; every part is still listed.

## What is not built

- The overnight run's Claude helpers started under a sign-in use that sign-in's own account (below). A run still needs the stored token to start any Claude helper (its start check, the percent reading and the token-in-history merge check all use it), so a laptop with sign-ins and no stored token runs no Claude helper; a sign-in whose folder holds no working login ends its helper with an error, and the part goes back (at most twice a night).
- A carried-on part on another laptop: the given-back branch lives in the first laptop's git folder (the run never pushes), so the second laptop's helper hears where the note is but cannot read it until the branch is pushed.
- Done is read from this laptop's own runs (above).

## Tests

`tests/test_giveback.py`, `tests/test_signins.py`, `tests/test_work_list_handout.py`, `tests/test_work_list_hooks.py`, `tests/test_work_list_room.py`, `tests/test_work_list_runner.py`, and `tests/test_work_list_e2e.py`, and `tests/test_signin_lines_takenext.py` (the stagger and the return line), and `tests/test_signin_lines.py` (the lines' numbers, `line_state`, `read_now` and the `near` reading): one laptop, two Claude sign-ins; one runs out with seven parts in progress, each is given back with a note, the other carries five on until it is full, and the first takes the last two back by files first when its room returns. Stand-in helpers and stand-in room readings only.
`tests/test_work_state.py` (the five states, the sign-ins, the route with the switch off and on) and `tests/test_screen_work.py` (the screen in node through `tests/js/app_harness.cjs`, the switch-off case included).
