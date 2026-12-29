# Pins

A pin is a note a person drops on a picture, kept with the picture and the spot.

Emma looks at a picture of the Clipboard example's paste step. She clicks the Paste button (a point) or drags around it (a
box); a numbered pin drops and she types "move this above the keyboard row". The note is kept with the picture and the spot.
Matthew's helper, whose current task serves the keyboard row part, hears it at its next step with a copy of the picture with
the numbered marks drawn in. The team sees it on a Design screen, in "Since you last looked", in Talk's Team tab and as an
open-pin count on the part in the Graph. When the work is done Emma marks it done.

Pins are recorded like a Talk `Message`: through the laptop's running gatekeeper as the laptop's helper identity, with `by` =
the person who clicked (`talkrecords.record_message`). No passkey prompt. A helper never writes a pin; it may write a reply.

Where the code is: `src/gatekeeper/pins.py` holds the names, limits, slip lines, the writes and `owners_of`. Everything is
behind the switch `pins` (on in the shipped file).

## Records and links

All in `kinds/team.toml`, only added (`kindsupgrade`); none is in `[signed]`. Every value is text: digits for whole numbers,
decimal text with at most six places for fractions (`0.4213`, `0`, `1`). The store takes text, bools, ints and floats; text
is what every other record uses and what syncs without surprises.

| Kind | Fields | What it is |
| --- | --- | --- |
| Picture | at, by, hash, ext, width, height, source, seconds, address | one image the team can pin on. `hash` is the sha256 hex (64 lowercase hex characters) of the file's bytes; `ext` is `png` or `jpg`; `width`, `height` are pixels; `source` is `demo-step`, `pasted`, `video-frame` or `capture`; `seconds` is a video frame's time in the cut (empty otherwise); `address` is a capture's page address (empty otherwise, at most 500 characters) |
| Pin | at, by, n, x, y, w, h, words, drawn | `n` is the number the author saw on the picture (1 up); `x`, `y`, `w`, `h` are fractions 0 to 1 of the picture's width and height (`w` = `h` = 0 for a point; `x + w` and `y + h` are at most 1); `words` is 1 to 500 characters; `drawn` is the hash of the drawn copy (the picture with every pin's mark numbered, made in the browser), or empty |
| PinReply | at, by, words | a reply (1 to 500 characters) |
| PinState | at, by, state | `open`, `done` or `wont`; the newest PinState is in force (no PinState reads as `open`). `heard` is never written: it is read (below) |

`at` is set by the gatekeeper when the record is written. `by` is at most 100 characters.

| Link | From | To | What it means |
| --- | --- | --- | --- |
| PINNED_ON | Pin | Picture | the picture the pin is on |
| OF | Picture | DemoStep | the demo step the picture shows |
| OF | PinReply | Pin | the pin the reply is to |
| OF | PinState | Pin | the pin the state is for |
| OF | Heard | Pin | the pin a helper heard (`Agent HEARD Heard`, as for a version or a message) |
| ABOUT | Pin | Choice | a part the pin is about (none or more) |
| ABOUT | Picture | Choice | a part the picture is about |
| SENT_TO | Pin | Agent | a helper the pin is sent to |
| REPLIED | Agent | PinReply | the helper that wrote the reply (a person's reply has no such link) |

The link from a pin to its picture is `PINNED_ON`, not `ON`: `ON` is one of the permission layer's own link names
(`schema.SYSTEM_LINKS`) and the store refuses it.

The graph never draws these four kinds or `PINNED_ON` and `REPLIED` (`pagedata.PIN_KINDS`, `PIN_LINKS`); a part shows its open pins as a count (below).

The ids are `picture-<copy>-<16 hex>`, `pin-<copy>-<16 hex>`, `pinreply-<copy>-<16 hex>`, `pinstate-<copy>-<16 hex>`
(`pins.picture_id` and the others); a Heard's id is `hooks.heard_item_id(copy, agent, pin)`.

## The switch

`"pins": true` is the last key of `src/gatekeeper/app/switches.json`. A test of the off case uses the `pins_off` fixture
(`tests/conftest.py`) and never edits the file. With the switch off nothing a person sees
or a helper hears changes, and every pins route answers what an unknown address answers (GET 404, POST 405). The page's
side bar row and the addresses `#/pins` exist only with it on (`App` reads `/api/switches`). With the switch `tabs_seven` on too, the row is
"Design" and `#/design` and `#/comments` open the screen; with `tabs_seven` off the row is "Pins" and `#/design` and `#/comments` are unknown.

## `src/gatekeeper/pins.py`

- Constants: `PICTURE`, `PIN`, `REPLY`, `STATE` (kind names) and `*_FIELDS`; `SOURCES`; `STATES = ("open", "done", "wont")`;
  `PICTURE_EXTS = {"png": "image/png", "jpg": "image/jpeg"}`; `MAX_PICTURE_BYTES = 5 * 1024 * 1024`; `WORDS_MAX = 500`;
  `BY_MAX = 100`; `HASH` (the 64 lowercase hex pattern).
- `SLIP_LINES`: every add and link line the laptop's helper needs. `hooks.SLIP_LINES` ends with them, so `./start` offers the
  newer helper slip together with the kinds upgrade.
- `may_record(copy_dir) -> (ok, why)`: `NO_KINDS` ("This copy's kinds have no pins yet; ./start offers the upgrade."),
  `NOT_UP`, or `NO_SLIP` ("This laptop's helper slip does not allow pins yet; ./start offers a newer one.").
- `PinsError(Exception)`: one plain line, nothing recorded.
- The writes, each through the running gatekeeper (ping, `may_record`, `research.read_items` checks, `research._run`), each
  returning the new item's id and refusing with `PinsError`:
  - `record_picture(copy, *, hash, ext, width, height, source, by, step=None, part=None, seconds=None, address=None)`: the
    Picture, `OF` the step, `ABOUT` the part. `seconds` only for `video-frame`, `address` only for `capture`.
  - `record_pin(copy, *, picture, x, y, w, h, words, by, parts, to, n, drawn=None)`: the Pin, `PINNED_ON` the picture, `ABOUT`
    each part, `SENT_TO` each agent. Fractions must be numbers (not text, not bool, not NaN) in 0 to 1 with `x + w <= 1` and
    `y + h <= 1`. The picture must be a Picture, each part a Choice, each `to` an Agent.
  - `record_reply(copy, *, pin, words, by, agent=None)`: the PinReply `OF` the pin; with `agent` also `REPLIED` from that
    agent. That is how a helper's reply is written.
  - `record_state(copy, *, pin, state, by)`: the PinState `OF` the pin.
  - `record_heard(copy, *, agent, pin)`: a Heard `OF` the pin and the Agent's `HEARD` link; the id is worked out from both, so
    twice is once.
- `owners_of(helpers, live, part_ids) -> [agent id]`: the helpers whose current task serves any of those parts, sorted. It is
  the reading Talk uses (`talkchat.current_tasks(helpers, live)`: a helper's newest claim; never the talk box's or the
  crew's tool). Everyone calls this one; nobody writes it again.

## Routes

All in `src/gatekeeper/pinroutes.py` (`PinRoutes(copy, person, project)`, built by the page server like `VideoRoutes`), wired
in `pageserver.py`. Each calls one function in a module of its own. A refusal is the page server's `WriteError`
(`appwrites.WriteError(status, reason)`), answered `{"ok": false, "reason": "<plain words>"}` with that status.

Every POST needs the page's own Origin (`http://localhost:<port>`, else 403). A page server started with no `--person`
answers 503 to every pins POST. A read needs no person. A success answers 200 unless said.

| Route | Calls | Request | Answer |
| --- | --- | --- | --- |
| `POST /api/pictures` | `pictures.store_upload(copy, data: bytes, content_type) -> dict` | RAW body (not JSON). `Content-Type` `image/png` or `image/jpeg` (else 415), `Content-Length` required (411) and at most `pins.MAX_PICTURE_BYTES` (else 413, connection closed); the other routes keep the 1,000,000 byte `MAX_BODY` | `{"hash","ext","width","height"}`. The file is stored at `<copy>/pictures/<hash>.<ext>`; no record yet |
| `GET /api/pictures/<64 hex>.<png\|jpg>` | `pictures.read_file(copy, name) -> (bytes, content_type) \| None` | | the file's bytes with that content type (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`); 404 when `None` |
| `POST /api/pictures/record` | `pictures.record_route(copy, person, body) -> dict` | `{"hash","ext","source","part"?,"step"?,"seconds"?,"address"?}` | `{"picture": id}` |
| `GET /api/pins` | `pinstate.read(copy, data, person) -> dict` | | see below |
| `POST /api/pins` | `pinwrites.make_pin(copy, data, person, body) -> dict` | `{"picture","x","y","w","h","words","parts"?,"to"?,"drawn"?}` | `{"pin": id, "n", "to": [agent ids]}`, plus `"unrouted": true` when it has no parts and no `to` |
| `POST /api/pins/<id>/reply` | `pinwrites.reply(copy, data, person, pin_id, body) -> dict` | `{"words"}` | `{"reply": id}` |
| `POST /api/pins/<id>/state` | `pinwrites.set_state(copy, data, person, pin_id, body) -> dict` | `{"state"}` | `{"state": id}` |
| `POST /api/pins/capture` | `pincapture.start(copy, data, person, project, body) -> dict` | `{"address","part"?,"step"?}` | 202 `{"id"}` |
| `GET /api/pins/capture/<id>` | `pincapture.status(copy, id) -> dict \| None` | | `{"state":"running\|done\|failed","picture"?,"why"?}`; 404 when `None` |

`data` is the page server's `PageData` (read through `data._read` and `data._rows`, as every other read does). `person` is
the page server's `--person` name (or None for a read). `project` is its `--project` folder or None. A pin id that is not an
id answers 404 "there is no such pin".

Rules the routes keep:

- `POST /api/pins`: `parts` default to the picture's parts (a demo step picture's step `SHOWS` choices, else the Picture's
  `ABOUT` part). The pin is sent to `pins.owners_of(helpers, live, parts)` plus any `to` the author names. `by` is `person`.
  `n` is the next number on that picture (the answer's `n`). A pin with no parts and no `to` reaches no one: it is recorded
  and answered with `"unrouted": true` so the screen can say so, and the talk box counts it nowhere.
- `POST /api/pins/capture`: only loopback addresses (`localhost`, `127.0.0.1`, `[::1]`, `*.localhost`).
- Pictures sync: files travel through `SHARED/pictures/<hash>.<ext>`, add-only; every receiver checks the sha256 matches the
  name, PNG or JPEG only, at most 5 MB (`docs/sync.md`, "Pictures"). The file's type is read from its bytes, never from a name
  or a header.

### `GET /api/pins`

```
{"switched_on": true, "can_record": true, "why": "",
 "pictures": [{"id","hash","ext","url","width","height","source","step","step_title","seconds","address",
               "parts": [{"id","title"}], "at","by"}],
 "pins": [{"id","picture","n","x","y","w","h","words","drawn_url","at","by",
           "parts": [{"id","title"}],
           "to": [{"agent","name","heard","heard_at"}],
           "state", "offer_done",
           "replies": [{"id","at","by","agent","words"}]}],
 "counts": {"<part id>": <open pins>},
 "parts": [{"id","title"}],
 "helpers": [{"id","name"}],
 "people": [...]}
```

`can_record` and `why` are `pins.may_record`'s answer. Each picture has `here` (its file is in `<copy>/pictures/`; false while
the file has not synced) and each pin `drawn_here` (the same for its drawn copy). `state` is the newest PinState (`open` when
none; two states in the same second are ordered by their place in the change log, then the id, by `pins.newest`, the one rule
the Design screen, the helper's hook note and the talk box all use), read as `heard` when it is
`open`, the pin was sent to at least one helper and every helper it was sent to has heard it. `offer_done` is the rule in
`pinstate.py`: the state is `open` or `heard`, and a helper the pin was sent to has a Heard of it and a Work it took that
serves one of the pin's parts has a file changed after that Heard (the time of the change log's record of the Work's `CHANGED`
link; the Work itself is usually taken before the pin, and a file changed before the hearing does not count; a pin with no
parts never offers). `drawn_url` is `/api/pictures/<hash>.png` of the drawn copy, or empty. `counts` is the open
pins (`open` and `heard`) per part; `done` and `wont` are not counted.

## The app

`src/gatekeeper/app/app.js` has `pins` in `ROUTE_NAMES`; `#/pins` and `#/pins/<picture id>` and the side bar row exist only while `/api/switches` says `pins` is on. With `tabs_seven` on the row is "Design" (address `#/design`; `#/comments` opens it too);
with `tabs_seven` off the row is "Pins" and `#/design` and `#/comments` are unknown. `index.html` loads `pin-layer.css` and
`screen-pins.css`, then `pin-layer.js` before `screen-demo.js` (so before every screen that uses it: demo, video, talk-dock,
pins), then `screen-pins.js`. `pageserver.SCREENS` has `pins` and `FRAME_FILES` has the two `pin-layer` files.

Class prefixes: `pl2-` for the pin layer (`pl-` is the Product screen's), `pn-` for the Design screen.

### The JS API (`App.pins`, defined in `pin-layer.js`)

```
App.pins = { layer(el, opts), upload(blob), imageFrom(event), drawCopy(picture, pins), url(picture) }
```

- `url(picture) -> string`: `/api/pictures/<hash>.<ext>` for `{hash, ext}` (the `url` of a picture record), or `""` when
  the hash or extension is not valid.
- `layer(el, opts) -> {update(opts), destroy()}`: draws a picture and its pins into `el`; in `add` mode a click makes a point
  pin and a drag a box. `opts`:
  - `picture`: `{hash, ext, width, height}` (a record of `GET /api/pins`);
  - `pins`: `[{id, n, x, y, w, h, words, state}]` drawn numbered at their spot (fractions as numbers, as the screen gets
    them from the answer);
  - `mode`: `"view"` (default) or `"add"`;
  - `selected`: a pin id to highlight, or null;
  - `onAdd(box)`: called with `{x, y, w, h}` (fractions 0 to 1, numbers; `w` = `h` = 0 for a point) after a click or drag in
    `add` mode;
  - `onSelect(pinId)`: called when a drawn pin is pressed.
- `upload(blob) -> Promise<{hash, ext, width, height}>`: `POST /api/pictures` with the blob raw; rejects with an `Error` whose
  message is the server's plain reason.
- `imageFrom(event) -> Blob | null`: the first PNG or JPEG a paste or drop event carries, or null.
- `drawCopy(picture, pins) -> Promise<Blob | null>`: the picture with every pin's mark numbered, as a PNG (made in the browser
  on a canvas); the Design screen uploads it and sends the hash as `drawn`. A drawn copy that cannot be made never stops the pin.

### The Design screen

`screen-pins.js`, `screen-pins.css`. `#/pins` is a heading and lead line, a bar (filter by part, filter by person, the count of
open pins), the way to add a picture (paste or drop an image, or type the address of a page running on this laptop and press
the capture button), the pins as rows (small picture with its marks, the number, the words, who and when, the parts, the
helpers it went to with a mark for each that heard, the reply thread, "Mark done" in the main button and a reason shown when `offer_done` (else a plain Done), Won't do,
Reopen and a reply box), open pins first and finished ones under their own heading, and a strip of the pictures.
`#/pins/<picture id>` is the big picture with its marks: a click or drag opens a card (a words box, a helper choice, Save,
Cancel) at the spot, and saving makes the drawn copy, uploads it and posts the pin. A picture whose file has not synced shows
"on its way" and takes no pin. When `can_record` is false the screen shows `why` and takes none. The screen reads
`GET /api/pins` on entering and after each write. Every text from the server is set as text, never as markup. The words on
the screen are in one `W` object marked `stand-in words (picks page)`.

## Capture

`POST /api/pins/capture` (`pincapture.py`): the person types the address of the team's running page; a headless browser takes
one picture of it and the picture is recorded with the source `capture`. `pinshot.py` is a standalone script (standard library
plus Playwright, run under a Python that has Playwright, never imported by the package; it is started the way
`video/film_page.py` is) that opens the address at 1440 x 900, waits for the load and a short rest, and saves a PNG. Only
loopback addresses are taken (`localhost`, `127.0.0.1`, `[::1]`, `*.localhost`; http or https); the capture runs on a
background thread, one at a time per copy, at most 60 seconds, and a finished status is kept for an hour. A page that needs a
sign-in is captured as whatever it shows, the sign-in page.

## Demo step stills

With `pins` on, a demo test's own picture becomes the step's picture. The runner gives a test's command the variable
`DEMO_TEST_STILL`, a path in the run's own temporary folder; a test that saves a PNG there (the web step template,
`demotests_templates/web_step.py`, saves the whole window) has it stored and recorded as a Picture of the step, source
`demo-step`, by `demotests.record_still(copy_dir, step_id, result, by="demo test")`. It never raises and never changes the
test's result: with the switch off, no picture, or any trouble, it records nothing. The Demo section of Event shows the newest picture of
a step with its marks and the buttons "Pin a note" and "Pin this screen" (the address of the page to capture).

## Video frames

With `pins` and `video` on, a frame of a cut or a still on the picks page can be pinned (`video/routes.py`; the frames made
are kept in the video folder's frames file, and the same frame, same place, time and bytes, gives the same picture):

- `POST /api/video/frame {"folder", "cut", "seconds"}`: the frame of `cut-<cut>.mp4` of make `folder` at `seconds`; or
  `{"folder", "name", "seconds"?}` for a check's own frame file. Answers `{"picture": id}`.
- `POST /api/video/file/<make>/frame {"moment", "option"}`: a still of the picks page as a Picture.
- `GET /api/video/file/<make>/pinned`: `{"<moment>:<option>": picture id}` for that make's stills.

With the switch off these POSTs answer what an unknown address answers (405). The Video screen shows "Pinned frames of this
cut" with each picture's pin count and a link to `#/pins/<picture id>`; the picks page marks the stills already pinned.

## Design rounds

A pin that asks for options (the pin card's "Show me options" box, or "show me options" in its words) starts a design round with the pin's helper as its owner: the helper makes three or four clearly different versions as real changes to the team's own code, each version gets a picture taken by the demo check, and Talk, `#/compare/<id>` and the Pins screen show them side by side with the helper's pick. A person picks one or mixes them in words, and the brief goes to the helper. Behind the switch `pins_options` (on in the shipped file, and only with `pins` on); `docs/pins-options.md` has the whole of it.

## Hearing

A helper hears a pin the way it hears a `Message` (`docs/hooks.md`): a helper the pin is `SENT_TO` with no Heard `OF` it is
told at its next step, one note for each picture. The note says who pinned, on what picture and which part, each pin numbered
as it is on the picture with its spot in words ("at 52% across, 85% down", and the box's size for a box), the path to the
picture to open (the drawn copy of the newest pin when it is here, else the picture; else it says the picture has not reached
this laptop and gives the spot in words only) and the command to reply with. Each told id is kept in the session's state
(`told_pins`) before anything is recorded, so a pin is never told twice; `up`'s `pin_heard` operation answers whether an Agent
has heard a pin. The helper writes the hearing (`record_heard`) and may answer with `pin-reply` (`docs/hooks.md`). An idle
Codex session is woken for an unheard pin with the wake key `pin:<id>`, and an idle Claude Code session by the waiter, as for
a version (`docs/hooks.md`, "Waking an idle session"). A helper never writes a Pin, a Picture or a PinState.

## Where people look

- **Design screen** and the side bar row, above.
- **Talk.** Pasting or dropping a picture on the dock's box uploads and records it and opens `#/pins/<picture id>`. Team shows a
  line when a pin is made ("Emma pinned a note on the picture of the step “Paste”: move this above the keyboard row") and when one is
  marked done or won't do, each with a button ("Open Design" to `#/design` with `tabs_seven` on, "Open the pins" to `#/pins` with it off; `talkchat.pin_messages`; the newest 40). A part that has an
  open pin and no helper whose current task serves it is offered by "Who takes <part>?" even when it answers no scoring line,
  and the item names up to three of those pins (`talknext.unowned_pins`).
- **Since you last looked** carries the same events (`talknext.pin_events`), each with the pin's parts.
- **Graph.** A part with open pins has "N pins" beside its name (`bloom.js`, from `counts`); the pins themselves are never
  drawn on the graph.
- **Demo and Video** show a picture's marks and counts, above.

## Tests

`tests/test_pins_seam.py` and `tests/test_pins_routes.py` (kinds, slip lines, switch, routes), `tests/test_pins_pictures.py` and
`tests/test_pins_sync.py` (the store and the shared folder), `tests/test_pins_bridge.py`, `tests/test_pins_records.py` and
`tests/test_pins_state.py` (reads and writes), `tests/test_pins_capture.py`, `tests/test_pins_demo_still.py`,
`tests/test_pins_hooks.py` and `tests/test_pins_hearing_e2e.py`, `tests/test_pins_talk.py`, `tests/test_pins_video.py`, and the
screens through node: `tests/test_pin_layer.py`, `tests/test_screen_pins.py`, `tests/test_screen_demo_pins.py`,
`tests/test_screen_video_pins.py`, `tests/test_screen_talk_pins.py`, `tests/test_screen_graph_pins.py`. `tools/pins-check/stills.py`
takes the pictures (`tools/pins-check/README.md`). Design rounds have their own tests and pictures (`docs/pins-options.md`).

## Notes for agents (from CLAUDE.md)

- Pins (switch `pins`, `docs/pins.md`): `src/gatekeeper/pins.py` (names, limits, slip lines, the writes, `owners_of`), `pictures.py` (the stored files in `<copy>/pictures/`), `pinroutes.py` (the page server's `/api/pictures` and `/api/pins` routes), `pinstate.py` (`GET /api/pins`), `pinwrites.py` (make a pin, reply, state), `pincapture.py` and `pinshot.py` (a picture of a page running on this laptop; loopback only), the pins' side of `hooks.py` (`pin-reply`, `told_pins`), `always_on.py` (`pin_heard`), `codexwake.py` (wake key `pin:<id>`), `sync.py` (`SHARED/pictures/`), `demotests.py` (`DEMO_TEST_STILL`, `record_still`), `video/routes.py` (frames), `talknext.py` and `talkchat.py` (Talk's lines and news); the screens `src/gatekeeper/app/pin-layer.js` and `.css` (`App.pins`, class prefix `pl2-`) and `screen-pins.js` and `.css` (the Pins screen `#/pins` and `#/pins/<picture id>`, side bar row after Demo, class prefix `pn-`), with pins in `screen-demo.js`, `screen-video.js`, `talk-dock.js`, `screen-graph.js` and `bloom.js`; `tools/pins-check/stills.py` (the pictures, run with a Python that has Playwright); tests `tests/test_pins_*.py`, `tests/test_pin_layer.py` and `tests/test_screen_*pins.py` (node, the screens; skip without node). The switch `pins` is `true` in the shipped file: the `pins_off` fixture (`tests/conftest.py`) is the off case (tests never edit the file); with it off nothing changes anywhere. The example team is Jonathan, Matthew and Emma, its product Clipboard.

### The pins switch
`pins` in `src/gatekeeper/app/switches.json` is `true`; a test of its off case uses the `pins_off` fixture in `tests/conftest.py` (tests never edit the file); `src/gatekeeper/switches.py` reads it with the copy folder, so `up`, the hooks and the page server agree. With it off nothing a person sees or a helper hears changes: no side bar row and `#/pins` is an unknown address, every pins route answers what an unknown address answers (GET 404, POST 405), the hooks tell nothing and `pin-reply` refuses with one line, Talk, the Graph, Demo and Video draw nothing about pins, `up` records no demo step picture. `./start` offers the kinds upgrade and a newer helper slip that carry the pin kinds whatever the switch says (`docs/pins.md`). `.venv/bin/python -m pytest -q tests/test_pins_seam.py` checks the switch and the off case.
