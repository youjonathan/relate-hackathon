"""Stand-in for `python -m gatekeeper.hooks run ... --program opencode`, for the plugin check only (not the real hook program).

Same command line as the real one. It reads the hook JSON on stdin, appends it to $FAKE_HOOK_LOG (one line, with the command line's
arguments), and answers from the JSON file $FAKE_HOOK_CONFIG (read at every call, so a test can change it between steps):
  {"<hook_event_name>": {"context": "text"}}                      -> {"hookSpecificOutput": {"hookEventName": E, "additionalContext": text}}
  {"PreToolUse": {"deny_tool": "Bash", "reason": "text", "deny_times": 1}}  -> a deny for that tool name, as the plugin sends it
                                                                  (Claude Code's name: Bash, Write, Edit ...), `deny_times` calls, then none
  {"<event>": {"context": "text", "times": 1}}                    -> `times` answers (default 1), then nothing; Stop's "block" counts the same way
  {"Stop": {"block": "text"}}                                     -> {"decision": "block", "reason": text}
Any event with no entry prints nothing and exits 0.

`python -m gatekeeper.hooks wait ...` (the waiter for an idle session) is faked too: it logs its input (with "wait": true), sleeps
`delay` seconds (default 3), then prints `text` on stderr and exits 2, `times` times (default 1), after that it exits 0 at once:
  {"Wait": {"text": "words", "delay": 5, "times": 1}}   (in $FAKE_WAIT_CONFIG, or $FAKE_HOOK_CONFIG when that is not set)
Any other argument list than `run ...` or `wait ...` exits 0 saying nothing. The real waiter ends by itself when its session ends; so does this
one when it is killed.
"""
import json, os, sys, time

argv = sys.argv[1:]
raw = sys.stdin.read()
inp = json.loads(raw or "{}")
log = os.environ.get("FAKE_HOOK_LOG")
is_wait = bool(argv) and argv[0] == "wait"
def note(extra):
    if log:
        with open(log, "a") as f:
            f.write(json.dumps(dict({"argv": argv, "input": inp, "env": {k: os.environ.get(k) for k in ("RELATE_KIT_FILE", "RELATE_PROGRAM", "PYTHONPATH", "DO_NOT_TRACK")}}, **extra)) + "\n")
note({"wait": True} if is_wait else {})
cfgp = os.environ.get("FAKE_HOOK_CONFIG")
cfg = json.load(open(cfgp)) if cfgp and os.path.exists(cfgp) else {}
if is_wait:   # its own file ($FAKE_WAIT_CONFIG), so the waiter and the hook runs never write the same file
    wp = os.environ.get("FAKE_WAIT_CONFIG") or cfgp
    wcfg = json.load(open(wp)) if wp and os.path.exists(wp) else {}
    w = wcfg.get("Wait")
    if w and w.get("times", 1) > 0:
        w["times"] = w.get("times", 1) - 1
        json.dump(wcfg, open(wp, "w"))
        time.sleep(w.get("delay", 3))
        note({"wait_result": "exit 2", "text": w["text"]})
        sys.stderr.write(w["text"])
        sys.exit(2)
    sys.exit(0)
ev = inp.get("hook_event_name")
c = cfg.get(ev)
if not c:
    sys.exit(0)
if ev == "PreToolUse" and "deny_tool" in c:
    if inp.get("tool_name") == c["deny_tool"] and c.get("deny_times", 1) > 0:
        c["deny_times"] = c.get("deny_times", 1) - 1
        json.dump(cfg, open(cfgp, "w"))
        print(json.dumps({"hookSpecificOutput": {"hookEventName": ev, "permissionDecision": "deny",
                                                  "permissionDecisionReason": c["reason"]}}))
    sys.exit(0)
if ev == "Stop" and "block" in c:
    if c.get("times", 1) > 0:
        c["times"] = c.get("times", 1) - 1
        json.dump(cfg, open(cfgp, "w"))
        print(json.dumps({"decision": "block", "reason": c["block"]}))
    sys.exit(0)
if "context" in c:
    if c.get("times", 1) > 0:
        c["times"] = c.get("times", 1) - 1
        json.dump(cfg, open(cfgp, "w"))
        print(json.dumps({"hookSpecificOutput": {"hookEventName": ev, "additionalContext": c["context"]}}))
