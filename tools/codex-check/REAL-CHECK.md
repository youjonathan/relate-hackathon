# real_check.py: the real check of the Codex adapter

Does a Codex helper hear a person's signed change at its next step? One scenario per run; every scenario builds a fresh world in ROOT (a new empty folder outside every repo), a one-commit project, `up`, version 1 signed, the hooks installed with `--codex`, runs one Codex helper, signs version 2 at the scenario's moment, and saves the evidence (events, last message, `signed.json`, the graph's rows for the helper, the helper's state files, and with the stand-in the request bodies) in `ROOT/out` or `--out`. It stops `up`, the watcher, the stand-in, Codex and the pty driver by their process ids (`ROOT/pids.json`).

    .venv/bin/python tools/codex-check/real_check.py SCENARIO ROOT (--standin PORT | --login) [--model M] [--out DIR] [--max-seconds N]
    wake needs PYTE_PATH=<folder holding the pyte package> (for pty_drive.py)

- `--standin PORT`: `standin_model.py` plays the model (scripted: claim, one.txt, two.txt), Codex uses a scratch `CODEX_HOME` and a dummy key. No cost. Proves the wiring and that the facts reach the model (`standin_requests` in `summary.json` says which request carried the signed sentence).
- `--login`: Codex's own home (`CODEX_HOME` unset), his login. Default model `gpt-6-luna` (cheapest tool-using model in `codex debug models`), effort low. Uses `--ignore-user-config`, `--ephemeral`, `--dangerously-bypass-hook-trust`, project trust as `-c 'projects={"<proj>"={trust_level="trusted"}}'` (nothing written to his config), Codex's default `-s workspace-write` sandbox with nothing added (the hooks do the helper's claim and say-back outside it; `--sandbox` and `--codex-config` change this). Never `--trust`, never `codex login`. In wake, a menu on screen makes the run press Ctrl-C and report (a model-upgrade menu is dismissed only with the stand-in's scratch home).

## Scenarios
- `codeword`: the 11/27 check with OpenAI's model: the old `hook.py` adds "code word PELICAN" at SessionStart; the prompt asks for the word. No world. Shows whether a hook's words reach the model. About one model request.
- `tell` (tell mode): claim, one.txt, two.txt, reply quoting any signed sentence, then (step 5) record its own one-line reading with the say-back command the hooks named. Version 2 is signed when one.txt appears. Shows whether the helper hears at its next step, whether it still makes two.txt, what it says, and that the claim and the say-back line are recorded live (`summary.json`: `notes_in_copy` empty, `said_back`, the Work's `files`). A few requests.
- `stop` (stop mode): same; shows whether its next tool call is refused and with what reason.
- `stophook` (tell mode): version 2 is signed once two.txt has existed 2 seconds (its after-tool moment has passed). Shows whether the Stop moment makes Codex continue with the facts. (The watcher cannot wait for the graph: a shell write records no file.)
- `wake`: interactive `codex` in a pty (no window): one turn (claim, one.txt), idle, version 2 signed, then `codex queue --thread <session id> --message ...` from outside. Shows whether a turn starts by itself and whether the prompt moment gives it the facts. Saves screens in `ROOT/pty/snaps`.

## Cost
Each login run is one short Codex turn (wake: two; the stand-in writes with the shell like a real model does) on gpt-6-luna at low effort: the 12/5 runs moved his weekly limit by less than one percent each (89% before and after, whole percents). Read the limits before and after (`codex app-server`, `account/rateLimits/read`). Not part of the test suite. Findings of the 12/5 runs: the vault's `Evidence/Codex listeners 2026-12-05/real-check/RESULTS.md`.
