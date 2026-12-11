# design-check

Takes the Design screen stills (`#/design`) on the Clipboard example, in a real browser, with stand-in tools only.

```
/opt/miniconda3/bin/python tools/design-check/stills.py OUT_DIR [--film] [--video] [--browser PATH] [--size WxH] [--scale N]
/opt/miniconda3/bin/modal run tools/design-check/modal_check.py --out OUT_DIR [--size WxH] [--scale N] [--video]   # no browser on the laptop (commit first: it sends the tracked files of HEAD only)
/opt/miniconda3/bin/modal run tools/design-check/modal_check.py --out OUT_DIR --tool pins-options   # tools/pins-options-check/stills.py the same way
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
- the right panel (the Talk dock) is switched to its Team tab, where the round's versions message sits, and shows it with its top in view in the list: `design-dock.png`; then switched to its You tab, shown with its top in view: `design-dock-you.png`; the tab is switched back after;
- the picture in tile 2 is clicked: `.dz-zoom` (a dialog, `data-dz-zoom-n="2"`) shows version 2 large in a drawn phone (`img.dz-zoom-img`, loaded), focus on `button[data-dz="zoom-close"]`, the large view's phone (`.dz-zoom .pk-device`) at least as high on screen as the single product phone (`.pk-device`) measured at the `design-point.png` step: `design-zoom.png`;
- ArrowRight steps to version 3 (`data-dz-zoom-n="3"`): `design-zoom-next.png`;
- Escape closes the large view: `.dz-zoom` is gone, `.cv-stage` is back and focus is on version 3's tile (a PASS or FAIL line, no still);
- `button.cv-pick[data-cv-pick="2"]` ("Use this") is pressed and the pick is read back from `/api/design/<id>`: `design-used.png`;
- round 2, as a person does it: "make the keys bigger" is typed into `textarea.dz-next-t` under the versions and `button[data-dz="next"]` (Send) is pressed. `/api/pins` and `/api/design` show a new pin on version 2's picture, a second round started from it (so options were asked) that follows version 2 (`after`, `ROUND_AFTER`) and is waiting, owned by emma-claude; the screen shows `.dz-marker` on the spot and the `.dz-working` line ("emma-claude is making 4 versions"): `design-round2.png`;
- the stand-in owner makes round 2's four versions the way it made round 1's (the same steps and lines, labelled "round 2"), and the stage shows them: `design-round2-options.png`.

It prints one `PASS` or `FAIL` line per step, writes `stills.json` and `stills.log` into OUT_DIR, stops everything it started by process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error. When a step stops the run it also saves `stopped.png`.

`--film` stops after `design-options.png` (the large-view steps are skipped) and leaves `up` and the page server running, with their folders, so a person can film the live screen. It prints the URL to open (`http://localhost:<port>/#/design`), the process numbers, and the lines that stop them (`kill <pids>`, then `rm -rf` of the folders). A failed run stops everything even with `--film`.

The page server runs with `--claude-code` and `RELATE_ASSISTANT_CLAUDE` names the test stand-in `tests/claude_standin.py` (`claude auth status` answers `{"loggedIn": true}` and exits 0; a `-p` run exits 1, so no model text is made). Talk's dock reads as signed in, as it does with a real signed-in `claude`: the "Talk needs Claude Code on this laptop" line does not show.

`--video` records the flow from the click on the spot to after `Use this` as `design-flow.webm` in OUT_DIR, at the chosen `--size`. The recording is a context of its own (the setup before the click is not on it) in two parts, joined with ffmpeg (needed): part one from the click (the card, the words typed key by key, `Show me options`, the waiting screen for about 2 s), part two from the stage with the four versions to after `Use this`. The stand-in owner's making of the versions happens between the parts, off camera. Part two includes the large view's opening, one step and Escape. Pauses of about 0.8 s follow the click and the typing and come before each of those and before `Use this`. The stills are taken as without `--video`.

`modal_check.py` runs it on Modal: a Debian image with Python 3.12, the repo's `requirements.txt`, Playwright's Chromium and ffmpeg, the tracked files of HEAD (`DESIGN_CHECK_COMMIT=<rev>` for another commit), `./setup` run in the container, and `stills.py` run there with the Linux headless shell path. The pictures, `stills.log`, `stills.json` and `design-flow.webm` come back into OUT_DIR; the PASS and FAIL lines are printed and the exit code is 1 on any FAIL.

`--tool pins-options` runs `tools/pins-options-check/stills.py` in the same container instead (`--video` is for the design tool only); its pictures, `stills.log` and `stills.json` come back into OUT_DIR the same way, with the same PASS and FAIL lines and exit code.
