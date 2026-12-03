# `add-person` end-to-end check

A browser check of the `add-person` command (`docs/add-person.md`): the real `start`, then the real `add-person`, each under a pseudo-terminal, and the new person's page in headless Chromium, up to the new person signing one change.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/add-person-check/add_person_check.py [--out DIR] [--browser PATH]
```

`--out` is where the stills and transcript go (default `scratch/add-person-check`, not committed). `--browser` is a Chromium headless shell to use instead of the newest one in `~/Library/Caches/ms-playwright/`. It needs `/opt/miniconda3/bin/python` with Playwright and the repo's `.venv`. Headless only: no window ever opens.

## What it does
1. Makes a temporary project (a git repo) and runs the real `start --person theo` with a new owner key and a test passphrase; theo's passkey is made on theo's page with Chromium's virtual authenticator and admitted.
2. Runs the real `add-person maya`. Checks maya's page is on its own port, the stop-the-helpers paragraph came first, maya's page shows a fingerprint and the terminal shows the same one, answers `yes`, types the passphrase.
3. Stops `up` by its process id and runs `start` again so that `up` reads maya's slip (marked `B2-P1` in the script: dropped once a running `up` takes in a new slip by itself).
4. Maya's page turns to "admitted" by itself; maya signs one change in New change; `/api/changes` shows it signed by `maya`; the page consoles have no errors.
5. Runs the stop line from the closing words: only maya's page stops; theo's page, `up` and an unrelated process keep running.
6. Checks the passphrase is in neither the transcript nor any file written.

It prints one line per check and exits 0 only when all pass. It saves `add-person-passkey.png`, `add-person-review.png`, `add-person-signed.png` and `add-person-transcript.txt`.

## What it starts and stops
The two commands, one headless browser with two contexts, and one unrelated `sleep`-like decoy. Whatever is left is stopped in a `finally` by process id, only for ids in the home whose file says up and whose `ps` command shows that program with this copy folder. Nothing is stopped by name or pattern. The temporary folder is deleted.

## What it does not prove
- The virtual authenticator is not a real fingerprint reader.
- One Mac, one laptop: both people use the same browser; no second device.
- The passphrase is a made-up test one typed by the check.
