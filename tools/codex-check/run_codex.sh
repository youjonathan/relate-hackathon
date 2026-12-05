#!/bin/bash
# Usage: run_codex.sh PORT CODEX_HOME PROJECT_DIR PROMPT [extra codex flags...]
# Runs one `codex exec` turn against the stand-in on 127.0.0.1:PORT with a scratch CODEX_HOME
# (refused unless it exists and is not ~/.codex).
set -euo pipefail
[ "$#" -ge 4 ] || { echo "usage: run_codex.sh PORT CODEX_HOME PROJECT_DIR PROMPT [flags...]" >&2; exit 2; }
. "$(dirname "$0")/guard_home.sh"
PORT=$1; export CODEX_HOME=$2; PROJ=$3; PROMPT=$4; shift 4
guard_codex_home
[ -d "$PROJ" ] || { echo "refusing: no project folder $PROJ" >&2; exit 2; }
cd "$PROJ"
export OPENAI_API_KEY=dummy
exec codex exec --skip-git-repo-check -s workspace-write -c check_for_update_on_startup=false \
  -c 'model="gpt-5.5"' -c 'model_provider="standin"' \
  -c "model_providers.standin={name=\"standin\",base_url=\"http://127.0.0.1:$PORT/v1\",wire_api=\"responses\",env_key=\"OPENAI_API_KEY\",requires_openai_auth=false}" \
  "$@" "$PROMPT"
