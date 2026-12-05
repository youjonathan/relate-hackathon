"""The text of `.relate/hook`, the launcher the shared hook files run (docs/hooks.md).

The launcher is committed with the project and has the same bytes on every laptop: no laptop path,
mode, copy or person is in it. What differs per laptop is the kit file `install --shared` writes
inside the clone's git common folder (never committed); the launcher reads it and starts
`python -m gatekeeper.hooks run` with it."""

KIT_NAME = "relate-kit.env"  # in the git common folder: shared by every working folder of the clone
KIT_NAMES = ("RELATE_PY", "RELATE_SRC", "RELATE_PROGRAM", "RELATE_COPY", "RELATE_MODE", "RELATE_PERSON")

LAUNCHER = r'''#!/bin/sh
# Relate hooks launcher, run by .claude/settings.json and .codex/hooks.json as
#   .relate/hook claude-code      or      .relate/hook codex
# with the hook's JSON on stdin. Committed with the project; the same file on every laptop.
# It starts the Relate kit this clone was set up with (the kit file in the git common folder, made
# by `python -m gatekeeper.hooks install --shared`, never committed). With no kit file for this
# clone it does nothing and prints nothing, so a teammate without the kit is not affected.
program=$1
case $program in
  claude-code | codex) ;;
  *) exit 0 ;;
esac
here=$(cd "$(dirname "$0")" 2>/dev/null && pwd) || exit 0
folder=$(dirname "$here")
common=$(git -C "$folder" rev-parse --git-common-dir 2>/dev/null) || exit 0
[ -n "$common" ] || exit 0
common=$(cd "$folder" && cd "$common" 2>/dev/null && pwd) || exit 0
kit=$common/relate-kit.env
[ -f "$kit" ] || exit 0
# a folder whose local entries still run these hooks (an older install, or a later local install)
# is served by them: exactly one of the two runs per moment
case $program in
  codex) localfile=$folder/.codex/hooks.json ;;
  *) localfile=$folder/.claude/settings.local.json ;;
esac
if [ -f "$localfile" ] && grep -qF -- '-m gatekeeper.hooks run' "$localfile" 2>/dev/null; then
  exit 0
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
if [ -z "$RELATE_PY" ] || [ ! -x "$RELATE_PY" ]; then
  printf '%s\n' "relate hooks: the python in this clone's kit file is missing ($RELATE_PY); run the hooks install again" >&2
  exit 0
fi
PYTHONPATH=$RELATE_SRC
DO_NOT_TRACK=1
export PYTHONPATH DO_NOT_TRACK
if [ -n "$RELATE_PROGRAM" ]; then export RELATE_PROGRAM; else unset RELATE_PROGRAM; fi
exec "$RELATE_PY" -m gatekeeper.hooks run --copy "$RELATE_COPY" --mode "$RELATE_MODE" \
  --person "$RELATE_PERSON" --program "$program"
'''
