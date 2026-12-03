#!/bin/bash
# The real check for "say it back": two real headless Claude Code helpers hear a signed change and are
# not told to say anything about it; does each record a line? Usage: run_say_back.sh MODEL [EVIDENCE_COPY_DIR]
# It costs model use, so it is not part of the test suite. Saves a short summary to
# tools/hooks-real-check/output/say-back-MODEL.txt (the throwaway folder shown as ROOT).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MODEL="${1:-haiku}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/say-back-check.XXXXXX")"
trap 'git -C "$TMP/proj" worktree prune 2>/dev/null; rm -rf "$TMP"; echo "removed the throwaway folder: $([ -e "$TMP" ] && echo NO || echo yes)"' EXIT
mkdir -p "$HERE/output"
cd "$TMP" || exit 1
EXTRA=()
[ -n "${2:-}" ] && EXTRA=(--copy-evidence "$2")
DO_NOT_TRACK=1 "$REPO/.venv/bin/python" "$HERE/say_back_check.py" "$TMP" --model "$MODEL" ${EXTRA[@]+"${EXTRA[@]}"} 2>&1 \
  | sed -e "s#/private$TMP#ROOT#g" -e "s#$TMP#ROOT#g" -e "s#$HOME#~#g" | tee "$HERE/output/say-back-$MODEL.txt"
exit "${PIPESTATUS[0]}"
