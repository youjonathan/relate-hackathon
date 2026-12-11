# Look check

Checks that every piece of visible text in the app holds WCAG AA over the night sky (`docs/app-screens.md`, "The night sky") at 30, 8, 6, 1 and 0 hours left, on Product, the Agents screen, the Graph, Event (closed, and with every fold opened), Research (closed, and with every fold opened: each card's "Evidence", every "How we know", every "Source"), New change, Notes, a change citing a note and the Demo screen (closed, and with every fold opened), all with the research switch on, and once on Product with no event. The judges' page (`web/index.html`) is checked too, served as `docs/web-page.md` says (Python's `http.server` over the repo's top folder, a port from 8841 up): its Graph and Product (the second with the control bar's "About this example" opened, the page's only fold), the frame and the control bar. That page answers its own `/api/` calls, so the run sets the hours left by giving the sky a clock (`Sky.setNow`) that stands that many hours before the page's own deadline. The Demo screen is not on that page.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/look-check/check.py [--hours 30,8,6,1,0] [--browser PATH] [--out DIR]
```

It needs `/opt/miniconda3/bin/python` with Playwright and Pillow, the repo's `.venv` and `src/`. It plays the saved example into a new folder under `$TMPDIR` (every record, as `tools/screen-stills` does), serves the played copy with the page server on a port from 8800 up, and opens each screen in headless Chromium at 1440 x 900. Set `HOME` to a temporary folder and `RELATE_NO_BROWSER=1` when you run it by hand.

A run with folds opened presses one closed fold at a time and looks for the next one after each press (a press draws the screen again and replaces the lines); it prints how many folds it opened and fails if any stays closed.

The hours left are set by answering `GET /api/event` with that many hours, so one server serves every hour. For each piece of text the page gives its box and its own colour. The background is the brightest pixel inside that box in a second picture of the same page with only the text made invisible, so the glass, the stars, the moon, the constellation and the Graph's lines stay in it. The contrast is the WCAG ratio; the bar is 4.5, or 3 for large text (24 px, or 18.66 px bold). `--out` keeps the pictures and `contrast.json`.

Text inside a disabled control (`disabled`, `aria-disabled="true"`, or the app's own switched-off button, `.btn.off`, such as the greyed "Confirm" button) is not measured: WCAG 1.4.3 exempts inactive controls. Each hour's line and a `Skipped:` line before the summary count how many pieces were skipped, so the summary's number counts only real failures.

It prints one line per hour and the four lowest pieces, then `Summary: N piece(s) of text below AA`, and exits 1 when N is not 0. Everything it starts is stopped by process id.

`tests/test_look_sky.py` runs it when a headless Chromium and a Python with Playwright and Pillow are found, and skips otherwise.
