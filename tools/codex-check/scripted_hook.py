#!/usr/bin/env python3
"""Scripted hook: reads its stdin JSON, then does what CONFIG.json says for that event.
Usage in hooks.json command: python3 scripted_hook.py CONFIG.json
CONFIG: {"<Event>": {"mode": "plain"|"json"|"deny"|"stop_once"|"stop_always", "text": "..."}}
  plain        print text on stdout
  json         print {"hookSpecificOutput": {"hookEventName": E, "additionalContext": text}}
  deny         (PreToolUse) print permissionDecision deny with permissionDecisionReason = text
  stop_once    (Stop) block with reason text only when stop_hook_active is false
  stop_always  (Stop) always block with reason text
Also appends one line per call to CONFIG.json's folder/calls.log."""
import json, os, sys
inp = json.load(sys.stdin)
cfgp = sys.argv[1]
cfg = json.load(open(cfgp)).get(inp.get("hook_event_name"))
with open(os.path.join(os.path.dirname(os.path.abspath(cfgp)), "calls.log"), "a") as f:
    f.write(json.dumps({"event": inp.get("hook_event_name"), "stop_hook_active": inp.get("stop_hook_active"),
                        "tool": inp.get("tool_name")}) + "\n")
if not cfg:
    sys.exit(0)
m, t, e = cfg["mode"], cfg["text"], inp.get("hook_event_name")
if m == "plain":
    print(t)
elif m == "json":
    print(json.dumps({"hookSpecificOutput": {"hookEventName": e, "additionalContext": t}}))
elif m == "deny":
    print(json.dumps({"hookSpecificOutput": {"hookEventName": e, "permissionDecision": "deny", "permissionDecisionReason": t}}))
elif m == "stop_once" and not inp.get("stop_hook_active"):
    print(json.dumps({"decision": "block", "reason": t}))
elif m == "stop_always":
    print(json.dumps({"decision": "block", "reason": t}))
