#!/bin/bash
# Usage: run_oss.sh PORT CODEX_HOME PROJECT_DIR PROMPT [extra flags...]
# The 11/27 local-model route (--oss, Ollama provider, model qwen3:8b) with Ollama's base URL
# (env CODEX_OSS_BASE_URL) pointed at the stand-in instead of Ollama.
PORT=$1; export CODEX_HOME=$2; cd "$3"; PROMPT=$4; shift 4
export CODEX_OSS_BASE_URL="http://127.0.0.1:$PORT/v1"
exec codex exec --skip-git-repo-check -s workspace-write --oss --local-provider ollama -m qwen3:8b "$@" "$PROMPT"
