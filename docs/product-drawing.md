# The product drawn

The one contract the product drawn works to. With the switch on, the Product screen is a 50/50 split:
the text on the left, a drawing of the product on the right. The main view (`#/product`) leads with the name, the product
statement (what the product is and who it is for, in two or three short sentences, written by the assistant with no list of parts),
the version line and a link "Product requirements". The link opens the requirements view (`#/product/requirements`): a back link
to Product, the product statement, every IN IT part with what it does and who builds it, the underneath parts, and what was
dropped with each reason and a "Why" link to the change. `#/product/<part id>` is the requirements view with that part selected; a press on a spot of the
drawing goes there, and the drawing stays on the right in both views. `requirements` is never read as a part id. With the switch off,
`#/product/requirements` shows the ordinary Product screen with no part selected. Every IN IT part has one spot on the
drawing: the live top-level parts that are not underneath parts. An underneath part (`productdrawing.is_underneath`: a part
titled "Groundwork", the project's setup, the same rule the screen uses for its "Underneath" section) is listed in that
section, not in "IN IT", and has no spot: it is never tagged, drawn, boxed or placed. Pointing at a spot selects its part; selecting a part lights its spot and opens its pop-up. Parts nested inside a
part sit inside their parent's spot.

Where the drawing comes from, in order:

1. **The assistant's drawing** (the default). When a version is signed, the assistant returns a structured layout, never
   markup: a JSON tree of blocks from a fixed hand-made kit, and the frame it picked. The app draws the tree inside a
   hand-made frame template (a phone, a browser, a desktop window, a terminal or a diagram). The program checks the tree
   (the kit and caps below) and refuses a failing answer whole, as Notes' suggestions are.
2. **A person's picture.** Any teammate can paste or drop a picture (a screenshot of the real product, a whiteboard photo)
   in place of the drawing and box each part on it with the pins box tool. Parts not boxed are "not placed yet".
3. **The plain fallback**, with no drawing and no picture: the parts as labelled boxes in the plan's order, no model call.
   It is worked out on each read, is the same tree on every laptop and is never recorded.

Where the code is: `src/gatekeeper/productdrawing.py` is the shared contract (names, limits, allow-list, slip lines,
`record_drawing`, the checks and the read). The switch `product_drawn` is on as shipped.

## Records and links

In `kinds/team.toml`, only added (`kindsupgrade`); not in `[signed]`. Every value is text.

| Kind | Fields | What it is |
| --- | --- | --- |
| ProductDrawing | at, by, source, frame, hash, ext, regions | the drawing of one signed version. `source` is `drawn` (the assistant's block tree) or `picture` (a teammate's screenshot boxed with the pins box tool); never `plain`. `frame` is one of `FRAMES` (`phone`, `browser`, `desktop`, `terminal`, `diagram`) or `FRAMES_EXTRA` (`android`, `tablet`, `windows`). `hash` is the sha256 hex (64 lowercase hex characters) of the stored file. `ext` is `json` for a drawn tree, `png` or `jpg` for a picture (then `hash` and `ext` name the pins Picture's file). `regions` is JSON text of at most 2000 characters: for a picture the list of `{"part","x","y","w","h"}` (fractions 0 to 1 of the picture; `x + w` and `y + h` at most 1; a part boxed once), for a drawn tree the sorted list of the part ids it tagged. The newest ProductDrawing for a version is in force. |

`at` is set by the gatekeeper (whole seconds; two drawings of one version in the same second are told apart by their order in this copy's change log, then by id). `by` is the person who clicked (at most 100 characters). The id is
`productdrawing-<copy>-<16 hex>` (`productdrawing.drawing_id`).

| Link | From | To | What it means |
| --- | --- | --- | --- |
| DRAWS | ProductDrawing | Version | the signed version the drawing is for |
| DRAWN_ON | ProductDrawing | Picture | the picture a picture drawing is drawn on (picture source only) |

Neither name is in `schema.SYSTEM_LINKS`. A drawing is written like a pin's picture: through the running gatekeeper as the
laptop's one helper identity after a person's click (or the assistant's finished drawing, `by` the person who signed), never
a person's signature, never a passkey prompt (`productdrawing.record_drawing`, which refuses with `ProductDrawingError`, one
plain line, nothing recorded). The slip lines are `productdrawing.SLIP_LINES`, appended to `hooks.SLIP_LINES` after pins'.

The graph never draws these: `ProductDrawing`, `DRAWS` and `DRAWN_ON` are in `pagedata.PIN_KINDS` and `PIN_LINKS`.

## The switch

`"product_drawn": true` is a key of `src/gatekeeper/app/switches.json`. Tests that need it off use the `product_drawn_off`
fixture (`tests/conftest.py`); `RELATE_SWITCHES_ON=product_drawn` is no longer needed. With the switch off the Product screen is as it
was and every route below answers what an unknown address answers (GET 404, POST 405). `screen-product.js` hands its draw to
`App.productDrawn.draw(el, ctx)` with the switch on; that function returns false when it drew nothing, and Product then draws as it always does.
The drawing, the selection, the frame menu and the tags need only this switch. "Use a picture" (and paste and drop) save the file through
pins' routes (`POST /api/pictures`, `/api/pictures/record`), which answer only with `pins` on: with `pins` off (as shipped) the screen shows no
"Use a picture" button and a paste or a drop does nothing (`picturesOn()` in `screen-product-drawn.js`).

## The kit and the frames

A tree is one block: `{"type", "part"?: a part id, "text"?: str, "items"?: [str], "children"?: [block]}` and nothing else
(`BLOCK_KEYS`). `productdrawing.BLOCKS`: chat_thread, keyboard, chip_row, list, card, toolbar, form, map_tile, image, text,
nav_bar, sidebar, prompt_line, and `group` (the container). Caps: `TEXT_MAX = 120` characters (a block's `text` and each of
its `items`), `ITEMS_MAX = 12`, `DEPTH_MAX = 4` levels, `BLOCKS_MAX = 60` blocks, `TREE_BYTES_MAX = 20_000` bytes of compact
JSON. `FRAME_BLOCKS` says which types each frame allows (for example `keyboard` only in phone, android and tablet;
`prompt_line` only in terminal; `sidebar` not in phone). A tree is valid when it holds only kit blocks and keys the frame
allows, keeps the caps, every IN IT part is on exactly one block's `part` and no block names a part outside the
version. There is no markup and no SVG anywhere.

How the check treats parts: `validate_tree(tree, part_ids, frame, underneath=())` takes the version's IN IT parts (its live
**top-level** parts, a part whose parent is the version itself, that are not underneath parts). Each must be on exactly
one block, anywhere in the tree (a card inside a group counts). A block that names an id in `underneath` is refused with its
own line; a block that names any other id is refused, a nested part's id included: **nested parts are never tagged**; they sit as untagged children inside their
parent's block and share its spot. `validate_tree` also refuses a text with a control character (a newline is fine), a
non-text `text` or `items`, a `part` that is not a part id, and a frame that is not one of `ALL_FRAMES`. Text stays text: a
script-looking line is kept as written and the screen draws it as text. The cleaned copy holds only the keys a block had.
`productdrawing.check_structure(tree)` is the same check with no frame and no parts (kit blocks, keys and caps only), used where
a file arrives. `fallback_tree`'s root is a `group` holding the frame's top block (`nav_bar` with the name; `text` in a diagram,
which has no bar; `prompt_line` in a terminal) and then one `card` per IN IT part (a `text` in a terminal) carrying its
`part` and title; an underneath part, and the parts inside it, get no block. Nested parts are untagged `text` children inside their parent's block, kept to `DEPTH_MAX` levels (deeper ones
become siblings at the deepest level); over `BLOCKS_MAX` blocks the nested titles go into the parent's `items` instead; a
product with more than 58 top-level parts has no fallback (`ProductDrawingError`, and the read answers `tree` null).
Titles longer than `TEXT_MAX` are cut with an ellipsis. Parts are in plan order: by title (numbers in their numeric order),
then id.

## The module's functions

`productdrawing.py` holds the contract, the checks, the stored files and the read; `productsketch.py` the assistant's drawing;
`screen-product-drawn.js` and `.css` the screen.

| Function | Does |
| --- | --- |
| `productdrawing.may_record(copy_dir) -> (bool, str)` | whether the kinds and the helper slip allow recording |
| `productdrawing.drawing_id(copy_name) -> str` | a new drawing id |
| `productdrawing.record_drawing(copy, *, version, source, frame, hash, ext, regions, by, picture=None) -> str` | writes a ProductDrawing and its links; returns its id |
| `productdrawing.is_underneath(title) -> bool` | whether a part with this title is an underneath part (`UNDERNEATH_TITLE`) |
| `productdrawing.validate_tree(tree, part_ids: list[str], frame: str, underneath=()) -> dict` | returns the cleaned tree; raises `ProductDrawingError` on any failure; the whole answer is refused, never partly kept |
| `productdrawing.fallback_tree(frame: str, name: str, parts: list[dict]) -> dict` | deterministic labelled boxes, one per IN IT part in plan order (`parts` are `{"id","title","parent"}`), nested parts as children inside their parent, no model call |
| `productdrawing.store_tree(copy, tree) -> str` | keeps a validated tree at `<copy>/drawings/<hash>.json` and returns the hash |
| `productdrawing.read_file(copy, name) -> (bytes, content_type) \| None` | the stored file `<hash>.json`, or None |
| `productdrawing.read(copy, data, person, version_id) -> dict` | the GET answer (below) |
| `productdrawing.record_picture_route(copy, data, person, body) -> dict` | the picture POST: records the drawing as `person`, returns `{"drawing": id}`, raises `WriteError` for a refusal |
| `productdrawing.record_frame_route(copy, data, person, body) -> dict` | the frame POST: records a new ProductDrawing with the same tree (or the fallback tree) under the new frame, returns `{"drawing": id}` |
| `productsketch.maybe_start(copy, data, person, claude_code: bool) -> None` | starts at most one background drawing per version |
| `productsketch.status(copy, version_id) -> dict` | `{"state": "none\|running\|refused\|done"}` |
| `productsketch.pick_frame(statement, parts) -> str` | the frame the assistant picks (its answer also carries it) |

On a new version only the changed, new or dropped parts' subtrees are redrawn; the rest is kept.

## Routes

All in `src/gatekeeper/drawingroutes.py` (`DrawingRoutes`, built by the page server like `PinRoutes`), only with the switch on.

| Route | Does |
| --- | --- |
| `GET /api/product/drawing?version=<id>` | `productdrawing.read(...)`; first calls `productsketch.maybe_start(copy, data, person, claudecode.enabled())`, whatever it raises (a failed start is logged by its error type only; the read still answers). A missing or invalid `version` is 400. |
| `GET /api/drawings/<64 hex>.json` | the file from `productdrawing.read_file`; 404 when not here. Headers: `Content-Type: application/json`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` |
| `POST /api/product/drawing/picture` | body `{"version","picture","regions":[{"part","x","y","w","h"}]}` -> `{"drawing": id}`. The page's own Origin is required (403), a page opened with no `--person` answers 503, a refusal is `{"ok": false, "reason": ...}` with its status |
| `POST /api/product/drawing/frame` | body `{"version","frame"}` -> `{"drawing": id}`: a person switches the template from a short menu; records a new ProductDrawing with the same tree (or the fallback in that frame) under the new frame. Same Origin, person and refusal rules |

The page server also calls `productsketch.maybe_start` every 20 seconds through `pageserver.DrawingWatch` (`Who draws, and when`).

## The read answer

`GET /api/product/drawing?version=<id>` answers:

```
{"version": id,
 "shows": "drawn" | "picture" | "plain",
 "shows_line": text,
 "from_version": id or null,
 "frame": one of the frames,
 "frames": [the frames a person can pick from],
 "tree": the cleaned tree, or the fallback tree, or null for a picture,
 "picture": {"hash", "ext", "url", "width", "height", "at"} or null,
 "regions": [{"part", "x", "y", "w", "h"}],
 "parts": [{"id", "title", "state": "live" | "dropped" | "being-drawn" | "not-placed", "builder": name or null, "parent": id or null}],
 "sketch": {"state": "none" | "running" | "refused" | "done"},
 "can_record": bool,
 "can_record_why": text}
```

- `shows` says what is drawn. Later live values `live-website`, `live-cli`, `live-phone-web`, `live-desktop-web` are a later
  slice, not built here.
- `shows_line` is the line under the frame: "Drawn from the plan" for drawn and plain, "" for a
  picture (`SHOWS_LINE_DRAWN`; stand-in words, picks page). A picture's time is `picture.at`, ISO UTC; the screen builds "Picture from
  HH:MM" from it in the page's own time zone, like the rest of the app.
- `tree` is set for drawn and plain; `picture` and `regions` only for a picture (`regions` is `[]` otherwise). A picture's
  `url` is `/api/pictures/<hash>.<ext>`.
- `from_version` is set when the drawing shown belongs to an earlier version because the asked one has none yet.
- `parts` lists every live part of the asked version in plan order, nested ones included, then (for a plan change) the parts of
  the earlier version that are gone, each `dropped`. `parent` is the id of the part it is nested in, or null for a top-level
  part (the ones with a spot on the drawing). A nested part has the state of the top-level part it sits in; an underneath part (and what is inside it) is always `live`, since it has no spot. `builder` is the
  name of the first helper (in the Product screen's helper order) whose work serves the part or a part nested in it, or null
  ("no one yet": the screen's amber state); a dropped part and a replaced version have none.
- `frames` is `FRAMES`, plus the current frame when it is one of `FRAMES_EXTRA`. A picture's `frame` is `diagram`.
- `from_version` is the nearest earlier version (following `REPLACES`) that has a drawing; the shown tree is checked against
  that version's own IN IT parts, since it was drawn for them. A stored tree that fails its check (the kit, the frame,
  the caps, a part left off or doubled), a damaged file, a picture file not stored here, or a frame outside `ALL_FRAMES` makes
  the answer the plain fallback for the asked version: never a broken drawing.
- An id that is not a version is a 404 `{"ok": false, "reason": ...}`.
- `sketch` is `productsketch.status` for the asked version. `can_record` is `productdrawing.may_record`'s answer and
  `can_record_why` its reason (empty when true).

**Plan-change rule.** If the asked version has no drawing in force but an earlier version does, the earlier one is shown
with `from_version` set: parts in it but not in the asked version are `dropped` (greyed and struck), parts new in the asked
version are `being-drawn` while a redraw runs for it and `not-placed` otherwise. For a picture, live parts with no box are
`not-placed`. With no drawing and no picture for any version, `shows` is `plain` with `fallback_tree`'s tree and every live
part is `live`.

## Files and sync

A drawn tree is stored at `<copy>/drawings/<hash>.json` (named by the sha256 of its bytes) and synced add-only through
`SHARED/drawings/` (`sync.exchange_drawings`, in each round after the pictures, as `exchange_pictures` does). The stored file is the
cleaned tree as compact JSON with sorted keys and no ASCII escaping, so the same tree is the same file and hash on every laptop.
A receiver takes a file in only when it is a plain file (never a link) of at most `TREE_BYTES_MAX` bytes, its bytes hash to its
name, it is UTF-8 JSON and `check_structure` passes (kit blocks, keys, caps; which parts a tree names cannot be known on arrival).
A file that fails is named once, left where it is and never kept. `read` and `GET /api/drawings/<hash>.json` check the same on
every serve, and `read` checks the parts against the version. A
picture is a pins `Picture` (`<copy>/pictures/`, `docs/pins.md`); its `ProductDrawing` links to it with `DRAWN_ON`.

## Who draws, and when

`src/gatekeeper/productsketch.py`. The page server looks every 20 seconds (`pageserver.DrawingWatch`, only with the switch on
and a `--person`, reading through a `PageData` of its own) and on each read of the drawing route calls
`maybe_start(copy, data, person, claude_code)`. It looks at the newest current version signed by `person` (the signer as
recorded, compared without regard to capitals). It starts one background run when that version has no `ProductDrawing`, has no
run state and the assistant has a key or `claude_code` is true; it never uses the relay, and a laptop whose person did not sign
the version does nothing.

A run's state is the file `<copy>/drawings/runs/<version>.json` (`running`, `refused` or `done`; the first `running` is made with an exclusive create, so of two processes asking at once one starts the run; later states are written atomically; with its
reason when refused). A running or finished run is never started again, and a refused one is not tried again. A `running`
older than 10 minutes with no run alive in this process reads `refused`. `status(copy, version_id)` is `{"state":
"none|running|refused|done"}`.

`pick_frame(statement, parts)` is words alone, no model: `phone` for a phone, iPhone, Android or mobile app, `browser` for a
website or web app, `desktop` for a Mac, Windows or desktop app, `terminal` for a command-line tool, else `diagram`. The
statement is read first, the parts' titles and descriptions only when it says nothing.

The request is the `product_drawing` entry of `assistant_contract.json` (the model is named only at the top of that file): the
system prompt explains the kit, its caps and `FRAME_BLOCKS` and asks for a clean, real-looking interface of the product, one
block for each live main part tagged with its id (the underneath parts and what is inside them are left out of the parts it is sent); the user message holds the version's statement, its live parts as JSON and
the suggested frame. The answer's shape is `{"frame", "tree"}`, the frame one of `ALL_FRAMES` and the tree four levels of
blocks with every key present (an empty `part`, `text`, `items` or `children` is left out when read). It goes through the same
`assistant._anthropic_answer` as Notes and Talk (a key, else Claude Code).

When an earlier version it replaced has a drawn `ProductDrawing`, the request also carries that tree and the main parts that
changed, are new or were dropped (compared by title and description, with those of the parts inside); the model is asked to
redraw only those. In code, when the answer's frame is the earlier one's, the block of each main part that did not change is
put back from the earlier tree wherever the new tree carries it.

The tree is checked (`validate_tree`, against the version's IN IT parts and the frame), stored (`store_tree`) and recorded
(`record_drawing`, `source` `drawn`, `ext` `json`, `regions` the sorted part ids the tree tagged, `by` the signer). An answer
that is not exactly `{"frame", "tree"}`, names a frame outside `ALL_FRAMES` or fails any check is refused whole, nothing is
stored or recorded, `sketch.state` reads `refused` and the screen shows the plain fallback.

## The two writes

`record_picture_route` refuses with `WriteError`: 404 for a version that does not exist; 422 for a body that is not exactly
`{version, picture, regions}`, a picture that is not a pins `Picture` or whose file is not stored on this laptop, a region that is not exactly `{part, x, y, w, h}`, a part
that is not an IN IT part of the version (an underneath part has no box), a part boxed twice, a fraction that is not a number from 0 to 1, or a box
that runs past the edge (`x + w` or `y + h` over 1); 409 when the kinds, the helper slip or the gatekeeper do not allow
recording. It records `source` `picture`, `frame` `diagram`, `hash` and `ext` of the Picture's file. Boxing no part at all is allowed
(every part reads `not-placed`).

`record_frame_route` takes `{version, frame}` with `frame` one of `ALL_FRAMES` (422 otherwise). It records a `drawn`
ProductDrawing under the new frame: the version's own drawn tree when it is still sound and fits the new frame, otherwise the
plain fallback tree in that frame (also when the version has no drawing of its own, or only an earlier version's shows). A
version whose own drawing is a picture is refused 422: a picture has no frame.

## Notes for agents (from CLAUDE.md)

- Product's scroll check: `/opt/miniconda3/bin/python tools/product-scroll/check.py [--browser PATH] [--engine webkit]` (headless Chromium; `--engine webkit` runs it in WebKit, which the desktop app's window uses; never port 8770; prints PASS or FAIL for the screen with `product_drawn` off and on, Talk's dock open and hidden: a long parts list is scrolled with the wheel and a redraw whose HTML changed must leave the position; a tool, not a pytest, since the Modal image has no browser).
- The product drawn (`docs/product-drawing.md`, switch `product_drawn`): `src/gatekeeper/productdrawing.py` (the contract: kind and link names, limits, the block kit and frames, `is_underneath` (the Groundwork part is listed in the Product requirements view's "Underneath" section and has no spot: the drawing holds the IN IT parts only), `SLIP_LINES`, `record_drawing`, the read and the checks), `productsketch.py` (the assistant's drawing, started when a version is signed), `drawingroutes.py` (`GET /api/product/drawing`, `GET /api/drawings/<hash>.json`, `POST /api/product/drawing/picture` and `/frame`), and the screen's `screen-product-drawn.js` and `.css` (`App.productDrawn`, called by `screen-product.js`). Tests: `tests/test_product_drawing_seam.py` (the switch, the routes, the contract tables, `record_drawing`; `tests/fixtures/team-before-productdrawing.toml` is the team's kinds file before it), `tests/test_product_drawing_core.py` (the checks, the stored files, the read), `tests/test_product_sketch.py` (the assistant's drawing, the redraw that keeps unchanged parts, one run for each version), `tests/test_product_drawing_example.py` (the saved example's drawing), `tests/test_product_kit.py` and `tests/test_screen_product_drawn.py` (the kit file and the screen's files and wiring, run with the other page tests; they need node to run the JS checks), and `tests/js/product_kit.test.cjs`, `tests/js/product_drawn.test.cjs` (node only: `node --test tests/js/<file>.cjs`; the Mac and any machine with node). `tests/drawing_standin.py` is the stand-in for Anthropic in the drawing tests: a server on 127.0.0.1 answering `POST /v1/messages`; a test points `RELATE_ANTHROPIC_URL` at it and sets a made-up key, so no model is called. Stills: `/opt/miniconda3/bin/python tools/product-drawn/stills.py OUT_DIR [--at 11:09] [--only main,plain,plan-change,frames] [--port N] [--browser PATH]` takes the Product screen from the real page server and the played example (nothing selected, Pins selected, the plain fallback of the first version, a plan change shown before its drawing exists, the browser and diagram frames switched through `POST /api/product/drawing/frame`, on a throwaway copy renamed `jonathan` because the example's helper slip names that copy), calling no model; `/opt/miniconda3/bin/python tools/product-frames/stills.py OUT_DIR [--browser PATH]` serves `tools/product-frames/gallery.html` (the kit's frames, three states each, and the two Clipboard phone states) and takes one still of each frame.

### The product drawn switch
`product_drawn` in `src/gatekeeper/app/switches.json` is `true`; the `product_drawn_off` fixture (`tests/conftest.py`) is for the off case (tests never edit the file). With it off the Product screen draws as it always has and every product drawing address answers what an unknown address answers (GET 404, POST 405). With it on (as shipped), `screen-product.js` hands its draw to `App.productDrawn.draw(el, ctx)`, which returns false when it drew nothing (then Product draws as usual).
