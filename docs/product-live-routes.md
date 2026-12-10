# The live frame's routes and the part overlay measure

The Product screen's drawn frame (`docs/product-drawing.md`) can show the team's real running product. This page covers the page server's live routes (`src/gatekeeper/liveroutes.py`) and the measure that finds where each part of the plan sits on a running web page (`src/gatekeeper/livemeasure.py`, with the browser script `src/gatekeeper/liveshot.py`). Finding and running the product is `productlive.py`; the terminal socket is `liveterm.py`. The names and words every piece shares are in `productlive.py`.

Everything here is behind the switch `product_live` (`src/gatekeeper/app/switches.json`, shipped false), which also needs `product_drawn`. With either off, every address below answers exactly as an address the server does not know: GET 404, POST 405 (the terminal path 404). `pageserver.py` hands over the paths only with both on.

## The routes
Every write needs the page's own Origin (403), a JSON object body (415, 400), and a page started with `--person` (503), as the drawing's writes do. A body with a key the route does not take is 400.

### `GET /api/product/live?version=<id>`
The read the Product screen polls every few seconds. It runs no git command and scans no folder: what was found and the product's state come from the runner (`LiveRunner.found()`, `state()`, which cache), the rest from `measure.json`, `picture.png`'s header and `cli-capture.json` (the last read again only when its modified time changes), and the version's drawing frame, which is read once and kept five seconds. A missing `version` or one that is not an id is 400; an id that is not a version is 404.

The answer:
- `found`: `{"kind", "how", "source", "name", "frame", "native_bridge", "missing"}`, or null when nothing was found.
- `frame`, `size`: `FRAME_OF[kind]`, except the version's drawing frame is kept when it is in the same family (phone, android or tablet for a phone app's web build; desktop or windows for a desktop app's page). `size` is `SIZES[frame]` as `{"w", "h"}`; a terminal has `{"w": 0, "h": 0}`. With nothing found, `frame` is the drawing's.
- `running`, `starting`, `url`, `error`, `elsewhere`: the runner's state, as it gave it.
- `needs_click`: true when `how` is not `static` (a static build starts when the screen opens).
- `shows`, `shows_line`: while the product runs, `SHOWS[kind]` and its line (`LINES`, or `NATIVE_LINE` when the code reaches for a native bridge). Not running: `picture` with an empty line (the screen writes "Picture from HH:MM, the product isn't running" from the picture's or capture's `at`) when there is a picture or a capture, else `drawn` with "Drawn from the plan". A product that cannot run here (`found.missing`) is never running, so it shows a picture or the drawing.
- `token`: the page server's per-launch token, for the terminal socket.
- `picture`: `{"url": "/api/product/live/picture.png", "at", "width", "height"}` for a web product with a finished measure of this frame, else null.
- `capture`: `{"at", "line", "output"}` from `cli-capture.json` for a command-line tool, else null (a file that is missing, broken or the wrong shape is absent).
- `regions`, `not_placed`, `measure`: the part overlay (below). `regions` and `not_placed` are for the asked version only; `measure` is `none`, `measuring`, `done` or `failed`.

### `GET /api/product/live/picture.png`
The last screenshot of the live page, with `Content-Type: image/png`, `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`; 404 when there is none.

### The writes
- `POST /api/product/live/run` `{}`: `runner.start()`; answers `{"ok": true, ...the runner's state}`. 409 with a plain reason when nothing was found, when the product cannot run here (`found.missing`) or when the runner refuses (`LiveError`). Who calls it (the person's "Run", or the screen on its own for a static build) is not the route's business.
- `POST /api/product/live/stop` `{}` and `POST /api/product/live/touch` `{}`: `runner.stop("stopped")` and `runner.touch()`; `{"ok": true}`.
- `POST /api/product/live/measure` `{"version"}`: starts a fresh measure of the opening state; answers `{"ok": true, "measure": "measuring"}`. One runs at a time: a second call while one runs starts nothing and answers the same. 409 when the product is not a web product or is not running; 404 for an id that is not a version.

## The measure
Only for web products (`website`, `phone-web`, `desktop-web`), on a thread, one at a time. A read of a running web product starts one when none was started for this run (the runner's `since`), this version and this frame, and none of this run is already on disk; "Show parts" is the measure write.

1. **The browser.** `liveshot.py --address http://127.0.0.1:<port>/ --size WxH --out DIR` opens the page in headless Chromium at the frame's size, waits for load and a short rest, and saves `shot.png` (the viewport only) and `elements.json`: up to 300 visible elements in document order, each `{"text", "role", "name", "x", "y", "w", "h"}` with the box in CSS pixels clipped to the viewport. It exits 0, or 1 with one line `error: ...`. Only a page on this laptop is opened. The package never imports it: `livemeasure.run_shot` runs it under a Python that has Playwright, found as `pincapture.py` finds one for `pinshot.py` (`video/templates.find_python`, never the package's `.venv`). The package checks and clips the elements again.
2. **Exact boxes.** For each live top-level part of the version, the current demo's steps that show the part are read (in step order). Every quoted phrase in a step's words (straight double, curly double or single quotes; an apostrophe inside a word is not a quote) is matched against the elements' text and accessible name, exactly first, then in any capitals. The first match's box is the part's region, `by: "step"`.
3. **The assistant.** The parts left go in one request, asked the way the product drawing is (the person's key, else their Claude Code, never the relay; with neither, this step is skipped): the part titles and notes and the numbered list of elements (role, words, box), nothing else. The answer is `{"placements": [{"part", "element"}]}`, element 0 meaning none. It is checked: element numbers whole and in range, part ids in the version, each part at most once, no other keys. One failure refuses the whole answer and none of its placements are kept; an assistant that cannot answer places nothing and the measure still finishes. Accepted ones are `by: "assistant"`; a part the steps already placed keeps its exact box.
4. **Not placed.** Parts left are in `not_placed`.

Regions are fractions 0..1 of `size`. A failed measure (the browser could not open the page, or saved no picture) writes `measure.json` with `state: "failed"` and a plain reason, with no regions.

## What stays on this laptop
`picture.png` and `measure.json` are in `<copy>/live/` (`productlive.state_dir`): never synced, never recorded. Each is written whole to a temporary name in the same folder and renamed over, the picture first. The picture and anything typed in the product never go to a model; the assistant is given part titles and notes and element words and boxes only. The live page is never given anything of All-Nighter's.

## How to test
- `tests/test_product_live_measure.py`: the quoted phrases, the exact matches, clipping, the assistant's placement through `tests/live_standin.py` (a stand-in for the messages address on 127.0.0.1, pointed at by `RELATE_ANTHROPIC_URL` with a made-up key), every refusal of an answer, the two files written whole, one measure at a time. The browser is a fake shot runner passed to `livemeasure.measure`.
- `tests/test_product_live_routes.py`: every route switched off and on through the real page server, the Origin and person rules, `shows` and `shows_line` for each state, the frame family rule, the picture's headers, and the measure started by a read and by a write. The runner is a fake.
- Both run on Modal (Playwright is not in that image): `checks/modal_tests.py`'s runner, never on the laptop.
- `liveshot.py` itself is run by hand against a small page served on port 0, under a Python that has Playwright (`/opt/miniconda3/bin/python src/gatekeeper/liveshot.py --address http://127.0.0.1:<port>/ --size 393x852 --out <folder>`); stop the server by its process number afterwards.
