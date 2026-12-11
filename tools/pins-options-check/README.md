# pins-options-check

Takes the pins-options stills on the Clipboard example, in a real browser, with stand-in tools only.

```
/opt/miniconda3/bin/python tools/pins-options-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]
/opt/miniconda3/bin/modal run tools/design-check/modal_check.py --out OUT_DIR --tool pins-options   # no browser on the laptop (commit first: it sends the tracked files of HEAD only)
```

`--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`. Run it from the repo root; it needs Playwright (the Python at `/opt/miniconda3`), the repo's `.venv` and the relate program installed as in `CLAUDE.md` (`RELATE_PROGRAM` names it when it is not on the usual path).

What it does, all in temporary folders, with no real model, no real `claude` and no key:

- makes a scratch git project from the Clipboard example (`templates/clipboard/`): its built web app `dist/`, a `demo-tests/tests.toml` and a web step test for the Keyboard row demo step (`demostep-jonathan-s1`). The step test serves the project's own `dist/` on a free port with Python's `http.server`, opens it in headless Chromium at the phone size (393x852, device scale 2), taps the first chip of the keyboard row and saves the screen to `DEMO_TEST_STILL`;
- plays `demo/sessions/example/` whole into a fresh copy, gives it a helper that may record (`tools/talk-check/make_helper.py`), starts `up` and the page server (`--person jonathan`, a free port, never 8770) with `RELATE_SWITCHES_ON=pins,pins_options,talk` and `RELATE_NO_BROWSER=1`; every program has `TZ=UTC`;
- runs the demo check's own path on the base commit (`demotests.run_test`, `demotests.record_still`), so the base picture is the Keyboard row step's picture;
- runs the stand-in for `claude -p` (`tools/real-session/standin_claude.py`) as the helper in a folder named `emma-claude` with the hooks installed; it takes the Keyboard row part;
- in `#/pins/<picture id>` clicks on the keyboard row and types "ugly, show me options"; the card has ticked "Show me options" (`options-card.png`); saves. The pin starts a design round owned by that helper;
- the stand-in hears the pin note and the design job (the job lines are printed into `stills.log`), the printed `design-start` command runs, and in each of four version folders a different real change is made to the Clipboard web app (a `<style>` block in `dist/index.html` that targets the `data-testid` elements) and committed; then the printed `design-done` command runs with a title for each version, pick 2 and a line of why, so the demo check shoots each version;
- takes `options-talk-dock.png` (Talk's dock on Team with the versions side by side; the dock is narrow, so the versions sit two by two), `options-talk-wide.png` (`#/talk`), `options-compare-dock-open.png` (`#/compare/<id>` with the dock open) and `options-compare.png` (the same with the dock hidden) and `options-pins-strip.png` (the pinned picture with its compare strip);
- types a mix ("left side of 1, right side of 3") on `#/compare/<id>` and sends it (`options-mixed.png`, the picked line on Talk, which sits under a folded grey line that the check opens, saying it went to the helper as its brief); the stand-in hears the brief, builds the mix on its real branch, the demo check shoots it and `options-built.png` shows that picture on the Pins screen;
- prints one `PASS` or `FAIL` line per check: the round reached `ready` with four versions each with a picture of a different hash, the helper's pick is marked, the brief was recorded and the stand-in heard it, the scratch branches still exist after the pick, and the page has no console errors;
- writes `stills.json` (commit, switches, files, steps, page console errors) and `stills.log` into OUT_DIR, stops everything it started by process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error. When a step stops the run it also saves `stopped.png`, the page at that moment.

It reuses `tools/screen-stills/stills.py` (the play, the page server, the waits, the browser choice and the stop).
