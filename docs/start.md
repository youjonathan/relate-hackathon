# `start`: from a finished `./setup` to the kit running

`start` is one command that takes a person from a finished `./setup` to the kit running for them and their AI helpers, with their own passkey ready to sign. Before it, the same ground was about ten separate steps (owner key, copy, slips, `up`, page server, passkey, hooks). The code is `src/gatekeeper/start.py`; `start` at the repo root is a small script that runs it with the repo's own `.venv` and `src/`.

## Run it
Stand in your project's folder (the folder your AI helpers work in) and type the path to wherever this repo is:

```
~/Projects/relate-hackathon/start
```

It works from any folder. Inside a git repo, "the project" is the repo's main working folder (the one `git worktree list` shows first), whichever folder or worktree of the repo you stand in; outside a repo it is the folder you stand in. The first run asks for your name (once; it is kept) and the owner key's passphrase, and waits while you make your passkey in the browser. Later runs ask nothing.

| Option | What it does |
| --- | --- |
| `--person NAME` | your name instead of being asked; a lowercase name of at most 23 characters, letters, digits and hyphens, not `owner` |
| `--key PATH` | the owner key (default `~/.config/relate-hackathon/owner.key`) |
| `--home DIR` | where this project's things live (below) |
| `--mode record\|tell\|stop` | what the hooks do (default `tell`, which never blocks a helper; `docs/hooks.md`); kept |
| `--port N` | the page's port on the first run (default: the first free one from 8770; a whole number from 1 to 65535); kept for good |
| `--no-open` | do not open the browser; only print the address. The environment variable `RELATE_NO_BROWSER=1` does the same for every run in that environment (it prints the address and one line that opening is switched off). Tests and checks set it (`tests/conftest.py`, `tools/start-check/start_check.py`, `tools/app-check/sign_check.py`), and any run by a helper must too: a person's own run leaves it unset and the page opens |
| `--wait-seconds N` | how long to wait for your passkey (default 1200, twenty minutes); a number above 0, anything else (`nan`, 0, a negative) stops with one line before anything starts |
| `--stop` | stop this project's page server and `up`, and nothing else |

## What it does, step by step
1. **Checks first, makes nothing.** Your name against the rules a slip holds, the owner key, the copy if there already is one, the port (and, if the copy already has your passkey slip, that the slip is for this page's address: one made on another port stops the run with one line, since it could never sign here). Any of these can stop the run with one plain line before anything is made.
2. **The owner key.** If there is none at the key path, it is made now, protected by a passphrase you type twice. If there is one and it is encrypted, it is used, and its passphrase is asked only when something new must be signed. A key with **no passphrase is refused** with one line: this command never uses such a key; give `--key` a new path (a key with a passphrase is made there) or move the old key aside yourself. It never moves, rewrites or deletes an existing key. If the copy is already in the home but the owner key is gone from the saved path, it stops with one line (it names the public key file in the copy, which says which key the copy was made with) and changes nothing: it never makes a new owner key for an existing copy. Put the key back, or start a new copy with a new `--home`.
3. **The copy.** A copy named `<name>-laptop` is made in the home with the repo's `kinds/team.toml` (`docs/kinds.md`), and a folder `shared/` beside it (you are alone, so the shared folder is a local one). If a copy is already there but was made with a `kinds/team.toml` that is not the repo's current one, it says so in one line and changes nothing: the copy was made with an older kinds file, so newer pieces need a new copy; stop this one (`start --stop`) and run again with a new `--home`.
4. **The page server.** Started so that it keeps running after the command ends, with your name and the port, and the browser opens at `http://localhost:PORT/#/new`. The port is the first free one from 8770 on the first run and is kept in `start.json`: your slip records the page's address, and a different port would make every later signature fail. Its process id is written to `pageserver.json` as soon as it starts, so Ctrl-C during the wait stops it and leaves nothing running untracked. If that port is taken by something else later, the command stops with one line instead of picking another.
5. **Your passkey.** If you have no owner-signed passkey slip yet, it first prints a paragraph: stop every AI coding helper working in this project, because a helper could leave a passkey request of its own, and this command shows the fingerprint to compare and admits only the one you confirm (`docs/slips.md`, "Admit people while no helper runs"). Then a best-effort check (`lsof -a -d cwd`, no sudo, no package) looks for processes whose working folder is inside the project or any of its worktrees, leaving out `start` itself, its page server, its `up` and its parent shell, and names those that are helpers: the program name from `lsof` (its `c` field, so a Claude Code started by the desktop app, whose path has a space in "Application Support", is found), or the command line, or the program path ending in one of `claude`, `codex`, `opencode`, `cursor-agent`, `aider`, `gemini` (`HELPER_COMMANDS` in `start.py`). Sessions usually have their own working folder elsewhere and run commands in the project through a shell, so for every process found in the project it also walks up its parents (`ps -o ppid=`, four levels, stopping at process 1 or at `start`'s own parent shell) and names any parent that is a helper, with its process id and the child that was in the project. Both are read-only: it only reads `lsof` and `ps`. If it finds any it asks "Stop them first. Carry on anyway? (yes/no)", and anything but yes stops with nothing admitted; the owner key, the copy and `start.json` may already be made and the page server is running, and the next run carries on from here (only a typed yes carries on; anything else, including a stray key, stops: it errs to safe). If it finds none it says so ("in this project's folders"), and that it cannot see every helper (one whose commands run elsewhere, or under another name). If `lsof` is missing or fails it says the check could not run and carries on. It never stops or signals any process. Then it tells you to make your passkey on the page ("Make a passkey for this laptop") and waits for the request the page writes to the copy's `admission/` folder. Ctrl-C ends the wait with a line saying the next run carries on from here; so does twenty minutes without a passkey. Any program on this laptop can also post a request for your name, so the comparison has to be with something the program cannot choose: the page shows the fingerprint it worked out in the browser from the key it just made, never one the server reports. Then:
   - **One request file for you:** it prints the passkey's fingerprint and asks "Does the page show the same fingerprint? (yes/no)". Only on **yes** does it write your slip from that request. On **no** it stops, admits nothing and says why. The folder is read again just before this question and just after the answer: if another request has arrived meanwhile, it goes to the next path instead of admitting.
   - **More than one:** it lists every request's fingerprint and asks you to type the first four characters of the one your page shows. Your own request may arrive after that list was shown, so after you type, the folder is read again and the four characters are matched against the fresh list. Exactly one match goes on: it shows that request's whole fingerprint and asks "Is that exactly the fingerprint your page shows? (yes/no)", and only **yes** admits it. No match admits nothing. Two or more matches admit nothing, and it says plainly that more than one request for this name starts the same way, that this can mean another program on this laptop sent one, which files they are, and what to do: delete the requests you did not make, make your passkey again on the page, and run `start` again. It never picks the newest silently. If the page does not show a fingerprint as yours (the page was reloaded), make the passkey again on the page.
   - A request file that cannot be used (unreadable, not a request the page makes, bad credential characters, another page address) is named in one line, with the note that you may delete it yourself; it is skipped when another request is fine, and stops the run when it is the only one.

   The passkey is made by your browser and device; this command never makes or uses one.
6. **The laptop's one helper identity.** If there is none yet: a key kept in the copy and a slip named `<name>-laptop-helper`, bound to this copy, with exactly the lines in `hooks.SLIP_LINES` (read from the code, so they follow it).
7. **Signing.** Your slip and the helper's slip are signed with the owner key in one passphrase prompt, then installed. The passphrase is read with `getpass` on the terminal (an empty one counts as one wrong try, three end the run); it is never in an argument, an environment variable, a file or a log, and the loaded key is dropped as soon as the signing is done. After you have made the key, the first run asks the passphrase once more here instead of holding the key in memory while it waits for your passkey.
8. **`up`.** Started only after both slips are installed (it reads slips only when it starts, so it never needs a restart), with the home's `shared/` and the helper's name, and waited for until its socket is there. One already running for this copy (its `state.json` says `"up": true` and `ps` shows `gatekeeper up` with this copy folder) is left alone.
9. **The hooks.** `hooks install` on the project, so every working folder of the project's repo gets them (`docs/hooks.md`); a folder that is no git repo gets just itself.
9a. **The standing sentence.** After the hooks, if the project's main working folder's `CLAUDE.md` does not already hold this sentence, `start` shows it with the file's path and asks once, "Add this sentence to PATH? (yes/no)" (with no such file: "Create the file and add this sentence to PATH? (yes/no)"):

    When the hooks tell you about a signed change, record in one line, with the say-back command they name, what the change means for your task.

   Why: a real helper records its own one-line reading of a signed change with `say-back` only when the project's instructions ask for it (0 of 4 real helpers without the sentence, 4 of 4 with it; `docs/evidence.md`, "Real helpers and saying it back"). Only `yes` or `y` adds it, as its own paragraph (a blank line first when the file does not end in one), touching nothing else and never twice; it says this changed a file in your repo, that helpers in other worktrees see it only once it is committed and in their checkout, and that you commit it yourself. Anything else adds nothing and prints one line on adding it by hand. The answer is kept in `start.json` as `say_back_sentence` (`added`, `declined` or `present`), so a second run asks nothing and changes nothing; a sentence already in the file (added by hand) is noticed as `present` and not asked about. Without a terminal it asks nothing and keeps nothing (it prints the sentence). `--stop` and `hooks uninstall` never touch `CLAUDE.md`. By hand: paste the sentence into the project's `CLAUDE.md` as its own paragraph and commit it.
10. **Ready.** The closing words say what is running: the app's address, `up` and the page server with their process ids, the copy folder, how many working folders have the hooks and in which mode, how to stop, and what a helper does next (below). The closing words say the app is ready for you to write and sign the idea's first version in New change when the copy has no signed Version yet, and that it is ready for the next change when it has one.

## What it never does
- It never asks for the passphrase more than once per run for signing, never stores it, and never signs with a key that has no passphrase.
- It never makes, holds or uses a passkey. Your browser makes it, and each signature needs your fingerprint, device password or PIN (`docs/passkeys.md`).
- It never signs a change for you and never writes a version: the first version of the idea is yours to write and sign in the app.
- It has no `--no-passphrase`, no software passkey and no test switch that signs for you. Its tests (`tests/test_start.py`) get what they need from a temporary `--home` and `--key`, a pseudo-terminal that types a test passphrase, and a software passkey posted to the page server the way the page posts it.
- It stops no program by name or pattern, and starts nothing in your project folder. What it does put in your project is what the hooks write (`docs/hooks.md`): `.claude/settings.local.json` and `.claude/relate-hooks/` in every working folder of the project's repo, and lines for them in each repo's `.git/info/exclude`. Everything else it keeps is in the home.

## Where it keeps things
Outside the project, in the home, which is `~/.local/share/relate-hackathon/<project folder name>-<8 hex of the project's absolute path>/` (or `--home DIR`):

| Path | What |
| --- | --- |
| `copy/` | the copy (`docs/gatekeeper.md`), its slips, its helper keys, its change log |
| `shared/` | the shared folder `up` syncs through |
| `logs/up.log`, `logs/pageserver.log` | what `up` and the page server print |
| `start.json` | the project's path, your name, the copy and helper names, the port, the owner key's path and the hook mode. No secret |
| `pageserver.json` | the page server's process id, port and whether it is up |

Every later run reads `start.json`, so you never retype an option. A run that is given a different name, key or port than `start.json` holds stops with one line.

## Running it twice
A second run with everything in place asks nothing, starts nothing, changes no file that exists (the same process ids, slips and settings file bytes) and prints the same closing words (but for the closing words, which follow whether a Version has been signed since). After a restart of the laptop (nothing running), the same command starts `up` and the page server again, on the same port, and asks nothing. The signed versions are still there: they are in the copy.

## Stopping
`start --stop` (with `--home DIR` if you used one). For the page server and for `up` separately, it reads the process id from its file, stops it only if the file says it is up and `ps -p PID -o command=` shows that program with this copy folder, and then sends `kill PID` (SIGTERM; `up` closes cleanly). If a check fails it stops that one not at all and says so. It never stops anything by name or pattern.

## What a helper does next
A helper's work is recorded only after it has taken a task. In its working folder it runs the line the closing words print (the real paths are in it):

```
python -m gatekeeper.hooks claim --copy DIR --choice PART_ID "task title"
```

`PART_ID` is the id of a live part of the product; `docs/hooks.md` ("Taking a task") says what the line records. The hooks give each helper what it has not heard when a person signs a change.

## A second person on a second laptop (described, not built)
`start` does not handle a second laptop: it makes a one-person kit whose shared folder is a folder on this laptop, and it makes its own owner key at first run. Two real laptops have never been run together with `start` or with any other part of the kit. What follows describes how a second laptop would join with the commands that exist; every step is run by hand, and one has no command yet. "Laptop 1" is the owner's (it holds `owner.key`); "laptop 2" is the second person's. All commands are `python -m gatekeeper ...` from the repo (`docs/gatekeeper.md` has each one's options).
1. **A shared folder both laptops reach** (a synced or network folder; `docs/sync.md`). Both laptops' `up` are given it as `--shared`.
2. **Laptop 1, the owner:** sends laptop 2 the public key `owner.pub` (public; the private key never leaves laptop 1) and the team's kinds file `kinds/team.toml`.
3. **Laptop 2, the second person:** runs `./setup`, then `copy-init DIR --name NAME-laptop --owner-pub owner.pub --kinds team.toml`. A copy accepts only slips signed by the key it was made with, which is why it needs laptop 1's `owner.pub` and not a key of its own.
4. **Laptop 2:** starts a page server on that copy by hand (`python -m gatekeeper.pageserver DIR --port N --person NAME`; no command wraps this outside `start`), opens it, and makes the passkey in New change. The page writes the request file to `DIR/admission/` and shows its fingerprint, worked out in the browser.
5. **Laptop 2:** `person-slip DIR NAME --from DIR/admission/NAME-FINGERPRINT.json OUT` writes the unsigned slip for the second person (it also makes their carrier key in `DIR/keys/`).
6. **Laptop 1, with the second person present:** `slip-sign OUT --key owner.key --kinds team.toml` (asks the passphrase, prints the passkey's fingerprint). The owner compares that fingerprint with the one laptop 2's page shows, in person, since this comparison is what binds the person to the key (`docs/slips.md`). Then `OUT` and `OUT.sig` go to laptop 2.
7. **The second laptop's helper slip: no command exists.** The helper `NAME-laptop-helper` needs its own key in laptop 2's copy and a slip with exactly the lines in `hooks.SLIP_LINES`, signed by the owner. `start` writes that slip through code in `start.py` that is not a command; the format is in `docs/slips.md` and the lines are `hooks.SLIP_LINES`. Until a command for this is built, it is made by hand or by a script.
8. **Every laptop:** `slip-install DIR OUT` for each signed slip (laptop 1 installs the second person's slips; laptop 2 installs those and also laptop 1's person and helper slips with their `.sig` files, copied over), because every copy must hold every person's slip. Then restart `up` wherever it runs: it reads slips only when it starts (`docs/app-writes.md`, "After the owner has admitted a person").
9. **Every laptop:** `up DIR --shared SHARED --helper NAME-laptop-helper`, and `python -m gatekeeper.hooks install PROJECT --copy DIR --person NAME --mode tell` in that laptop's project.

Not built: `start` for a joining laptop, sharing the owner's public key, a command for the helper slip, and restarting the other laptops' `up`.
