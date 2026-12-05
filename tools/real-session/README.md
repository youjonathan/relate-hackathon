# tools/real-session

The written protocol for the before-and-after test with real Claude Code helpers on two machines, the throwaway project they work on, their prompts, and the script that scores a run.

- `PROTOCOL.md`: the design, the exact words that are signed, the timeline, the evidence a run must save, the measures and the lines the report must carry. Read it first.
- `project/`: the Pantry Weekend template (standard library only). The runner copies it into a fresh git repo for each run. It is not part of this repo's code and `pytest` does not collect it (`pyproject.toml` has `testpaths = ["tests"]`).
- `prompts/`: one file per helper and step; the runner fills `{{CLAIM}}`.
- `score.py`: `python tools/real-session/score.py RUN_DIR [RUN_DIR2]` prints the measures for one run, or two side by side with the difference, and writes `score.json` beside each. A rehearsal is scored alone.
- `run.py` (with `machines.py`): the runner. One run per call, from fresh copies and a fresh project, carrying out `PROTOCOL.md` and saving `RUN_DIR` as it says, then running `score.py` on it:

  ```
  .venv/bin/python tools/real-session/run.py RUN_DIR --mode record|tell --signer stand-in|person \
      --other local:/abs/folder | ssh:user@host:/abs/base  [--model MODEL] [--claude CMD] [--rehearsal] \
      [--port N] [--time-scale F] [--save-session FOLDER] [--dry]
  ```

  Run it with the repo's own `.venv` python (`--dry` and the refusals need only `python3`). It refuses, with one line and nothing made, any path under `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`, port 8770 (the default port of person mode is 8781) and a RUN_DIR or local `--other` folder that is not empty. `--signer stand-in` signs the three versions through `up`'s socket with the repo's software passkey (no browser, no page server); `--signer person` prints the lines for the person to run in their own Terminal (`start`, `join invite`) and a card with every word to type in New change, and waits. The other machine is a second folder on this Mac (`local:`) or a machine reached over `ssh -o BatchMode=yes` (`ssh:`; the repo's tracked files at the current commit are copied to `BASE/repo` with `git archive` and `./setup` runs there once). `--dry` prints every step and card and makes nothing. `--time-scale F` multiplies every wait of the timeline (tests only; recorded in `run.json` `notes`). Exit 0 done, 1 refused or failed, 2 stopped by the protocol's abort rule (what there is is saved, `notes` says so, the run is not scored). It stops what it started by process id and names any process still naming RUN_DIR in `notes`.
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
