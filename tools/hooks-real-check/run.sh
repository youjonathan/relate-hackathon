#!/bin/bash
# The real check for the hooks: a real headless Claude Code helper (haiku) hears a signed change of
# mind at its next step, from two working folders of one throwaway repo. It costs model use, so it is
# not part of the test suite. When `claude -p` is not logged in, `desktop_check.py` (setup, check, stop)
# prepares the same check for a session started in the desktop app. Saves its output to tools/hooks-real-check/output/real-check.txt.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/hooks-real-check.XXXXXX")"
trap 'git -C "$TMP/proj" worktree prune 2>/dev/null; rm -rf "$TMP"; echo "removed the throwaway folder: $([ -e "$TMP" ] && echo NO || echo yes)"' EXIT
mkdir -p "$HERE/output"
cd "$TMP" || exit 1
DO_NOT_TRACK=1 "$REPO/.venv/bin/python" "$HERE/real_check.py" "$TMP" 2>&1 | tee "$HERE/output/real-check.txt"
exit "${PIPESTATUS[0]}"
