# The dark line

One helper misses a signed change on purpose, the same way every time. Its line of light on the page stays dark until the helper is back and has heard, and then it lights. The work it did meanwhile is marked "built before it heard" (`docs/labels.md`). The code is `src/gatekeeper/darkline.py`.

The failure in the demo is made on purpose with `gatekeeper.darkline`; the rest is the product as it runs.

## The two kinds
1. **helper**: the helper's own program is ended. It builds nothing while it is down. When it comes back, its new session hears at session start, before its first step (`docs/hooks.md`: every source of a session start, `resume` included, gives what the Agent has not heard). A resumed session keeps its session id, so it is the same Agent and its own line lights.
2. **gatekeeper**: the gatekeeper (`up`) on the helper's laptop is killed while the helper keeps working. The hooks let the work through and note it (`docs/hooks.md`, when the gatekeeper is down). When the gatekeeper is back it takes the notes in before it serves anything, then syncs and receives the change (`docs/always-on.md`). The helper hears at its next step, and the work it took meanwhile is labelled "built before it heard", because the copy that wrote it had no Heard record for that helper and that version.

## The commands
```
python -m gatekeeper.darkline miss --kind gatekeeper --copy DIR
python -m gatekeeper.darkline miss --kind helper --pid PID --folder FOLDER
python -m gatekeeper.darkline back --kind gatekeeper --copy DIR
python -m gatekeeper.darkline back --kind helper
```
Each prints one line saying exactly what it did, with the process ids. A check that fails prints one line starting `refused:` and exits 1; nothing is stopped or started.

- `miss --kind gatekeeper` reads `DIR/state.json`, which must say `"up": true`, and takes the process id from it. `ps -p PID -o command=` is read as one text, never split at spaces (folders such as "Obsidian Vault" are fine). It must be exactly `PYTHON -m gatekeeper up DIR --shared SHARED --helper NAME [--every N] [--project FOLDER]` (`./start` and `join` add `--project`): the words come right after a Python program, DIR is an absolute path equal to the copy asked for (a relative or short name is refused), and `--every` is a whole number. It saves the copy, shared folder, helper name, `--every` and `--project` in `.darkline-NAME.json` beside the copy (never inside it), looks once more that the process is still the same one, and sends SIGKILL to that one process id.
- `miss --kind helper` takes the process id the caller gives. `ps -p PID -o command=` must be exactly the helper program's command (`PYTHON -m gatekeeper.darkline helper-program --copy ... --folder FOLDER ...`) with the absolute `FOLDER`. Then SIGKILL to that one process id.
- `back --kind gatekeeper` builds the command from known parts, never from saved text: this Python, `-m gatekeeper up`, the copy folder, `--shared`, `--helper`, `--every` and `--project` (when `up` had one). Each saved part is checked: the copy, shared and project folders exist and are absolute, the helper name fits the helper-name rule, `--every` is a whole number. It refuses if an `up` for the copy is already running, and waits until the new one answers; if it does not answer in time it stops the one it started and says so.
- `back --kind helper` starts nothing. The helper's next session starts as any session does. A session resumed with the same session id is the same Agent, hears at its start and lights its own line; a session with a new id is a new Agent, and the old one stays dark.

The scene needs Matthew's line to exist and be dark; a missing line fails the check. Neither command ever stops anything but the one process id it checked. Neither uses a process name or pattern.

## The scene
```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.darkline scene ROOT --kind gatekeeper|helper
```
`ROOT` is a new, empty folder. The scene can be run again and again, each time in a new folder. It builds two laptop copies, Jonathan's (where he signs) and Matthew's (where his helper works), each with its own `up`, sharing a folder. Then:

1. Jonathan signs the example's first version (the saved example session's own statement).
2. Matthew's helper takes the task "Account sign-in" and touches `account.py`; Jonathan's helper takes "Laptop link" and touches `link.py`. The two copies swap records.
3. `miss`.
4. Jonathan signs version 2, "You paste earlier copies from the keyboard, not from an app.", which drops Account sign-in and Background saver. Jonathan's helper takes its next step and hears his words.
5. Kind gatekeeper: Matthew's helper keeps working. It takes the task "Copy alerts" and touches `alerts.swift` and `clipboard.py`; the hooks note it and say nothing. Kind helper: nothing is built.
6. `back`. Kind gatekeeper: `up` takes in the notes and the two copies swap records. Kind helper: Matthew's helper starts a new session of the same conversation.
7. Matthew's helper's next step: a prompt (kind gatekeeper) or the session start (kind helper). The hook gives it Jonathan's words. The copies swap records again.

At each point it prints what `pagedata` reads on Jonathan's copy for each helper: heard or not heard, and the line lit or dark, with how many helpers that covers. At the end it prints the label of every piece of work, from Jonathan's change log, with the files each took. The names, texts and files come from `team_example.py` and the saved example session (`demo/sessions/example/`); its two signed statements are used word for word, signed again with a passkey made for the scene. Kind gatekeeper ends with Account sign-in "built before the change" (Jonathan's copy had read it when she signed), drag-to-swap "built before it heard", and reminders "built before the change". Kind helper has no work in between, so its helper has one piece, "built before the change".

The scene ends with one line per check and `RESULT: PASS` or `RESULT: FAIL`, and its exit code says which. It stops every `up` and helper program it started, each through its own process handle (it never looks a process up by its command line), before it returns, including when a step fails. Each `up` is on its clean-up list the moment it starts. `run_scene` gives the same information as data (`points`, `works`, `checks`, `pids`).

## What is real and what is made on purpose
- Real: both gatekeepers (`up`), the hooks program run through its own shell line (`hooks.hook_command`) with the same JSON on stdin as Claude Code gives it, the claim command, notes taken while down, sync and the waiting rule, the sorting, the labels, `pagedata`, Jonathan's signed change checked by every rule.
- Made on purpose: the failure itself (`miss`), and the helpers. Matthew's helper and Jonathan's helper are scripted programs (`helper-program`): they take one step per line from the scene and run the real hooks. No Claude Code session runs here.
- Made for the scene: the passkey is a software passkey (`passkeys.SoftwarePasskey`); its private key is an ordinary object, so it shows the checks work and protects nobody. Keys and slips are made fresh in each scene folder. Matthew is not a signer, so his helper has no person in the graph and no WORKS_FOR link.

## Tests
`tests/test_darkline.py` runs the scene five times in a row for each kind, in fresh folders, and checks that every run gives the same result: after `miss` Matthew's helper is dark on Jonathan's copy and every other helper is lit; after `back` the helper hears Jonathan's words before its next action and its line lights; for kind gatekeeper the two files touched meanwhile belong to work labelled "built before it heard". After each run it checks that every process id the scene started is gone and that no process names the scene's folder. It also tests that `miss` and `back` refuse what they cannot verify and stop nothing else (decoy processes are started and stopped by the test, by their own handles).

## Notes for agents (from CLAUDE.md)

- The dark line scene (makes one helper miss a signed change on purpose, then brings it back): `PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.darkline scene ROOT --kind gatekeeper|helper` (ROOT a new, empty folder; `docs/darkline.md`).
