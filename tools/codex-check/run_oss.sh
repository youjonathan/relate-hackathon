#!/bin/bash
# Usage: run_oss.sh PORT CODEX_HOME PROJECT_DIR PROMPT [extra flags...]
# The 11/27 local-model route (--oss, Ollama provider, model qwen3:8b) with Ollama's base URL
# (env CODEX_OSS_BASE_URL) pointed at the stand-in instead of Ollama. Scratch CODEX_HOME only.
set -euo pipefail
[ "$#" -ge 4 ] || { echo "usage: run_oss.sh PORT CODEX_HOME PROJECT_DIR PROMPT [flags...]" >&2; exit 2; }
. "$(dirname "$0")/guard_home.sh"
PORT=$1; export CODEX_HOME=$2; PROJ=$3; PROMPT=$4; shift 4
guard_codex_home
[ -d "$PROJ" ] || { echo "refusing: no project folder $PROJ" >&2; exit 2; }
cd "$PROJ"
export CODEX_OSS_BASE_URL="http://127.0.0.1:$PORT/v1"
exec codex exec --skip-git-repo-check -s workspace-write -c check_for_update_on_startup=false --oss --local-provider ollama -m qwen3:8b "$@" "$PROMPT"
