#!/usr/bin/env python3
"""Logging hook: saves its stdin JSON to LOGDIR/NNN-<event>[-<tool>].json, prints nothing.
Usage in hooks.json command: python3 loghook.py LOGDIR"""
import json, os, sys, time
d = sys.stdin.read()
try:
    j = json.loads(d)
except Exception:
    j = {"_raw": d}
os.makedirs(sys.argv[1], exist_ok=True)
n = len(os.listdir(sys.argv[1])) + 1
name = "%03d-%s" % (n, j.get("hook_event_name", "unknown"))
if j.get("tool_name"):
    name += "-" + str(j["tool_name"]).replace("/", "_")
json.dump(j, open(os.path.join(sys.argv[1], name + ".json"), "w"), indent=2)
