# `start` end-to-end check

A browser check of the `start` command (`docs/start.md`): the real command under a pseudo-terminal, and the real page in headless Chromium, from a finished `./setup` to a first version signed in the app.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/start-check/start_check.py [--out DIR] [--browser PATH]
```

`--out` is where the transcript and pictures go (default `scratch/start-check`, not committed; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. It needs `/opt/miniconda3/bin/python` with Playwright, and the repo's `.venv` (run `./setup` once; in a worktree whose `.venv` is a link, never run it there).

## What it does
1. In a temporary folder under `/tmp`, makes a project: a git repo with one commit and a second worktree.
2. Runs the real `start` from inside the project under a pseudo-terminal, with `--home` and `--key` in the temporary folder, `--person jonathan` and `--no-open`. The owner key is new, so the check types a test passphrase twice on the terminal. It reads the terminal as it goes.
3. Opens the address the command printed in headless Chromium (1440 x 900, time zone UTC) with the DevTools protocol's `WebAuthn` virtual authenticator. It checks the passkey panel is first on New change (the team's three commands folded away), presses "Make a passkey", reads the fingerprint the page shows (the page works it out in the browser from the key it just made), checks the terminal shows the same one and asks to compare, answers `yes`, types the passphrase when asked, answers `yes` to the question about the standing say-back sentence (the temporary project has no `CLAUDE.md`, so this creates it with just that sentence; `yes` so the path that changes a file is the one checked, and it checks the file's bytes and the answer kept in `start.json`), and waits for the closing words ("Ready").
4. Checks the page turns to "Your passkey is admitted" by itself (it polls; no reload), writes and signs a first version (a name, a sentence, a product line, three parts) in New change, and checks `/api/changes` shows it signed by `jonathan` and the page console has no errors.
5. Runs `start` again: it must ask nothing, print the same closing words, keep the same process ids, and leave the slips, `start.json`, `pageserver.json`, `copy.toml`, the project's `CLAUDE.md` and both `.claude/settings.local.json` files byte for byte the same.
6. Runs the stop command from the closing words (`start --home DIR --stop`): both processes stop, and an unrelated process the check started stays running.
7. Checks the test passphrase is in neither the transcript nor any file the command wrote.

It prints one line per check (`ok: ...`, or `FAIL: ...` and a stop) and exits 0 only when all pass. It saves `start-transcript.txt` (the three terminal runs; the passphrase is never echoed by the terminal, and the check fails if it appears), `start-passkey.png` (step 1 with the panel waiting and the fingerprint showing), `start-ready.png` (New change after admission) and `start-signed.png` (the Graph after signing) into `--out`.

## What it starts and stops
It starts the `start` command (which starts `up` and the page server, and leaves them running), the headless browser, and one unrelated `sleep` process to show `--stop` stops only its own two. `start --stop` stops `up` and the page server. Whatever is left (a failed run, Ctrl-C, SIGTERM) is stopped in a `finally`, by process id only: the ids recorded in the home are used only when the file says it is up and `ps -p PID -o command=` shows that program with this copy folder. Nothing is stopped by name or pattern. The temporary folder is deleted. The headless browser is closed by Playwright.

## What it does not prove
- The virtual authenticator is not a real fingerprint reader: it answers the browser's passkey request at once, so Touch ID, a real security key and the operating system's own prompt are not tried (`tools/passkey-check/` is the check for a real device).
- The passphrase is a made-up test one, typed by the check; a person's own passphrase and a terminal typed by a person are not tried.
- It is one laptop on one macOS machine, one person and one team copy: no second laptop, no Linux, no `./setup` (it uses the existing `.venv`).
- It signs one first version only; the second and third versions are `tools/app-check/`'s work.
