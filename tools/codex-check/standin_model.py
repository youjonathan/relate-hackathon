#!/usr/bin/env python3
"""Stand-in model server for `codex exec` (Responses API, streamed).

Usage: standin_model.py PORT OUTDIR [SCENARIO.json]

Scenario: a JSON list of replies, used one per request Codex sends (the Nth
POST /v1/responses gets reply N; after the last, a plain "done" text).
  {"text": "words"}                       a plain text message
  {"shell": "echo hi"}                    a shell tool call (tool name taken from Codex's tools list)
  {"apply_patch": "*** Begin Patch..."}   an apply_patch call (freeform or function form, as offered)
  {"call": {"name": "...", "arguments": {...}}}   any function call, raw
Every request body is saved as OUTDIR/request-NNN.json. Stop it with `kill PID`.
Port 8770 is refused (Jonathan's live copy).
"""
import json, os, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]); OUT = sys.argv[2]
SCEN = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else []
if PORT == 8770:
    sys.exit("port 8770 is not allowed")
os.makedirs(OUT, exist_ok=True)
LOCK = threading.Lock(); COUNT = [0]


def tools_of(body):
    return {t.get("name"): t for t in body.get("tools", []) if t.get("name")}


def build_item(reply, body):
    uid = uuid.uuid4().hex[:12]
    tools = tools_of(body)
    if "text" in reply:
        return {"type": "message", "role": "assistant", "id": "msg_" + uid,
                "content": [{"type": "output_text", "text": reply["text"], "annotations": []}]}
    if "shell" in reply:
        for name in ("shell_command", "exec_command", "shell", "local_shell"):
            if name in tools:
                t = tools[name]
                props = (t.get("parameters") or {}).get("properties", {})
                key = "cmd" if "cmd" in props else "command"
                args = {key: reply["shell"] if key == "cmd" or name == "shell_command" else ["bash", "-lc", reply["shell"]]}
                if name == "shell_command" or name == "exec_command":
                    args = {key: reply["shell"]}
                return {"type": "function_call", "id": "fc_" + uid, "call_id": "call_" + uid,
                        "name": name, "arguments": json.dumps(args)}
        raise SystemExit("no shell tool offered: " + str(list(tools)))
    if "apply_patch" in reply:
        t = tools.get("apply_patch")
        if t and t.get("type") == "custom":
            return {"type": "custom_tool_call", "id": "ctc_" + uid, "call_id": "call_" + uid,
                    "name": "apply_patch", "input": reply["apply_patch"]}
        if t:
            return {"type": "function_call", "id": "fc_" + uid, "call_id": "call_" + uid,
                    "name": "apply_patch", "arguments": json.dumps({"input": reply["apply_patch"]})}
        raise SystemExit("no apply_patch tool offered: " + str(list(tools)))
    if "call" in reply:
        c = reply["call"]
        return {"type": "function_call", "id": "fc_" + uid, "call_id": "call_" + uid,
                "name": c["name"], "arguments": json.dumps(c.get("arguments", {}))}
    raise SystemExit("bad reply " + str(reply))


def sse(ev, data):
    return ("event: %s\ndata: %s\n\n" % (ev, json.dumps(data))).encode()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/tags"):  # Ollama route: Codex checks the model is installed
            self._send(200, json.dumps({"models": [{"name": "qwen3:8b", "model": "qwen3:8b"}]}).encode())
        elif self.path.startswith("/api/version"):
            self._send(200, json.dumps({"version": "0.40.16"}).encode())
        elif self.path.rstrip("/").endswith("/models") or "/models" in self.path:
            self._send(200, json.dumps({"object": "list", "data": [], "models": []}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        if not self.path.endswith("/responses"):
            with LOCK:
                open(os.path.join(OUT, "other-%s.txt" % int(time.time() * 1000)), "wb").write(self.path.encode() + b"\n" + raw)
            return self._send(404, b"{}")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"_raw": raw.decode("utf8", "replace")}
        with LOCK:
            COUNT[0] += 1; k = COUNT[0]
            json.dump(body, open(os.path.join(OUT, "request-%03d.json" % k), "w"), indent=2)
        reply = SCEN[k - 1] if k <= len(SCEN) else {"text": "done"}
        item = build_item(reply, body)
        rid = "resp_" + uuid.uuid4().hex[:12]
        base = {"id": rid, "object": "response", "status": "in_progress", "output": []}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close"); self.end_headers()
        w = self.wfile
        w.write(sse("response.created", {"type": "response.created", "response": base}))
        w.write(sse("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": item}))
        w.write(sse("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}))
        done = dict(base, status="completed", output=[item],
                    usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                           "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}})
        w.write(sse("response.completed", {"type": "response.completed", "response": done}))
        w.flush(); self.close_connection = True


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print("standin listening on 127.0.0.1:%d pid %d" % (PORT, os.getpid()), flush=True)
    srv.serve_forever()
