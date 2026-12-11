# Review check

A headless-browser check of the review of a part (`#/review/<run>/<n>`): a real All-Nighter run on a part that has a "done when" list, worked by a stand-in Claude (`tools/real-session/standin_claude.py`: no model, no login, no cost), then the review screen photographed closed and opened in headless Chromium.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/review-check/check.py [--out DIR] [--browser PATH] [--design PATH] [--keep]
```

`--out` is where the pictures and `transcript.txt` go (default `scratch/review-check`, which git ignores). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. `--design PATH` (optional) is a designer's HTML file: the check opens it in the same browser at 1440 wide, photographs the two screens of option 1 (`#w1 .screen`, first closed, second opened) and saves `review-closed-beside-design.png` and `review-opened-beside-design.png` (design on the left, the built screen on the right, the same height, labelled "Design" and "Built"; made with Pillow). The design file is never copied into the repo. `--keep` keeps the temporary folder. It takes about 2 to 4 minutes.

It needs Playwright in `/opt/miniconda3/bin/python`, `git`, and the repo's `.venv` and `src/` (in a worktree whose `.venv` and `.tools` are links, never run `./setup`). Only headless Chromium, 1440 x 900, one browser. It never uses port 8770 or 8765 (the page server takes the first free port from 8830), never reads or writes `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`, and never reads the real Keychain (`RELATE_REAL_SESSION_TOKEN_SERVICE` is a made-up service).

## What it does
1. Makes a throwaway world in a new short folder under the system's temporary folder (this file's `world make`, run under `.venv`, because Relate is there; it calls `tools/overnight-check/world.py`'s `make_world`): an owner key, a copy, `up`, one idea with two signed parts, "Pins" (its note makes the stand-in write a function and its unittest) and "History" (left unstarted), a git project whose tests `python3 -m unittest` runs.
2. Gives "Pins" an accepted done-when list of three items with `./all-nighter done-when Pins --add ...`: "Pinned copies don’t get cleared after 8 hours.", "A copy you pin goes to the top of the row.", "Unpinning a copy takes it off the top."
3. Sets the throwaway world's load line to 64, the highest it takes (`./all-nighter laptop --load-line 64`), so a busy Mac does not hold the helper back, then starts a run on "Pins" with `./all-nighter start` (stop time 15 minutes ahead, cap 1 helper-hour, test command `python3 -m unittest`, one helper, the stand-in as the Claude program), and the page server with `--person` and `--project`.
4. Waits until the helper is finished and merged with its tests passed (`GET /api/agents`) and prints the helper's `done_when` verdict from its record (it should hold `all_passed: true` with three items).
5. Opens `#/review/<run>/<n>`, folds the Talk panel first if it is open (its "Hide" button; the design shows Talk closed) and saves `review-closed.png`; clicks "See the code changes" and saves `review-opened.png`; opens `#/agents/<run>/<n>` and checks it lands on `#/review/<run>/<n>`.
6. One PASS or FAIL line per check, a total, and exit 0 only when every line passed. The checks on the screen: the closed view says "finished Pins." and "It promised three things, and all three are checked and passing."; exactly three "Checked and passing"; no `test_` name, no `/`-path and none of "Tested by", "Hide code" in it; "What it changed"; a "See the code changes" button; the opened view shows the three test names, "Back to the summary", the file names, and no line starting `diff --git`, `index `, `+++ ` or `--- `; Back returns to the closed view; the console has no errors; the port is not 8770.
7. Stops everything it started, by process id only (the run through `all-nighter stop`, any helper still recorded as running after its command line is checked, the page server, `up` by its stop rule), also on Ctrl-C or TERM, and removes the temporary folder unless `--keep`.

A missing screen or route makes its lines FAIL; the check still runs to the end and cleans up.

## What it does not prove
- The helper is a stand-in: it reports each promise from the tests it really ran, so this shows how the screen reads a report, not how a real Claude Code or Codex words one.
- One laptop, one world, one part with three promises that all pass. A failed or unreported promise is not drawn here.
