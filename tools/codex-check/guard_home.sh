# Sourced by the scripts that run Codex against the stand-in: refuses unless CODEX_HOME is set, is an
# existing folder, and is not (or inside) the real ~/.codex. Real paths are compared.
guard_codex_home() {
  if [ -z "${CODEX_HOME:-}" ] || [ ! -d "$CODEX_HOME" ]; then
    echo "refusing: CODEX_HOME must be set to an existing scratch folder" >&2; return 1
  fi
  local real mine
  real=$(cd "$CODEX_HOME" && pwd -P); mine=$(cd "$HOME/.codex" 2>/dev/null && pwd -P || echo "$HOME/.codex")
  case "$real/" in
    "$mine"/*) echo "refusing: CODEX_HOME is the real ~/.codex" >&2; return 1;;
  esac
}
