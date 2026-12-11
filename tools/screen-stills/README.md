# Screen stills

One still picture of each of the app's screens on the saved example (`demo/sessions/example/`), at the moment the design draws: 48 seconds after Jonathan signed version 2, with matthew-codex-1 not yet heard. Nothing is drawn by hand: the pictures are the app's own screens served by the page server. Research, `decided` and `talk` are switched on in `src/gatekeeper/app/switches.json`, so every picture shows them, and `--switch decided` (below) takes the feed's own picture. `switches.json` is never changed by a run.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT_DIR [--port N] [--browser PATH] [--helper NAME] [--assistant] [--switch decided] [--drawn] [--size WxH] [--scale N]
```

`OUT_DIR` is made if missing. `--port` is the first page server's port (a free one by default). `--browser` is a Chromium headless shell to launch instead of the one found in Playwright's cache. `--drawn` is kept and does nothing new: `product_drawn` is on in the shipped file, so Product shows the example's Clipboard drawing without it. `--helper` is the helper selected on the Agents picture, by the name the page shows (default `matthew-codex-1`; `emma-claude-2` shows its `Said back` line in the side panel). `--size WxH` is the browser window in CSS px (default `1440x900`) and `--scale N` is Playwright's `device_scale_factor` (default 1): a picture is W x N by H x N px (`--size 1440x900 --scale 2` gives 2880 x 1800). `stills.py` keeps the one place for the size; the other two tools reuse it.

The third play's wait holds for the whole demo story: the play has ended and `/api/demo` gives the same steps twice running, whatever state each step is in (with `demo_tests` on, step 2 reads "broken (test failed)", not "run it again").

`--switch decided` takes only that screen's picture, with only that switch added through `RELATE_SWITCHES_ON` (the page server's environment): the saved example played to its end at the research clock (2026-12-11 18:00 UTC, 8 hours left), `decided.png` being Product scrolled to its "AI decided" feed.

It needs `/opt/miniconda3/bin/python` with Playwright, and the repo's `.venv` and `src/`.

## Pictures (1440 x 900 by default, time zone UTC)
| File | Route |
| --- | --- |
| `product.png` | `#/product` |
| `product-part.png` | `#/product/<Background saver's id>` |
| `change.png` | `#/change/<version 2's id>` |
| `helpers.png` | `#/helpers/<the --helper helper's id>` (matthew-codex-1 selected by default) |
| `graph.png` | `#/graph` |
| `notes.png` | `#/notes`, Talk's dock hidden |
| `new.png` | `#/new`, step 1 ("Review the change"), once its Keep/Drop list is drawn; nothing is typed or sent |
| `product-before.png` | `#/product` with only version 1 |
| `demo.png` | `#/demo`, the Demo section of Event at the end of the example (every record played; the deadline line is the same on every run) |
| `event.png` | `#/event`, the Event screen's read view at the end of the example (the event Jonathan signs at 10:58, before version 1, and his marks of 11:28; same play and clock as `demo.png`) |
| `product-event.png` | `#/product` at the end of the example, with the event's hours-left line, name and scoring lines (each with what answers it) at the top of the left column; same play as `demo.png` |
| `newchange-breaks.png` | `#/new`, step 2 ("Review and sign" pressed, never signed) with a drafted cut of Pins, showing "This cut breaks"; the same play as `demo.png` |
| `research.png` | `#/research` at the end of the example: the scorecard at the top with the checkable lines' checks, Jonathan's answer on Usefulness and the waiting cards, the crew panel with its report, the notes |
| `research-card.png` | `#/research`, one waiting judgment card in full (its line, evidence, question and answer box), scrolled to the middle of the picture; nothing typed or sent |
| `change-based-on.png` | `#/change/<version 2's id>`, with its "Based on" section in view |
| `event-write-up.png` | `#/event`, scrolled to its "Before the write-up" line (how many questions wait for the team, with the link to Research) |
| `research-open.png` | `#/research` at 8 hours left (the research server's clock is 2026-12-11 18:00 UTC), the first card's "Evidence" and "How we know" opened on the answered scoring line (with "Change my answer") |
| `new-research.png` | `#/new`, at 8 hours left: the change in the main column, the passkey prompt and "Based on" in the right column |
| `notes-research.png` | `#/notes`, at 8 hours left, Talk's dock hidden |
| `notes-added.png` | `#/notes`, Talk's dock hidden, the same visit as `notes-research.png` (the first, no seen mark): the lines of the example's own newest Notes edit (11:03) as added lines (a plus and a tint), the bar and the panel's log, every time the example's own |
| `event-research.png` | `#/event`, at 8 hours left: "Where the rules came from" and "About this event" in the right column |

`stills.log` beside them says what was taken, at which session time, and any page console errors.

## What it does
1. plays the example into a new folder under `$TMPDIR` at the pace `instant until 11:01:30, 1x until 11:02:48, 0.0001x` (all times UTC): the records to 11:01:30 are written at once, the signing at 11:02:00 and the four hearings at 11:02:07 in real time, then so slowly that neither the 11:04:00 work of matthew-codex-1 nor its 11:08:00 hearing arrives while the pictures are taken;
2. starts every page server and play with `TZ=UTC`, the browser's own zone, and every page server on a fixed clock, set in the tool's own command (the example's clock, 2026-11-28 11:30:00 UTC, for every server but the research one in step 6 and the `--switch` run, which use the research clock, 2026-12-11 18:00 UTC; set the way `./try` reads it: `demostate.utcnow` is replaced in the tool's own command, the app is not changed), so Demo, Event, Product and the sky all say the same hours left (326.5 on the example's clock, 8 on the research clock) and a run on any day reads alike; serves the played copy with the page server (`--person jonathan`) and opens headless Chromium;
3. reads version 2, the Background saver part and matthew-codex-1 from `/api/changes`, `/api/graph` and `/api/helpers`, waits until the session clock reaches 11:02:46, and takes each picture once its screen has finished drawing (for Notes: either its "not built" line or more than 40 characters of text is on the page; for the others: its marks are on the page, no "not built" line and no "No change with this id" line; for all: the fonts are loaded and its HTML has not changed for about 0.6 s);
4. stops that page server and play, starts a second one that holds only version 1 (`instant until 11:01:30, 0.0001x`) and takes `product-before.png`;
5. stops that page server and play, plays every record at once (`instant`), serves it on the example's clock, and takes `demo.png`, `event.png` and `product-event.png`; then drops Pins on New change, types a sentence and a reason, presses Review and sign (a draft is made; nothing is signed) and takes `newchange-breaks.png`;
6. serves the same played copy with another page server (at the research clock, 8 hours left) and takes `research.png`, `research-card.png`, `change-based-on.png`, `event-write-up.png`, `research-open.png`, `new-research.png`, `notes-research.png`, `notes-added.png` (a copy of the same Notes visit) and `event-research.png`;
7. prints the page's console errors, stops everything it started and removes its temporary folders.

The exit code is 0 only when all twenty pictures were taken and the page console had no error.

## What it starts and stops
Three plays and four page servers (the fourth, at the research clock, serves the third play's copy after the third page server is stopped), one after the other: each page server and play is stopped, by its printed process id, before the next pair starts, so one page server runs at a time. A play and a page server are also stopped by id on Ctrl-C or SIGTERM. The headless browser is closed by Playwright, not stopped by a printed id.

## What it does not prove
- The pictures are of the saved example, not of a real session.
- The session clock runs in real time, so the pictures are taken within a few seconds after 11:02:48, not at one instant; `stills.log` gives the session time of each.
- It does not check the pictures against the design: someone looks at them.

## The assistant stills (`--assistant`)
`stills.py OUT_DIR --assistant` takes only two pictures of Talk (`docs/talk.md`), against a **stand-in** for Anthropic, never the real service:

| File | What it shows |
| --- | --- |
| `talk-paste-standin.png` | `#/product` with Talk docked on Team: a team chat of nine lines (Jonathan, Matthew and Emma on who Clipboard is for, images and how long copies are kept; the words are in `stills.py`, `TEAM_CHAT`) put in the box with `App.talkDock.open`, sent, and Talk's answer showing |
| `new-suggested-standin.png` | `#/new/suggested/<id>` with the change Talk drafted from the chat in `tests/fixtures/assistant/pasted.txt`, opened from its "Open in New change" link: "From Talk" in the left column, the quoted words highlighted and numbered, one row accepted (Pins' Keep pressed, "1 of 7 accepted") |

`standin_anthropic.py` is a small server on 127.0.0.1 that answers `POST /v1/messages` in the Messages API shape: a Talk question with one sentence (and, when the question holds the words of the pasted.txt chat, a drafted change: the laptop link needs no account, the new parts "Paste from keyboard" and "Pairing" (a name the played example already has, such as "Keyboard row", is refused as a copy)), a Notes request with the same Clipboard lines as `tests/talk_standin.py`, the event's paste, and a helper's question with nothing. It reads the product's parts from the request, so the part ids are the ones the page server sent. Drops follow the chat's words (Background saver, Account sign-in); the played example's version 2 has already dropped them, so none of its rows is a drop. The page server runs with `RELATE_ANTHROPIC_URL` pointing at the stand-in and a made-up `ANTHROPIC_API_KEY` (`sk-ant-stand-in-not-a-real-key`; never a real key), plus `--person jonathan`. Nothing is signed: the copy cannot sign and Review and confirm is not pressed.

It plays the whole example at the research clock (8 hours left), runs `tools/talk-check/make_helper.py` on the played copy (a helper slip), starts `up` on it (Talk and Notes record through a running gatekeeper), one page server, the stand-in and one headless browser, and stops each of its own by process id. The words are the stand-in's, not a model's: the pictures show how the screens look, not how a real model answers.

For `newchange-breaks.png` the tool also starts `up` (a gatekeeper that stays running) on the third copy, with an empty temporary shared folder and the helper name `jonathan-helper`, because the review of a draft is asked of a running gatekeeper; nothing is signed, and `up` is stopped by its process id with the rest.

## Words stills (`words.py`, `modal_words.py`)
Four pictures of the screens whose words are judged, on the saved example played to its end at the research clock (8 hours left, shipped switches), for any commit, so a before and an after can sit side by side. `words.py` reuses this folder's `stills.py` (the play, the clock, the page server, `take`) and takes `event-rubric.png` (`#/event`, the scoring lines at the top, each with the crew's check or facts and a person's answer under it), `product.png` (`#/product`, the drawn Product screen), `product-requirements.png` (`#/product/requirements`; a commit without that view shows the Product screen) and `settings.png` (`#/settings`, Rights first as the gear opens it). It writes `stills.json` and `stills.log`, stops what it started by process id and exits 1 on any failure or page console error.

```
python tools/screen-stills/words.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]    # where a Python with Playwright and the repo's .venv are
/opt/miniconda3/bin/modal run tools/screen-stills/modal_words.py --out DIR [--commit REV] [--size WxH] [--scale N]    # on Modal, no browser on the laptop
```

`modal_words.py` sends the tracked files of `REV` (default `HEAD`; commit first) and runs `./setup` in the container; `words.py` always comes from the working tree, so an older commit is shot with today's tool. `--commit` is also read from the command line when the image is built.
