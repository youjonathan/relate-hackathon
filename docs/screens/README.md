# Screenshots

Pictures of the app's screens, 1440 x 900, time zone UTC. `helpers.png` and `change.png` were retaken on 2026-12-03 at commit 2939cdf (plus the stills tool's `--helper` option) to show the helpers' `Said back` lines. The others were taken on 2026-12-02 from commit ada7392: a run at 2939cdf gives the same `product.png`, `graph.png` and `new-change.png` pixel for pixel, and a `notes.png` that differs only in a strip 9 pixels wide at the right edge; the `*-standin.png` pictures were not retaken. They show the saved example (`demo/sessions/example/`) 48 seconds after Jonathan signed version 2, with matthew-codex-1 not yet heard. Nothing is drawn by hand: they are the app's own screens served by the page server.

| File | Screen | Command |
| --- | --- | --- |
| `product.png` | Product | `/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR` |
| `change.png` | the change (version 2); in its agents list, under emma-claude and emma-claude-2, each helper's `Said back` line | same run |
| `helpers.png` | Agents, matthew-codex-1 selected: `Said back` lines under emma-claude and emma-claude-2 (the second is cut with "…" at the table's edge), nothing under the other three helpers; the side panel is open on the right with its close X | same run (`--helper NAME` selects another helper) |
| `graph.png` | Graph | same run |
| `notes.png` | Notes (the assistant is not connected) | same run |
| `notes-added.png` | Notes with the lines of the example's own newest Notes edit (11:03) as added lines, Talk hidden | same run (taken on the played example at the research clock) |
| `new-change.png` | New change, step 1 (`new.png` in the tool's output) | same run |
| `talk-paste-standin.png` | Talk with a team chat pasted, sent and answered | `/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR --assistant` |
| `new-suggested-standin.png` | New change from a change Talk drafted, one row accepted | same `--assistant` run |
| `pins-screen.png` | Design: two open pins on the Clipboard screenshot, one with a helper's reply | `/opt/miniconda3/bin/python tools/pins-check/stills.py OUT_DIR` |
| `pins-drop.png` | a pin dropped on the Paste button, the card open with "move this above the keyboard row" typed | same run |
| `pins-picture.png` | the big pinned picture with its two marks (a point and a box) | same run |
| `pins-drawn-copy.png` | the drawn copy a helper opens: the picture with every pin's mark numbered | same run |
| `pins-reply.png` | one pin's row with the helper's reply thread | same run |
| `pins-graph.png` | Graph, Keyboard row with its count of open pins | same run |
| `pins-talk.png` | Talk, the Team line for each pin | same run |

The Demo section of the Event screen (`#/demo`, "Can we demo right now?") and New change's "This cut breaks" review are taken by the same tool (`demo.png`, `newchange-breaks.png`, `tools/screen-stills/README.md`); no picture of them is committed here yet.

The `pins-*.png` pictures are taken with the switches `pins` and `talk` on, on the saved example with a small Clipboard screenshot drawn for the run (`tools/pins-check/README.md`); the page server allows one person, so both pins are Jonathan's.

Both runs ended with "Page console errors: none." (`tools/screen-stills/README.md`).

The two `Said back` lines in `helpers.png` and `change.png` are written by `demo/sessions/make_example.py`, not by a real helper. The `*-standin.png` pictures come from a stand-in for Anthropic (a small local server that returns fixed answers), not from a real model call. The suggestion's words are the stand-in's, not a model's.

## The pictures

The example's times are recorded in UTC (Jonathan signs at 11:02 UTC). The app shows each time in the browser's own time zone, so a judge in California sees 03:02, not 11:02; the pictures were taken with the time zone set to UTC.

Taken by `tools/screen-stills/stills.py` on the saved example, 48 seconds after Jonathan signed version 2, with matthew-codex-1 not yet heard (how each was made: the table above). The first six are made with no model; the last two come from a stand-in for Anthropic and were taken before the one real model call (2026-12-05).

![Product: what the team is building, as signed](product.png)

Product.

![The page for one change](change.png)

The page for one change; under emma-claude and emma-claude-2 in its agents list, each helper's `Said back` line.

![Agents: each helper, whether it heard, and when](helpers.png)

Agents, with matthew-codex-1 selected: Emma's two Claude Code helpers show their own `Said back` lines (written by the example's script); the helpers with no line show nothing.

![Graph: the change and a line of light to each helper that has heard](graph.png)

The Graph.

![Notes](notes.png)

Notes.

![Notes with the assistant's added lines](notes-added.png)

Notes with the lines the assistant wrote, each with a plus and a tint until seen; the times are the example's own. Taken on the played example, not from a stand-in.

![New change](new-change.png)

New change.

![Talk with a pasted team chat answered](talk-paste-standin.png)

Talk with a team chat pasted, sent and answered. From a stand-in for Anthropic.

![New change filled in from a suggestion](new-suggested-standin.png)

New change from a change Talk drafted, one row accepted. From a stand-in for Anthropic.

![Design: two open pins and a helper's reply](pins-screen.png)

The Design screen.

![A pin dropped on the Paste button](pins-drop.png)

A pin dropped on the Paste button, the card open.

![The pinned picture](pins-picture.png)

The big picture with a point and a box.

![The drawn copy](pins-drawn-copy.png)

The drawn copy a helper opens.

![A pin with a helper's reply](pins-reply.png)

One pin's row after the helper heard it and replied.

![Graph with the count of open pins](pins-graph.png)

The Graph, Keyboard row with "2 pins".

![Talk with a line for each pin](pins-talk.png)

Talk, Team.
