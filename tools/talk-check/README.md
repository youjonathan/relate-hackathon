# talk-check

Checks the talk box's docked chat on the saved example, in a real browser, and takes its stills.

```
/opt/miniconda3/bin/python tools/talk-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]
```

`--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`: a picture is W x N by H x N px.

Run it from the repo root; it needs Playwright (the Python at `/opt/miniconda3`) and the repo's `.venv`.

What it does, all in temporary folders:

- plays `demo/sessions/example/` whole into a fresh copy, and gives that copy a helper that may record (`make_helper.py`: the example's keys are made from fixed words and protect nothing), so a real `up` can run on it and a tap on "Who takes Keyboard row?" really hands the part over;
- starts `up`, the stand-in for Anthropic (`tests/talk_standin.py`, no key, no real call) and the page server on a port from 8990 up (never 8770) with `RELATE_SWITCHES_ON=talk,questions` and `RELATE_NO_BROWSER=1`; every program has `TZ=UTC`; the page server's clock and the browser's are fixed at 8 hours before the example's deadline;
- opens the app as Jonathan in headless Chromium at `--size` (1440 by 900 by default) and takes, in this order, `talk-waits.png`, `talk-after.png` (the grey summary line "Handed out 1 part", folded), `talk-after-opened.png` (the line opened, its first row opened: the brief, "Edit brief", "Reassign"), `talk-next.png` (after "Go on"), `talk-you.png`, `talk-demo.png`, `talk-hidden.png`, `talk-wide.png`, `talk-wide-you.png`, `talk-wide-moon.png` (a person's bubble over the moon), `talk-wide-cold.png` (#/talk opened first), `talk-draft.png` (Talk drafted a cut of Pins for "Drop Pins"; "Open in New change" was pressed and the change waits there, not confirmed: the check reads Accept all and Review on the page and that the number of versions has not moved); then, from a second page server on the same copy with the `talk` switch off, `product-off.png` and `demo-off.png` (the shipped file has `talk` on and is never edited: that one server's `PYTHONPATH` starts with a temporary folder holding a copy of the shipped switches with `talk` false and a `sitecustomize.py` that points `switches.FILE` at it, and the folder is removed at the end);
- the dock opens on You (first open of the day) and the check goes to Team; the chat is read in its new DOM (replies are plain `.tc-say` text with no bubble and no mark; what All-Nighter did is a folded `.tc-sum` line that opens to `.tc-step` rows, a row opens to its brief and the links "Edit brief" and "Reassign"; the drafted change's "Open in New change" is a link in a row); every picture prints where the first message sits under the body's top edge and the check fails above 60 px; `proof-boxes.json` holds the dock's box in the folded and opened pictures;
- checks what each picture must show in the page's DOM (the reply buttons and that none is marked, the buttons gone after the tap, the one amber dot and none in Jonathan's own chat, `body.td-open` in the first five and not in the switch-off pictures, About this check under the steps on Demo, the Talk opener after Hide, `body.td-wide` on `#/talk`), prints one line per check (`PASS` or `FAIL`) and exits 1 on any FAIL;
- with the dock closed, opens every screen (`#/graph`, `#/product`, `#/change/<first version>`, `#/helpers` and the rest of pageserver's SCREENS list) at the window's size and at 1280 x 800 and fails, naming the screen and the element, if the closed Talk opener's box overlaps any visible text, button, link or input (a screen that does not open with the shipped switches shows no opener and is reported as skipped); then seeds one teammate message into the chat feed the page reads (the saved example admits only Jonathan) and checks that on Team her bubble starts at the column's left with her name above it, his own bubble ends at the column's right, and takes `talk-teammate.png`;
- stops everything it started by process id and removes its folders; it writes `talk-check.log` into OUT_DIR.

It reuses `tools/screen-stills/stills.py` (the play, the page server, the waits, the browser choice and the stop).
