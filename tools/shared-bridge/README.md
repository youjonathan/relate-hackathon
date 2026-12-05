# shared-bridge

Keeps two machines' shared folders in step, so a Mac and one other machine (another Mac or a Linux machine) can swap the team's records. Each machine runs its own copy behind its gatekeeper (`up`), which swaps records through a local folder `<home>/shared` (`docs/sync.md`). This bridge runs on the Mac and copies files between the Mac's shared folder and the other machine's, over `ssh` with `rsync`. Two local folders work too (for tests, or for folders a sync service already shares).

```
python3 tools/shared-bridge/bridge.py LOCAL_SHARED REMOTE_SHARED --mine COPY[,COPY...] [--every SECONDS] [--log FILE] [--once] [--ssh-option OPT ...]
python3 tools/shared-bridge/bridge.py LOCAL_SHARED git:URL --mine COPY[,COPY...] --git-store DIR --home-id ID --owner-pub PATH [--python PATH] [--every SECONDS] [--log FILE] [--once]
```
The second line is git mode (below): the other side is a branch set in a git repository the team already shares.

`REMOTE_SHARED` is `host:/absolute/path` (or `user@host:/absolute/path`; no spaces in the path) or a local folder. `--mine` names the copies whose `<copy>.jsonl` lives on this side; every other copy's file lives on the remote side. It runs with the `.venv` Python or a plain `python3` (standard library only). It prints `pid N` at start.

## What travels
- `<copy>.jsonl`: only from the side where that copy lives to the other side.
- `slips/<helper>.v<version>.<digest>.toml` and `.toml.sig`: both ways, add-only. A file the other side already has is never replaced; if the bytes differ, a warning is logged once.
- `joins/<copy>.json`: like `<copy>.jsonl`, only from the side where that copy lives (the side `--mine` names for the Mac's copies; every other copy lives on the remote side) to the other side, replacing the other side's file when its bytes differ. A request on the far side is never copied back over the side where its copy lives, so a file planted there changes nothing. A machine that joins again with a new key rewrites its own request on its own side, and the new one travels. The bridge keeps no memory of earlier rounds.

## What never travels
Anything else: other file names, other folders, folders inside `slips/` or `joins/`, symlinks (never followed, and a symlinked `slips` or `joins` folder is skipped), copy folders (`copy.toml`, `keys/`, `start.json`). Nothing is ever deleted. The bridge refuses to start if either path is not a folder or holds `copy.toml`, `keys/` or `start.json`, and stops copying if one appears later. Each file lands whole (rsync's temporary file, then rename; in local mode a temporary file, then `os.replace`), so a reader never sees half a file.

## Nothing is trusted
The bridge does no checking of its own. Every copy re-checks every record and slip that arrives (signatures, slips, the waiting rule). A tampered file on the wire or on the other machine is refused or stopped by the receiving copy, the same as in a local folder.

## Setting up ssh key login (Mac to the other machine)
```
ssh-keygen -t ed25519            # if you have no key yet
ssh-copy-id user@host            # or add ~/.ssh/id_ed25519.pub to ~/.ssh/authorized_keys there
ssh -o BatchMode=yes user@host true   # must succeed with no password prompt
```
The bridge always passes `-o BatchMode=yes -o ConnectTimeout=10`; add more with `--ssh-option` (for example `--ssh-option "IdentityFile=~/.ssh/relate"` or `--ssh-option "-p 2222"`).

## What the other machine needs
`rsync` (the bridge says so on stderr and in its log when it is missing, and exits 1), `python3` (3.8 or later, standard library only) and ssh access. The shared folder must exist there already. The bridge uses only rsync flags that Apple's `openrsync` and Linux rsync 3.x both accept (`-t`, `--files-from`, `-e`).

## The delay
A record waits for its own copy's `up` round (about 5 seconds to write the file), then the bridge's interval (default 2 seconds, plus the time to copy), then the other `up`'s round (about 5 seconds to read it): roughly 12 seconds end to end at the defaults.

## The log
One JSON line each: a round (`t`, `pulled`, `pushed`, `bytes`, `seconds`), a clock reading (`t`, `offset_s`, `rtt_s`; every 30 seconds over ssh, once in local mode with offset 0), a warning. Only file names, sizes and times are written. A failed round (network down) is logged and the next round tries again. `offset_s` is the other machine's clock minus this one's.

## Stopping it
Ctrl-C, or `kill <the pid it printed>` (SIGTERM). Both stop it cleanly. `--once` runs one round and exits (0 done, 1 refused or failed).

## A sync service instead
Dropbox, Syncthing or a similar folder service can do the same job: put only the shared folder on it, never a copy folder (`copy.toml`, `keys/`, the store).

## Git mode
`REMOTE_SHARED` given as `git:<url>` (any address `git` takes: `git:https://github.com/team/pantry-weekend`, `git:git@github.com:team/pantry-weekend.git`, `git:file:///path/to/bare.git` for tests) makes the bridge talk to a git repository instead of a second folder, so laptops hear each other through GitHub with no shared folder, rsync or ssh. It uses your own git login (the credential helper or ssh key you already use for that repo); an address that holds a login or password (`https://user:token@...`) is refused. Arguments, all required in git mode:
- `--git-store DIR`: a bare repository the bridge keeps (it makes it; no working folder, hooks off with `core.hooksPath=/dev/null`, the address is never written into it). The bridge also writes `relate-state.json` there.
- `--home-id ID`: this home's random id (8 to 64 letters, digits, `-`, `_`), made once and kept by the caller. Every commit the bridge pushes names it.
- `--owner-pub PATH`: the team's owner public key. A slip is written to the folder only after `src/gatekeeper/slipcheck.py` (run with `--python`, default the kit's `.venv/bin/python`, else this Python) says its name's hash matches the file and its signature verifies with this key.
- `--mine`: as before, the copies on this laptop. `--every` defaults to 5 seconds in git mode.

What it does each round: one `git fetch` of every `relate/*` branch; reads them (below); then, for each of its own copies, builds a tree of that copy's files and, only when that tree differs from the tree on the remote's `relate/<copy>`, force-pushes one orphan commit to `relate/<copy>` (a commit with no parent, replaced each time). Nothing is pushed to any other branch.

- Own branch `relate/<copy>` holds: `<copy>.jsonl`, `joins/<copy>.json`, and every whole slip pair in this folder's `slips/`.
- Read from every other `relate/X`, by exact name and only from plain files (mode 100644; no link, no executable) under a size cap (`<X>.jsonl` 64 MB, a request 64 KB, a slip 64 KB, a signature 1 KB): `X.jsonl` and `joins/X.json` (the writer's latest replaces the local file, as in the other modes) and `slips/*.toml` with `.toml.sig` (add-only, written after the check above; a pair that fails is skipped and not remembered by name, so the real pair from another branch is still taken). Anything else in a branch (an extra file, a link, a folder, an odd branch name such as `relate/a/b`) is named once in the log and never written. Slips are written before records every round. Nothing is ever deleted locally.
- The branch of another home: the bridge never force-pushes over a `relate/<copy>` whose last commit names another home id when it has never pushed that branch itself (so a second home cannot take a copy name); it says so in one line.
- Nothing stops for good. Junk pushed onto your `relate/<copy>` is replaced at your next round (the round is counted in `overwritten_rounds` and `overwritten_by_copy` in `relate-state.json`, and warned every time); a deleted branch is pushed again; an unreachable remote or a refused push (also a force-push refused by a branch or organisation rule) is one plain line in the log, work stays local, and the next round tries again. `--once` exits 1 after such a round.
- `relate-state.json` (in `--git-store`): `home_id`, `rounds`, `pushes`, `unchanged_skips` (rounds where the trees matched and nothing was pushed), `overwritten_rounds`, `overwritten_by_copy`, `deleted_rounds`, `last_error`.
- Costs and what the repo's owner should know: `docs/sync.md`, "Git mode". Tests: `tests/test_shared_bridge_git.py` (real git, a local bare repo as the remote; no network).

## Three or more machines
One bridge per pair, all from one hub machine, with `--mine` naming the copies on the hub side. Not tested.
