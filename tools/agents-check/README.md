# Agents check

A headless-browser check of the Agents screen as it is with the switch `orchestrator_decides` off (with it on there is no Agents screen; `tools/orchestrator-check/` checks that case) (`#/agents`, `docs/agents-screen.md`): the real `up`, the real page server, the real screen and routes, a stand-in Claude (`tools/real-session/standin_claude.py`: no model, no login, no cost) and headless Chromium.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/agents-check/check.py [--out DIR] [--browser PATH] [--keep]
```

`--out` is where the pictures and `transcript.txt` go (default `scratch/agents-check`, which git ignores). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. `--keep` keeps the temporary folder. It takes about 2 to 4 minutes.

It needs Playwright in `/opt/miniconda3/bin/python`, `git`, and the repo's `.venv` and `src/` (in a worktree whose `.venv` and `.tools` are links, never run `./setup`). Only headless Chromium, 1440 x 900, one browser. It never uses port 8770 (the page server takes the first free port from 8830), never reads or writes `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`, and never reads the real Keychain (`RELATE_REAL_SESSION_TOKEN_SERVICE` is a made-up service).

## What it does
1. Makes a throwaway world in a new short folder under the system's temporary folder, with `world_cli.py` (run under `.venv`, because Relate is there; it calls `tools/overnight-check/world.py`'s `make_world`): an owner key, a copy, `up`, one idea with two signed parts whose notes make the stand-in write a small function and its unittest, a git project whose tests `python3 -m unittest` runs.
2. Starts the page server (`--person <the world's person> --project <the project>`) with `RELATE_AGENTS_CLAUDE_CMD` set to the stand-in, `RELATE_OVERNIGHT_TICK=1` and `STANDIN_PAUSE=2`.
3. Opens `#/agents` (the world keeps the switch `orchestrator_decides` off, so the screen, its settings panel and its Start buttons are there) and checks, one PASS or FAIL line each: both parts with "Start Claude Code"; the empty line; Start on part 1 opening the settings panel with part 1 ticked and the Start button off; the button on once the stop time (now plus 10 minutes), the cap `1` and the test command `python3 -m unittest` are typed; the start lines (the lid line among them) and the run strip; the agent under part 1 with output lines; its end in words with its branch merged and tests passed on the card; the review (`#/agents/<run>/<n>`) with part 1's note, the changed files and the diff lines; two more running sessions made through the hooks (`SessionStart` and `claim`, through the world's running `up`) on part 1, which give it "2 agents on this part" with both names under the part and on its group head (and part 2 none); "Pull an all-nighter" over part 2 with cap `1` and no test command (the no-test line before it is pressed, the start lines after, an agent under part 2); the console without errors. Also two lines about the world: the socket path stays under 103 characters, and the port is not 8770.
4. Saves `agents-empty.png`, `agents-settings.png`, `agents-running.png`, `agents-done.png`, `agents-review.png`, `agents-two-on-a-part.png` and `agents-overnight.png` into `--out`, and `fail-NN.png` for any failed line.
5. Stops everything it started, by process id only: the runner of each run through `all-nighter stop` (or its recorded process id, after its command line is checked), any helper still recorded as running (command line checked), the page server, and `up` by its stop rule. It does the same on Ctrl-C or a TERM signal. It removes the temporary folder unless `--keep`.

It prints the total and exits 0 only when every line passed.

## The console line
Chromium writes "Failed to load resource" into the console for every answer of 400 or more. Start with no run going is answered 409 `needs_settings` by design, and the screen then opens the settings panel, so that one line is not counted; any other console line or refused answer is.

## What it does not prove
- The helper is a stand-in, so nothing here shows how a real Claude Code or Codex behaves; `tools/overnight-check/check.py --real` does that.
- It does not click Merge: the run merges the finished helper itself when its tests pass. The merge route is tested in `tests/test_agentroutes.py`.
- One laptop, one world.
