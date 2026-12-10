# App signing check

A browser check of the New change screen on a fresh team copy: a person makes a passkey through the page, writes and signs a first version, then a second and a third in the app, and the check reads `/api/changes` to see that what was signed is what was written.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/app-check/sign_check.py [--out DIR] [--browser PATH]
```

`--out` is where the pictures go (default `scratch/app-check`; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`.

It needs `/opt/miniconda3/bin/python` with Playwright, and the repo's `.venv` and `src/`.

## What it does
1. makes a fresh team copy (`laptop`), an owner key with no passphrase and a shared folder in a temporary folder;
2. starts `up` on the copy and the page server on it with `--person jonathan` (each process id is printed; the page server's output goes to a log in the temporary folder);
3. opens headless Chromium at 1440 x 900 (time zone UTC) with the DevTools protocol's `WebAuthn` virtual authenticator in place of Touch ID;
4. on New change, writes a first version of 24 parts, reviews it, makes the passkey through the page, runs the three commands the page shows (`person-slip`, `slip-sign` with the owner key, `slip-install`), restarts `up` so it reads the new slip, signs the version in the app;
5. writes and signs a second version (drops Account sign-in and gives a drop reason, leaving the words field empty; adds Keyboard row with a note; gives a reason for the change) and a third (drops Background saver with no drop reason and gives a reason for the change), checking before the third that the Keep/Drop list shows all 25 parts;
6. checks `/api/changes`: the signer of each version, the product line of the first and second, the part notes of the first and second (the third version's part notes are not checked), the second version's drop reason and empty words, the third version's empty drop reasons, the reasons and `replaces` of the second and third, and that the page console has no errors.

It prints one line per check (`ok: ...`, or `FAIL: ...` and a stop), saves `new-step1.png` (the second change, writing) and `new-step2.png` (the same change, "You are about to sign") into `--out`, and also `first-step2-panel.png`, `third-step1.png` and `third-step2.png`. The exit code is 0 only when every check passes.

## What it starts and stops
`up`, the page server and the headless browser. It stops `up` and the page server by the process id it printed (SIGTERM, then a kill after a wait), also on Ctrl-C or SIGTERM, prints the ids it stopped, and deletes its temporary folder. The headless browser is closed by Playwright, not stopped by a printed id. A failed wait or check prints one `FAIL:` line with what it waited for or checked, and the run exits 1.

## What it does not prove
- The virtual authenticator is not a real fingerprint reader: it answers the browser's passkey request at once, so Touch ID, a real security key and the operating system's own prompt are not tried (`tools/passkey-check/` is the check for a real device).
- It signs with a no-passphrase owner key made for the run, not a person's own key.
- It is one laptop on one team copy: no second laptop receives the versions.
