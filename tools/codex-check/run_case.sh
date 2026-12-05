#!/bin/bash
# Usage: run_case.sh WORKDIR NAME SCENARIO.json 'HOOKCONFIG-JSON' [MAXREQ]
# WORKDIR is an existing folder under a temporary folder (/tmp, /private/tmp, $TMPDIR); the case lives in the
# new folder WORKDIR/NAME, made by this script. It deletes nothing and refuses a NAME that already exists.
# Fresh scratch CODEX_HOME + throwaway git project there; stand-in on a free port; hooks = scripted_hook.py
# with the config on every event (no matcher). Saves requests to WORKDIR/NAME/requests, codex output, calls.log.
# Stops the stand-in and Codex it started, by their own pids, on any exit.
set -euo pipefail
[ "$#" -ge 4 ] || { echo "usage: run_case.sh WORKDIR NAME SCENARIO.json 'HOOKCONFIG-JSON' [MAXREQ]" >&2; exit 2; }
W=$1; N=$2; SC=$3; CFG=$4; MAX=${5:-50}
case "$N" in ""|*/*|.|..|-*|*[!A-Za-z0-9._-]*) echo "refusing: NAME must be one plain word (letters, digits, . _ -)" >&2; exit 2;; esac
[ -d "$W" ] || { echo "refusing: WORKDIR $W is not an existing folder" >&2; exit 2; }
[ -f "$SC" ] || { echo "refusing: scenario file $SC not found" >&2; exit 2; }
case "$MAX" in ""|*[!0-9]*) echo "refusing: MAXREQ must be a number" >&2; exit 2;; esac
W=$(cd "$W" && pwd -P)
SC=$(cd "$(dirname "$SC")" && pwd -P)/$(basename "$SC")   # the script changes folder: the scenario path must be absolute
case "$W" in /tmp/*|/private/tmp/*|/private/var/folders/*|/var/folders/*) ;; *) echo "refusing: WORKDIR must be under a temporary folder" >&2; exit 2;; esac
T="$(cd "$(dirname "$0")" && pwd)"
D=$W/$N
. "$T/guard_home.sh"
SP=""; CP=""
cleanup() {
  [ -n "$CP" ] && kill "$CP" 2>/dev/null || true
  [ -n "$SP" ] && kill "$SP" 2>/dev/null || true
}
trap cleanup EXIT
[ ! -e "$D" ] || { echo "refusing: $D already exists (this script deletes nothing; pick a new NAME)" >&2; exit 2; }
mkdir -p "$D/home" "$D/proj/.codex" "$D/requests"
echo "$CFG" > "$D/hookcfg.json"
python3 - "$D" "$T" <<'PY'
import json,sys
d,t=sys.argv[1:]
c={"type":"command","command":"/usr/bin/python3 %s/scripted_hook.py %s/hookcfg.json"%(t,d),"timeout":10}
json.dump({"hooks":{e:[{"hooks":[c]}] for e in ["SessionStart","UserPromptSubmit","PreToolUse","PostToolUse","Stop"]}},open(d+"/proj/.codex/hooks.json","w"))
PY
cd "$D/proj"
git init -q .; echo hi > README; git add .; git -c user.email=a@b -c user.name=x commit -qm i
PORT=$((19000 + RANDOM % 900))
python3 "$T/standin_model.py" $PORT "$D/requests" "$SC" > "$D/server.log" 2>&1 & SP=$!
sleep 1
"$T/${RUNNER:-run_codex.sh}" $PORT "$D/home" "$D/proj" "do the task" --trust --dangerously-bypass-hook-trust < /dev/null > "$D/codex-output.txt" 2>&1 & CP=$!
echo "stand-in pid $SP, codex pid $CP"
for i in $(seq 1 90); do
  kill -0 $CP 2>/dev/null || break
  [ "$(ls "$D/requests" | wc -l)" -ge "$MAX" ] && { echo "cap reached: stopping codex"; kill $CP; break; }
  sleep 1
done
kill -0 $CP 2>/dev/null && { echo "timeout: stopping codex"; kill $CP; } || true
kill $SP 2>/dev/null || true
echo "requests: $(ls "$D/requests" | wc -l)"
