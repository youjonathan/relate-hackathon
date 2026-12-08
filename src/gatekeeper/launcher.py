"""The text of `.relate-hook`, the launcher the shared hook files run (docs/hooks.md).

The launcher is committed with the project and has the same bytes on every laptop: no laptop path,
mode, copy or person is in it. What differs per laptop is the kit file `install --shared` writes
inside the clone's git common folder (never committed); the launcher reads it and starts
`python -m gatekeeper.hooks run` with it."""

from pathlib import Path

LAUNCHER_PATH = Path(".relate-hook")  # at the top of the working folder; the one place the path lives
KIT_NAME = "relate-kit.env"  # in the git common folder: shared by every working folder of the clone
KIT_NAMES = ("RELATE_PY", "RELATE_SRC", "RELATE_PROGRAM", "RELATE_COPY", "RELATE_MODE", "RELATE_PERSON")

LAUNCHER = r'''#!/bin/sh
# Relate hooks launcher, run by .claude/settings.json and .codex/hooks.json as
#   .relate-hook claude-code [pre-tool|wait]      or      .relate-hook codex
# with the hook's JSON on stdin, or, for Claude Code's status line (only with the room switch on),
#   .relate-hook claude-code statusline
# with the status line's JSON on stdin. Committed with the project; the same file on every laptop.
# It starts the Relate kit this clone was set up with (the kit file in the git common folder, made
# by `python -m gatekeeper.hooks install --shared`, never committed). With no kit file for this
# clone it does nothing and prints nothing, so a teammate without the kit is not affected.
program=$1
moment=$2
case $program in
  claude-code | codex) ;;
  *) exit 0 ;;
esac
folder=$(cd "$(dirname "$0")" 2>/dev/null && pwd) || exit 0
common=$(git -C "$folder" rev-parse --git-common-dir 2>/dev/null) || exit 0
[ -n "$common" ] || exit 0
common=$(cd "$folder" && cd "$common" 2>/dev/null && pwd) || exit 0
kit=$common/relate-kit.env
[ -f "$kit" ] || exit 0
# a folder whose local entries still run these hooks (an older install, or a later local install)
# is served by them when they work: exactly one of the two runs per moment (the hook itself checks
# that the local entry's python and src are there, and steps aside only then)
case $program in
  codex) localfile=$folder/.codex/hooks.json ;;
  *) localfile=$folder/.claude/settings.local.json ;;
esac
via=0
if [ -f "$localfile" ] && grep -qE -- '-m gatekeeper\.hooks (run|wait)' "$localfile" 2>/dev/null; then
  via=1
fi
# the kit file holds only comments and RELATE_NAME='value' lines; any other line, or a grep that
# fails, and it is not read
pattern="^(#.*|RELATE_[A-Z]+='([^']|'\\\\'')*')\$"
good=$(LC_ALL=C grep -Ec "$pattern" "$kit" 2>/dev/null)
total=$(wc -l < "$kit" 2>/dev/null | tr -d ' ')
if [ -z "$good" ] || [ "$good" != "$total" ]; then
  printf '%s\n' "relate hooks: the kit file $kit is not in the form install writes; run the hooks install again" >&2
  exit 0
fi
RELATE_PY= RELATE_SRC= RELATE_PROGRAM= RELATE_COPY= RELATE_MODE= RELATE_PERSON=
. "$kit"
# Claude Code's before-a-tool-call moment: the action classes look only at a shell command or an
# `mcp__` tool, so outside stop mode no Python is started for any other tool (the tool's name is read
# with grep from the hook's JSON, which is kept to be passed on)
if [ "$moment" = pre-tool ]; then
  input=$(cat)
  if [ "$RELATE_MODE" != stop ] && ! printf '%s' "$input" | grep -Eq '"tool_name"[[:space:]]*:[[:space:]]*"(Bash|mcp__)'; then
    exit 0
  fi
fi
if [ -z "$RELATE_PY" ] || [ ! -x "$RELATE_PY" ]; then
  printf '%s\n' "relate hooks: the python in this clone's kit file is missing ($RELATE_PY); run the hooks install again" >&2
  exit 0
fi
if [ -z "$RELATE_SRC" ] || [ ! -d "$RELATE_SRC/gatekeeper" ]; then
  printf '%s\n' "relate hooks: the source folder in this clone's kit file is missing ($RELATE_SRC); run the hooks install again" >&2
  exit 0
fi
PYTHONPATH=$RELATE_SRC
DO_NOT_TRACK=1
export PYTHONPATH DO_NOT_TRACK
if [ -n "$RELATE_PROGRAM" ]; then export RELATE_PROGRAM; else unset RELATE_PROGRAM; fi
set -- --program "$program"
[ "$via" = 1 ] && set -- "$@" --via-shared "$folder"
# the status line command (Claude Code, `room`): its JSON goes straight on to `hooks statusline`, which prints
# one line; a kit that does not know the command (an older checkout) prints nothing
if [ "$moment" = statusline ]; then
  "$RELATE_PY" -m gatekeeper.hooks statusline --help >/dev/null 2>&1 || exit 0
  exec "$RELATE_PY" -m gatekeeper.hooks statusline --copy "$RELATE_COPY"
fi
# the waiting hook (Claude Code, `wake`): it runs in the background and stays; its exit code 2 wakes the session
if [ "$moment" = wait ]; then
  # only the waiter's own decision may exit 2: a kit that does not know `wait` (an older checkout) would end in
  # argparse's own code 2, which wakes the session, so it is asked first (a kit that knows it ends 0 on any line)
  "$RELATE_PY" -m gatekeeper.hooks wait --help >/dev/null 2>&1 || exit 0
  # the waiter re-reads the mode in this kit file at each look, so a mode changed there ends it
  RELATE_KIT_FILE=$kit
  export RELATE_KIT_FILE
  exec "$RELATE_PY" -m gatekeeper.hooks wait --copy "$RELATE_COPY" --mode "$RELATE_MODE" \
    --person "$RELATE_PERSON" "$@"
fi
if [ "$moment" = pre-tool ]; then
  printf '%s' "$input" | "$RELATE_PY" -m gatekeeper.hooks run --copy "$RELATE_COPY" --mode "$RELATE_MODE" \
    --person "$RELATE_PERSON" "$@"
  exit 0
fi
exec "$RELATE_PY" -m gatekeeper.hooks run --copy "$RELATE_COPY" --mode "$RELATE_MODE" \
  --person "$RELATE_PERSON" "$@"
'''
