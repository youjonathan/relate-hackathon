# clipboard-build

Two Modal scripts for the Clipboard template in `templates/clipboard/`. Nothing here runs npm, node, jest, pytest or a
browser on the laptop; everything runs on Modal with the signed-in Modal client.

## `modal_build.py`

    /opt/miniconda3/bin/modal run tools/clipboard-build/modal_build.py --out DIR [--tests-only]

Copies the tracked files of `templates/clipboard/` into a container (Node 22, Python 3.12, `relate-db==1.3.0`,
`pytest==9.2.0`), runs `npm ci` (or `npm install` the first time, which makes `package-lock.json`), then
`npx expo export --platform web` with no source maps, `npx tsc --noEmit` (a type error fails the run), the jest tests, and `python -m pytest -q demo-tests` (reported as
`pytest=skipped (no demo-tests)` when that folder is not there). It writes `DIR/dist/`, `DIR/package-lock.json` and
`DIR/output.txt`, and its last line is `clipboard PASS jest=<n passed> pytest=<n passed> tsc=ok dist=<bytes>` or
`clipboard FAIL <why>`.

`--tests-only` runs the same install and the two test sets on the committed files and builds nothing (`dist=not built`).

To refresh the shipped web build: run it with `--out` set to a scratch folder, copy `DIR/dist/` and
`DIR/package-lock.json` into `templates/clipboard/`, and commit.

## `modal_stills.py`

    /opt/miniconda3/bin/modal run tools/clipboard-build/modal_stills.py --out DIR [--size 393x852]

Headless Chromium on Modal serves the committed `templates/clipboard/dist/` at the root of a port and saves four PNGs at the
phone frame's size (device scale 3): `open.png`, `chip-tapped.png`, `laptop-copy.png`, `pinned.png`.
