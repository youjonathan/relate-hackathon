#!/bin/bash
# One whole OpenCode run in a scratch home and a throwaway git project, against the stand-in model. No key. Runs in the Modal box.
#   case.sh NAME SCENARIO.json 'PROMPT' PLUGIN.ts [extra env as NAME=value ...]
# Everything lands in /out/NAME/: requests (the stand-in's saved request bodies), probe.log (hook inputs), run.jsonl (opencode's own
# events), the project's files afterwards, opencode's logs. The stand-in is stopped by its pid on exit.
set -u
NAME=$1; SCEN=$2; PROMPT=$3; PLUGIN=$4; shift 4
OUT=/out/$NAME; mkdir -p $OUT
BASE=$(mktemp -d /tmp/case-XXXXXX)
export HOME=$BASE/home; mkdir -p $HOME
export XDG_CONFIG_HOME=$HOME/.config XDG_DATA_HOME=$HOME/.local/share XDG_CACHE_HOME=$HOME/.cache XDG_STATE_HOME=$HOME/.local/state
export OPENCODE_DISABLE_AUTOUPDATE=true OPENCODE_DISABLE_LSP_DOWNLOAD=true DO_NOT_TRACK=1
export PROBE_LOG=$OUT/probe.log
AUTO=--auto
for kv in "$@"; do export "$kv"; done
[ -n "${NO_AUTO:-}" ] && AUTO=""
PORT=${STANDIN_PORT:-19001}
python3 /work/check/standin_chat.py $PORT $OUT/requests $SCEN > $OUT/standin.out 2>&1 &
SP=$!
trap 'kill $SP 2>/dev/null' EXIT
PROJ=$BASE/project; mkdir -p $PROJ/.opencode/plugins; cd $PROJ
git init -q . && git config user.email t@t && git config user.name t && echo base > README.md && git add . && git commit -qm base
[ -n "$PLUGIN" ] && cp $PLUGIN .opencode/plugins/
cat > opencode.json <<JSON
{
  "\$schema": "https://opencode.ai/config.json",
  "autoupdate": false,
  "model": "standin/standin",
  "provider": { "standin": { "npm": "@ai-sdk/openai-compatible", "name": "standin",
    "options": { "baseURL": "http://127.0.0.1:$PORT/v1", "apiKey": "none" },
    "models": { "standin": { "name": "standin", "tool_call": true, "limit": { "context": 100000, "output": 4000 } } } } }
}
JSON
if [ -n "${KIT_SRC:-}" ]; then   # a Relate kit file in the project's git folder, as `install --shared` writes it (KIT_LATE=1: at /tmp/late-kit.env, for the run to copy in)
  KITFILE=$PROJ/.git/relate-kit.env; [ -n "${KIT_LATE:-}" ] && KITFILE=/tmp/late-kit.env
  cat > $KITFILE <<KIT
RELATE_PY='$(command -v python3)'
RELATE_SRC='$KIT_SRC'
RELATE_COPY='/tmp/fake-copy'
RELATE_MODE='${KIT_MODE:-stop}'
RELATE_PERSON='Maya'
KIT
fi
sleep 1
if [ -n "${SERVE:-}" ]; then   # a server that stays up, a client attached to it: the idle session can be woken
  opencode serve --port 4097 --print-logs --log-level DEBUG > $OUT/serve.log 2>&1 &
  SRV=$!
  trap 'kill $SP $SRV 2>/dev/null' EXIT
  for i in $(seq 1 40); do curl -s --max-time 20 -o /dev/null http://127.0.0.1:4097/session && break; sleep 1; done
  timeout ${RUN_TIMEOUT:-420} opencode run --attach http://127.0.0.1:4097 --format json $AUTO -m standin/standin "$PROMPT" > $OUT/run.jsonl 2> $OUT/run.stderr < /dev/null
  echo "opencode run exit $?" > $OUT/exit.txt
  sleep 4
  if [ -n "${WAKE_OUTSIDE:-}" ]; then   # from outside: the HTTP API, as the plugin's client does
    SID=$(curl -s http://127.0.0.1:4097/session | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['id'])")
    echo "session $SID" >> $OUT/exit.txt
    curl -s -o $OUT/wake-response.txt -w "prompt_async http %{http_code}\n" -X POST http://127.0.0.1:4097/session/$SID/prompt_async \
      -H 'content-type: application/json' -d "{\"parts\":[{\"type\":\"text\",\"text\":\"$WAKE_OUTSIDE\"}]}" >> $OUT/exit.txt
    sleep 5
    curl -s http://127.0.0.1:4097/session/$SID/message > $OUT/messages-after-wake.json
  fi
  kill $SRV 2>/dev/null; wait $SRV 2>/dev/null
else
  timeout ${RUN_TIMEOUT:-420} opencode run --format json --print-logs --log-level DEBUG $AUTO -m standin/standin "$PROMPT" > $OUT/run.jsonl 2> $OUT/run.stderr < /dev/null
  echo "opencode exit $?" > $OUT/exit.txt
fi
(cd $PROJ && git status --short > $OUT/project-status.txt; find . -path ./.git -prune -o -type f -print | grep -v node_modules > $OUT/project-files.txt)
cp -r $PROJ/*.txt $OUT/ 2>/dev/null
find $HOME/.local/share/opencode/log -type f -exec cp {} $OUT/ \; 2>/dev/null
exit 0
