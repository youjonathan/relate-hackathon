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
3. Counts any console error, page error, failed request or 4xx/5xx answer as a failure, except the Google Fonts request the app's page makes (it fails offline).
4. Stops both servers by their process handles and removes the temporary folder (the link only, never the repo).

## Pictures
`control-bar.png`, `drawer-query.png`, `drawer-typed.png`, `drawer-reset.png`; with the answers also `graph-end.png`, `product.png`, `change.png`, `helpers.png` and `graph-mid-light.png`.

## What it needs
`/opt/miniconda3/bin/python` with Playwright (the repo's `.venv` does not have it) and a Chromium headless shell in `~/Library/Caches/ms-playwright/`.
