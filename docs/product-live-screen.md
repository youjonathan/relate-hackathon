# The live frame on the Product screen

What a person sees when the team's real running product sits inside the drawn frame on the right half of the Product
screen (`docs/product-drawing.md`). Behind the switch `product_live` (off on main), which needs `product_drawn` on too.
With either off, `product-live.js` does nothing, the screen asks for no `/api/product/live` address and the right half is
exactly what the product drawn draws. The words and addresses are the contract's (`GET /api/product/live`, the
`POST .../run`, `stop`, `touch`, `measure` and the terminal socket); this page is the screen's side.

Files: `src/gatekeeper/app/product-live.js` and `product-live.css` (the live frame), the seam in
`screen-product-drawn.js` (it calls `App.productLive.sync`, `wants`, `holds`, `mount`, `foot` and `key`), the terminal
library in `vendor/xterm/` (xterm.js 6.0.0, `window.Terminal`; it has no fit add-on, so the screen sizes the terminal itself).

## What is read

While the screen is open the screen asks `GET /api/product/live?version=<id>` for the version shown: every 3 seconds while
something starts or runs (or a terminal is open), every 15 seconds otherwise. A draw of the screen (once a second) says the
screen is still shown; with no draw for 6 seconds the reading stops and the product is told to stop.

## What a person sees

| The answer | The right half | The line under the frame | Buttons |
| --- | --- | --- | --- |
| A web product running (website, phone app's web build, desktop app's page) | the kit's frame with an empty screen and, in it, the live page | the answer's `shows_line` ("Live: website", ...; the native-bridge line when the code references a native bridge) | Show the drawing, Show parts, Stop |
| A web product that needs a click, not running, no picture | the drawing, as slice 1 | "Drawn from the plan" | Run |
| The same, with a last picture | the picture in the frame's screen, boxes over it | "Picture from HH:MM, the product isn't running" | Run |
| A static build (`needs_click` false) | the drawing until `running` and `url` arrive; the screen posts `run` once when it opens | as above | Run only if it stops later |
| A command-line tool, before Run, with a capture | the terminal frame; the last capture in a read-only terminal | "Picture from HH:MM, the product isn't running" (from `capture.at`) | Run |
| A command-line tool, before Run, no capture | the drawing | "Drawn from the plan" | Run |
| A command-line tool, a terminal open | the terminal frame with the live terminal | "Live: command-line tool" | Show the drawing, Stop |
| `found.missing` or `error` | the drawing or the last picture | the usual words, then the reason in a dimmer tone, after a middle dot | no Run for `missing` |
| Nothing found (`found` null) | the drawing, as slice 1 | as slice 1 | as slice 1 |

A teammate's own picture (slice 1's "Use a picture") keeps its place while the product is not running; a running product
shows live over it. While a live page shows, the frame menu and "Use a picture" are not offered (the frame is the product's
kind); in the picture and drawing views they are as in slice 1.

### The live page

The frame is drawn by the kit with no tree. Inside its screen element is a layer of the page's own CSS size (the answer's
`size`), scaled with a CSS transform to fill the screen and centred, so a page of another shape is letterboxed. In the layer:

`<iframe src=<url> sandbox="allow-scripts allow-forms allow-same-origin" referrerpolicy="no-referrer">`

No top navigation, no popups, nothing injected into it. It is at `127.0.0.1:<port>` while the app is at
`localhost:<page port>`: another origin, so no cookies or storage are shared. In a phone frame the page covers the whole
screen element, status bar included.

### The terminal

The terminal frame holds an xterm `Terminal` set in the kit's terminal text (14.5 px on 23 px lines, the kit's mono font and
the frame's colours; the dim colour for error lines). Its columns and rows come from the screen element's size and a
measured character cell, sent as `{"t":"size"}` when the socket opens and when the frame is resized. Nothing starts without a
click: "Run" opens `new WebSocket('ws://' + location.host + '/api/product/live/term', ['an-live', 'an-token.' + token])`.

- `ready`: the prompt `$ <name> ` is written. At the prompt the line is edited here: printable keys, Backspace; arrows are
  ignored; Ctrl-C clears the line and writes a new prompt. Enter sends `{"t":"run","line"}` (an empty line too: a tool run by
  `make run` takes no words).
- While a program runs every key goes raw as `{"t":"in","d"}`, Ctrl-C included.
- `out` is written as it is (colour codes kept). `exit` writes the prompt again (on a new line if needed).
- `error` is written in the dim colour; if a line had been sent, the prompt returns. `bye` closes the socket and Run returns.
- "Stop" ends the running program (`{"t":"stop"}`); at the prompt it ends the terminal. "Show the drawing" hides the terminal
  without closing it; "Show it live" brings it back.

### The part overlay

Over a live web page and over a picture the answer's `regions` (fractions of `size`) are drawn with slice 1's boxes
(`pd-box`: amber when no one builds the part, accent when selected). The overlay is placed over the page as it is on
screen (not scaled with the frame), so its tags read at their normal size, and it lets a click outside a box through to the
page. A box with `by: "assistant"` always carries "placed by the assistant" in its tag. The parts in `not_placed` are listed
beside the frame as slice 1 lists "Not placed yet"; a press on one selects it.

The overlay hides as soon as the person clicks into the live page: the browser then moves focus to the iframe, the window
gets `blur`, and the screen hides the overlay when `document.activeElement` is that iframe (this works in Chromium; a click on
a box does not blur the window). While it is hidden, selecting a part in the left list still shows that part's box alone.
"Show parts" posts `measure` for the version and shows the overlay again once the answer's `measure` is `done` with a newer
stamp (`measure_at`, else `picture.at`) or after it was seen `measuring`; `failed` says so in the line.

## Heartbeat and leaving

While a live web product is shown (running, not a terminal) the screen posts `/api/product/live/touch` every 60 seconds.
On leaving the screen (a hash change away from `#/product`, or `pagehide`, or no draw for 6 seconds) the terminal socket is
closed and `/api/product/live/stop` is posted with `fetch(..., {keepalive: true})`. Selecting a part (`#/product/<id>`)
does not leave. A tool or product is never started without a click, apart from the static build above.

## How it is tested

`tests/js/product_live.test.cjs` runs the screen and the live frame in node with the real kit, a made-up DOM, a made-up
`Terminal`, `WebSocket` and `fetch`: the iframe's attributes and scaling, the terminal's prompt, line editing and raw keys,
each state's line and buttons, the overlay and its hiding, the toggle, the heartbeat and polling times, leaving, the switch
off, and hostile texts. `tests/test_screen_product_live.py` runs that file and checks the switch-off and switch-on reads
through the app harness. Both run on Modal with `tests/test_screen_product_drawn.py`:

`node --test tests/js/product_live.test.cjs` (plain node, one run at a time)
