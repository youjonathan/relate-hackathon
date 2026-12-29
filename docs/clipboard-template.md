# The Clipboard template

The example project in `templates/clipboard/`, its build and its checks.

### Run

- The Clipboard template (`templates/clipboard/`, its README is the project's own): the example team's real project, copied by a later build into a judge's new project folder. Two halves: the laptop side in Python (`clipboard.py` the companion and its server, `store.py` the Relate directory store, `pins.py`, `search.py`; `demo-tests/` holds the four demo tests) and the phone side in Expo (React Native, TypeScript: `App.tsx`, `src/`, `__tests__/`). `dist/` is the committed ready-made web build (`npx expo export --platform web`), served as static files at a port's root and shown in a 393 x 852 phone frame; in it the keyboard row and the laptop link are labelled stand-ins. The story's test results in the saved example stay scripted.
- Clipboard's tests run on Modal, never on the Mac: `/opt/miniconda3/bin/modal run tools/clipboard-build/modal_build.py --out DIR [--tests-only]` (the tracked files, `npm ci`, the web export, jest and `python -m pytest -q demo-tests`; writes `DIR/dist/`, `DIR/package-lock.json`, `DIR/output.txt` and ends with one line `clipboard PASS jest=<n> pytest=<n> dist=<bytes>` or `clipboard FAIL <why>`; `--tests-only` builds nothing) and `/opt/miniconda3/bin/modal run tools/clipboard-build/modal_stills.py --out DIR [--size 393x852]` (headless Chromium on Modal takes stills of the committed `dist/`).
- `tests/test_clipboard_template.py` guards that the template matches the saved example's records (`team_example.py`, `demo/sessions/make_example.py`): every live part is named in its README's Parts section, the files the records name exist, no dropped part's file exists, `demo-tests/tests.toml` matches the demo steps, `dist/` is complete and under 3 MB, and `package.json` has the `web` script.
- `templates/` projects a later build copies into a judge's new project folder; today `templates/clipboard/` (see "Run").
