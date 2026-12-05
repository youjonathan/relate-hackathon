# codex-check: a stand-in model for `codex exec`, and the real check of the Codex hooks

Two uses. The stand-in below reads what Codex hands its hooks and what reaches the model, with no login. `real_check.py` (`REAL-CHECK.md`) runs one real Codex helper against the hooks in `docs/hooks.md`, "Codex": `real_check.py SCENARIO ROOT (--standin PORT | --login)`; `--standin` costs no model use, `--login` uses the person's own Codex login and costs model use. The 2026-12-05 evidence these tools made is in Jonathan's vault (`Projects/Relate Hackathon/Evidence/Codex listeners 2026-12-05/`), not in this repo.

`standin_model.py` plays the model for Codex 0.172.0 so hooks and what reaches the model can be read without a real model or a login.
It speaks the Responses API (`POST /v1/responses`, streamed events), saves each request body as `request-NNN.json`, and answers from a scenario file.

## Run it
    python3 standin_model.py PORT OUTDIR scenario.json &      # note the pid: kill <pid> to stop. Port 8770 is refused.

Scenario = JSON list, reply N answers request N (after the end: a text "done"):
`{"text": "..."}`, `{"shell": "cat notes.txt"}`, `{"apply_patch": "*** Begin Patch\n..."}`, or `{"call": {"name": "...", "arguments": {}}}`.
See `scenario-edit.json`.

## Point Codex at it (always a scratch CODEX_HOME, never ~/.codex)
`run_codex.sh PORT SCRATCH_CODEX_HOME PROJECT_DIR "prompt" [flags]` does:

    CODEX_HOME=<scratch> OPENAI_API_KEY=dummy codex exec --skip-git-repo-check -s workspace-write \
      -c 'model="gpt-5.5"' -c 'model_provider="standin"' \
      -c 'model_providers.standin={name="standin",base_url="http://127.0.0.1:PORT/v1",wire_api="responses",env_key="OPENAI_API_KEY",requires_openai_auth=false}' \
      "prompt" < /dev/null

- Model name `gpt-5.5`: it has built-in metadata, so Codex offers the freeform `apply_patch` tool (other names fall back to metadata with only `exec_command`). The shell tool is `exec_command` with `{"cmd": ...}`.
- Give it `< /dev/null`: a background `codex exec` otherwise waits on stdin.
- For project hooks (`.codex/hooks.json`) add `--trust --dangerously-bypass-hook-trust` (see the evidence `hook-inputs/README.md`).

## The Ollama route (the 11/27 check)
`run_oss.sh` runs `--oss --local-provider ollama -m qwen3:8b` with env `CODEX_OSS_BASE_URL=http://127.0.0.1:PORT/v1`. (`model_providers.ollama` cannot be overridden: Codex refuses built-in ids.) The stand-in answers `GET /api/tags` and `/api/version` so Codex sees the model as installed.

## Other files
- `loghook.py`: hook that saves its stdin JSON to a folder, prints nothing.
- `scripted_hook.py`: hook that prints plain text / JSON additionalContext / a deny / a Stop block, from a config file.
- `run_case.sh WORKDIR NAME scenario 'hookconfig' [MAXREQ]`: one whole run (scratch home, throwaway git project, stand-in, Codex), stops both by pid on any exit. It refuses a WORKDIR outside a temporary folder, an unsafe NAME or a NAME that already exists, and deletes nothing. `RUNNER=run_oss.sh` for the Ollama route. `run_codex.sh`, `run_oss.sh` and `appserver_probe.py` refuse to run unless `CODEX_HOME` is an existing folder other than `~/.codex` (`guard_home.sh`); every Codex call passes `-c check_for_update_on_startup=false`.
