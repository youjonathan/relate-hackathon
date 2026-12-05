# shared-bridge

Keeps two machines' shared folders in step, so a Mac and one other machine (another Mac or a Linux machine) can swap the team's records. Each machine runs its own copy behind its gatekeeper (`up`), which swaps records through a local folder `<home>/shared` (`docs/sync.md`). This bridge runs on the Mac and copies files between the Mac's shared folder and the other machine's, over `ssh` with `rsync`. Two local folders work too (for tests, or for folders a sync service already shares).

```
python3 tools/shared-bridge/bridge.py LOCAL_SHARED REMOTE_SHARED --mine COPY[,COPY...] [--every SECONDS] [--log FILE] [--once] [--ssh-option OPT ...]
<kit>/.venv/bin/python tools/shared-bridge/bridge.py LOCAL_SHARED git:URL --mine COPY[,COPY...] --git-store DIR --home-id ID --owner-pub PATH [--python PATH] [--every SECONDS] [--log FILE] [--once]
```
The second line is git mode (below): the other side is a branch set in a git repository the team already shares.

`REMOTE_SHARED` is `host:/absolute/path` (or `user@host:/absolute/path`; no spaces in the path) or a local folder. `--mine` names the copies whose `<copy>.jsonl` lives on this side; every other copy's file lives on the remote side. It runs with the `.venv` Python or a plain `python3` (standard library only; 3.8 or later) in the folder and ssh modes. In git mode the slip check needs the kit's Python (3.11 or later, its `.venv/bin/python`): the bridge refuses to start with one plain line unless `--python` (default `<kit>/.venv/bin/python`, else the Python running the bridge) is 3.11 or later, so run the bridge with the kit's `.venv/bin/python` too. It prints `pid N` at start.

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
- `--git-config KEY=VALUE` (repeatable, optional): a git setting applied to every git command the bridge runs, for the project's own `core.sshCommand`, `url.<base>.insteadOf` (or `pushInsteadOf`), `credential.*` and `http.*`; any other key is refused at start (so a setting cannot turn hooks back on or add an alias).
- `--mine`: as before, the copies on this laptop. `--every` defaults to 5 seconds in git mode.

What it does each round, in this order: `git ls-remote` of the `relate/*` branches (only lowercase copy names are ever fetched; any other name, such as `relate/Alpha` beside `relate/alpha` or `relate/alpha/x`, is named once in the log and skipped, so names that differ only in case can never collide in the store's ref files on a case-insensitive disk); then, for each of its own copies, the **push first**: it builds a tree of that copy's files and, only when that tree differs from the tree on the remote's `relate/<copy>`, force-pushes one orphan commit to `relate/<copy>` (a commit with no parent, replaced each time). The push never waits on fetching or reading other branches, and never depends on a fetch succeeding. Only then does it fetch the other copies' branches whose commit changed (by exact name) and read them. Nothing is pushed to any other branch, except that a branch under `relate/<copy>/` (which would stop `relate/<copy>` from existing) is deleted by a separate push first.

- Own branch `relate/<copy>` holds: `<copy>.jsonl`, `joins/<copy>.json`, and every whole slip pair in this folder's `slips/`.
- Read from every other `relate/X`, by exact name and only from plain files (mode 100644; no link, no executable) under a size cap (`<X>.jsonl` 64 MB, a request 64 KB, a slip 64 KB, a signature 1 KB): `X.jsonl` and `joins/X.json` (the writer's latest replaces the local file, as in the other modes) and `slips/*.toml` with `.toml.sig` (add-only, written after the check above; a pair that fails is skipped, so the real pair from another branch is still taken). Anything else in a branch (an extra file, a link, a folder, an odd branch name such as `relate/a/b`) is named once in the log and never written. Slips are written before records every round. Nothing is ever deleted locally.
- Two homes using one copy name: copy names are kept unique when a copy is admitted; if two homes still share one, each pushes its own files every round and warns every round (`other_home_rounds` in the state and a line in the log) that the remote branch's last commit names another home, so the fight is visible, never silent.
- What can still delay it, and for how long: a person or helper with push access can push junk branches, or loop pushes onto your branch, and a laptop may then hear old or junk files between its writer's rounds, for as long as the loop runs (no limit; it never changes the plan). Many junk branches slow hearing a new copy, within these limits per round: at most 64 other branches looked at and 16 fetched. Only copies named in installed (owner-checked) slips go first, never join requests or anything else a branch holds; then branches that changed; then the one looked at longest ago. A quarter of the slots always go to the branches looked at longest ago (16 of the 64 reading slots, 4 of the 16 fetch slots), whatever junk exists, so with N branches every branch is fetched and read within ceil(N / 4) rounds (18 rounds, about 90 seconds at the default 5-second round, for 71 branches that all change every round; 5 rounds, about 25 seconds, when the junk branches do not change) plus git's own time. Slip checks: at most 20 new ones a round, spent one branch at a time in turn, the branches of copies named in installed slips and pairs under installed helpers first (that group takes turns round by round too, not always in name order), so a real new slip on such a branch is checked in the round it is read (one round when it is the first unchecked pair there; each further unchecked pair on that branch waits one more round at worst) and a real slip on any other branch within ceil(B / 20) rounds when B branches hold unchecked pairs. A pair whose file name's digest is not its bytes' digest costs no check. Check results are kept on disk in `relate-slipcache.json` by file name and contents; the oldest are dropped past 4000, never the result for a pair exactly as it is on this disk (so the file cannot outgrow 4000 plus the pairs on disk). A branch whose fetch fails or times out is skipped for the next 1, 2, 4 ... up to 32 rounds (`fetch_backoff` in the state: rounds left); every try counts as a look, so a branch that cannot be fetched goes to the back of the line, and a backed-off branch takes no slot, the reserved ones included. A local slip whose bytes do not match the digest in its own name is replaced by the real one when it arrives. A round that hits a limit or takes over 30 seconds is reported in `relate-state.json` (`skipped_last_round`, `last_slow_round`, `slow_rounds`) and in the log; what was left is taken in later rounds.
- Nothing stops for good. Junk pushed onto your `relate/<copy>` is replaced at your next round (counted in `overwritten_rounds` and `overwritten_by_copy`, only when the remote's files differ from yours, and warned every time); a deleted branch is pushed again; an unreachable remote or a refused push (also a force-push refused by a branch or organisation rule) is one plain line in the log, work stays local, and the next round tries again. `--once` exits 1 after such a round. Your own file that is over its size cap or not a plain file is not shared and is named in `own_files_skipped` and the log.
- A bad value in `relate-state.json` (anything but a whole number, in a count) is reset to zero with one line in the log; the bridge still starts.
- Stopping: SIGTERM or Ctrl-C ends any running git or slip-check child at once (its whole process group; SIGKILL after 3 seconds if it will not go) and the bridge exits within a few seconds, not at the end of the round. A lock file a killed git left in the store is removed at the next start when it is over 10 minutes old.
- ssh: your own `core.sshCommand` (git config) or `GIT_SSH_COMMAND` is used as it is; only when neither is set does the bridge use `ssh -o BatchMode=yes -o ConnectTimeout=10`.
- `relate-state.json` (in `--git-store`): `home_id`, `rounds`, `pushes`, `unchanged_skips` (counted per copy per round: the trees matched and nothing was pushed), `overwritten_rounds`, `overwritten_by_copy`, `deleted_rounds`, `other_home_rounds`, `slow_rounds`, `fetch_backoff`, `last_round_seconds`, `skipped_last_round`, `last_slow_round`, `own_files_skipped`, `last_error`.
- Costs and what the repo's owner should know: `docs/sync.md`, "Git mode". Tests: `tests/test_shared_bridge_git.py` (real git, a local bare repo as the remote; no network).

## Three or more machines
One bridge per pair, all from one hub machine, with `--mine` naming the copies on the hub side. Not tested.
