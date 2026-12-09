"""Stand-in for `python -m gatekeeper.hooks run ... --program opencode`, for the plugin check only (not the real hook program).

Same command line as the real one. It reads the hook JSON on stdin, appends it to $FAKE_HOOK_LOG (one line, with the command line's
arguments), and answers from the JSON file $FAKE_HOOK_CONFIG (read at every call, so a test can change it between steps):
  {"<hook_event_name>": {"context": "text"}}                      -> {"hookSpecificOutput": {"hookEventName": E, "additionalContext": text}}
  {"PreToolUse": {"deny_tool": "Bash", "reason": "text", "deny_times": 1}}  -> a deny for that tool name, as the plugin sends it
                                                                  (Claude Code's name: Bash, Write, Edit ...), `deny_times` calls, then none
  {"<event>": {"context": "text", "times": 1}}                    -> `times` answers (default 1), then nothing; Stop's "block" counts the same way
  {"Stop": {"block": "text"}}                                     -> {"decision": "block", "reason": text}
Any event with no entry prints nothing and exits 0.
"""
import json, os, sys

argv = sys.argv[1:]
raw = sys.stdin.read()
inp = json.loads(raw or "{}")
log = os.environ.get("FAKE_HOOK_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({"argv": argv, "input": inp}) + "\n")
cfgp = os.environ.get("FAKE_HOOK_CONFIG")
cfg = json.load(open(cfgp)) if cfgp and os.path.exists(cfgp) else {}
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
