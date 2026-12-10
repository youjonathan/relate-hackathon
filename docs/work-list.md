# The work list

The work list (switch `work_list`, off in the shipped `switches.json`) shows every part of the current plan in one place, one row each, with where it stands. It sits beside the queue's "Your turn" list (the switch `queue`) and never replaces it: "Your turn" is what a person must decide, the work list is where the work is. With the switch off nothing a person sees changes: no side bar row, no address, no route, and the hooks and the runner do nothing new.

## Giving a part back, then carrying on

A helper that cannot finish its part (its sign-in is near its limit, its process ended, or the overnight run stopped it at the cap) gives the part back instead of leaving it stuck (`src/gatekeeper/giveback.py`):

1. A short state note is committed on the part's own branch, at `.all-nighter/given-back/<part id>.md`: what is finished, what is left in order and where the work is. The helper writes it; when the helper is gone first, the program writes it from the record (the branch, its last commit, the last test results), never from a model.
2. A `GiveBack` record says so in the plan: `GIVES_BACK` to the part, `RETURNS` to the hand-off that was in force (which is then no longer in force, so the part is open again) and `GAVE_BACK` from the helper's Agent, or from the laptop's talk-box Agent when the program did it.
3. The part goes out again like any open part. The next hand-off `CARRIES` the give-back, and the helper it goes to hears one fixed line the program makes from the record (`giveback.carry_line`): who handed it, who started it, and where the note is. The note itself reaches that helper only as a file in the repo it works in.

## Sign-ins

Room is read and handed out per sign-in, not per laptop and tool (`src/gatekeeper/signins.py`). A person names each sign-in with a label ("personal", "school"); the laptop's own `signins.json` (never synced, never committed) says which folder the tool keeps it in. The plan holds one `SignIn` item for each (`tool`, `label`), the link `RUNS_UNDER` from a helper's Agent to its sign-in, `READ_ROOM` from the sign-in to its `Room` readings and `TO_SIGNIN` from a hand-off to the sign-in it goes to. No token, key or folder is in the plan.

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

## Tests

`tests/test_work_state.py` (the five states, the sign-ins, the route with the switch off and on) and `tests/test_screen_work.py` (the screen in node through `tests/js/app_harness.cjs`, the switch-off case included).
