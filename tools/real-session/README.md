# tools/real-session

The written protocol for the before-and-after test with real Claude Code helpers on two machines, the throwaway project they work on, their prompts, and the script that scores a run.

- `PROTOCOL.md`: the design, the exact words that are signed, the timeline, the evidence a run must save, the measures and the lines the report must carry. Read it first.
- `project/`: the Pantry Weekend template (standard library only). The runner copies it into a fresh git repo for each run. It is not part of this repo's code and `pytest` does not collect it (`pyproject.toml` has `testpaths = ["tests"]`).
- `prompts/`: one file per helper and step; the runner fills `{{CLAIM}}`.
- `score.py`: `python tools/real-session/score.py RUN_DIR [RUN_DIR2]` prints the measures for one run, or two side by side with the difference, and writes `score.json` beside each. A rehearsal is scored alone.
- `run.py` (with `machines.py`): the runner. One run per call, from fresh copies and a fresh project, carrying out `PROTOCOL.md` and saving `RUN_DIR` as it says, then running `score.py` on it:

  ```
  .venv/bin/python tools/real-session/run.py RUN_DIR --mode record|tell --signer stand-in|person \
      --other local:/abs/folder | ssh:user@host:/abs/base  [--ssh-option Key=Value ...] [--model MODEL] [--claude CMD] [--rehearsal] \
      [--port N] [--time-scale F] [--save-session FOLDER] [--dry]
  ```

  Run it with the repo's own `.venv` python (`--dry` and the refusals need only `python3`). It refuses, with one line and nothing made, any path under `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`, port 8770 (the default port of person mode is 8781) and a RUN_DIR or local `--other` folder that is not empty. `--signer stand-in` signs the three versions through `up`'s socket with the repo's software passkey (no browser, no page server); `--signer person` prints the lines for the person to run in their own Terminal (`start`, `join invite`) and a card with every word to type in New change, and waits. The other machine is a second folder on this Mac (`local:`) or a machine reached over `ssh -o BatchMode=yes` (`ssh:`; the repo's tracked files at the current commit are copied to `BASE/repo` with `git archive` and `./setup` runs there once). `--dry` prints every step and card and makes nothing. `--time-scale F` multiplies every wait of the timeline (tests only; recorded in `run.json` `notes`). Exit 0 done, 1 refused or failed, 2 stopped by the protocol's abort rule (what there is is saved, `notes` says so, the run is not scored). It stops what it started by process id and names any process still naming RUN_DIR in `notes`.
- `--ssh-option Key=Value` (repeatable, `ssh:` only) adds an ssh option for the other machine, such as `Port=N`, `IdentityFile=PATH`, `IdentitiesOnly=yes`, `UserKnownHostsFile=PATH`, `StrictHostKeyChecking=accept-new`. The runner passes the same options to every ssh call, every rsync `-e` and the bridge it starts (the bridge's own `--ssh-option`). It is the one way to reach a machine on another port or with its own key; `modal_machine.py up` prints the exact options.
- `modal_machine.py`: makes, checks and ends the other machine as a Sandbox in his own Modal workspace; see "The other machine on Modal" below.
- `helper.py`, `standin_claude.py`, `evidence.py`: the parts the runner calls (one `claude -p` per helper, a stand-in for it, and the evidence readers).
- Tests: `tests/test_real_session_score.py` (synthetic evidence; no model, no clock, no network); `tests/test_real_session_parts.py`; `tests/test_real_session_run.py` (the refusals, the dry run, the words against `PROTOCOL.md`, the ssh machine through a stand-in `ssh`, and two whole runs with stand-in helpers; the whole runs are marked `realtime`: `.venv/bin/python -m pytest -m realtime tests/test_real_session_run.py`).

The runner and its tests make no model call; a real run costs model use only through the `claude` the helpers start.

## More about a run
- RUN_DIR lives outside the repo. It holds the raw transcripts and the throwaway owner key and passkey of the run; none of that is ever committed. Only scored counts and cleaned excerpts are.
- On an ssh machine `BASE/repo` is copied once and reused by every run; each run is made in a fresh `BASE/runs/<RUN_DIR name>`, and a run refuses if that folder exists.
- Before anything is made each machine is checked for git 2.28 or later, rsync, python3 and `claude --version`, and `claude auth status` (no model use) says it is logged in; the stand-in skips the login check. `--claude-other CMD` names `claude` on the other machine (default: what `bash -lc 'command -v claude'` finds there, since `~/.local/bin` is often not on a non-login ssh PATH). `--person-name NAME` is the name `start` is given in person mode (default `jonathan`).
- The filled prompts are saved as `prompts/<helper>-<n>.from-<template>.md`, so `H2-1.from-H2-0.md` is the warm-up's text.
- A helper that runs out of turns ends as `max-turns`, which does not stop the run.
- Change 2 changes the product statement and nothing else, because the app's New change screen cannot edit a kept part's description.

## The other machine on Modal
`modal_machine.py` makes one Sandbox (a throwaway Debian machine) in his Modal workspace and `run.py` uses it as `--other`. Run it with `/opt/miniconda3/bin/python` (the one with the `modal` client, already signed in). Nothing new to sign up for and no window opens.

One evening on one sandbox (every command below is `/opt/miniconda3/bin/python tools/real-session/modal_machine.py ...`; the state and key files go to `~/.relate-real-session/`, which survives a reboot; `--state FILE` picks another path, with no spaces, outside the repo):

1. `/opt/miniconda3/bin/python tools/real-session/modal_machine.py up --hours 6` makes the machine and prints the `--other` and `--ssh-option` lines. Use them in every `run.py` call below as `OTHER...`.
2. `/opt/miniconda3/bin/python tools/real-session/modal_machine.py install-claude --no-token`: Claude Code with no login, for the stand-in.
3. A stand-in rehearsal: `.venv/bin/python tools/real-session/run.py RUN_DIR --mode tell --signer stand-in OTHER... --rehearsal --model standin --claude "python3 $PWD/tools/real-session/standin_claude.py" --claude-other "python3 /root/relate/repo/tools/real-session/standin_claude.py"`.
4. `claude setup-token` on the Mac once (his own browser step; a token that lasts a year), then `/opt/miniconda3/bin/python tools/real-session/modal_machine.py install-claude`: it asks for the token with a hidden prompt (never an argument, never an environment variable, never echoed, so it is in no shell history) and sends it to the sandbox by stdin. Run it again at any time, with or without a token: it always leaves a working `claude`.
5. Run 1: `run.py RUN_DIR1 --mode record --signer stand-in OTHER...` (real `claude` on both machines).
6. Run 2: `run.py RUN_DIR2 --mode tell --signer person OTHER...` (he signs).
7. `/opt/miniconda3/bin/python tools/real-session/modal_machine.py down`: ends the sandbox and then deletes the key files. `/opt/miniconda3/bin/python tools/real-session/modal_machine.py status` asks Modal whether it is running; `/opt/miniconda3/bin/python tools/real-session/modal_machine.py list` shows every running sandbox this tool made (id and age); `/opt/miniconda3/bin/python tools/real-session/modal_machine.py down --id ID` ends one with no state file. If `down` says it could not end the sandbox, it may still be billing: run it again.

- What it is: 2 CPUs and 4 GiB by default (`--cpu`, `--memory`), up to 23 hours (`--hours`, default 6, so a run that has to be redone still fits in one evening; Modal ends it by itself at that time). It runs `sshd` as its main program and opens port 22 as a raw TCP tunnel. The base folder is `/root/relate`, the user `root`. `up` writes the state file as soon as Modal has made the sandbox, and ends the sandbox and deletes the key files if it fails, or is stopped by Ctrl-C, SIGTERM or SIGHUP.
- Cost: Sandboxes bill at the non-preemptible rates, 0.00003942 dollars per core-second and 0.00000667 per GiB-second: 2 CPUs and 4 GiB cost about 0.38 dollars an hour (0.284 for the cores, 0.096 for the memory), billed for the seconds it lives. Six hours is about 2.3 dollars. Forgetting it costs that per hour until `--hours` ends it, so run `down`.
- Safety: the tunnel accepts connections from any address on the internet. sshd takes only a key (no passwords, no keyboard-interactive, root by key only), and the key is a pair made for this one machine by `up`: private key mode 600 beside the state file, never printed, the sandbox's public half in its `authorized_keys`. `up` also reads the sandbox's own host key and puts it in the run's known_hosts file, so the first ssh checks it. `down` ends the sandbox and deletes the key files; the ended machine's record is moved aside by the next `up` (`machine.<time>.json`), so the same state file can be used again.
- Where the token lives: in the sandbox at `/root/.relate-claude-token` (mode 600), read by a small `claude` wrapper at `/usr/local/bin/claude`. Every helper in the sandbox runs as root and could read it. It goes with the sandbox at `down`; an `install-claude --no-token` removes it earlier. Whether `claude auth status` there says logged in with the token has not been tried (no real login has been made); `run.py` checks it before anything starts and stops with one line if it is not.
- The run itself: `git archive` of the repo and `./setup` run in the sandbox (the `relate` program is downloaded there; outbound internet is on). `--ssh-option` is how `run.py` reaches it (a port, an identity file, a known_hosts file); option values may hold no whitespace.

### The trial (2026-12-05, commit cb971d9)
A sandbox of 2 CPUs and 4 GiB ran about 7 minutes. `ssh` into it with the key worked and a password login was refused. `install-claude` put Claude Code 2.1.337 in it (`claude auth status`: not logged in). A stand-in rehearsal (`--mode tell`, stand-in signer, `--time-scale 0.2`) ran through it over real ssh (`git archive`, `./setup`, `join` over the bridge, helpers H3 and H4 over ssh, evidence fetched back): `score.py` said ok, nothing missing, the other machine's clock 1.2 s ahead of the Mac's (plus or minus 0.1 s), and change 1 reached it in 1.8 s. Cost about 0.05 dollars. No real model call and no real login were made.
