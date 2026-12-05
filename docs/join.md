# `join`: a second machine joins the team's record

`join` adds another machine to a team whose record already runs on one. The owner's machine prints one line; the other machine runs it; the owner compares one key id and confirms once. Before it, the same ground was eight steps by hand (`docs/start.md`, "A second person on a second laptop"). The code is `src/gatekeeper/join.py`; `join` at the repo root is a small script that runs it with the repo's own `.venv` and `src/`.

It joins a *machine* (a copy and a helper identity, with `up` and the hooks). With `--github` it also admits one person who signs with GitHub on that machine (below); a passkey person there is not built, so otherwise the machine's helpers record their work and the owner's page signs for the owner.

## The two commands

**On the owner's machine** (where `start` has run; it reads the home's `start.json`):

```
join invite [--home DIR] [--key PATH] [--name COPY] [--key-fingerprint FP] [--wait-seconds N]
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
3. Waits for its own helper slip, installing every slip pair that appears in `<shared>/slips/` with the slips piece's own code (`sync.exchange_slips`: its checks, then `copy.install_slip`); a pair that fails is named once and never installed (a slip signed by another owner fails here, since the copy checks it against the owner key from the code). When its own helper's slip is installed, naming this machine's key and copy, it starts `up` (`--shared <home>/shared --helper <copy>-helper`) so that it keeps running after the command ends, with its process id kept in the copy's `state.json`; installs the hooks in the project (`hooks install`; mode `tell` by default; `--person` defaults to the name in the copy name before `-m…`, else it asks); and prints the standing say-back sentence for the person to add to the project's `CLAUDE.md` themselves (`join` never writes that file). Then it prints "Ready", with the copy folder, `up`'s process id, the hooks' mode and how to stop.
4. Safe to run twice: nothing new is made, and `up` is started again if it is down. A wait that ends (Ctrl-C or `--wait-seconds`) says the same command carries on.
5. `join --stop` stops this machine's `up` by the stop rule in `CLAUDE.md` (the process id in `state.json`, only if it says `"up": true` and `ps -p PID -o command=` shows `gatekeeper up` with this copy folder, then `kill PID`) and nothing else.

The home is `~/.local/share/relate-hackathon/<project folder name>-<8 hex of the project's path>/` as for `start`, or `--home DIR`. A home that `start` made (the owner's) is never used to join. It keeps `copy/`, `shared/`, `logs/up.log` and `join.json` (the invite's number, the names, the mode; no secret).

## A person who signs with GitHub (`join CODE --github LOGIN`)

This is how a teammate who signs with GitHub joins, on her own Mac (for example Maya, who does not code): she installs the desktop app, signs in with GitHub there once, and from then on confirms a change with one click. The machine joins as before, and the same run also admits her as a person whose slip names her copy and her key (`docs/github-signin.md`). Without `--github` on either side, nothing here applies and `join` works as above.

**Her Mac:** `join CODE --github LOGIN [--person NAME]` (`--person NAME` is required with `--github`, one plain line if it is missing: the default (the name before `-m…`) is usually the owner's own name, which is taken. NAME must be a name nobody on the team has. If the owner refuses a name, run `join` again with another `--person NAME`: with `--github` a changed name is a retry, not a block, and the owner deletes the old request file as the refusal says). Besides the helper key it makes the person's carrier key in the new copy's `keys/` (reused, never replaced, on a second run), and the request carries three more fields: `person`, `person_key` (base64) and `github`. It prints the machine's key id as before and says: open the desktop app on this Mac, sign in with GitHub as LOGIN, and the owner will read your key's fingerprint to you by voice, video or in person. It waits for its helper slip and the person slip, then starts `up` and the hooks. The person key's private half never leaves her copy; the owner never holds it.

**The owner's machine:** `join invite` checks the three fields strictly (all or none; a login, a usable person name, a real public key); a bad request is named once and ignored, as any bad request. After the key-id yes it refuses a person name already in use (a person, copy, helper, request or slip) before anything is signed, then reads LOGIN's `Relate ` keys from GitHub the way `person-slip --github` does (the newest made in the last 30 minutes; `--key-fingerprint FP` picks one when the newest is older or there are several), shows its fingerprint (when the person's own slip is already installed in the owner's copy, from a first `join invite` that stopped halfway, it reads nothing and asks nothing more about her: nothing new is signed for her) and asks `Read this fingerprint to NAME by voice, video or in person ... Same? (yes/no)` (only `yes` or `y`). The comparison is with the fingerprint the person's app shows, by voice, video or in person, never from a chat or email message: it is what stops a key that someone else registered with a phished sign-in. It warns when `gh` says LOGIN cannot reach the project's repo (from the project folder's `origin`), then asks the owner key's passphrase **once** and signs the person's GitHub-form slip (version 1, no `github_from`, her carrier key, the new copy) together with the helper's slip, installs both and publishes both to `<shared>/slips/`. A machine that joined earlier without `--github` can add its person later: run `join CODE --github LOGIN --person NAME` on it again (the request is rewritten with the person; where the bridge only adds, delete the old request file in the owner's `joins/`), and `join invite --name COPY` on the owner's machine, which finds the machine already admitted and admits only the person: the same id question, the stop-the-helpers check, the GitHub read, the fingerprint question and one passphrase for the one slip. The joining side waits for that slip and says what it is waiting for if it gives up (its `up` keeps running as it was). Every refusal is one plain line, GitHub not reachable included (admission needs GitHub; signing later does not).

**Then, in the desktop app on her Mac:** the app finds the person slip in its copy whose `github_key` is its own key, signs her in as NAME, and each change she signs is one click on Confirm in the app's own Confirm window. Until the owner's slip arrives, the app shows the admit instructions.

## Git mode

When the owner started with `start --share git` (`docs/start.md`, "Git mode"), the team's plan travels on `relate/<copy>` branches of the project's own repo, and nothing else changes in the steps above:
- **Owner:** `join invite` prints a code that also carries the transport and the repo address (the line it prints says so), and checks first that its bridge is running (if not, one line: run `start` again, which starts it). It reads the joiner's request as ever from `<shared>/joins/<copy>.json`; the bridge puts it there from the joiner's branch. For a GitHub person it applies the collaborator rule before reading any key: refused unless `gh api repos/OWNER/REPO/collaborators/LOGIN` answers 204 (with no `gh` logged in, one line and only a typed `yes` carries on; off github.com no check, said once). The key-id and fingerprint questions are the same.
- **Teammate:** in a clone of the same repo, `~/Relate/join CODE`. The project's `origin` must name the code's repo: only the owner and repo name are compared, from any spelling (`https://`, `git@host:owner/repo`, an ssh alias). A different repo is one plain line and nothing is made. The same owner and repo name at different hosts (an ssh alias that only `~/.ssh/config` knows) shows both addresses and goes on only on a typed `yes`. After that check the machine uses **its own** `origin` (not the owner's spelling) for everything: the name check, the bridge and `join.json`, and gives the bridge the project's own git settings (`core.sshCommand`, `url.*.insteadOf`, `credential.*`, `http.*` from its `.git/config`), read once at the first `join`, shown in plain words (`credential.*` and `http.*` values only as "set", never printed) and kept in `join.json` as `git_config` beside the address; later runs use the kept ones and only note a change. The bridge receives them privately: in a file of mode 0600 in the home (`bridge-git.conf`, given as `--git-config-file`), never on its command line. On the first run only (a rerun never looks, so a junk commit cannot stop a restart) it fetches and, if `relate/<copy>` is on the remote with a last commit that names another home, shows that and asks to type `yes` to carry on (anything else makes nothing). It then makes the copy and the request, **starts the bridge before it waits for its slips**, and installs the owner's slips as they arrive by the owner's branch. `join --stop` stops `up` and the bridge by the stop rule (waiting up to 30 seconds for the bridge to end). A second `join` changes nothing, and starts the bridge again if it died (after waiting for an old one that is still exiting).
- The costs (GitHub reachable, a few seconds more to hear, push events, what the branches show) are in `docs/sync.md`, "Git mode".

## The code

`rj1.<owner public key>.<sha256 of kinds.toml>.<new copy name>.<invite id>.<check>`: plain copy-pasteable text with dots between six parts, and nothing else in it.

| Part | What |
| --- | --- |
| `rj1` | the format version |
| owner public key | the 32 bytes of the owner's public key, in base64url without padding (the same bytes `keys.save_public_key` writes to `owner.pub`, in a spelling that has no `/`, `+` or `=` to break a paste) |
| kinds SHA-256 | the fingerprint of the copy's `kinds.toml`, so the joining repo can check it is at the same commit |
| copy name | the new copy's name |
| invite id | 16 random hex characters, so a request answers this invite |
| `rj2` | git mode: the same six parts, and the invite part reads `<invite id>:git:<repo address in base64url>`. A reader that knows only `rj1` refuses it as "a different version of join"; this code still reads `rj1` codes, which folder mode keeps making |
| check | the first four hex characters of the SHA-256 of everything before it; it catches a cut or mistyped code, and is no protection against a forged one |

## What travels, and how

- **The code** goes from the owner to the other machine directly (a chat message, or typed). It is the only thing that carries trust.
- **Everything else goes through the shared folder** (`<home>/shared` on each machine), filled between machines by the bridge in `tools/shared-bridge/` (rsync over ssh) or by any synced folder: `<copy>.jsonl` (each copy's own records, `docs/sync.md`), `slips/<helper>.v<version>.<digest>.toml` and `.toml.sig` (owner-signed slips, only ever added, never changed, written by a temporary file and `os.replace`) and `joins/<copy>.json` (a joining machine's unsigned request, written only by that machine). Everything in the shared folder is untrusted.

## The two trust checks

1. **The owner's key in the code.** The joining copy trusts only slips signed by the key in the code, and `copy.install_slip` verifies each slip against it. Anyone who can change the code can choose which owner the new machine trusts; that is why the code travels directly from the owner. A machine that was given a wrong code ends up in a team of its own that nobody admits it to: it never becomes ready.
2. **The key id, confirmed by the owner.** Anyone who can write into the shared folder can write a join request. The owner's machine works out the key id from the key in the request and asks the owner whether the joining machine shows that id; only a yes, and a request that is the same bytes after the answer, produces a signed slip. The slip holds the key the owner confirmed, so a swapped request cannot get a slip for its own key. For a GitHub request the id covers more than the helper key: it is worked out from the helper key, the person's name, her carrier key and her GitHub login together (16 hex characters of the SHA-256 of their canonical join, in four groups of four), the joining machine prints it, and the owner's first question shows it beside the person's name and login. A request whose `person_key` was swapped on the way therefore shows another id and is refused at that question (and a request that states an id other than its own fields give, or whose `person_key` is the helper's key, is ignored). The joining machine in turn starts only when the owner's slips name its own keys and copy.

What the owner admits is a machine's helper: a slip with exactly the lines the hooks need (`hooks.SLIP_LINES`), bound to one copy; and, for a request that carries `github`, also the person: a GitHub-form slip for her name, naming the new copy and her carrier key. For a GitHub request `join invite` first says to stop the helpers and looks for ones working in the project (`start.check_helpers`, as `add-person` does), as for any admission of a person.

## What never leaves the owner's machine

The owner's private key and its passphrase. `join invite` reads the key only to sign, after the passphrase is typed on the terminal, and lets it go straight after; the passphrase is never in an argument, an environment variable, a file or a log. The joining machine has no owner key and never asks for one. Its helper's private key stays in its copy's `keys/`.

## macOS and Linux

Both: the commands use `ps`, `kill` and the shared folder only (no `lsof`, no browser). The script needs the repo's `.venv` (`./setup`), as `start` does.

## What it does not do

- **A passkey person on the joining machine** (a passkey, a page server there): not built; only the GitHub person above is. `docs/start.md` and `docs/slips.md` describe admitting a person by passkey.
- **Three or more machines:** each joins the same way: run `join invite` again (it picks the next name), send that code, confirm. Every machine must hold every slip; a running `up` takes in the slips for machines admitted after it started by itself.
- It does not move files between machines; the shared folder's bridge does.
- It does not edit the project's `CLAUDE.md` or `README.md`.
