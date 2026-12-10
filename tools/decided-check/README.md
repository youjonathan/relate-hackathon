# Decided check

A browser check of the "AI decided" feed on Product, its Overturn, and the Talk chat's "See the choice log" link, with the switches `talk` and `decided` on (`docs/decided.md`, `docs/talk.md`). It uses a fresh team copy, the real `up`, the real page server and headless Chromium with a virtual authenticator.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/decided-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N] [--until N]
```

`OUT_DIR` is made if missing. `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. `--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`. `--until N` stops after step N (a debugging aid). It needs `/opt/miniconda3/bin/python` with Playwright and the repo's `.venv` and `src/`. A run takes about 20 seconds.

## What it does
It prints one `PASS:` or `FAIL:` line per check and exits 1 on any FAIL or any console error on the page.
1. Setup: a fresh team copy (a fresh `HOME`, an owner key with no passphrase), `up` and the page server (`--person jonathan`) with `RELATE_SWITCHES_ON=talk,decided` and `RELATE_NO_BROWSER=1`; the passkey is made through New change and a first version with two parts is confirmed through the page; `GET /api/switches` answers `talk` and `decided` true.
2. Choices: a helper session folder is named `emma-claude` and gets a `SessionStart` hook run with the session id `1` (so the hooks have recorded the session and its Agent, which the page shows as `emma-claude 1`, a name a hook session always has with a space), a task `Text sign-up` taken under Sign-up with `python -m gatekeeper.hooks claim`, then `python -m gatekeeper.hooks decide --copy DIR --session S --folder F --chose ... --why ... --over ...` once as a choice and once with `--left-out`. `GET /api/decided` lists two lines, the left out one first.
3. Product (`#/product`, as Jonathan): the "AI decided" feed draws each line's words, the "Left out" tag on the left out line only, and an Overturn control on each line. Still `decided-feed.png`.
4. The Talk dock shows "AI helpers decided 2 things without a person." (the count matches the record) and a "See the choice log" link to `#/product`; the page is first moved to the Graph, where the dock is drawn, and clicking the link there goes to Product with the feed in view. Still `decided-talk-link.png`.
5. Overturn: on the left out line, Overturn is opened, "Add the calendar link back" typed and Confirm pressed; the page's own sign step uses the virtual authenticator. `GET /api/decided` then shows that line `overturned` with those words and `by` jonathan, the feed draws it as overturned, the other line is not overturned. Still `decided-overturned.png`.
6. The helper hears it: a `UserPromptSubmit` hook run in the same session (the helper's next step) is told the overturn; what it heard goes to `heard-overturn.txt` and must hold Jonathan's words and "Jonathan overturned a choice you logged".

## Which way the choices are written
A real hook session (the hooks' `run` for `SessionStart`, then the real `hooks decide`), not `decided.record`. It is light: no model and no Claude Code process, only two short hook commands in a temporary folder, and it is the only way step 6 can be checked.

## What it starts and stops
`up` (twice, because `up` reads the helper slips when it starts), the page server and the headless browser, on a port from 9010 to 9039 (never 8770). It prints each process id as it starts it, stops each by its id (SIGTERM, then a kill after a wait), also on Ctrl-C or SIGTERM, prints the ids and deletes its temporary folder. The browser is closed by Playwright. Short-lived hook commands run to the end on their own.

## What it saves
In `OUT_DIR`: `decided-feed.png`, `decided-talk-link.png`, `decided-overturned.png`, `heard-overturn.txt`, `decided-check.log` (every line printed), copies of `up.log`, `up2.log` and `pageserver.log`, and `fail-NN.png` for a failed check.

## What it does not prove
- The helper is not a model: the session is made by running the hooks' commands in a folder, as a helper's session would, and "heard" is what the next hook step adds, not what a model does with it.
- The virtual authenticator is not a real fingerprint reader (`tools/passkey-check/`).
- It confirms with a no-passphrase owner key made for the run, on one laptop and one team copy.
- The Talk chat has no Anthropic key here (no model call), so the dock shows its line and link but cannot ask anything.
- Both lines are written by one helper with no task, so "no task" shows on them; a line under a task is not drawn here.
- It never reads or writes `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`, and never reads a key.
