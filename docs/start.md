# `start`: from a finished `./setup` to the kit running

`start` is one command that takes a person from a finished `./setup` to the kit running for them and their AI helpers, with their own passkey ready to sign. Before it, the same ground was about ten separate steps (owner key, copy, slips, `up`, page server, passkey, hooks). The code is `src/gatekeeper/start.py`; `start` at the repo root is a small script that runs it with the repo's own `.venv` and `src/`.

## Run it
Stand in your project's folder (the folder your AI helpers work in) and type the path to wherever this repo is:

```
~/Projects/relate-hackathon/start
```

It works from any folder; the folder you stand in is "the project". The first run asks for your name (once; it is kept) and the owner key's passphrase, and waits while you make your passkey in the browser. Later runs ask nothing.

| Option | What it does |
| --- | --- |
| `--person NAME` | your name instead of being asked; a lowercase name of at most 23 characters, letters, digits and hyphens, not `owner` |
| `--key PATH` | the owner key (default `~/.config/relate-hackathon/owner.key`) |
| `--home DIR` | where this project's things live (below) |
| `--mode record\|tell\|stop` | what the hooks do (default `tell`, which never blocks a helper; `docs/hooks.md`); kept |
| `--port N` | the page's port on the first run (default: the first free one from 8770); kept for good |
| `--no-open` | do not open the browser; only print the address |
| `--wait-seconds N` | how long to wait for your passkey (default 1200, twenty minutes) |
| `--stop` | stop this project's page server and `up`, and nothing else |

## What it does, step by step
1. **Checks first, makes nothing.** Your name against the rules a slip holds, the owner key, the copy if there already is one, the port. Any of these can stop the run with one plain line before anything is made.
2. **The owner key.** If there is none at the key path, it is made now, protected by a passphrase you type twice. If there is one and it is encrypted, it is used, and its passphrase is asked only when something new must be signed. A key with **no passphrase is refused** with one line: this command never uses such a key; give `--key` a new path (a key with a passphrase is made there) or move the old key aside yourself. It never moves, rewrites or deletes an existing key.
3. **The copy.** A copy named `<name>-laptop` is made in the home with the repo's `kinds/team.toml` (`docs/kinds.md`), and a folder `shared/` beside it (you are alone, so the shared folder is a local one). If a copy is already there but was made with a `kinds/team.toml` that is not the repo's current one, it says so in one line and changes nothing: the copy was made with an older kinds file, so newer pieces need a new copy; stop this one (`start --stop`) and run again with a new `--home`.
4. **The page server.** Started so that it keeps running after the command ends, with your name and the port, and the browser opens at `http://localhost:PORT/#/new`. The port is the first free one from 8770 on the first run and is kept in `start.json`: your slip records the page's address, and a different port would make every later signature fail. If that port is taken by something else later, the command stops with one line instead of picking another.
5. **Your passkey.** If you have no owner-signed passkey slip yet, it tells you to make your passkey on the page ("Make a passkey for this laptop") and waits for the request the page writes to the copy's `admission/` folder. Ctrl-C ends the wait with a line saying the next run carries on from here; so does twenty minutes without a passkey. Then it prints the passkey's fingerprint and asks "Does the page show the same fingerprint? (yes/no)". Only on **yes** does it write your slip from that request. On **no** it stops, admits nothing and says why. The passkey is made by your browser and device; this command never makes or uses one.
6. **The laptop's one helper identity.** If there is none yet: a key kept in the copy and a slip named `<name>-laptop-helper`, bound to this copy, with exactly the lines in `hooks.SLIP_LINES` (read from the code, so they follow it).
7. **Signing.** Your slip and the helper's slip are signed with the owner key in one passphrase prompt, then installed. The passphrase is read with `getpass` on the terminal; it is never in an argument, an environment variable, a file or a log, and the loaded key is dropped as soon as the signing is done. After you have made the key, the first run asks the passphrase once more here instead of holding the key in memory while it waits for your passkey.
8. **`up`.** Started only after both slips are installed (it reads slips only when it starts, so it never needs a restart), with the home's `shared/` and the helper's name, and waited for until its socket is there. One already running for this copy (its `state.json` says `"up": true` and `ps` shows `gatekeeper up` with this copy folder) is left alone.
9. **The hooks.** `hooks install` on the project, so every working folder of the project's repo gets them (`docs/hooks.md`); a folder that is no git repo gets just itself.
10. **Ready.** The closing words say what is running: the app's address, `up` and the page server with their process ids, the copy folder, how many working folders have the hooks and in which mode, how to stop, and what a helper does next (below). The app is then ready for you to write and sign the idea's first version in New change.

## What it never does
- It never asks for the passphrase more than once per run for signing, never stores it, and never signs with a key that has no passphrase.
- It never makes, holds or uses a passkey. Your browser makes it, and each signature needs your fingerprint, device password or PIN (`docs/passkeys.md`).
- It never signs a change for you and never writes a version: the first version of the idea is yours to write and sign in the app.
- It has no `--no-passphrase`, no software passkey and no test switch that signs for you. Its tests (`tests/test_start.py`) get what they need from a temporary `--home` and `--key`, a pseudo-terminal that types a test passphrase, and a software passkey posted to the page server the way the page posts it.
- It stops no program by name or pattern, and starts nothing in your project folder.

## Where it keeps things
Nothing lands in your project. The home is `~/.local/share/relate-hackathon/<project folder name>-<8 hex of the project's absolute path>/` (or `--home DIR`):

| Path | What |
| --- | --- |
| `copy/` | the copy (`docs/gatekeeper.md`), its slips, its helper keys, its change log |
| `shared/` | the shared folder `up` syncs through |
| `logs/up.log`, `logs/pageserver.log` | what `up` and the page server print |
| `start.json` | the project's path, your name, the copy and helper names, the port, the owner key's path and the hook mode. No secret |
| `pageserver.json` | the page server's process id, port and whether it is up |

Every later run reads `start.json`, so you never retype an option. A run that is given a different name, key or port than `start.json` holds stops with one line.

## Running it twice
A second run with everything in place asks nothing, starts nothing, changes no file that exists (the same process ids, slips and settings file bytes) and prints the same closing words. After a restart of the laptop (nothing running), the same command starts `up` and the page server again, on the same port, and asks nothing. The signed versions are still there: they are in the copy.

## Stopping
`start --stop` (with `--home DIR` if you used one). For the page server and for `up` separately, it reads the process id from its file, stops it only if the file says it is up and `ps -p PID -o command=` shows that program with this copy folder, and then sends `kill PID` (SIGTERM; `up` closes cleanly). If a check fails it stops that one not at all and says so. It never stops anything by name or pattern.

## What a helper does next
A helper's work is recorded only after it has taken a task. In its working folder it runs the line the closing words print (the real paths are in it):

```
python -m gatekeeper.hooks claim --copy DIR --choice PART_ID "task title"
```

`PART_ID` is the id of a live part of the product; `docs/hooks.md` ("Taking a task") says what the line records. The hooks give each helper what it has not heard when a person signs a change.

## A second person on a second laptop (described, not built)
`start` makes a one-person kit: the shared folder is a folder on this laptop. Joining a second laptop to the same team is these steps, none of them done by `start`:
1. The second person runs `./setup` on their laptop, and the two laptops use the same shared folder (a synced or network folder; `docs/sync.md`). They run this command there with their own `--person` and a `--home` whose `shared/` is that folder.
2. One person holds the owner key. Today every laptop's `start` makes its own owner key at first run, and a copy only accepts slips signed by the key it was made with, so for two laptops to be one team the second laptop's copy has to be made with the first laptop's public key (`owner.pub`), and the owner has to sign the second person's slips, with the passkey fingerprint compared in person. `start` has no option for either.
3. Every laptop installs the second person's signed slip (`slip-install`) and restarts its `up`, because `up` reads slips only when it starts (`docs/app-writes.md`, "After the owner has admitted a person").

Not built: sharing the owner's public key, signing another laptop's slips through `start`, or restarting the other laptops' `up`. Two real laptops have never been run together with this command or with any other part of the kit.
