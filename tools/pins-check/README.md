# pins-check

Takes the pins stills on the saved example, in a real browser.

```
/opt/miniconda3/bin/python tools/pins-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]
```

`--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`. Run it from the repo root; it needs Playwright (the Python at `/opt/miniconda3`) and the repo's `.venv`.

What it does, all in temporary folders, with no real model and no key:

- plays `demo/sessions/example/` whole into a fresh copy, gives that copy a helper that may record (`tools/talk-check/make_helper.py`), and starts `up` and the page server (`--person jonathan`, a free port, never 8770) with `RELATE_SWITCHES_ON=pins,talk` and `RELATE_NO_BROWSER=1`; every program has `TZ=UTC`;
- draws a small Clipboard screenshot in headless Chromium from a tiny page, uploads it through the page (`App.pins.upload`) and records it as a picture of the Keyboard row part;
- in `#/pins/<picture id>` clicks the Paste button and types "move this above the keyboard row", chooses emma-claude on the card (`pins-drop.png`), saves, then drags a box over the right part of the clips list and saves a second pin (it goes to no helper: none works on that part). A press on Save pin that does nothing is a FAIL line; the pin is then saved with Cmd+Enter so the run goes on. The page server allows one person, so both pins are Jonathan's;
- fetches the first pin's `drawn_url` and saves it as `pins-drawn-copy.png`; when a pin has no drawn copy the step fails and says so;
- records that helper hearing the pin and replying (`pins.record_heard`, `pins.record_reply(..., agent=<a helper the pin went to>)`) against the running `up`;
- takes `pins-screen.png` (the Design screen), `pins-reply.png` (the pin's row with the reply thread), `pins-picture.png` (the big picture with its marks), `pins-graph.png` (the Graph with the count on the part) and `pins-talk.png` (Talk);
- prints one `PASS` or `FAIL` line per step, writes `stills.json` (commit, switches, files, steps, page console errors) and `stills.log` into OUT_DIR, stops everything it started by process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error.

It reuses `tools/screen-stills/stills.py` (the play, the page server, the waits, the browser choice and the stop).
