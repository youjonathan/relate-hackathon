# Pins

The one contract every piece of the pins build works to. A pin is a note a person drops on a picture, kept with the picture
and the spot.

Emma looks at a picture of the Clipboard example's paste step. She clicks the Paste button (a point) or drags around it (a
box); a numbered pin drops and she types "move this above the keyboard row". The note is kept with the picture and the spot.
Matthew's helper, whose current task serves the keyboard row part, hears it at its next step with a copy of the picture with
the numbered marks drawn in. The team sees it on a Pins screen, in "Since you last looked", in Talk's Team tab and as an
open-pin count on the part in the Graph. When the work is done Emma marks it done.

Pins are recorded like a Talk `Message`: through the laptop's running gatekeeper as the laptop's helper identity, with `by` =
the person who clicked (`talkrecords.record_message`). No passkey prompt. A helper never writes a pin; it may write a reply.

Where the code is: `src/gatekeeper/pins.py` is the shared contract (names, limits, slip lines, the writes, `owners_of`).
Behind the switch `pins` (off on main).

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

Departure from the brief: the link from a pin to its picture is `PINNED_ON`, not `ON`: `ON` is one of the permission layer's
own link names (`schema.SYSTEM_LINKS`) and the store refuses it. Every other name is as asked.

The graph never draws these four kinds or `PINNED_ON` and `REPLIED` (`pagedata.PIN_KINDS`, `PIN_LINKS`, mirrored in
`web/answers/pagedata.js`).

The ids are `picture-<copy>-<16 hex>`, `pin-<copy>-<16 hex>`, `pinreply-<copy>-<16 hex>`, `pinstate-<copy>-<16 hex>`
(`pins.picture_id` and the others); a Heard's id is `hooks.heard_item_id(copy, agent, pin)`.

## The switch

`"pins": false` is the last key of `src/gatekeeper/app/switches.json`. Tests set it with `RELATE_SWITCHES_ON=pins`, never by
editing the file; the `pins_off` fixture (`tests/conftest.py`) is for the off case. With the switch off nothing a person sees
or a helper hears changes, and every pins route answers what an unknown address answers (GET 404, POST 405). The page's
side bar row and address `#/pins` exist only with it on (`App` reads `/api/switches`).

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
in `pageserver.py`. Each calls one function in a module of its own. While a function raises `NotImplementedError` (a piece
not built yet) the route answers `501 {"error": "not built yet"}`. A refusal is the page server's `WriteError`
(`appwrites.WriteError(status, reason)`), answered `{"ok": false, "reason": "<plain words>"}` with that status.

Every POST needs the page's own Origin (`http://localhost:<port>`, else 403). A page server started with no `--person`
answers 503 to every pins POST. A read needs no person. A success answers 200 unless said.

| Route | Calls | Request | Answer |
| --- | --- | --- | --- |
| `POST /api/pictures` | `pictures.store_upload(copy, data: bytes, content_type) -> dict` | RAW body (not JSON). `Content-Type` `image/png` or `image/jpeg` (else 415), `Content-Length` required (411) and at most `pins.MAX_PICTURE_BYTES` (else 413, connection closed); the other routes keep the 1,000,000 byte `MAX_BODY` | `{"hash","ext","width","height"}`. The file is stored at `<copy>/pictures/<hash>.<ext>`; no record yet |
| `GET /api/pictures/<64 hex>.<png\|jpg>` | `pictures.read_file(copy, name) -> (bytes, content_type) \| None` | | the file's bytes with that content type (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`); 404 when `None` |
| `POST /api/pictures/record` | `pictures.record_route(copy, person, body) -> dict` | `{"hash","ext","source","part"?,"step"?,"seconds"?,"address"?}` | `{"picture": id}` |
| `GET /api/pins` | `pinstate.read(copy, data, person) -> dict` | | see below |
| `POST /api/pins` | `pinwrites.make_pin(copy, data, person, body) -> dict` | `{"picture","x","y","w","h","words","parts"?,"to"?,"drawn"?}` | `{"pin": id, "n", "to": [agent ids]}` |
| `POST /api/pins/<id>/reply` | `pinwrites.reply(copy, data, person, pin_id, body) -> dict` | `{"words"}` | `{"reply": id}` |
| `POST /api/pins/<id>/state` | `pinwrites.set_state(copy, data, person, pin_id, body) -> dict` | `{"state"}` | `{"state": id}` |
| `POST /api/pins/capture` | `pincapture.start(copy, data, person, project, body) -> dict` | `{"address","part"?,"step"?}` | 202 `{"id"}` |
| `GET /api/pins/capture/<id>` | `pincapture.status(copy, id) -> dict \| None` | | `{"state":"running\|done\|failed","picture"?,"why"?}`; 404 when `None` |

`data` is the page server's `PageData` (read through `data._read` and `data._rows`, as every other read does). `person` is
the page server's `--person` name (or None for a read). `project` is its `--project` folder or None. A pin id that is not an
id answers 404 "there is no such pin".

Rules the builders keep:

- `POST /api/pins`: `parts` default to the picture's parts (a demo step picture's step `SHOWS` choices, else the Picture's
  `ABOUT` part). The pin is sent to `pins.owners_of(helpers, live, parts)` plus any `to` the author names. `by` is `person`.
  `n` is the next number on that picture (the answer's `n`).
- `POST /api/pins/capture`: only loopback addresses (`localhost`, `127.0.0.1`, `[::1]`, `*.localhost`).
- Pictures sync: files travel through `SHARED/pictures/<hash>.<ext>`, add-only; every receiver checks the sha256 matches the
  name, PNG or JPEG only, at most 5 MB.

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

`can_record` and `why` are `pins.may_record`'s answer. `state` is the newest PinState (`open` when none), read as `heard`
when it is `open` and every helper it was sent to has heard it. `offer_done` is true when one of its helpers heard it and
afterwards recorded work on that part (piece C1 defines the exact rule). `drawn_url` is the URL of the drawn copy or empty.
`counts` is the open pins per part (`done` and `wont` are not counted).

## The app

`src/gatekeeper/app/app.js` has `pins` in `ROUTE_NAMES`; `#/pins` and the side bar row "Pins" (right after Demo, the word is a
stand-in) exist only while `/api/switches` says `pins` is on. `index.html` loads `pin-layer.css` and `screen-pins.css`, then
`pin-layer.js` before `screen-demo.js` (so before every screen that uses it: demo, video, talk-dock, pins), then
`screen-pins.js`. `pageserver.SCREENS` has `pins` and `FRAME_FILES` has the two `pin-layer` files.

Class prefixes: `pl2-` for the pin layer (`pl-` is the Product screen's), `pn-` for the Pins screen.

### The JS API (`App.pins`, defined in `pin-layer.js`)

```
App.pins = { layer(el, opts), upload(blob), imageFrom(event), drawCopy(picture, pins), url(picture) }
```

- `url(picture) -> string`: `/api/pictures/<hash>.<ext>` for `{hash, ext}` (the `url` of a picture record), or `""` when
  the hash or extension is not valid.
- `layer(el, opts) -> {update(opts), destroy()}`: draws a picture and its pins into `el`; a click makes a point pin and a drag
  a box. `opts`:
  - `picture`: `{hash, ext, width, height}` (a record of `GET /api/pins`);
  - `pins`: `[{id, n, x, y, w, h, words, state}]` drawn numbered at their spot (fractions as numbers, as the screen gets
    them from the answer);
  - `mode`: `"view"` (default) or `"add"` (a click or drag makes a new pin);
  - `selected`: a pin id to highlight, or null;
  - `onAdd(box)`: called with `{x, y, w, h}` (fractions 0 to 1, numbers; `w` = `h` = 0 for a point) after a click or drag in
    `add` mode;
  - `onSelect(pinId)`: called when a drawn pin is pressed.
- `upload(blob) -> Promise<{hash, ext, width, height}>`: `POST /api/pictures` with the blob raw; rejects with an `Error` whose
  message is the server's plain reason.
- `imageFrom(event) -> Blob | null`: the first PNG or JPEG a paste or drop event carries, or null.
- `drawCopy(picture, pins) -> Promise<Blob | null>`: the picture with every pin's mark numbered, as a PNG (made in the browser
  on a canvas); upload it with `upload` and send the hash as `drawn`.

The stand-in in the seam: `layer` draws just the `<img>`; `upload` rejects; `imageFrom` and `drawCopy` answer null.

The Pins screen registers `App.screen('pins', {...})` in `screen-pins.js` and draws a heading only until it is built.

## Who owns what

Each piece adds its own test files named `tests/test_pins_<piece>*.py` or `tests/test_screen_<x>_pins.py`. A piece touches
only its own files.

| piece | owns |
| --- | --- |
| A2 store + sync | `src/gatekeeper/pictures.py`, `src/gatekeeper/sync.py`, `tests/test_pins_pictures.py`, `tests/test_pins_sync.py` |
| A1 bridge | `tools/shared-bridge/bridge.py` and its tests |
| B capture + demo stills | `src/gatekeeper/pincapture.py`, `src/gatekeeper/pinshot.py`, `src/gatekeeper/demotests.py`, `src/gatekeeper/demotests_templates/web_step.py`, `app/screen-demo.js`/`.css` |
| C1 pin records' reads and writes | `src/gatekeeper/pinwrites.py`, `src/gatekeeper/pinstate.py` |
| C2 pin layer + Pins screen | `app/pin-layer.js`/`.css`, `app/screen-pins.js`/`.css` |
| D hearing | `src/gatekeeper/hooks.py`, `src/gatekeeper/always_on.py` |
| E where to look | `talknext.py`, `talkchat.py`, `talkchatwrites.py`, `app/talk-dock.js`/`.css`, `app/screen-graph.js`, `app/bloom.js` |
| F video | `src/gatekeeper/video/routes.py`, `video/make.py`, `app/screen-video.js`/`.css` |
| G docs + stills | `docs`, `CLAUDE.md`, `README`, `tools/pins-check/` |

The seam owns `kinds/team.toml`, `tests/fixtures/team-before-pins.toml`, the saved example, store, web session and Try story,
`switches.json`, `pins.py`, `pinroutes.py`, `pageserver.py`, `app.js`, `index.html`, `tests/conftest.py`,
`tests/test_pins_seam.py`, `tests/test_pins_routes.py` and this file. Nobody else edits them; if a piece needs a change in one,
it stops and reports.

## The hook note (piece D)

`hooks.py` hears a pin the way it hears a `Message`: a helper whose Agent a pin is `SENT_TO` and has no Heard `OF` it is told at
its next step, with a copy of the picture (the drawn copy when the pin has one) the helper can open, and writes the hearing
with `pins.record_heard`'s steps (a Heard `OF` the pin, the Agent's `HEARD` link). The seam changed `hooks.py` only in the
concatenation that ends `hooks.SLIP_LINES` with `pins.SLIP_LINES`; the slip lines already hold every line a helper needs for
the hearing (`link Heard OF Pin`, `link Agent REPLIED PinReply`, `add PinReply`). A helper writes a reply with
`pins.record_reply(..., agent=<its id>)`; it never writes a Pin, a Picture or a PinState.
