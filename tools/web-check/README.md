# The judges' page check

Opens the no-install page (`web/index.html`) in a headless browser at 1440 x 900 and checks it, one line per check.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/web-check/check.py OUT_DIR [--only-page] [--only-try] [--answers-stub FILE] [--browser PATH]
```

`OUT_DIR` is made if missing; the pictures go into it. Exit code 0 when every check passed, 1 otherwise; each failure is one plain line.

- Default: every check, including the screens (Graph, Product, the page for the newest change, AI helpers) and the Graph with the slider just after the newest change is signed. These need the app's answers, `web/answers/*.js`.
- `--only-page`: the checks that do not need the answers: load, control bar, session switch, slider, step buttons, Play, the query drawer, Reset, the shim's 501 and passkey answers, the failure line, and the repo's top folder. Requests for `web/answers/*.js` that are not there are not counted as failures in this mode.
- `--only-try`: only the Try it yourself checks (below), with their own server and browser.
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

## Try it yourself
After the other checks (and alone with `--only-try`) the check plays `web/?try` against the real `web/sessions/try/story.json`; the beats, choices, `held`, `also` and `queries` are read from that file. It runs the story three times on one page, with Reset between: the decision sent by "Pick it", typed in other case, and typed with other case and punctuation. One line per check:
- `?try` loads, the Try panel shows, and the time until it is ready to use is printed (fail above 15 s).
- Five typed sentences that are not the decision ("Keep the app; no keyboard.", "No keyboard row.", "Who takes Keyboard row?", the opposite decision, an off-topic question) each get one plain line that names the decision and "Pick it", show no bubble she did not type, and write nothing; "Pick it" works after the dock's Hide button, and Reset opens the panel again; the story's start answers are on the chat.
- The confirm card shows the exact statement, every `shows` line, the "This click also confirms:" block with every `also` line, the exact words of the change and of each `also` statement, and the stand-in key's label, fingerprint and one signature line for each statement. Confirm runs the play, "Skip to the end" reaches the beat's step, the hand-out line has no button (and is absent while it is a held stand-in), the Talk box is filled with the story's overrule sentence ("give Keyboard row to matthew-codex-1"), the Try panel's step 4 shows it with a "Fill it in" button, and one new version is in the in-page store.
- The overrule: a wrong sentence sent from the box gets one plain line that names the sentence the story can play, and writes nothing (no "Done:" line, no new version, no "heard" line, the panel unchanged); "Fill it in" puts the right sentence back; sending it (Ask on two runs, Enter on the run that used "Pick it") plays the overrule, the agent's "Done: …" line is in the chat, step 5, Open Queries, is the current step, and the panel says that the helper heard the hand-off and at what time. Reset brings back the first beat, the start answers and the store as it was; each run's key has a new fingerprint.
- Held words: none of the story's `held` text, no "Go on" or "Later", no link whose address starts with `#/demo` or `#/research`, and no reply button but the tap's recorded choices, anywhere on the page (visible text, `placeholder`, `title`, `aria-label`, a textarea's value), checked after every beat, on Graph, Product, the change page and AI helpers, and in the Queries drawer after each of the story's `queries`.
- Every message of the shared agent on screen, in Team and You, carries the "Scripted reply" tag.
- No request to any origin but the page's own, and no console error, page error or 4xx/5xx answer on any Try path.

## Pictures
`control-bar.png`, `control-bar-1366x768.png`, `control-bar-1024x700.png`, `control-bar-800x600.png`, `loading.png`, `drawer-query.png`, `drawer-typed.png`, `drawer-reset.png`; with the answers also `graph-end.png`, `product.png`, `change.png`, `helpers.png` and `graph-mid-light.png`, `graph-opening-light.png`, `graph-1440x900.png`, `graph-1440x800.png`, `graph-1280x720.png` and `product-switch-on.png` and `product-1440x800.png`, `change-1440x800.png`, `helpers-1440x800.png`. Try it yourself adds `try-ask.png`, `try-confirm.png` and `try-after-overrule.png`.

## What it needs
`/opt/miniconda3/bin/python` with Playwright (the repo's `.venv` does not have it) and a Chromium headless shell in `~/Library/Caches/ms-playwright/`.
