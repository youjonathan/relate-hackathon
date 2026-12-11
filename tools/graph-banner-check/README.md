# Graph banner check

Checks, in a real browser, that the Graph screen's banner ("<name> made this change.", `#toastbox .toast`) covers no helper label or other mark. It plays the saved example (`demo/sessions/example`), opens `#/graph` at the moment `tools/screen-stills/stills.py` takes `graph.png` (it imports that tool's setup), and measures twice: Talk's docked chat closed and open. In the page it reads the canvas size, the banner box and the boxes of every `[data-node]`, `.bl`, `.bn`, `.bh`, `.gcard` and link tag inside `#gwrap`.

Two commands, both from the repo root:

- `/opt/miniconda3/bin/modal run tools/graph-banner-check/modal_check.py --out DIR [--size WxH] [--scale N] [--route HASH] [--ready SELECTOR] [--via-symlink]`: runs it on Modal (`--via-symlink` serves the played copy through a link in another folder, as the film's Graph shot does) (the tracked files of HEAD, or of `GRAPH_CHECK_COMMIT=<rev>`; commit first). No browser runs on the laptop.
- `python tools/graph-banner-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N] [--route HASH] [--ready SELECTOR] [--via-symlink]`: runs it where it stands, with a Python that has Playwright and a `.venv` from `./setup` (Modal does this in the container).

Pictures in DIR: `graph-dock-closed.png`, `graph-dock-open.png`, plus `stills.json` (state, canvas size, banner box, overlaps, commit) and `stills.log`.

Output is one line per state. `PASS graph-dock-closed canvas=WxH banner=x,y,w,h` means the banner overlaps nothing. `FAIL graph-dock-closed banner overlaps <name> label` lists every mark the banner covers. Exit code 1 on any FAIL, any page console error or any failure.

Another screen: `--route '#/helpers'` (default `#/graph`) takes the same two pictures there, `<slug>-dock-closed.png` and `<slug>-dock-open.png` (`helpers-dock-closed.png`), measures no banner and prints `PASS <name>` for each picture when the page drew with no console error and `FAIL <name> page console error: <error>` when it logged one. A route other than `#/graph` with no `--ready` (and no default) is refused at once, before any setup. The one console line it ignores is a failed load of `/api/agents` with status 409 (no helper running; the app shows nothing then); any other console error still fails. `--ready SELECTOR` is what the screen must show before the pictures: default `.hp-table .hp-row` for `#/helpers` routes, required for any other route but `#/graph`. One size per run; call the command again with another `--size` (for example `--size 1100x800`) for another window.
