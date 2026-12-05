#!/bin/bash
# Usage: run_codex.sh PORT CODEX_HOME PROJECT_DIR PROMPT [extra codex flags...]
# Runs one `codex exec` turn against the stand-in on 127.0.0.1:PORT with a scratch CODEX_HOME.
PORT=$1; export CODEX_HOME=$2; cd "$3"; PROMPT=$4; shift 4
export OPENAI_API_KEY=dummy
exec codex exec --skip-git-repo-check -s workspace-write \
  -c 'model="gpt-5.5"' -c 'model_provider="standin"' \
  -c "model_providers.standin={name=\"standin\",base_url=\"http://127.0.0.1:$PORT/v1\",wire_api=\"responses\",env_key=\"OPENAI_API_KEY\",requires_openai_auth=false}" \
  "$@" "$PROMPT"
