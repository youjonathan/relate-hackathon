# design-check

Takes the Design screen stills (`#/design`) on the Clipboard example, in a real browser, with stand-in tools only.

```
/opt/miniconda3/bin/python tools/design-check/stills.py OUT_DIR [--film] [--browser PATH] [--size WxH] [--scale N]
```

`--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`. Run it from the repo root; it needs Playwright (the Python at `/opt/miniconda3`), the repo's `.venv` and the relate program installed as in `CLAUDE.md` (`RELATE_PROGRAM` names it when it is not on the usual path). Switches: `RELATE_SWITCHES_ON=pins,pins_options,talk`.

The setup is the one of `tools/pins-options-check/` (the tool imports its helpers): a scratch git project from the Clipboard example with a demo test that shoots its web app, the saved example played into a temporary copy, `up` and the page server (`--person jonathan`, a free port, never 8770) and a stand-in for `claude -p` as the helper `emma-claude`, who takes the Keyboard row part. No real model, no real `claude`, no key.

Before the flow, the base picture is recorded as the signed version's product drawing (`POST /api/product/drawing/picture`) with a box over the Keyboard row, the History list and the Pins and Laptop link parts, so a click on the row names the Keyboard row's owner. If the route refuses, the tool picks Keyboard row in the card's part select.

The flow on `#/design`:

- the product picture `.dz-pic` is the base Clipboard shot (the demo step picture the tool records): `design-point.png`;
- a click on the Keyboard row (placed as fractions of the picture) opens `.dz-card` naming emma-claude; "the row is ugly, show me options" is typed in `textarea.dz-words`: `design-card.png`; `button.dz-options` is pressed;
- `.dz-marker` sits on the spot: `design-working.png`;
- the stand-in owner hears the pin note, runs `design-start`, makes four versions (four CSS changes to the Clipboard web app, each committed), runs `design-done` with pick 2 and its why;
- the screen turns into `.dz-stage` with four `.cv-item` tiles, the advised one outlined: `design-options.png`;
- `button.cv-pick[data-cv-pick="2"]` ("Use this") is pressed and the pick is read back from `/api/design/<id>`: `design-used.png`.

It prints one `PASS` or `FAIL` line per step, writes `stills.json` and `stills.log` into OUT_DIR, stops everything it started by process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error. When a step stops the run it also saves `stopped.png`.

`--film` stops after `design-options.png` and leaves `up` and the page server running, with their folders, so a person can film the live screen. It prints the URL to open (`http://localhost:<port>/#/design`), the process numbers, and the lines that stop them (`kill <pids>`, then `rm -rf` of the folders). A failed run stops everything even with `--film`.
