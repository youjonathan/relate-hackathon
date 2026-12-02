# Screenshots

Pictures of the app's screens, 1440 x 900, time zone UTC, taken on 2026-12-02 from commit ada7392 (the stills tool is unchanged since). They show the saved example (`demo/sessions/example/`) 48 seconds after Maya signed version 2, with theo-codex-1 not yet heard. Nothing is drawn by hand: they are the app's own screens served by the page server.

| File | Screen | Command |
| --- | --- | --- |
| `product.png` | Product | `/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR` |
| `change.png` | the change (version 2) | same run |
| `helpers.png` | AI helpers, theo-codex-1 selected | same run |
| `graph.png` | Graph | same run |
| `notes.png` | Notes (the assistant is not connected) | same run |
| `new-change.png` | New change, step 1 (`new.png` in the tool's output) | same run |
| `notes-assistant-standin.png` | Notes with the team's chat in the paste box, before Send | `/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR --assistant` |
| `new-suggested-standin.png` | New change from a suggestion, one row accepted | same `--assistant` run |

Both runs ended with "Page console errors: none." (`tools/screen-stills/README.md`).

The two `*-standin.png` pictures come from a stand-in for Anthropic (a small local server that returns one fixed suggestion), not from a real model call. The suggestion's words are the stand-in's, not a model's.
