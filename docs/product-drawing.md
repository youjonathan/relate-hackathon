# The product drawn

The one contract every piece of the product drawn build works to. With the switch on, the Product screen is a 50/50 split:
the text on the left (name, the product sentence, the parts in the current signed version with what each does and who builds
it, and what was dropped and why), a drawing of the product on the right. Every live top-level part has one spot on the
drawing. Pointing at a spot selects its part; selecting a part lights its spot and opens its pop-up. Parts nested inside a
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
`record_drawing`, and the signatures the pieces fill in). Behind the switch `product_drawn` (off on main).

## Records and links

In `kinds/team.toml`, only added (`kindsupgrade`); not in `[signed]`. Every value is text.

| Kind | Fields | What it is |
| --- | --- | --- |
| ProductDrawing | at, by, source, frame, hash, ext, regions | the drawing of one signed version. `source` is `drawn` (the assistant's block tree) or `picture` (a teammate's screenshot boxed with the pins box tool); never `plain`. `frame` is one of `FRAMES` (`phone`, `browser`, `desktop`, `terminal`, `diagram`) or `FRAMES_EXTRA` (`android`, `tablet`, `windows`). `hash` is the sha256 hex (64 lowercase hex characters) of the stored file. `ext` is `json` for a drawn tree, `png` or `jpg` for a picture (then `hash` and `ext` name the pins Picture's file). `regions` is JSON text of at most 2000 characters: for a picture the list of `{"part","x","y","w","h"}` (fractions 0 to 1 of the picture; `x + w` and `y + h` at most 1; a part boxed once), for a drawn tree the sorted list of the part ids it tagged. The newest ProductDrawing for a version is in force. |

`at` is set by the gatekeeper. `by` is the person who clicked (at most 100 characters). The id is
`productdrawing-<copy>-<16 hex>` (`productdrawing.drawing_id`).

| Link | From | To | What it means |
| --- | --- | --- | --- |
| DRAWS | ProductDrawing | Version | the signed version the drawing is for |
| DRAWN_ON | ProductDrawing | Picture | the picture a picture drawing is drawn on (picture source only) |

Neither name is in `schema.SYSTEM_LINKS`. A drawing is written like a pin's picture: through the running gatekeeper as the
laptop's one helper identity after a person's click (or the assistant's finished drawing, `by` the person who signed), never
a person's signature, never a passkey prompt (`productdrawing.record_drawing`, which refuses with `ProductDrawingError`, one
plain line, nothing recorded). The slip lines are `productdrawing.SLIP_LINES`, appended to `hooks.SLIP_LINES` after pins'.

The graph is not told to leave these out yet: `pagedata.py` and `web/answers/pagedata.js` (as for `PIN_KINDS`) are the
screen or core piece's to change if a ProductDrawing dot should not show on the Graph.

## The switch

`"product_drawn": false` is a key of `src/gatekeeper/app/switches.json`. Tests set it with
`RELATE_SWITCHES_ON=product_drawn`, never by editing the file; the `product_drawn_off` fixture (`tests/conftest.py`) is for
the off case. With the switch off the Product screen is as it was and every route below answers what an unknown address
answers (GET 404, POST 405). `screen-product.js` hands its draw to `App.productDrawn.draw(el, ctx)` only with the switch on;
that function returns false when it drew nothing, and Product then draws as it always does.

## The kit and the frames

A tree is one block: `{"type", "part"?: a part id, "text"?: str, "items"?: [str], "children"?: [block]}` and nothing else
(`BLOCK_KEYS`). `productdrawing.BLOCKS`: chat_thread, keyboard, chip_row, list, card, toolbar, form, map_tile, image, text,
nav_bar, sidebar, prompt_line, and `group` (the container). Caps: `TEXT_MAX = 120` characters (a block's `text` and each of
its `items`), `ITEMS_MAX = 12`, `DEPTH_MAX = 4` levels, `BLOCKS_MAX = 60` blocks, `TREE_BYTES_MAX = 20_000` bytes of compact
JSON. `FRAME_BLOCKS` says which types each frame allows (for example `keyboard` only in phone, android and tablet;
`prompt_line` only in terminal; `sidebar` not in phone). A tree is valid when it holds only kit blocks and keys the frame
allows, keeps the caps, every live top-level part is on exactly one block's `part` and no block names a part outside the
version. There is no markup and no SVG anywhere.

## The module's functions and who builds each

Pieces: **seam** (this build), **core** (`productdrawing.py`, checks, files, the read), **sketch** (`productsketch.py`),
**screen** (`screen-product-drawn.js` and `.css`). A function not built raises `NotImplementedError`, which the page server
answers 501 `{"error": "not built yet"}`.

| Function | Does | Piece |
| --- | --- | --- |
| `productdrawing.may_record(copy_dir) -> (bool, str)` | whether the kinds and the helper slip allow recording | seam, built |
| `productdrawing.drawing_id(copy_name) -> str` | a new drawing id | seam, built |
| `productdrawing.record_drawing(copy, *, version, source, frame, hash, ext, regions, by, picture=None) -> str` | writes a ProductDrawing and its links; returns its id | seam, built |
| `productdrawing.validate_tree(tree, part_ids: list[str], frame: str) -> dict` | returns the cleaned tree; raises `ProductDrawingError` on any failure; the whole answer is refused, never partly kept | core |
| `productdrawing.fallback_tree(frame: str, name: str, parts: list[dict]) -> dict` | deterministic labelled boxes, one per top-level part in plan order (`parts` are `{"id","title","parent"}`), nested parts as children inside their parent, no model call | core |
| `productdrawing.store_tree(copy, tree) -> str` | keeps a validated tree at `<copy>/drawings/<hash>.json` and returns the hash | core |
| `productdrawing.read_file(copy, name) -> (bytes, content_type) \| None` | the stored file `<hash>.json`, or None | core |
| `productdrawing.read(copy, data, person, version_id) -> dict` | the GET answer (below) | core |
| `productdrawing.record_picture_route(copy, data, person, body) -> dict` | the picture POST: records the drawing as `person`, returns `{"drawing": id}`, raises `WriteError` for a refusal | core |
| `productdrawing.record_frame_route(copy, data, person, body) -> dict` | the frame POST: records a new ProductDrawing with the same tree (or the fallback tree) under the new frame, returns `{"drawing": id}` | core |
| `productsketch.maybe_start(copy, data, person, claude_code: bool) -> None` | starts at most one background drawing per version | sketch |
| `productsketch.status(copy, version_id) -> dict` | `{"state": "none\|running\|refused\|done"}` | sketch |
| `productsketch.pick_frame(statement, parts) -> str` | the frame the assistant picks (its answer also carries it) | sketch |

On a new version only the changed, new or dropped parts' subtrees are redrawn (piece "sketch"'s job); the rest is kept.

## Routes

All in `src/gatekeeper/drawingroutes.py` (`DrawingRoutes`, built by the page server like `PinRoutes`), only with the switch on.

| Route | Does |
| --- | --- |
| `GET /api/product/drawing?version=<id>` | `productdrawing.read(...)`; first calls `productsketch.maybe_start(copy, data, person, claudecode.enabled())`, swallowing NotImplementedError. A missing or invalid `version` is 400. |
| `GET /api/drawings/<64 hex>.json` | the file from `productdrawing.read_file`; 404 when not here. Headers: `Content-Type: application/json`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` |
| `POST /api/product/drawing/picture` | body `{"version","picture","regions":[{"part","x","y","w","h"}]}` -> `{"drawing": id}`. The page's own Origin is required (403), a page opened with no `--person` answers 503, a refusal is `{"ok": false, "reason": ...}` with its status |
| `POST /api/product/drawing/frame` | body `{"version","frame"}` -> `{"drawing": id}`: a person switches the template from a short menu; records a new ProductDrawing with the same tree (or the fallback in that frame) under the new frame. Same Origin, person and refusal rules |

The page server also calls `productsketch.maybe_start` whenever it notices a new signed version (piece "sketch" wires that).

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
 "picture": {"hash", "ext", "url", "width", "height"} or null,
 "regions": [{"part", "x", "y", "w", "h"}],
 "parts": [{"id", "title", "state": "live" | "dropped" | "being-drawn" | "not-placed"}],
 "sketch": {"state": "none" | "running" | "refused" | "done"},
 "can_record": bool,
 "can_record_why": text}
```

- `shows` says what is drawn. Later live values `live-website`, `live-cli`, `live-phone-web`, `live-desktop-web` are a later
  slice, not built here.
- `shows_line` is the line under the frame: "Drawn from the plan" for drawn and plain, "Picture from <HH:MM>" for a
  picture (`SHOWS_LINE_DRAWN`, `SHOWS_LINE_PICTURE`; stand-in words, picks page).
- `tree` is set for drawn and plain; `picture` and `regions` only for a picture (`regions` is `[]` otherwise). A picture's
  `url` is `/api/pictures/<hash>.<ext>`.
- `from_version` is set when the drawing shown belongs to an earlier version because the asked one has none yet.
- `sketch` is `productsketch.status` for the asked version. `can_record` is `productdrawing.may_record`'s answer and
  `can_record_why` its reason (empty when true).

**Plan-change rule.** If the asked version has no drawing in force but an earlier version does, the earlier one is shown
with `from_version` set: parts in it but not in the asked version are `dropped` (greyed and struck), parts new in the asked
version are `being-drawn` while a redraw runs for it and `not-placed` otherwise. For a picture, live parts with no box are
`not-placed`. With no drawing and no picture for any version, `shows` is `plain` with `fallback_tree`'s tree and every live
part is `live`.

## Files and sync

A drawn tree is stored at `<copy>/drawings/<hash>.json` (named by the sha256 of its bytes) and synced add-only through
`SHARED/drawings/`; every receiver re-checks the hash and `validate_tree` on arrival and never keeps a file that fails. A
picture is a pins `Picture` (`<copy>/pictures/`, `docs/pins.md`); its `ProductDrawing` links to it with `DRAWN_ON`.

## Who draws, and when

`src/gatekeeper/productsketch.py`. The page server looks every 20 seconds (`pageserver.DrawingWatch`, only with the switch on
and a `--person`, reading through a `PageData` of its own) and on each read of the drawing route calls
`maybe_start(copy, data, person, claude_code)`. It looks at the newest current version signed by `person` (the signer as
recorded, compared without regard to capitals). It starts one background run when that version has no `ProductDrawing`, has no
run state and the assistant has a key or `claude_code` is true; it never uses the relay, and a laptop whose person did not sign
the version does nothing.

A run's state is the file `<copy>/drawings/runs/<version>.json` (`running`, `refused` or `done`, written atomically; with its
reason when refused). A running or finished run is never started again, and a refused one is not tried again. A `running`
older than 10 minutes with no run alive in this process reads `refused`. `status(copy, version_id)` is `{"state":
"none|running|refused|done"}`.

`pick_frame(statement, parts)` is words alone, no model: `phone` for a phone, iPhone, Android or mobile app, `browser` for a
website or web app, `desktop` for a Mac, Windows or desktop app, `terminal` for a command-line tool, else `diagram`. The
statement is read first, the parts' titles and descriptions only when it says nothing.

The request is the `product_drawing` entry of `assistant_contract.json` (the model is named only at the top of that file): the
system prompt explains the kit, its caps and `FRAME_BLOCKS` and asks for a clean, real-looking interface of the product, one
block for each live main part tagged with its id; the user message holds the version's statement, its live parts as JSON and
the suggested frame. The answer's shape is `{"frame", "tree"}`, the frame one of `ALL_FRAMES` and the tree four levels of
blocks with every key present (an empty `part`, `text`, `items` or `children` is left out when read). It goes through the same
`assistant._anthropic_answer` as Notes and Talk (a key, else Claude Code).

When an earlier version it replaced has a drawn `ProductDrawing`, the request also carries that tree and the main parts that
changed, are new or were dropped (compared by title and description, with those of the parts inside); the model is asked to
redraw only those. In code, when the answer's frame is the earlier one's, the block of each main part that did not change is
put back from the earlier tree wherever the new tree carries it.

The tree is checked (`validate_tree`, against the version's live main parts and the frame), stored (`store_tree`) and recorded
(`record_drawing`, `source` `drawn`, `ext` `json`, `regions` the sorted part ids the tree tagged, `by` the signer). An answer
that is not exactly `{"frame", "tree"}`, names a frame outside `ALL_FRAMES` or fails any check is refused whole, nothing is
stored or recorded, `sketch.state` reads `refused` and the screen shows the plain fallback.
