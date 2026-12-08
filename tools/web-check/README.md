# The judges' page check

Opens the no-install page (`web/index.html`) in a headless browser at 1440 x 900 and checks it, one line per check.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/web-check/check.py OUT_DIR [--only-page] [--answers-stub FILE] [--browser PATH]
```

`OUT_DIR` is made if missing; the pictures go into it. Exit code 0 when every check passed, 1 otherwise; each failure is one plain line.

- Default: every check, including the screens (Graph, Product, the page for the newest change, AI helpers) and the Graph with the slider just after the newest change is signed. These need the app's answers, `web/answers/*.js`.
- `--only-page`: the checks that do not need the answers: load, control bar, session switch, slider, step buttons, Play, the query drawer, Reset, the shim's 501 and passkey answers, the failure line, and the repo's top folder. Requests for `web/answers/*.js` that are not there are not counted as failures in this mode.
- `--answers-stub FILE`: loads FILE in place of `web/answers/labels.js`, to try the screen checks before the answers exist. The Graph mid-light check needs answers that follow the clock, so a fixed stub fails it.
- `--browser PATH`: a Chromium headless shell to launch instead of the one found in Playwright's cache.

## What it does
1. Serves the repo with Python's `http.server` on 127.0.0.1, on a free port from 8841 up, from a temporary folder that holds a link `relate-hackathon` to the repo, so the page is at `/relate-hackathon/web/` as on GitHub Pages. A second server serves the repo's top folder, for the last check.
2. Opens the page, waits for the replay to be ready, and runs the checks. The browser is headless only (Playwright's Chromium headless shell, found the way `tools/graph-recording/record.py` finds it).
3. Counts any console error, page error, failed request or 4xx/5xx answer as a failure. Any request to Google Fonts (`fonts.googleapis.com`, `fonts.gstatic.com`) is a failure too: the typefaces ship in the repo.
4. Stops both servers by their process handles and removes the temporary folder (the link only, never the repo).

## The newer checks
- Opening: the page stands just before the newest signed change, plays through it by itself, and the 350 ms opening light runs (counted through `Element.animate`); it runs again after a drag back and forward, a drag from the end onto the signing, and Play.
- After a jump, no frame shown to the judge (a frame counted once per animation frame, with the veil not showing) says a helper is late by minutes.
- The whole Graph at 1440 x 900, 1440 x 800 and 1280 x 720: every helper's mark and label inside the visible frame and clear of the legend.
- The shim's edge answers (blank query values, trailing slashes, HEAD), Product without its dangling sentence, and a session with no records (a throwaway copy of `web/sessions/` in a temporary folder).
- The helpers the check expects are the example's Agents whose tool is not `crew`: the crew's Agents are in the database (a typed count query sees them) but are no helpers, so the Graph, the helper list and the helper count leave them out.
- The example's facts (step numbers, times, helper names, stopped helpers) are read from its `replay.json` and the app's own answers, not written in the check.
- The check opens `?session=example` for every check that reads the example's facts, so it does not depend on which session `web/sessions/index.json` names as default (`webreplay add ... --default` changes that); one check opens the page with no `?session=` and finds the default.
- The control bar keeps a time slider of at least 240 px at 1366 x 768, 1024 x 700 and 800 x 600.
- While the WebAssembly file is held back (a few seconds, through Playwright's route) the app is covered with a solid veil and the loading line, and no empty Graph shows.
- The opening play waits for a visible tab; opening on the Graph adds no history entry; the step line says the person's name once; a query with no rows because the slider stands before its change says so; `/api/copies` carries `"person": null`.

- The switch `demo_tests`: a fresh page counts its requests for `src/gatekeeper/app/switches.json` over a load and four screens (exactly one), and `/api/event` (answered in the page) carries `tests.on` as the file says and a result line for each step with a test (the saved example's five `TestRun`s are four steps' newest results). The page has no Event or Demo screen, so no screen draws a test line; the check says so and `product-switch-on.png` shows Product, the home.

## Pictures
`control-bar.png`, `control-bar-1366x768.png`, `control-bar-1024x700.png`, `control-bar-800x600.png`, `loading.png`, `drawer-query.png`, `drawer-typed.png`, `drawer-reset.png`; with the answers also `graph-end.png`, `product.png`, `change.png`, `helpers.png` and `graph-mid-light.png`, `graph-opening-light.png`, `graph-1440x900.png`, `graph-1440x800.png`, `graph-1280x720.png` and `product-switch-on.png` and `product-1440x800.png`, `change-1440x800.png`, `helpers-1440x800.png`.

## What it needs
`/opt/miniconda3/bin/python` with Playwright (the repo's `.venv` does not have it) and a Chromium headless shell in `~/Library/Caches/ms-playwright/`.
