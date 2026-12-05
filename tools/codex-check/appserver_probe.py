#!/usr/bin/env python3
"""Second client over stdio JSON-RPC: Usage: appserver_probe.py PORT THREAD_ID OUTFILE  (CODEX_HOME must be a scratch home)
Starts `codex app-server` (stdio) with the stand-in provider, then: initialize, thread/resume, thread/inject_items (no turn),
turn/start, and turn/steer during an active turn. Logs every message to OUTFILE. Stops its child by pid at the end."""
import json, os, subprocess, sys, threading, time
port, tid, out = sys.argv[1:4]
home = os.environ.get("CODEX_HOME")  # a scratch home only: never fall back to the real ~/.codex
if not home or not os.path.isdir(home) or os.path.realpath(home).startswith(os.path.realpath(os.path.expanduser("~/.codex"))):
    sys.exit("refusing: CODEX_HOME must be an existing scratch folder, not ~/.codex")
cmd = ["codex", "app-server", "-c", "check_for_update_on_startup=false", "-c", 'model="gpt-5.5"', "-c", 'model_provider="standin"', "-c",
       'model_providers.standin={name="standin",base_url="http://127.0.0.1:%s/v1",wire_api="responses",env_key="OPENAI_API_KEY",requires_openai_auth=false}' % port]
env = dict(os.environ, OPENAI_API_KEY="dummy")
p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
log = open(out, "w"); msgs = []; nid = [0]
def reader():
    for ln in p.stdout:
        msgs.append(ln); log.write("<< " + ln); log.flush()
threading.Thread(target=reader, daemon=True).start()
def send(method, params=None, notif=False):
    nid[0] += 1; m = {"method": method, "params": params or {}}
    if not notif: m["id"] = nid[0]
    log.write(">> " + json.dumps(m) + "\n"); log.flush()
    p.stdin.write(json.dumps(m) + "\n"); p.stdin.flush(); time.sleep(float(os.environ.get("STEP_WAIT", "4")))
try:
    send("initialize", {"clientInfo": {"name": "probe", "version": "0"}})
    send("initialized", notif=True)
    send("thread/resume", {"threadId": tid})
    send("thread/inject_items", {"threadId": tid, "items": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "PELICAN-INJECT injected without a turn"}]}]})
    send("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "PELICAN-TURNSTART from second client"}]})
    time.sleep(3)
finally:
    p.terminate(); print("child pid was", p.pid)
