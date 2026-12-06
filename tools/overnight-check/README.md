# tools/overnight-check

The check of All-Nighter (`docs/overnight.md`, code `src/gatekeeper/overnight/`): a short whole night on a throwaway project, and one PASS or FAIL line for each thing it checks.

    .venv/bin/python tools/overnight-check/check.py ROOT [--real] [--codex] [--minutes N] [--cap CAP] [--keep] [--dry]

- `check.py`: the check. ROOT is a new empty folder outside every repo (it refuses one that is not, and any folder of Jonathan's own: `~/.local/share/relate-hackathon/`, `~/.config/relate-hackathon/`). It makes the world, runs `./all-nighter start --parts ... --until <now + N minutes> --cap CAP --test "python3 -m unittest" --project ... --home ... --foreground`, then `./all-nighter summary`, and checks:
  1. the run ended;
  2. each of the two parts has a helper with an end reason;
  3. each finished helper's branch merged with its tests passed;
  4. `summary.txt` names both parts and holds the lid line nowhere (the start output holds it once);
  5. no helper, runner or caffeinate process is left (by the process ids in the records);
  6. the integration branch `overnight/<run id>/merged` exists;
  7. with `--real` only: Claude's stream holds a `rate_limit_event`, or the summary says no reading came (which one is recorded in the line).

  It prints the total (`N PASS, M FAIL`), exits 1 on any FAIL, saves its console to `ROOT/check.txt`, and stops everything it started by process id (`up` by its stop rule). It removes the world's folders only when every line passed and `--keep` was not given (`--keep` keeps the folders but still stops `up` and every other process the check started); `check.txt` and `summary.txt` stay.
- `world.py`: `make_world(root, parts, codex=False)` makes, in ROOT, a throwaway owner key (no passphrase), a copy with `kinds/team.toml`, the helper's slip, `up` (its process id noted), one idea with a first version holding the parts, signed with the software passkey through `up`'s socket (the pieces `tools/real-session/run.py --signer stand-in` uses), a small git project (`project/`: a README and a test file run by `python3 -m unittest`), and the kit file and hooks in `tell` mode (per folder; Codex's entries too with `codex=True`). It returns the paths, the copy, the `up` process id and the home. `stop_world(world)` stops `up` by the stop rule.
- `standin_codex_model.py`: the stand-in model for a Codex helper (`--codex` without `--real`).

## Without `--real`
Claude is `tools/real-session/standin_claude.py` (no model, no login, no cost). With `--codex`, Codex helpers run the real `codex exec` against `standin_codex_model.py` on a free port (never 8770) with a scratch `CODEX_HOME` and a dummy key; `~/.codex` is never used. The stand-in model is stopped by its process id at the end.

## `--real`
The real check: real Claude Code helpers under the token kept in the macOS login Keychain by `tools/real-session/claude_token.py` (never the Mac's own `claude` login). It costs model use.
- Without a stored token (`python3 tools/real-session/claude_token.py check` says none) it prints one line saying the real check waits for the token, makes nothing and exits 1.
- With `--codex` too, the Codex helpers use Codex's own login. The check asks nothing and prints that Codex's limit cannot be read without spending model use; look at it in Codex first.
- It never prints the token; the run's own environment scrub handles it (`src/gatekeeper/overnight/claude.py`).

## `--dry`
Prints every step and command it would run and makes nothing (no folder, no process, no Keychain read).

## Tests
`tests/test_overnight_check.py` runs the dry run, the wait for the token (the token reader is replaced; the Keychain is never read), the world (made and stopped in a temporary folder) and the PASS and FAIL lines against a made-up run folder. No model is called and the runner is not started.
