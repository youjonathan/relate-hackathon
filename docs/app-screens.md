# The app's screens

The app is one page, served by the page server (`docs/page-data.md`). `src/gatekeeper/app/` holds it:

- `index.html` loads Inter the way the design does, every `screen-*.css`, then `bloom.js`, `app.js` and every `screen-*.js`.
- `look.css` holds every colour and the typeface: the design's whole style block plus a few lines for a live page. Screens do not edit it.
- `app.js` is the frame (the side bar, the top bar, the routes, the polling) and `window.App`; a classic script, no outside library.
- `bloom.js` is the graph's drawing inside the drawing area.
- `screen-graph.js` is the Graph screen. `screen-product.js`, `screen-change.js`, `screen-helpers.js`, `screen-new.js` and `screen-notes.js` are the other five screens, each with a `.css` beside it (a screen's own lines, only class names that start with its prefix: `pr-`, `ch-`, `hp-`, `nw-`, `nt-`, or the design's own classes).

The page is drawn at 1440 by 900. Only the Graph screen is built; the other five register as not built.

## Opening it

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N] [--person NAME]
```

Then open http://localhost:8770/ (or the port given) in a browser. `DIR` is a copy folder. To look at the saved example, play it into a new folder (`python -m gatekeeper.session play demo/sessions/example --into ROOT`) and give the server `ROOT/maya`.

## The frame

The side bar shows the current version's idea name in the workspace row (one line, cut with an ellipsis); Product, Notes, AI helpers (with the number of helpers, and an amber dot when any helper is late on the drawn version) and Graph; the laptops (this copy, marked "this laptop", then each other copy it has read, named as stored; a played session's copy, which `/api/copies` marks with `replay_of`, is a viewer: it is left out and the laptop it replays is listed in its place, marked "this laptop", once and counted once; every other copy is listed, including a real laptop that has read its teammates' records and written none yet); the person's row; and the foot rows ("Synced across N laptops", N the number of laptops listed). With a configured person (the page server's `--person`, in `/api/copies` as `person`) the row shows their avatar letter, their name by `personName` and "you" on the right, above "Synced across"; without one there is no row. The lit row is the shown screen's `nav`.

The top bar is the shown screen's `topbar(ctx)`; the screen's container is made by the frame under it, and the screen owns everything inside the container.

### Routes

The screen comes from the hash, written with `encodeURIComponent` for each id:

| Hash | Screen | Lit row |
|---|---|---|
| `#/product`, `#/product/<part id>` | `product` | Product |
| `#/change/<version id>` | `change` | none |
| `#/helpers`, `#/helpers/<helper id>` | `helpers` | AI helpers |
| `#/new` | `new` | Notes |
| `#/notes` | `notes` | Notes |
| `#/graph` | `graph` | Graph |

`ctx.route` is the screen's name and `ctx.params` the decoded pieces after it (`#/helpers/` and `#/helpers` both give `params: []`, never `['']`).

The frame runs a screen's `mount` once, when the screen is entered, and not when only its params change (`#/change/a` to `#/change/b`): `draw` runs again with the new `ctx.params`. A screen whose watches depend on its params restarts them itself in `draw` when the params change (stop the old `App.watch` and start a new one). An empty or unknown hash (or one that does not decode, or one whose screen is not loaded) opens Product when Product is built, otherwise Graph. Every link inside a screen is an element with `data-go="#/..."`; one click handler on the page follows it (`App.go`). The top bar's "New change" goes to `#/new` on every screen; the search box and the braces button do nothing.

A screen that is not built shows the frame, its top bar and one line, "This screen is not built yet." The five that are not built are Product, the page for one change ("How it got here"), AI helpers, New change (under Notes) and Notes.

### `window.App`

`app.js` makes `window.App`; each `screen-*.js` calls `App.screen` as it loads.

- `App.screen(name, def)` registers a screen: `def = { built, nav, topbar(ctx), mount(el, ctx), draw(el, ctx), unmount(el) }`. `nav` is the lit side bar row (`product`, `notes`, `helpers`, `graph`, or `''`). `mount` runs on entering the screen, `draw` on every redraw (at least once a second and after every answer), `unmount` on leaving. A screen with `built: false` gets none of the three.
- `ctx`, handed to every call: `route`, `params`, `ver` (the drawn version, or null), `versions` (the `/api/changes` list), `graph` (the `/api/graph?version=<ver.id>` answer, or null), `work` (the per-helper rows for `ver`, or null: `{rows, views, elapsed, lateAfterS}`, each row `{helper, path, kind, wait, line}` with `kind` one of stop, warned, go, soon, late), `now` (the session clock in ms), `lateCount`, `longestLate`, `copies` and `helpers` (the last answers), `person` (the configured person, or null) and `thisLaptop` (`replay_of`, else `copy`).
- `App.watch(path, everyMs, onAnswer)` fetches `path` now and every `everyMs` while the screen is shown, keeps the last good answer, calls `onAnswer(json)` and redraws. It returns `{stop(), last()}`. The frame stops every watch a screen started when the screen is left. A failed fetch keeps the last good answer.
- `App.screenDef(name)` returns the definition object registered for `name` (`null` for a name no screen has registered), the same object the frame calls. A screen hangs its plain functions on its own definition (`def.parse = function ...`) so a test reaches them through the harness's `eval` step (`tests/js/app_harness.cjs`).
- `App.get(path)` is a promise of the JSON; `App.post(path, obj)` is a promise of `{status, body}` (a JSON body, `Content-Type: application/json`, same origin); `App.go(hash)` navigates; `App.redraw()` draws again now.
- `App.util` holds what every screen shares: `esc`, `ico`, `ICON`, `setHtml` (sets only when the HTML changed), `clockTime`, `dur`, `plural`, `cutShort`, `first` (a name's capital first letter), `personName`, `programName`, `isMine(helper)`, `ownerOf(helper)`, `helperLetter(helper)`, `avatar(letter)`, `pill(kind, text)`, `versionNumber(versions, id)` and `topRight(searchLabel)`.

### Display rules

- A person's name: written all in lower case it is shown with a capital first letter (`maya` is `Maya`); any other name as stored. The Graph shows the signer so ("Maya at 11:02").
- A program: `claude-code` is `Claude Code`, `codex` is `Codex`, `opencode` is `OpenCode`; any other as stored. The Graph shows it so ("Codex, on theo").
- A laptop: its copy name as stored.
- A helper's owner: the helper's `person`, else none. `ownerOf` gives it as stored.
- `isMine(helper)` is true when the helper's `person` is the configured person, or, when the helper has no person, its `laptop` is this laptop.
- `helperLetter(helper)` is the capital first letter of the helper's `person`, else its `name`.
- A version's number is its place in its idea's line of versions, counted along `replaces` (1 for a first version); `versionNumber` gives null for a version not in the list.
- Times of day (`HH:MM`) are in the browser's own time zone; durations come from `dur`.

## The Graph screen

`screen-graph.js` draws it. The frame reads, and asks again as often as shown:

- `GET /api/changes` every second. The drawn version is the newest version with `current: true`. No such version: the drawing area is empty and the panel says "No change signed yet."
- `GET /api/graph?version=<id>` after each changes answer: the items, links, paths and `parts`. `bloom.js` draws them (`Bloom.render`), on every redraw. While the newest version's graph has not arrived the drawing is left as it is. Leaving the Graph keeps its elements, so coming back draws into the same drawing area and the opening light does not play again.
- `GET /api/helpers` and `GET /api/copies` every 2 seconds.

A fetch that fails keeps the last good answer and shows nothing new.

### The session clock

All "for 48 s", "waiting 48 s" and "after 7 s" values use one clock. Its now is the largest of: each other copy's `newest_record_at` plus (`served_at` minus that copy's `last_received_at`), and, when this copy has records of its own, `served_at`; plus the browser's time since the `/api/copies` answer arrived. In a live copy this is the laptop's own clock; in a played session it is the played session's clock, which starts at the time of the newest record read and runs on from there. Times of day (`11:02`) are shown in the browser's own time zone. In a paced replay the wait counter runs at normal speed between records, so during a sped-up stretch it lags the replay's clock and jumps when the next record arrives (the page cannot know the replay's speed). The page draws again every second with the last answers, and every redraw reads the clock once and uses that reading for the top bar, the panel and `Bloom.render`, so the top bar's pill and the late helper's label show the same seconds.

### The 30-second rule

A helper that has not heard the drawn version is "soon" ("Not heard yet") until 30 seconds after the version was signed on the session clock (`LATE_AFTER_S` at the top of `app.js`, handed to screens as `ctx.work.lateAfterS`), and "late" from 30 seconds on ("Not heard for 48 s"; under a minute in seconds, then whole minutes, from 60 minutes hours and minutes: "1 h 40 min"; from 100 hours ">99 h", so the longest text is "99 h 59 min" and Bloom sizes the second line for "Carried on after 99 h 59 min"). A helper that has heard is "stop", "warned" or "go" from its answer ("Stopped after 7 s", "Warned after 7 s", "Carried on after 7 s": seconds from signing to its `heard_at`).

### Two states of the side panel

- No helper late: the change card is selected and the panel is about the change: the sentence, who signed it and when, how many helpers and laptops it reaches, "Heard x of y" with one bar segment per helper (stop, warned, go; grey for those not heard) and the counts in words. For the first 30 seconds after signing, while not every helper has heard, a toast says how many have.
- One or more helpers late: the top bar shows an amber pill with the count and the longest wait; the panel is about the first late helper in path order: its name, the wait, its program (and laptop when known), its tasks, why the change reaches it (the path from the version to the helper, with "dropped" in red on dropped parts), and, from its last step, what to do.

Pressing the change card or a helper's mark in the drawing switches the panel to that view; pressing empty canvas goes back to the automatic part. The drawing marks a helper with a `data-helper` attribute holding the helper's id.

## Drawn but does nothing yet

The side bar's search and pencil buttons, the top bar's search box and braces button, the graph's filter chips (Parts, Tasks, Files, AI helpers, Finished tasks, Laptop), the zoom box, "Show me around", "Command menu", and the panel's buttons "Open change", "Copy a message for ..." and "Open helper". They look as drawn, do not change on hover and do nothing when pressed. The four navigation rows change the screen, and the top bar's "New change" goes to `#/new`.
