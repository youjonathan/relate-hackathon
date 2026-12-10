# `join`: a second machine joins the team's record

`join` adds another machine to a team whose record already runs on one. The owner's machine prints one line; the other machine runs it; the owner compares one key id and confirms once. Before it, the same ground was eight steps by hand (`docs/start.md`, "A second person on a second laptop"). The code is `src/gatekeeper/join.py`; `join` at the repo root is a small script that runs it with the repo's own `.venv` and `src/`.

It joins a *machine* (a copy and a helper identity, with `up` and the hooks). With `--github` it also admits one person who signs with GitHub on that machine (below); a passkey person there is not built, so otherwise the machine's helpers record their work and the owner's page signs for the owner.

## The two commands

**On the owner's machine** (where `start` has run; it reads the home's `start.json`):

```
join invite [--home DIR] [--key PATH] [--name COPY] [--github LOGIN --person NAME] [--key-fingerprint FP] [--wait-seconds N]
```

1. Checks the new copy's name: lowercase letters, digits and hyphens, starting with a letter, **at most 23 characters** (a longer name cannot be played back by `gatekeeper.session`), not this machine's own copy, and not used by any record file (`*.jsonl`), join request or slip in the shared folder, any slip in the copy, or an invite already made. Default name: `<person>-m2`, then `-m3` and so on; when that would be over 23 characters it stops with one line saying so and to give `--name NAME`, and makes nothing (an invite of this machine's that nobody has been admitted under yet is carried on instead of skipped).
2. Makes sure the copy's own slips (the person's and the laptop helper's, and any admitted earlier) are in `<shared>/slips/`.
3. Prints one line for the other machine, `~/Relate/join CODE` (the script's path spelled from the owner's home; the full path when the repo is not under it; the code itself is unchanged), which the other machine runs with the path to its own Relate folder in front of `join`, and says plainly that the code must reach the other machine **from the owner directly** (a chat message, or typed in): whoever controls the code chooses which owner the new machine trusts. The invite is kept in the home's `join.json` (no secret), so running the command again with the same name carries on with the same code.
4. Waits for `<shared>/joins/<copy>.json` (Ctrl-C, or `--wait-seconds N` (default 1200), ends the wait with a line saying that the next `join invite --name COPY` carries on). A request that names another invite, copy or kinds file, or whose key id is not its own key's, is named once and ignored. When a good one arrives it works out the key id **from the key in the file** and asks, for example: "The machine maya-m2 should show the key id 1a2b 3c4d 5e6f 7a8b. Does it? (yes/no)". It reads the file again right after the answer; if it changed, nothing is admitted. Anything but `yes` or `y` admits nothing.
5. On yes: asks the owner key's passphrase (the way `start` does: `getpass`, three tries, the key dropped straight after signing), writes the slip for helper `<copy>-helper` (version 1, the `key` and `copy` lines and exactly `hooks.SLIP_LINES`), signs its exact bytes, installs it in the owner's copy (`copy.install_slip`) and puts the signed pair in `<shared>/slips/` under the same file names. The `up` running on the owner's machine takes the new slip in by itself within one sync round (`docs/sync.md`, "Slips"); nothing is restarted. Running it again for an admitted copy admits nothing new and says so.

**On the joining machine**, in the project's folder (the project is the repo's main working folder, as `start` works it out; the project's code must be at the same commit as the owner's):

```
join CODE [--home DIR] [--person NAME (required with --github)] [--github LOGIN] [--mode record|tell|stop] [--wait-seconds N]
join --stop [--home DIR]
```

1. Reads CODE and checks the repo's `kinds/team.toml` SHA-256 against the code's; if they differ it stops with one line (run the same commit as the owner's machine) and makes nothing. It never makes or reads an owner key, has no page server and makes no passkey. A home that already holds a copy of another team (another owner key), another name or another kinds file is refused and left as it is.
2. Makes the copy named in the code (as `copy-init` does, with the owner's public key from the code and the repo's `kinds/team.toml`), the helper's key in the copy (it never leaves the copy's `keys/`), and `<shared>/joins/<copy>.json` (fields: `copy`, `helper`, `key`, `key_id`, `kinds_sha256`, `invite`, `made_at` in UTC), by a temporary file and `os.replace`. It prints "Tell the owner this machine's key id: XXXX XXXX XXXX XXXX".
3. Waits for its own helper slip, installing every slip pair that appears in `<shared>/slips/` with the slips piece's own code (`sync.exchange_slips`: its checks, then `copy.install_slip`); a pair that fails is named once and never installed (a slip signed by another owner fails here, since the copy checks it against the owner key from the code). When its own helper's slip is installed, naming this machine's key and copy, it starts `up` (`--shared <home>/shared --helper <copy>-helper`) so that it keeps running after the command ends, with its process id kept in the copy's `state.json`; installs the hooks in the project (`hooks install --shared`; mode `tell` by default; `--person` defaults to the name in the copy name before `-m…`, else it asks); and prints the standing say-back, decide and note sentences (`start.SAY_BACK_SENTENCE`, `start.DECIDED_SENTENCE`, `start.NOTE_SENTENCE`, `docs/start.md` step 9a) for the person to add to the project's `CLAUDE.md` themselves (`join` never writes that file; a sentence the file already holds is said to be there instead). Either way it then syncs the `room` status line in each working folder on this laptop (`docs/hooks.md`, "The status line"), which is never committed. It never changes a committed shared hooks file: on a clone that already has the launcher and `.claude/settings.json` with our entries it writes only this clone's kit file, in the git common folder, and prints no commit note, and when those files do not match the code and this run's switches (they have fewer moments than this laptop's switches want, or more) it prints one line saying so: the next `start` run with these switches rewrites the committed files, and until then helpers there run the moments the files have. It writes the shared files only when they are missing, and then prints the note "Commit these files in <folder>: ..." (`docs/hooks.md`, "The shared install"). Then it prints "Ready", with the copy folder, `up`'s process id, how many working folders of the project the hooks cover now and in which mode, a line "not covered yet: <folders> (it gets the hooks once it takes the commit that has the shared files)" when a working folder is on a commit without them, and how to stop.
4. Safe to run twice: nothing new is made, and `up` is started again if it is down. A wait that ends (Ctrl-C or `--wait-seconds`) says the same command carries on.
5. `join --stop` stops this machine's `up` by the stop rule in `CLAUDE.md` (the process id in `state.json`, only if it says `"up": true` and `ps -p PID -o command=` shows `gatekeeper up` with this copy folder, then `kill PID`) and nothing else.

The home is `~/.local/share/relate-hackathon/<project folder name>-<8 hex of the project's path>/` as for `start`, or `--home DIR`. A home that `start` made (the owner's) is never used to join. It keeps `copy/`, `shared/`, `logs/up.log` and `join.json` (the invite's number, the names, the mode; no secret).

## A person who signs with GitHub (`join CODE --github LOGIN`)

This is how a teammate who signs with GitHub joins, on her own Mac (for example Maya, who does not code): she installs the desktop app, signs in with GitHub there once, and from then on confirms a change with one click. The machine joins as before, and the same run also admits her as a person whose slip names her copy and her key (`docs/github-signin.md`). Without `--github` on either side, nothing here applies and `join` works as above.

**Her Mac:** `join CODE --github LOGIN [--person NAME]` (`--person NAME` is required with `--github`, one plain line if it is missing: the default (the name before `-m…`) is usually the owner's own name, which is taken. NAME must be a name nobody on the team has. If the owner refuses a name, run `join` again with another `--person NAME`: with `--github` a changed name is a retry, not a block, and the owner deletes the old request file as the refusal says). Besides the helper key it makes the person's carrier key in the new copy's `keys/` (reused, never replaced, on a second run), and the request carries three more fields: `person`, `person_key` (base64) and `github`. It prints the machine's key id as before and says: open the desktop app on this Mac, sign in with GitHub as LOGIN, and the owner will read your key's fingerprint to you by voice, video or in person. It waits for its helper slip and the person slip, then starts `up` and the hooks. The person key's private half never leaves her copy; the owner never holds it.

**The owner's machine:** `join invite` checks the three fields strictly (all or none; a login, a usable person name, a real public key); a bad request is named once and ignored, as any bad request. After the key-id yes it refuses a person name already in use (a person, copy, helper, request or slip) before anything is signed, then reads LOGIN's `Relate ` keys from GitHub the way `person-slip --github` does (the newest made in the last 30 minutes; `--key-fingerprint FP` picks one when the newest is older or there are several), shows its fingerprint (when the person's own slip is already installed in the owner's copy, from a first `join invite` that stopped halfway, it reads nothing and asks nothing more about her: nothing new is signed for her) and asks `Read this fingerprint to NAME by voice, video or in person ... Same? (yes/no)` (only `yes` or `y`). The comparison is with the fingerprint the person's app shows, by voice, video or in person, never from a chat or email message: it is what stops a key that someone else registered with a phished sign-in. It warns when `gh` says LOGIN cannot reach the project's repo (from the project folder's `origin`), then asks the owner key's passphrase **once** and signs the person's GitHub-form slip (version 1, no `github_from`, her carrier key, the new copy) together with the helper's slip, installs both and publishes both to `<shared>/slips/`. A machine that joined earlier without `--github` can add its person later: run `join CODE --github LOGIN --person NAME` on it again (the request is rewritten with the person; where the bridge only adds, delete the old request file in the owner's `joins/`), and `join invite --name COPY` on the owner's machine, which finds the machine already admitted and admits only the person: the same id question, the stop-the-helpers check, the GitHub read, the fingerprint question and one passphrase for the one slip. The joining side waits for that slip and says what it is waiting for if it gives up (its `up` keeps running as it was). Every refusal is one plain line, GitHub not reachable included (admission needs GitHub; signing later does not).

**Then, in the desktop app on her Mac:** the app finds the person slip in its copy whose `github_key` is its own key, signs her in as NAME, and each change she signs is one click on Confirm in the app's own Confirm window. Until the owner's slip arrives, the app shows the admit instructions.

**A second project on the same Mac (the switch `github_keep`).** With the switch on, the app keeps the person's GitHub permission and her key for every project on her Mac, so joining another project needs no GitHub step on her side: only that project's `join CODE --github LOGIN --person NAME`. Her key is then older than 30 minutes, so the new team's owner runs `join invite --name NAME --key-fingerprint "<the four groups of four hex characters her app shows>"` (a plain `join invite` is refused after the key id answer, with a line that names `--key-fingerprint`), answers yes to the key id and to "Same? (yes/no)" after comparing the fingerprint with her by voice, video or in person, and types the owner key passphrase (`docs/github-signin.md`, "Keeping the GitHub permission").

## Made in the app, finished in Terminal (the switch `invite`)

With the switch `invite` on (`CLAUDE.md`, "The invite switch"), the owner makes the invite in the app instead of in Terminal: "Invite a teammate" under the Laptops list takes a name and, for a person who signs with GitHub, her GitHub login. The app answers with the line to send, with a Copy button, and shows each invite's state: waiting (nothing has come back), asked (the teammate's request has arrived, with its key id) or admitted. The routes are `GET` and `POST /api/invite` (`docs/page-data.md`, `docs/app-writes.md`); the work is `src/gatekeeper/invites.py`, which writes the invite into the home's `join.json` exactly as `join invite` does before it waits.

**Two writers, one file.** The page server and a waiting `join invite` both write `join.json`; each takes an exclusive lock on `join.json.lock` beside it around read-and-write and writes through a temporary name of its own, so neither loses the other's invite. `join invite --github LOGIN --person NAME` checks the person name (a name a person can have, and not the copy's name or its helper's) before it prints the line, with the checks the teammate's `join` makes.

**What never passes through the page:** the page server holds no key and never opens the owner key. The key-id yes, the GitHub fingerprint yes and the owner key's passphrase stay in Terminal, on the owner's laptop, in `join invite --name NAME`.

**Which command is which.** `join invite --name NAME` means three things, by what `NAME` is:

- *An invite made in the app (or earlier in Terminal) that nobody has been admitted under:* it is finished. It uses the same code, waits for the request if it has not arrived (as `join invite` waits) or reads it if it has, then asks the key-id yes, the fingerprint yes (when the invite has a GitHub login) and the passphrase. If the invite has a GitHub login, it is the one the request must come from.
- *A machine that already joined without `--github`* (the person-only path): `join invite --name NAME` once more, after the machine ran `join CODE --github LOGIN --person NAME`, admits the person; the helper's slip is not made again. No login is expected, so any login in the request is read as today.
- *A name nothing has used:* a new invite, as before.

**The person flags.** An invite for a person who signs with GitHub has a line that carries `--github LOGIN --person NAME` after the code, so her laptop gets a person as well as a helper (without them a joining laptop gets only a helper, and its person cannot confirm changes). The app makes that line when it is given a login; in Terminal, `join invite --github LOGIN --person NAME` does (both words, or neither; `--person` alone is refused). The login is kept with the invite. When the request arrives, `join invite` checks that its GitHub login is the one invited (compared without regard to case); a request from another login, or with none, is refused with one plain line and nothing is signed. In the app a person's name is also the name for her laptop's copy: the person cannot share a name with the copy that carries her, so the copy is `NAME-laptop`, as `start` names a new person's laptop (a refusal in one plain line if that name is taken), and the app shows that name and the exact `join invite --name` line to run.

**Steps for a team of two, from clone to the second laptop's helper hearing a change** (each action a person takes, the owner, Maya, inviting Noor who signs with GitHub):

| | Owner's laptop | Noor's laptop |
| --- | --- | --- |
| Before | 1 clone, 2 `./setup`, 3 `start`, 4 `join invite --name NAME` (prints a line with no person flags), 5 tell Noor the `--github` and `--person` words to add, 6 send the line, 7 key-id yes, 8 fingerprint yes, 9 passphrase: **9** | 1 clone, 2 `./setup`, 3 add the flags the owner told her, 4 run the line, 5 read her key id to the owner, 6 sign in with GitHub in the app: **6** |
| After, made in the app | 1 clone, 2 `./setup`, 3 `start`, 4 Invite a teammate in the app (name, login), 5 Copy and send the line, 6 `join invite --name NAME` in Terminal, 7 key-id yes, 8 fingerprint yes, 9 passphrase: **9** | 1 clone, 2 `./setup`, 3 run the line as sent, 4 read her key id to the owner, 5 sign in with GitHub in the app: **5** |
| After, made in Terminal | 1 clone, 2 `./setup`, 3 `start`, 4 `join invite --github LOGIN --person NAME`, 5 send the line, 6 key-id yes, 7 fingerprint yes, 8 passphrase: **8** | **5**, as above |

The owner's laptop keeps its nine steps when the invite is made in the app (the new first half is a form in place of a Terminal command and a message); the gain is that the line is right the first time and nobody has to know the flags. From Noor's second laptop's `up` starting, the helper hears a change in the same way as before: the change is signed, the record travels through the shared folder and the helper hears it (`docs/sync.md`).

## The code

`rj1.<owner public key>.<sha256 of kinds.toml>.<new copy name>.<invite id>.<check>`: plain copy-pasteable text with dots between six parts, and nothing else in it.

| Part | What |
| --- | --- |
| `rj1` | the format version |
| owner public key | the 32 bytes of the owner's public key, in base64url without padding (the same bytes `keys.save_public_key` writes to `owner.pub`, in a spelling that has no `/`, `+` or `=` to break a paste) |
| kinds SHA-256 | the fingerprint of the copy's `kinds.toml`, so the joining repo can check it is at the same commit |
| copy name | the new copy's name |
| invite id | 16 random hex characters, so a request answers this invite |
| check | the first four hex characters of the SHA-256 of everything before it; it catches a cut or mistyped code, and is no protection against a forged one |

## What travels, and how

- **The code** goes from the owner to the other machine directly (a chat message, or typed). It is the only thing that carries trust.
- **Everything else goes through the shared folder** (`<home>/shared` on each machine), filled between machines by the bridge in `tools/shared-bridge/` (rsync over ssh) or by any synced folder: `<copy>.jsonl` (each copy's own records, `docs/sync.md`), `slips/<helper>.v<version>.<digest>.toml` and `.toml.sig` (owner-signed slips, only ever added, never changed, written by a temporary file and `os.replace`) and `joins/<copy>.json` (a joining machine's unsigned request, written only by that machine). Everything in the shared folder is untrusted.

## The two trust checks

1. **The owner's key in the code.** The joining copy trusts only slips signed by the key in the code, and `copy.install_slip` verifies each slip against it. Anyone who can change the code can choose which owner the new machine trusts; that is why the code travels directly from the owner. A machine that was given a wrong code ends up in a team of its own that nobody admits it to: it never becomes ready.
2. **The key id, confirmed by the owner.** Anyone who can write into the shared folder can write a join request. The owner's machine works out the key id from the key in the request and asks the owner whether the joining machine shows that id; only a yes, and a request that is the same bytes after the answer, produces a signed slip. The slip holds the key the owner confirmed, so a swapped request cannot get a slip for its own key. For a GitHub request the id covers more than the helper key: it is worked out from the helper key, the person's name, her carrier key and her GitHub login together (16 hex characters of the SHA-256 of their canonical join, in four groups of four), the joining machine prints it, and the owner's first question shows it beside the person's name and login. A request whose `person_key` was swapped on the way therefore shows another id and is refused at that question (and a request that states an id other than its own fields give, or whose `person_key` is the helper's key, is ignored). The joining machine in turn starts only when the owner's slips name its own keys and copy.

What the owner admits is a machine's helper: a slip with exactly the lines the hooks need (`hooks.SLIP_LINES`), bound to one copy; and, for a request that carries `github`, also the person: a GitHub-form slip for her name, naming the new copy and her carrier key. For a GitHub request `join invite` first says to stop the helpers and looks for ones working in the project (`start.check_helpers`, as `start` does), as for any admission of a person.

## What never leaves the owner's machine

The owner's private key and its passphrase. `join invite` reads the key only to sign, after the passphrase is typed on the terminal, and lets it go straight after; the passphrase is never in an argument, an environment variable, a file or a log. The joining machine has no owner key and never asks for one. Its helper's private key stays in its copy's `keys/`.

## macOS and Linux

Both: the commands use `ps`, `kill` and the shared folder only (no `lsof`, no browser). The script needs the repo's `.venv` (`./setup`), as `start` does.

## What it does not do

- **A passkey person on the joining machine** (a passkey, a page server there): not built; only the GitHub person above is. `docs/start.md` and `docs/slips.md` describe admitting a person by passkey.
- **Three or more machines:** each joins the same way: run `join invite` again (it picks the next name), send that code, confirm. Every machine must hold every slip; a running `up` takes in the slips for machines admitted after it started by itself.
- It does not move files between machines; the shared folder's bridge does.
- It does not edit the project's `CLAUDE.md` or `README.md`.
