# product-live stills

Takes the pictures of the Product screen's live frame (switches `product_drawn` and `product_live` on) from the real page server and the played example. No model is called.

Run from the repo root:

    /opt/miniconda3/bin/python tools/product-live/stills.py OUT_DIR [--only web,cli,fallback] [--at 11:09] [--port N] [--browser PATH]

It takes the repo's `.venv` (linked in a worktree), Playwright for `/opt/miniconda3/bin/python` and a Chromium headless shell in Playwright's cache (or `--browser PATH`). `--at` is a UTC clock time on the example's day; the default 11:09 is the moment the product-drawn tool's `main` scene uses (version 2 signed).

Each scene plays `demo/sessions/example` into a new temp folder, makes a temp git repo (branch `main`, one commit) as the team's project, serves the played copy with `--person jonathan --project <that repo>`, `RELATE_SWITCHES_ON=product_drawn,product_live` and `RELATE_PRODUCT_LIVE_DIR` set to a temp folder (never the real cache), and drives headless Chromium at 1440 x 900, time zone UTC, Talk's chat hidden:

| Scene | The project | Pictures | The line under the frame |
| --- | --- | --- | --- |
| `web` | the tracked files of `templates/clipboard`, its `dist/` web build included | `web-live-phone.png`, `web-live-pins-selected.png` (Pins picked in the left list) | Live: phone app's web build |
| `cli` | `fixtures/cli/`, a small standard-library Python tool `clip` (`list`, `pin N`, `--help`) declared in `[project.scripts]` | `cli-before-run.png`, `cli-live.png` (Run pressed, `list` typed) | Live: command-line tool |
| `fallback` | `fixtures/fallback/README.md` only, nothing runnable | `fallback-drawn.png` | Drawn from the plan |

The `web` scene waits for the iframe to show Clipboard's page, the line to read as above and the part overlay's measure to finish (done or failed; with no model, parts may read "not placed yet"). The `cli` scene waits for the prompt `$ clip `, types `list` and Enter, and waits for the output.

It writes `OUT_DIR/index.json` (the commit, each scene's pictures, the line read from the page, pass or fail with the reason) and prints one line per scene. The exit code is 0 only when every scene got its expected line. Every program it starts has `TZ=UTC` and is stopped by the process id it noted, also on Ctrl-C; its temp folders are removed in the end.
