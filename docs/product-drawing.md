# The product drawn

The one contract every piece of the product drawn build works to. With the switch on, the Product screen is a 50/50 split:
the text on the left (name, the product sentence, the parts in the current signed version with what each does and who builds
it, and what was dropped and why), a drawing of the product on the right. Every live top-level part has one spot on the
drawing. Pointing at a spot selects its part; selecting a part lights its spot and opens its pop-up. Parts nested inside a
part sit inside their parent's spot.

Where the drawing comes from, in order:

1. **The assistant's sketch** (the default). When a version is signed, the assistant draws the product as a simple SVG sketch
   in the film's drawn style, from the version's statement and live parts. The program checks it (the allow-list below) and
   refuses a failing answer whole, as Notes' suggestions are.
2. **A person's picture.** Any teammate can paste or drop a picture (a screenshot of the real product, a whiteboard photo)
   in place of the sketch and box each part on it with the pins box tool. Parts not boxed are "not placed yet".
3. **The plain fallback**, with no sketch and no picture: the parts as labelled boxes in the plan's order, no model call.
   It is worked out on each read, is the same text on every laptop and is never recorded.

Where the code is: `src/gatekeeper/productdrawing.py` is the shared contract (names, limits, allow-list, slip lines,
`record_drawing`, and the signatures the pieces fill in). Behind the switch `product_drawn` (off on main).

## Records and links

In `kinds/team.toml`, only added (`kindsupgrade`); not in `[signed]`. Every value is text.

| Kind | Fields | What it is |
| --- | --- | --- |
| ProductDrawing | at, by, source, hash, ext, regions | the drawing of one signed version. `source` is `sketch` or `picture` (never `plain`). `hash` is the sha256 hex (64 lowercase hex characters) of the stored file. `ext` is `svg` for a sketch, `png` or `jpg` for a picture. `regions` is JSON text of at most 2000 characters: for a picture the list of `{"part","x","y","w","h"}` (fractions 0 to 1 of the picture; `x + w` and `y + h` at most 1; a part boxed once), for a sketch the sorted list of the part ids it tagged. The newest ProductDrawing for a version is in force. |

`at` is set by the gatekeeper. `by` is the person who clicked (at most 100 characters). The id is
`productdrawing-<copy>-<16 hex>` (`productdrawing.drawing_id`).

| Link | From | To | What it means |
| --- | --- | --- | --- |
| DRAWS | ProductDrawing | Version | the signed version the drawing is for |
| DRAWN_ON | ProductDrawing | Picture | the picture a picture drawing is drawn on (picture source only) |

Neither name is in `schema.SYSTEM_LINKS`. A drawing is written like a pin's picture: through the running gatekeeper as the
laptop's one helper identity after a person's click (or the assistant's finished sketch, `by` the person who signed), never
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

## The module's functions and who builds each

Pieces: **seam** (this build), **core** (`productdrawing.py`, checks, files, the read), **sketch** (`productsketch.py`),
**screen** (`screen-product-drawn.js` and `.css`). A function not built raises `NotImplementedError`, which the page server
answers 501 `{"error": "not built yet"}`.

| Function | Does | Piece |
| --- | --- | --- |
| `productdrawing.may_record(copy_dir) -> (bool, str)` | whether the kinds and the helper slip allow recording | seam, built |
| `productdrawing.drawing_id(copy_name) -> str` | a new drawing id | seam, built |
| `productdrawing.record_drawing(copy, *, version, source, hash, ext, regions, by, picture=None) -> str` | writes a ProductDrawing and its links; returns its id | seam, built |
| `productdrawing.validate_svg(text: str, part_ids: list[str]) -> str` | returns the cleaned SVG text; raises `ProductDrawingError` on any failure; the whole answer is refused, never partly kept | core |
| `productdrawing.fallback_svg(name: str, parts: list[dict]) -> str` | deterministic labelled boxes in plan order, nested parts inside their parent, each top-level part one `data-part` region (`parts` are `{"id","title","parent"}`) | core |
| `productdrawing.store_svg(copy, text) -> str` | keeps a validated sketch at `<copy>/drawings/<hash>.svg` and returns the hash | core |
| `productdrawing.read_file(copy, name) -> (bytes, content_type) \| None` | the stored file `<hash>.svg`, or None | core |
| `productdrawing.read(copy, data, person, version_id) -> dict` | the GET answer (below) | core |
| `productdrawing.record_picture_route(copy, data, person, body) -> dict` | the POST answer: records the drawing as `person`, returns `{"drawing": id}`, raises `WriteError` for a refusal | core |
| `productsketch.maybe_start(copy, data, person, claude_code: bool) -> None` | starts at most one background sketch per version | sketch |
| `productsketch.status(copy, version_id) -> dict` | `{"state": "none\|running\|refused\|done"}` | sketch |

## Routes

All in `src/gatekeeper/drawingroutes.py` (`DrawingRoutes`, built by the page server like `PinRoutes`), only with the switch on.

| Route | Does |
| --- | --- |
| `GET /api/product/drawing?version=<id>` | `productdrawing.read(...)`; first calls `productsketch.maybe_start(copy, data, person, claudecode.enabled())`, swallowing NotImplementedError. A missing or invalid `version` is 400. |
| `GET /api/drawings/<64 hex>.svg` | the file from `productdrawing.read_file`; 404 when not here. Headers: `Content-Type: image/svg+xml`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; sandbox` |
| `POST /api/product/drawing/picture` | body `{"version","picture","regions":[{"part","x","y","w","h"}]}` -> `{"drawing": id}`. The page's own Origin is required (403), a page opened with no `--person` answers 503, a refusal is `{"ok": false, "reason": ...}` with its status |

The page server also calls `productsketch.maybe_start` whenever it notices a new signed version (piece "sketch" wires that).

## The read answer

`GET /api/product/drawing?version=<id>` answers:

```
{"version": id,
 "source": "sketch" | "picture" | "plain",
 "from_version": id or null,
 "svg": cleaned svg text or null,
 "picture": {"hash", "ext", "url", "width", "height"} or null,
 "regions": [{"part", "x", "y", "w", "h"}],
 "parts": [{"id", "title", "state": "live" | "dropped" | "being-drawn" | "not-placed"}],
 "sketch": {"state": "none" | "running" | "refused" | "done"},
 "can_record": bool,
 "can_record_why": text}
```

- `svg` is set for a sketch and for plain (the fallback); `picture` and `regions` only for a picture (`regions` is `[]`
  otherwise). A picture's `url` is `/api/pictures/<hash>.<ext>`.
- `from_version` is set when the drawing shown belongs to an earlier version because the asked one has none yet.
- `sketch` is `productsketch.status` for the asked version. `can_record` is `productdrawing.may_record`'s answer and
  `can_record_why` its reason (empty when true).

**Plan-change rule.** If the asked version has no drawing in force but an earlier version does, the earlier one is shown
with `from_version` set: parts in it but not in the asked version are `dropped` (greyed and struck), parts new in the asked
version are `being-drawn` while a sketch is running for it and `not-placed` otherwise. For a picture, live parts with no
box are `not-placed`. With no sketch and no picture for any version, `source` is `plain` with `fallback_svg`'s text and
every live part is `live`.

## The SVG allow-list

`productdrawing.SVG_ELEMENTS`: svg, g, rect, circle, ellipse, line, polyline, polygon, path, text, tspan, title.
`productdrawing.SVG_ATTRIBUTES`: the frame (`xmlns`, `viewBox`, `width`, `height`, `preserveAspectRatio`, `id`, `class`,
`transform`), geometry, paint, text, and `data-part`. Never: script, style, foreignObject, image, use, a, any `on*`
attribute, `href` or `xlink:href`, any value holding `url(`. At most `MAX_SVG_BYTES` (200,000). Every live top-level part
has exactly one `data-part` region; no region names a part that is not in the version. Anything else refuses the whole
answer.

## Files and sync

A sketch is stored at `<copy>/drawings/<hash>.svg` (named by the sha256 of its bytes) and synced add-only through
`SHARED/drawings/`; every receiver re-checks the hash and `validate_svg` on arrival and never keeps a file that fails. A
picture is a pins `Picture` (`<copy>/pictures/`, `docs/pins.md`); its `ProductDrawing` links to it with `DRAWN_ON`.

## Who draws the sketch, and when

When a version is signed, only the laptop of the person who signed it starts one background sketch for that version, and
only when the assistant has a key or Claude Code (the same path as Notes and Talk), never the relay. The answer is checked
(`validate_svg`), stored (`store_svg`) and recorded (`record_drawing`, `by` the person who signed). A refused answer is not
kept; `sketch.state` reads `refused` and the screen shows the plain fallback.
