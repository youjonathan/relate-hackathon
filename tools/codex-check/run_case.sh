#!/bin/bash
# Usage: run_case.sh WORKDIR NAME SCENARIO.json 'HOOKCONFIG-JSON' [MAXREQ]
# Fresh scratch CODEX_HOME + throwaway git project under WORKDIR; stand-in on a free port; hooks = scripted_hook.py
# with the config on every event (no matcher). Saves requests to WORKDIR/NAME/requests, codex output, calls.log.
# Stops the stand-in and (if the stand-in has seen MAXREQ requests) Codex, by their own pids.
W=$1; N=$2; SC=$3; CFG=$4; MAX=${5:-50}; T="$(cd "$(dirname "$0")" && pwd)"
D=$W/$N; rm -rf "$D"; mkdir -p "$D/home" "$D/proj/.codex" "$D/requests"
echo "$CFG" > "$D/hookcfg.json"
python3 - "$D" "$T" <<'PY'
import json,sys
d,t=sys.argv[1:]
c={"type":"command","command":"/usr/bin/python3 %s/scripted_hook.py %s/hookcfg.json"%(t,d),"timeout":10}
json.dump({"hooks":{e:[{"hooks":[c]}] for e in ["SessionStart","UserPromptSubmit","PreToolUse","PostToolUse","Stop"]}},open(d+"/proj/.codex/hooks.json","w"))
PY
cd "$D/proj"; git init -q .; echo hi > README; git add .; git -c user.email=a@b -c user.name=x commit -qm i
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
kill -0 $CP 2>/dev/null && { echo "timeout: stopping codex"; kill $CP; }
kill $SP
echo "requests: $(ls "$D/requests" | wc -l)"
