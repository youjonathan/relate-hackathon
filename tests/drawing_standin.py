"""A stand-in for Anthropic's messages address for the tests of the product drawing (src/gatekeeper/productsketch.py): no
model, no key. `python3 tests/drawing_standin.py PORT` answers `POST /v1/messages` on 127.0.0.1 in the real response shape.
A drawing request is known by its `<statement>` tags; anything else gets a 400.

By default the answer is a good one built from the request itself: the frame the request suggests and a tree of one `card`
block for each main part it lists, tagged with the part's id, inside a `group`, every key of the answer's shape present (an
empty one means "not there", as the program's reader expects). `reply` (a dict, or a function of the request body) replaces it,
`mode` makes it fail the way the real one can ("401", "429", "500", "refusal", "max_tokens", "garbage"), `calls` counts the
requests it got and `seen` keeps them."""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def message(text: str, stop: str = "end_turn") -> dict:
    return {"id": "msg_drawing_test", "type": "message", "role": "assistant", "stop_reason": stop,
            "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": text}]}


def block(type_, part="", text="", items=(), children=()):
    """A block in the answer's own shape: every key there, empty when not used."""
    return {"type": type_, "part": part, "text": text, "items": list(items), "children": list(children)}


def read_request(content: str):
    """(the frame suggested, the parts as listed) from the program's user message."""
    frame = re.search(r"The frame suggested by the program: (\w+)", content).group(1)
    parts = json.loads(re.search(r"Its parts, as JSON:\n(.*?)\n\nThe frame suggested", content, re.S).group(1))
    return frame, parts


def good_answer(content: str) -> dict:
    frame, parts = read_request(content)
    cards = [block("card", p["id"], p["title"], ["Open"]) for p in parts if p["parent"] is None]
    return {"frame": frame, "tree": block("group", "", "", (), cards)}


class StandIn:
    """The stand-in on a free 127.0.0.1 port, in a thread."""

    def __init__(self, port: int = 0):
        self.mode = "ok"
        self.reply = None
        self.calls = 0
        self.seen = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                try:
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                except (ValueError, KeyError, TypeError):
                    body = None
                outer.calls += 1
                outer.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                code, raw = outer.answer(self.path, body)
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/v1/messages"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def answer(self, path: str, body):
        if path != "/v1/messages" or not isinstance(body, dict):
            return 404, b"{}"
        content = body.get("messages", [{}])[0].get("content", "")
        if "<statement>" not in content:
            return 400, json.dumps({"type": "error", "error": {"message": "not a drawing request"}}).encode()
        m = self.mode
        if m in ("401", "429", "500"):
            return int(m), json.dumps({"type": "error", "error": {"message": "stand-in failure"}}).encode()
        if m == "refusal":
            return 200, json.dumps(message("", stop="refusal")).encode()
        if m == "max_tokens":
            return 200, json.dumps(message('{"frame": "ph', stop="max_tokens")).encode()
        if m == "garbage":
            return 200, b"<html>"
        answer = self.reply(body) if callable(self.reply) else self.reply if self.reply is not None else good_answer(content)
        return 200, json.dumps(message(json.dumps(answer))).encode()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python3 tests/drawing_standin.py PORT")
    s = StandIn(int(sys.argv[1]))
    print(f"drawing stand-in on {s.url}", flush=True)
    try:
        s.thread.join()
    except KeyboardInterrupt:
        s.close()
