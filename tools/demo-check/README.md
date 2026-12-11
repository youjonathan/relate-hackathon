# Demo check

A browser check of "Can we demo right now?" on a fresh team copy: the real `up`, the real page server, the real Demo screen and New change in headless Chromium. A person's passkey (Chromium's virtual authenticator) signs the demo steps and the runs through the page, then work changes under the steps the way a helper's hooks change it, and the steps change state.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/demo-check/demo_check.py [--out DIR] [--browser PATH]
```

`--out` is where the pictures go (default `scratch/demo-check`; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. It never opens a visible browser: only headless Chromium, and `RELATE_NO_BROWSER=1` in every process it starts.

It needs `/opt/miniconda3/bin/python` with Playwright, `git`, and the repo's `.venv` and `src/`.

## What it does
1. makes, in a temporary folder, a fresh team copy (`laptop`), an owner key with no passphrase (made for the run, as `tools/app-check/sign_check.py` does), the laptop's helper slip (with the lines the hooks need), a shared folder and a small git project; starts `up` and the page server (`--person jonathan --project <the project>`), printing each process id;
2. New change: writes a first version with three parts (Background saver, Account sign-in, Laptop link) and says with the needs control that Laptop link needs Account sign-in; makes the passkey through the page, runs the owner's three commands, restarts `up`, signs it. The screen cannot nest a part, so the second version (Copy alerts under Background saver, four parts in all) is drafted with `POST /api/drafts` (`add_under`) and signed with the page's own `App.signDraft`;
3. Demo section of Event (`#/demo`): the empty state; writes three steps in the editor with the parts picked and a deadline 40 hours ahead; reviews the exact statement; signs; reads `GET /api/demo` (three steps, never run, the deadline line);
4. a helper's session starts through the hook (`hooks run`, SessionStart), `claim` takes a task under Account sign-in and a Write of `src/account.py` is fed to the hook; "I ran it and it worked" on step 1: the exact statement is shown, signed, the step reads Worked with Jonathan and a time;
5. `claim` a task under Background saver and feed the hook a Write of a new file `src/watcher.py`: step 1 reads Run it again with the new work and the file, each marked from the change log; step 2 is run and signed, then `os.utime` moves `src/account.py`'s file time ahead: step 2 reads Run it again from this laptop's files, by the file's modification time;
6. New change: drafts a cut of Account sign-in (the part step 3's Laptop link needs, and step 2's own part); on the review step "This cut breaks" names step 3 and why; it is not signed and is discarded;
7. the demo tests (switch `demo_tests`, on in `src/gatekeeper/app/switches.json`): puts `demo-tests/tests.toml` in the small project with a passing test on step 1 (`true`) and a failing test on step 3 (prints two lines, the second with a made-up `<b>` tag, then `exit 1`), runs `python -m gatekeeper demo test DIR --project FOLDER` (exit 1; step 1 passed, step 2 no test, step 3 failed (exit 1); "2 tests: 1 passed, 1 failed, 0 timed out; 1 steps have no test."), then on the Demo screen checks: step 3's pill reads "Broken (test failed)" with the failed-test look and no other step has it; the header says "Not yet: 1 step broken by a failed test, 2 to run again."; each opened step shows its own test line (`Test failed at ... (exit 1).`, `Test passed at ...`) and the failing step says its newest test did not pass; the output is closed at first ("Show the test's output"), one click opens it as text (the `<b>` tag is shown, not drawn) and the link says "Hide the test's output", a second click closes it; `GET /api/demo` carries each step's newest test (steps list broken ones first, so the check finds a step by its number);
8. checks that the page console has no errors.

It prints one line per check (`ok: ...`, or `FAIL: ...` and a stop) and saves `demo-empty.png`, `demo-editor.png`, `demo-worked.png`, `demo-run-again.png` and `newchange-breaks.png` and `demo-tests.png` (the failing step's output open) (1440 x 900, time zone UTC) into `--out`. The exit code is 0 only when every check passes.

## What it starts and stops
`up` (twice: it is restarted to read the passkey's slip), the page server and the headless browser. It stops `up` and the page server by the process id it printed (SIGTERM, then a kill after a wait), also on Ctrl-C or SIGTERM, prints the ids it stopped, and deletes its temporary folder. The browser is closed by Playwright.

## What it does not prove
- The virtual authenticator is not a real fingerprint reader (`tools/passkey-check/` is the check for a real device).
- It signs with a no-passphrase owner key made for the run.
- The hooks are fed the JSON Claude Code sends (as `tests/test_hooks.py` does); no real Claude Code session runs.
- One laptop on one team copy.
- It marks no required item to a step, so it takes no home-screen picture of a step's test line under "Shown by" (it prints a note saying so).
- It does not prove the demo itself works: "Worked" is only what the reads say.
