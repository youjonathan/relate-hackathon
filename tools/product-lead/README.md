# Product layout stills

Four stills of Product (`#/product`) at each moment of the saved example (`demo/sessions/example/`), for the Product layout switch `product_lead`: the switch on and off, each with Talk's docked chat open and hidden. `talk` is on in all four. Both switches are set only through `RELATE_SWITCHES_ON` (`talk,product_lead` or `talk`); `switches.json` is never changed.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/product-lead/stills.py OUT_DIR [--at 11:04,11:09] [--port N] [--browser PATH] [--strict]
```

`OUT_DIR` is made if missing. `--at` is a comma-separated list of UTC clock times on the example's day (default `11:04,11:09`); the times are arguments so the tool can be run again on the example team once it is remade. `--port` is the page servers' port (a free one by default; 8770 is refused). `--browser` is a Chromium headless shell to launch instead of the one in Playwright's cache. `--strict` fails when, with `product_lead` on, the screen never draws the demo (without it the tool waits 10 seconds for it, takes the still anyway and writes `"demo_read": false`, which is what a build without the layout gives). `demo_read` is true only when Product's own layout (`.pl-ov`) drew its demo rows or its "No demo steps yet" line; the sky asks for `/api/demo` itself, so the requests are not what it checks. With the switch off the tool waits for the built Product's own content (`.pr-ov`) and `demo_read` is false.

It needs `/opt/miniconda3/bin/python` with Playwright, and the repo's `.venv` and `src/`.

## What it makes
For each time, in `OUT_DIR`: `on-open-1104.png`, `on-hidden-1104.png`, `off-open-1104.png`, `off-hidden-1104.png` (the time is the `--at` value without the colon), 1440 x 900, and one `stills.json` for the run: each still's name, time, the newest record the played copy held, switches, commit, whether the chat was open or hidden, whether the demo was read, and the page's console and page errors (a still with errors makes the run exit 1).

## How
Each time gets its own play of the example into a temporary folder (`--pace "instant until HH:MM:00, 0.0001x"`), served by the page server with `--person jonathan`. Its clock is fixed at 2026-12-11 18:00 UTC, 8 hours before the example event's deadline (as in `tools/screen-stills`), so the hours left are the same on every run. Every program starts with `TZ=UTC` and the browser's time zone is UTC. The chat is hidden the way Talk keeps its own choice: `localStorage` `td-open` is `0` (set before the page loads); the tool checks that `body.td-open` (open) or the "Talk" opener (hidden) is really there. Before each still it waits for the event read (and, with the switch on, the demo read), the fonts, the dock and 0.6 seconds of an unchanged page. Everything it starts is stopped by the process id it noted, also on Ctrl-C, and its temporary folders are removed.

## Time
About 30 seconds for the default two times (eight stills; measured 26 seconds).
