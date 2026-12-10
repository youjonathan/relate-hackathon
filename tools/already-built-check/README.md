# Already built check

What helpers hear when two of them touch the same thing, on a fresh team copy holding one story. The card that asked "Is this the same thing?" had its screen in the side bar's "Your turn" panel; that panel is gone, so the card has no screen now and no browser check of it.

## `heard.py`
Plays the design's story with a real `up` and the real hooks and saves what each hook adds as `heard.txt`. From the repo root:

```
.venv/bin/python tools/already-built-check/heard.py OUT_DIR
```

Emma's helper (part Laptop link) and Matthew's helper (part History) each work in a git folder of their own: (a) Emma's helper adds `sqlalchemy` to `requirements.txt` and creates `src/db.py`, and Matthew's helper takes its next step; (b) both edit `src/clipboard.py`, and both take their next steps; (c) Matthew's helper adds `peewee`, and both take their next steps; (d) two other helpers, on Background saver and Billing, write `src/background_saver.py` and `src/laptop_link.py`, and both take their next steps. Then the same story runs again on a second fresh copy with the switch `built` off.

`OUT_DIR/heard.txt` holds every step as a heading line followed by exactly the text the hook added, or `(nothing new)`. One line is printed for each check (each expectation of the story, true or false) and the exit code is 1 when any is false. It is the only file written in `OUT_DIR`.

Each story gets its own team copy in a temporary folder (the parts and the two people written through the gatekeeper with software passkeys), with `HOME` a temporary folder, `RELATE_SWITCHES_ON=built` (unset for the second story), `RELATE_NO_BROWSER=1` and `RELATE_HOOKS_SESSION` removed. It starts no page server and no browser, never uses port 8770 and never reads the owner's own folders, stops each `up` by its process number (also on Ctrl-C) and deletes its temporary folder. It needs the repo's `.venv`. The text of a session's start carries the copy's temporary path.
