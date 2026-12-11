"""A stand-in for Anthropic's messages address for the tests of the live frame's part overlay measure
(src/gatekeeper/livemeasure.py): no model, no key. `python3 tests/live_standin.py PORT` answers `POST /v1/messages` on 127.0.0.1
in the real response shape. A placement request is known by its "The elements of the page's opening screen:" line; anything else
gets a 400.

By default the answer is a good one built from the request itself: each part listed goes to the first element whose words
hold the part's title (any capitals), else 0 ("none"). `reply` (a dict, or a function of the request body) replaces it, `mode`
makes it fail the way the real one can ("401", "429", "500", "refusal", "max_tokens", "garbage"), `calls` counts the requests it
got and `seen` keeps them."""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def message(text: str, stop: str = "end_turn") -> dict:
    return {"id": "msg_live_test", "type": "message", "role": "assistant", "stop_reason": stop,
            "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": text}]}


def read_request(content: str):
    """(the parts as listed, the element lines) from the program's user message."""
    parts = json.loads(re.search(r"The parts, as JSON:\n(.*?)\n\nThe elements of the page's opening screen:", content, re.S).group(1))
    lines = content.split("The elements of the page's opening screen:\n", 1)[1].splitlines()
    return parts, lines


def good_answer(content: str) -> dict:
    parts, lines = read_request(content)
    placements = []
    for p in parts:
        number = next((i for i, line in enumerate(lines, 1) if p["title"].casefold() in line.casefold()), 0)
        placements.append({"part": p["id"], "element": number})
    return {"placements": placements}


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
        if "The elements of the page's opening screen:" not in content:
            return 400, json.dumps({"type": "error", "error": {"message": "not a placement request"}}).encode()
        m = self.mode
        if m in ("401", "429", "500"):
            return int(m), json.dumps({"type": "error", "error": {"message": "stand-in failure"}}).encode()
        if m == "refusal":
            return 200, json.dumps(message("", stop="refusal")).encode()
        if m == "max_tokens":
            return 200, json.dumps(message('{"placements": [', stop="max_tokens")).encode()
        if m == "garbage":
            return 200, b"<html>"
        answer = self.reply(body) if callable(self.reply) else self.reply if self.reply is not None else good_answer(content)
        return 200, json.dumps(message(json.dumps(answer))).encode()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python3 tests/live_standin.py PORT")
    s = StandIn(int(sys.argv[1]))
    print(f"live stand-in on {s.url}", flush=True)
    try:
        s.thread.join()
    except KeyboardInterrupt:
        s.close()
