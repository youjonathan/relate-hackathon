# relate-hackathon

A "gatekeeper" for a Relate (Neo4j's embedded graph database) directory store: the only program that opens the store for writing. Helpers ask it; it checks permission slips, applies the write and logs a signed change note.

## Install from a clean checkout
```
/opt/homebrew/bin/uv venv --python /usr/local/bin/python3.12 .venv
/opt/homebrew/bin/uv pip install --python .venv/bin/python -r requirements.txt
mkdir -p .tools
curl -sSfL -o .tools/relate https://github.com/relatedb/relate/releases/download/v1.3.0/relate-darwin-arm64
chmod +x .tools/relate
```
Check the download against `SHA256` in the release's `SHA256SUMS` (expected `b1d2d2f59fca696b0c2df35364c8a198a317b6fa733f0b8ff21b8fdcb7e30bc6`). No sudo, nothing system-wide. Do not install the project in editable mode.

## Run
- Checks: `.venv/bin/python checks/<name>.py 2>&1 | tee checks/output/<name>.txt` (see `checks/README.md`).
- Tests: `.venv/bin/python -m pytest`
- Run the `relate` program with `DO_NOT_TRACK=1` in its environment (it sends anonymous usage metrics otherwise; see `docs/relate-notes.md`).

## Where things live
- `src/gatekeeper/` code: `schema.py` (kinds, links, value limits), `actions.py` (the five typed actions and their checks), `cypher.py` (one parameterized statement per action), `store.py` (the single writer), `demo_seed.py` (demo data), `keys.py` (signing and verifying), `slips.py` (permission slips); `tests/` tests; `checks/` Relate database checks and their saved output; `docs/relate-notes.md` verified Relate facts; `DISCLOSURES.md` AI use and reused code (contest rule).

## Slips and keys
- The slip format is in `docs/slips.md`.
- The demo slips in `demo/slips/` are unsigned text; sign each with an owner key (`sign_slip`) before use.
- Private keys (`*.key`) never go in the repo; tests make temporary keys.

## Rules
- The product's name lives only in `src/gatekeeper/name.py`.
- Never push, create a GitHub repo, or add a remote without the owner's yes.
- Tests rely on `pythonpath = ["src"]` in `pyproject.toml`; no editable install, so each git worktree tests its own `src/`.
