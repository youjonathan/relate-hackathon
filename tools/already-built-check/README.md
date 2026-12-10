# Already built check

A browser check of the "Is this the same thing?" card in the queue's "Your turn" panel, on a fresh team copy holding one story: Emma's helper (Laptop link) added `sqlalchemy` and created `src/db.py`, and Matthew's helper (History) added `peewee`.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/already-built-check/card_still.py [--out DIR] [--browser PATH]
```

`--out` is where the pictures go (default `scratch/already-built-check`; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`.

## What it does
1. makes a team copy in a temporary folder (two people with software passkeys, two helpers, their records written through the gatekeeper), with `HOME` a temporary folder and `RELATE_SWITCHES_ON=queue,built`;
2. starts `up` and the page server (`--person emma`, a port from 8970 up), reads `GET /api/queue` for the card;
3. opens the app in headless Chromium, presses "Your turn", checks the card's title, its reason and both buttons, and saves `same-thing-card.png`;
4. presses "Same thing: make a change", checks New change opens, saves `same-thing-open.png`;
5. checks the console has no errors.

It never opens a visible browser, never uses port 8770, never reads the owner's own folders, stops each process it started by its process number (also on Ctrl-C) and deletes its temporary folder. It needs `/opt/miniconda3/bin/python` with Playwright and the repo's `.venv` and `src/`. Exit 0 only when every check passes.

## The panel's height
Until `build/research-on` (commit 278cc07, "queue panel shows every item") merges, `queue.css` gives the panel (`.qp`) `max-height:40%` of a wrapper with no height of its own, so the panel is cut to about 67 pixels. The check reads the page's own computed `max-height` of `.qp`: when it is not a `vh` value it injects `.qp{max-height:55vh}`, that branch's rule, before the card's picture, and says which it did; once the fix is in main it injects nothing. Until the merge the pictures use that branch's panel height.

## What helpers hear (`heard.py`)
Plays the design's story with a real `up` and the real hooks and saves what each hook adds as `heard.txt`. From the repo root:

```
.venv/bin/python tools/already-built-check/heard.py OUT_DIR
```

Emma's helper (part Laptop link) and Matthew's helper (part History) each work in a git folder of their own: (a) Emma's helper adds `sqlalchemy` to `requirements.txt` and creates `src/db.py`, and Matthew's helper takes its next step; (b) both edit `src/clipboard.py`, and both take their next steps; (c) Matthew's helper adds `peewee`, and both take their next steps; (d) two other helpers, on Background saver and Billing, write `src/background_saver.py` and `src/laptop_link.py`, and both take their next steps. Then the same story runs again on a second fresh copy with the switch `built` off.

`OUT_DIR/heard.txt` holds every step as a heading line followed by exactly the text the hook added, or `(nothing new)`. One line is printed for each check (each expectation of the story, true or false) and the exit code is 1 when any is false. It is the only file written in `OUT_DIR`.

Each story gets its own team copy in a temporary folder (the parts and the two people written through the gatekeeper with software passkeys), with `HOME` a temporary folder, `RELATE_SWITCHES_ON=built` (unset for the second story), `RELATE_NO_BROWSER=1` and `RELATE_HOOKS_SESSION` removed. It starts no page server and no browser, never uses port 8770 and never reads the owner's own folders, stops each `up` by its process number (also on Ctrl-C) and deletes its temporary folder. It needs the repo's `.venv`. The text of a session's start carries the copy's temporary path.
