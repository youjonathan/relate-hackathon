"""A stand-in for Anthropic's Messages API that Claude Code can talk to (no model, no key).

    python3 standin_anthropic.py PORT OUT_DIR CLAIM_COMMAND

Answers `POST /v1/messages` on 127.0.0.1 as a server-sent-events stream (or one JSON message when the request says
`"stream": false`), the way Claude Code reads it, and `POST /v1/messages/count_tokens`. Every request is saved: its
body in OUT_DIR/requests/NNN.json (the key header left out), one summary line in OUT_DIR/requests.jsonl with the
arrival time, and what the stand-in answered.

A request that lists tools is the conversation itself ("main"); one that lists none (a title, a quota check) gets the
one word `ok`. The answer to a main request, read from its last user message:
- a text carrying TASK_MARK, before any assistant turn: one `tool_use` of the Bash tool running CLAIM_COMMAND (the
  helper taking its task, as the session-start facts say to);
- a tool result: a short text, so the turn ends (`Stop`);
- a body that holds a wake ending (`WAKE_READ` or `WAKE_QUIET` of hooks.py) it did not hold at the request before:
  one short text, and the summary line says `"wake": true` and which ending;
- anything else: one short text.
"""
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TASK_MARK = "STANDIN-TASK"
WAKE_READ = "This came while you were idle: write your one-line reading, then stop; do not start new work because of it."
WAKE_QUIET = "This came while you were idle: do not start new work because of it."
WAKE_ANY = "This came while you were idle"


def last_user(body: dict) -> dict:
    for m in reversed(body.get("messages") or []):
        if m.get("role") == "user":
            return m
    return {}


def blocks(message: dict) -> list:
    c = message.get("content")
    return [{"type": "text", "text": c}] if isinstance(c, str) else (c or [])


def text_of(message: dict) -> str:
    out = []
    for b in blocks(message):
        if b.get("type") == "text":
            out.append(b.get("text", ""))
        elif b.get("type") == "tool_result":
            c = b.get("content")
            out.append(c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict)))
    return "\n".join(out)


def sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


class StandIn:
    def __init__(self, port: int, out_dir, claim_command: str):
        self.out = Path(out_dir)
        (self.out / "requests").mkdir(parents=True, exist_ok=True)
        self.claim = claim_command
        self.lock = threading.Lock()
        self.n = 0
        self.wake_seen = 0
        self.events = []  # the summary lines, in order
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                try:
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    body = json.loads(raw) if raw else {}
                except (ValueError, TypeError):
                    body = {}
                path = self.path.split("?")[0]
                if path == "/v1/messages/count_tokens":
                    return self.reply_json({"input_tokens": 100})
                if path != "/v1/messages" or not isinstance(body, dict):
                    return self.reply_json({"type": "error", "error": {"type": "not_found_error", "message": "stand-in"}}, 404)
                content, stop, info = outer.decide(path, self.headers, body)
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    for chunk in outer.stream(body, content, stop):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                else:
                    self.reply_json(outer.message(body, content, stop))

            def reply_json(self, obj, code=200):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def decide(self, path, headers, body):
        now = time.time()
        main = bool(body.get("tools"))
        prior_assistant = sum(1 for m in body.get("messages") or [] if m.get("role") == "assistant")
        last = last_user(body)
        last_text = text_of(last)
        has_result = any(b.get("type") == "tool_result" for b in blocks(last))
        whole = json.dumps(body)
        wakes = whole.count(WAKE_ANY)
        with self.lock:
            self.n += 1
            n = self.n
            new_wake = main and wakes > self.wake_seen
            if main:
                self.wake_seen = max(self.wake_seen, wakes)
        ending = ("WAKE_READ" if WAKE_READ in whole else "WAKE_QUIET" if WAKE_QUIET in whole else "") if new_wake else ""
        if not main:
            content, kind = [{"type": "text", "text": "ok"}], "aux ok"
        elif new_wake:
            content, kind = [{"type": "text", "text": "Heard it (stand-in): the plan changed; I will not start new work."}], "wake answer"
        elif has_result:
            content, kind = [{"type": "text", "text": "Task recorded. Ready (stand-in)."}], "text after tool result"
        elif TASK_MARK in last_text and prior_assistant == 0:
            content, kind = [{"type": "text", "text": "Recording my task."},
                             {"type": "tool_use", "id": "toolu_standin_claim", "name": "Bash",
                              "input": {"command": self.claim, "description": "Record my task"}}], "tool_use claim"
        else:
            content, kind = [{"type": "text", "text": "Ok (stand-in)."}], "text"
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        line = {"n": n, "t": now, "clock": time.strftime("%H:%M:%S", time.localtime(now)), "path": path,
                "model": body.get("model"), "stream": bool(body.get("stream")), "main": main,
                "tools": len(body.get("tools") or []), "messages": len(body.get("messages") or []),
                "last_user_has_tool_result": has_result, "last_user_text": last_text[:700],
                "wake": new_wake, "wake_ending": ending, "answered": kind}
        redacted = {k: ("<hidden>" if k.lower() in ("x-api-key", "authorization") else v) for k, v in headers.items()}
        (self.out / "requests" / f"{n:03d}.json").write_text(json.dumps({"headers": redacted, "body": body}, indent=1))
        with self.lock:
            self.events.append(line)
            with open(self.out / "requests.jsonl", "a") as f:
                f.write(json.dumps(line) + "\n")
        return content, stop, line

    def message(self, body, content, stop):
        return {"id": "msg_standin", "type": "message", "role": "assistant", "model": body.get("model") or "claude-standin",
                "content": content, "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 5}}

    def stream(self, body, content, stop):
        msg = self.message(body, [], None)
        msg["usage"] = {"input_tokens": 10, "output_tokens": 1}
        yield sse("message_start", {"type": "message_start", "message": msg})
        for i, b in enumerate(content):
            if b["type"] == "text":
                yield sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
                yield sse("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": b["text"]}})
            else:
                yield sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {
                    "type": "tool_use", "id": b["id"], "name": b["name"], "input": {}}})
                yield sse("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {
                    "type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
            yield sse("content_block_stop", {"type": "content_block_stop", "index": i})
        yield sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}})
        yield sse("message_stop", {"type": "message_stop"})

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    if len(sys.argv) != 4 or not sys.argv[1].isdigit():
        sys.exit("usage: python3 standin_anthropic.py PORT OUT_DIR CLAIM_COMMAND")
    s = StandIn(int(sys.argv[1]), sys.argv[2], sys.argv[3])
    print(f"stand-in on http://127.0.0.1:{s.port}", flush=True)
    s.thread.join()
