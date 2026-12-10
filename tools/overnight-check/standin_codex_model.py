#!/usr/bin/env python3
"""Stand-in model for an All-Nighter Codex helper: runs the claim command its prompt gives, then ends.

Usage: standin_codex_model.py PORT OUTDIR [FINAL_TEXT]

It is `tools/codex-check/standin_model.py` (imported, unchanged) with one difference: instead of
answering from a fixed scenario, it reads each request. While the request holds no tool result, it
answers with a shell call that runs the line of the prompt that starts `PYTHONPATH=` and holds
`-m gatekeeper.hooks claim`. Once a tool result is in, it answers with FINAL_TEXT (default "done").
Stop it with `kill PID`. Port 8770 is refused."""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FINAL = sys.argv[3] if len(sys.argv) > 3 else "done"
sys.argv = sys.argv[:3]  # the base program reads PORT and OUTDIR (a third word would be its scenario file)

spec = importlib.util.spec_from_file_location(
    "codex_check_standin_model", os.path.join(HERE, "..", "codex-check", "standin_model.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
original = base.build_item


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)


def has_tool_result(body) -> bool:
    return any(isinstance(i, dict) and str(i.get("type", "")).endswith("_output") for i in body.get("input", []))


def claim_line(body):
    for text in strings(body.get("input", [])):
        for line in text.splitlines():
            if line.startswith("PYTHONPATH=") and "-m gatekeeper.hooks claim" in line:
                return line
    return None


def build_item(reply, body):
    line = claim_line(body)
    if line and not has_tool_result(body):
        return original({"shell": line}, body)
    return original({"text": FINAL}, body)


base.build_item = build_item

if __name__ == "__main__":
    server = base.ThreadingHTTPServer(("127.0.0.1", base.PORT), base.H)
    print("standin listening on 127.0.0.1:%d pid %d" % (base.PORT, os.getpid()), flush=True)
    server.serve_forever()
