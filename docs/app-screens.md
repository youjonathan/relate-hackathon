# The app's screens

The app is one page, served by the page server (`docs/page-data.md`). `src/gatekeeper/app/` holds it: `index.html` (loads Inter the way the design does, then the three files), `look.css` (every colour and the typeface; the design's whole style block plus a few lines for a live page), `app.js` (the frame and the Graph screen's side panel; a classic script, no outside library) and `bloom.js` (the graph's drawing inside the drawing area). The page is drawn at 1440 by 900.

## Opening it

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N] [--person NAME]
```

Then open http://localhost:8770/ (or the port given) in a browser. `DIR` is a copy folder. To look at the saved example, play it into a new folder (`python -m gatekeeper.session play demo/sessions/example --into ROOT`) and give the server `ROOT/maya`.

## The frame

The side bar shows the current version's idea name in the workspace row (one line, cut with an ellipsis); Product, Notes, AI helpers (with the number of helpers, and an amber dot when any helper is late on the drawn version) and Graph; the laptops (this copy, marked "this laptop", then each other copy it has read, named as stored; a played session's copy, which `/api/copies` marks with `replay_of`, is a viewer: it is left out and the laptop it replays is listed in its place, marked "this laptop", once and counted once; every other copy is listed, including a real laptop that has read its teammates' records and written none yet); and the foot rows ("Synced across N laptops", N the number of laptops listed). No row for the person is drawn: no GET address says who signs on this laptop (`--person` is only used by the write routes).

The screen comes from the hash: `#/graph` (also the default), `#/product`, `#/notes`, `#/helpers`. Product, Notes and AI helpers are not built: each shows the frame, a top bar with its name, and one line, "This screen is not built yet."

## The Graph screen

It reads, and asks again as often as shown:

- `GET /api/changes` every second. The drawn version is the newest version with `current: true`. No such version: the drawing area is empty and the panel says "No change signed yet."
- `GET /api/graph?version=<id>` after each changes answer: the items, links, paths and `parts`. `bloom.js` draws them (`Bloom.render`), once per answer and again when a mark is pressed.
- `GET /api/helpers` and `GET /api/copies` every 2 seconds.

A fetch that fails keeps the last good answer and shows nothing new.

### The session clock

All "for 48 s", "waiting 48 s" and "after 7 s" values use one clock. Its now is the largest of: each other copy's `newest_record_at` plus (`served_at` minus that copy's `last_received_at`), and, when this copy has records of its own, `served_at`; plus the browser's time since the `/api/copies` answer arrived. In a live copy this is the laptop's own clock; in a played session it is the played session's clock, which starts at the time of the newest record read and runs on from there. Times of day (`11:02`) are shown in the browser's own time zone. In a paced replay the wait counter runs at normal speed between records, so during a sped-up stretch it lags the replay's clock and jumps when the next record arrives (the page cannot know the replay's speed). The page draws again every second with the last answers, and every redraw reads the clock once and uses that reading for the top bar, the panel and `Bloom.render`, so the top bar's pill and the late helper's label show the same seconds.

### The 30-second rule

A helper that has not heard the drawn version is "soon" ("Not heard yet") until 30 seconds after the version was signed on the session clock (`LATE_AFTER_S` at the top of `app.js`), and "late" from 30 seconds on ("Not heard for 48 s"; under a minute in seconds, then whole minutes, from 60 minutes hours and minutes: "1 h 40 min"; from 100 hours ">99 h", so the longest text is "99 h 59 min" and Bloom sizes the second line for "Carried on after 99 h 59 min"). A helper that has heard is "stop", "warned" or "go" from its answer ("Stopped after 7 s", "Warned after 7 s", "Carried on after 7 s": seconds from signing to its `heard_at`).

### Two states of the side panel

- No helper late: the change card is selected and the panel is about the change: the sentence, who signed it and when, how many helpers and laptops it reaches, "Heard x of y" with one bar segment per helper (stop, warned, go; grey for those not heard) and the counts in words. For the first 30 seconds after signing, while not every helper has heard, a toast says how many have.
- One or more helpers late: the top bar shows an amber pill with the count and the longest wait; the panel is about the first late helper in path order: its name, the wait, its program (and laptop when known), its tasks, why the change reaches it (the path from the version to the helper, with "dropped" in red on dropped parts), and, from its last step, what to do.

Pressing the change card or a helper's mark in the drawing switches the panel to that view; pressing empty canvas goes back to the automatic choice. The drawing marks a helper with a `data-helper` attribute holding the helper's id.

## Drawn but does nothing yet

The side bar's search and pencil buttons, the top bar's search box, braces button and "New change", the graph's filter chips (Parts, Tasks, Files, AI helpers, Finished tasks, Laptop), the zoom box, "Show me around", "Command menu", and the panel's buttons "Open change", "Copy a message for ..." and "Open helper". They look as drawn, do not change on hover and do nothing when pressed. The four navigation rows change the screen.
