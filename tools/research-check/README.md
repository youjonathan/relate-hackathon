# research-check

Checks the Research screen (a shelf of reports on the left, the open report as writing, Talk beside it) on the saved example, in a real browser, and takes its stills. Stand-ins only: no real `claude`, no key; ports from 8990 up (never 8770 or 8765); `RELATE_SWITCHES_ON=talk,research` reaches the page server, `switches.json` is never edited.

```
/opt/miniconda3/bin/modal run tools/research-check/modal_check.py --out OUT_DIR [--size WxH] [--scale N]   # no browser on the laptop (commit first: it sends tracked files only)
/opt/miniconda3/bin/python tools/research-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]   # the same check locally (one browser)
```

The driver needs Playwright (`/opt/miniconda3/bin/python` has it); the play, `up` and the page server run on `$RELATE_PYTHON`, else this checkout's `.venv`, else the driver's Python, and the page server finds the relate program through `$RELATE_PROGRAM`. In a worktree with no `.venv`: `RELATE_PYTHON=<main checkout>/.venv/bin/python RELATE_PROGRAM=<main checkout>/.tools/relate /opt/miniconda3/bin/python tools/research-check/check.py OUT_DIR`.

`--size` (default `1440x900`) and `--scale` (default 1) are as in `tools/screen-stills/README.md`.

What it does: plays `demo/sessions/example/` whole into a fresh copy, gives it a helper that may record (`tools/talk-check/make_helper.py`), starts `up`, the stand-in for Anthropic (`tests/talk_standin.py`) and the page server (clock 8 hours before the deadline), opens the app as Jonathan in headless Chromium and prints one `PASS` or `FAIL` line per check; exit 1 on any FAIL. It writes `research-check.log` into OUT_DIR and stops everything it started by process id.

Stills: `research-shelf.png` (first report open, Talk beside), `research-collapsed.png` (shelf folded, the open report's title and the way back), `research-followup.png` (the follow-up, its origin block), `research-marks.png` (a report with two people's marks, one flag on hover, margin notes), `research-light.png` (the first, in the light look: `data-look="light"` on the page), `research-compare.png` (two reports picked, a compare question asked in Talk; the reply and the "Write this up" offer show once Talk builds them).

Checks: shelf titles in order with the follow-up indented under its parent; the fold is remembered across a reload; no settings form, reply boxes, answer buttons or stance tags on Research; footnote numbers match the sources line and the answer's own numbering; pointing at a tinted passage shows that person's flag and lights their margin note (and the other way round); the follow-up's origin block and its link back; the compare exchange.
