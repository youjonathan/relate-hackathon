#!/usr/bin/env python3
"""Stand-in model server for OpenCode (OpenAI-compatible Chat Completions, streamed or not). No key is read or needed.

Usage: standin_chat.py PORT OUTDIR [SCENARIO.json]

Scenario: a JSON list of replies, used one per request that offers tools (the Nth such POST /v1/chat/completions gets
reply N; after the last, a plain "done"). A request with no tools (OpenCode's title request) gets the text "stand-in
title" and does not use up a reply.
  {"text": "words"}                              a plain text message
  {"tool": "write", "args": {"filePath": ...}}   one tool call (name and arguments as OpenCode offers them)
  {"tools": [{"tool": ..., "args": ...}, ...]}   several tool calls in one reply
A reply may also carry {"hold_until": "/path"}: the stand-in answers only once that file exists (up to 240 seconds), so a
check can do something (sign a change) while the helper is between two steps. Each request also adds one line to
OUTDIR/requests.jsonl at its arrival: {n, t (epoch), clock, reply (the reply's number, or null for a request with no tools),
holding}.
Every request body is saved as OUTDIR/request-NNN.json (all of them, titles too), headers in request-NNN.headers.json.
Stop it with `kill PID`. Port 8770 is refused (Jonathan's live copy).
"""
import json, os, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]); OUT = sys.argv[2]
SCEN = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else []
if PORT == 8770:
    sys.exit("port 8770 is not allowed")
os.makedirs(OUT, exist_ok=True)
LOCK = threading.Lock(); COUNT = [0]; USED = [0]


def calls_of(reply):
    if "tool" in reply:
        return [reply]
    return reply.get("tools", [])


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, json.dumps({"object": "list", "data": [{"id": "standin", "object": "model"}]}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        if not self.path.endswith("/chat/completions"):
            return self._send(404, b"{}")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"_raw": raw.decode("utf8", "replace")}
        with LOCK:
            COUNT[0] += 1; k = COUNT[0]
            json.dump(body, open(os.path.join(OUT, "request-%03d.json" % k), "w"), indent=2)
            hdr = {h: v for h, v in self.headers.items() if h.lower() not in ("authorization", "x-api-key")}
            json.dump(hdr, open(os.path.join(OUT, "request-%03d.headers.json" % k), "w"), indent=2)
            if body.get("tools"):
                USED[0] += 1; u = USED[0]
                reply = SCEN[u - 1] if u <= len(SCEN) else {"text": "done"}
                u_used = u
            else:
                reply = {"text": "stand-in title"}; u_used = None
            with open(os.path.join(OUT, "requests.jsonl"), "a") as f:
                f.write(json.dumps({"n": k, "t": time.time(), "clock": time.strftime("%H:%M:%S"), "reply": u_used,
                                    "holding": bool(reply.get("hold_until"))}) + "\n")
        hold = reply.get("hold_until")
        if hold:
            end = time.time() + 240
            while not os.path.exists(hold) and time.time() < end:
                time.sleep(0.1)
        uid = uuid.uuid4().hex[:12]
        calls = calls_of(reply)
        tcs = [{"index": i, "id": "call_%s_%d" % (uid, i), "type": "function",
                "function": {"name": c["tool"], "arguments": json.dumps(c.get("args", {}))}} for i, c in enumerate(calls)]
        msg = {"role": "assistant", "content": reply.get("text") if not tcs else None}
        if tcs:
            msg["tool_calls"] = tcs
        finish = "tool_calls" if tcs else "stop"
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        base = {"id": "chatcmpl-" + uid, "created": int(time.time()), "model": body.get("model", "standin")}
        if not body.get("stream"):
            return self._send(200, json.dumps(dict(base, object="chat.completion", usage=usage,
                              choices=[{"index": 0, "message": msg, "finish_reason": finish}])).encode())
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close"); self.end_headers()

        def chunk(delta, fin=None, **extra):
            d = dict(base, object="chat.completion.chunk", choices=[{"index": 0, "delta": delta, "finish_reason": fin}], **extra)
            self.wfile.write(("data: %s\n\n" % json.dumps(d)).encode())
        chunk({"role": "assistant", "content": ""})
        if tcs:
            chunk({"tool_calls": tcs})
        else:
            chunk({"content": reply.get("text", "")})
        chunk({}, finish)
        if (body.get("stream_options") or {}).get("include_usage"):
            d = dict(base, object="chat.completion.chunk", choices=[], usage=usage)
            self.wfile.write(("data: %s\n\n" % json.dumps(d)).encode())
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush(); self.close_connection = True


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print("standin listening on 127.0.0.1:%d pid %d" % (PORT, os.getpid()), flush=True)
    srv.serve_forever()
