# Settings Claude check

Takes two pictures of the Settings screen (`#/settings`) in a real browser, to see the Claude section that says which one is answering: `settings-claude.png` (the page server started with `--claude-code` against the test stand-in for `claude`, signed in, so "Answering now: your Claude Code.") and `settings-none.png` (nothing connected, so "None connected."). It plays the saved example, as `tools/screen-stills/stills.py` does (it imports that tool's setup). No real model, no real `claude`, no key.

Two commands, both from the repo root:

- `/opt/miniconda3/bin/modal run tools/settings-claude-check/modal_check.py --out DIR [--size WxH] [--scale N] [--before]`: runs it on Modal (the tracked files of HEAD; commit first). With `--before` and `SETTINGS_BEFORE_COMMIT=origin/main` in the environment, the app folder is that commit's, for the picture of the screen without the section. No browser runs on the laptop.
- `python tools/settings-claude-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N] [--no-section]`: runs it where it stands, with a Python that has Playwright and a `.venv` from `./setup`.

Output is one line per state: `PASS settings-claude (source claude): Answering now: your Claude Code.` or `FAIL ...`; with `--no-section` a `SHOT` line instead. Exit code 1 on any FAIL, any page console error or any failure.
