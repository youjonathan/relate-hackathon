# Event check

A browser check of "the event at the top" on a fresh team copy: the real `up`, the real page server, the real Event screen, Product's top lines, New change and the Demo screen in headless Chromium. A person's passkey (Chromium's virtual authenticator) signs the event, a first version, three demo steps, a corrected event and the marks, all through the page.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/event-check/event_check.py [--out DIR] [--browser PATH]
```

`--out` is where the pictures and `transcript.txt` go (default `scratch/event-check`; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. It never opens a visible browser: only headless Chromium (time zone America/Los_Angeles, so the local time differs from UTC), and `RELATE_NO_BROWSER=1` in every process it starts. It never uses port 8770 and never reads or writes the owner's own folders: the copy, owner key and project are made under a temporary folder.

It needs `/opt/miniconda3/bin/python` with Playwright, `git`, and the repo's `.venv` and `src/`.

## What it does
1. makes a fresh team copy, an owner key with no passphrase, a small git project; starts `up` and the page server (`--person jonathan --project`); makes the passkey through New change's review step and runs the owner's three commands; restarts `up`;
2. **the event first, before any version**: `#/event` (the side bar's first item, above Product), the empty state (`event-empty.png`); pastes `demo/event/relate-rules-2026-11-27.txt` with the address and date read from `demo/event/README.md`; fills the name, the deadline words `Dec 11, 2026 @ 6:00pm PST` and two scoring lines copied from the page's section 5 (no key, so by hand); tries a retyped line (the screen says "Not in the page." and refuses to review, the server refuses the same line with 422); `event-editor.png`; the review shows the UTC and the local time; signs; `GET /api/event` holds the words exactly; Product with an event and no version (the event's hours-left line, its scoring lines and the link to the Event screen must show above "No changes yet"; FAIL otherwise);
3. signs a first version with three parts and three demo steps; the Demo section of Event's deadline line is the event's; a second open of the step editor does not ask for a deadline (the first one does, see below);
4. corrects the event: a second page (the overview), two checklist items pasted with their leading box (the box is dropped), the two scoring lines unchanged; the lines keep their ids;
5. the suggestion path: starts `tools/screen-stills/standin_anthropic.py`, restarts the page server with `RELATE_ANTHROPIC_URL` pointing at it and a made-up `ANTHROPIC_API_KEY`, checks "Suggest from this page" fills the rows from the rules page; not signed (`event-suggested.png`);
6. marks: one part for one scoring line, one demo step for one required item (`event-marks.png`); signs; `/api/event` and the read view show the marked line's part, "Nothing in the plan answers it yet." on the other, the shown item's step and state, "Not shown yet" on the other (`event-signed.png`);
7. Product: the hours-left line equals `/api/demo`'s and `/api/event`'s `clock.line`; the two scoring lines with what answers each (`product-event.png`);
8. runs `python -m gatekeeper event COPY --show-query` on the check's own copy and checks it prints the same name and deadline line, each scoring line with its points and what answers it, each required item on its own line followed by the steps that show it (with ids and states) or by "nothing in the record shows it yet" (one item of each kind here), and the queries (`event-command.txt`);
9. checks the page console has no errors (the refused polls while the page server restarts in step 5 are cleared, as they are expected).

It prints one line per check (`ok: ...` or `FAIL: ...`); a failed check is counted, a picture of the page is saved as `fail-NN.png`, and the run goes on. At the end it prints the total. Exit 0 only when every check passes.

## What it starts and stops
`up` (twice), the page server (twice), the stand-in for Anthropic and the headless browser. It prints each process id as it starts it, stops each by its id (SIGTERM, then a kill after a wait), also on Ctrl-C or SIGTERM, prints the ids it stopped, and deletes its temporary folder. The browser is closed by Playwright.

## What it does not prove
- The virtual authenticator is not a real fingerprint reader (`tools/passkey-check/`).
- It signs with a no-passphrase owner key made for the run.
- The suggestion's words are the stand-in's, not a model's.
- It does not prove a mark is true: a mark says what the signer thinks.
- One laptop on one team copy.

## What it checks about the deadline
With an event signed and no demo yet, the Demo section of Event shows the event's deadline line, and its first step editor asks no deadline ("The deadline is the event's, so it is not asked here."); the check reports a `FAIL` if the field is shown. "Suggest from this page" may answer at once or with 202 and a poll of the screen; the check waits for the filled rows either way.
