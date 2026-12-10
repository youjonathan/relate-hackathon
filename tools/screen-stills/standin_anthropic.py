"""A fixed stand-in for Anthropic's Messages API, for the assistant stills (tools/screen-stills/README.md).

Run: python tools/screen-stills/standin_anthropic.py PORT
It listens on 127.0.0.1 only and answers every POST /v1/messages with the same kind of suggestion, built
from the design's team chat (tests/fixtures/assistant/pasted.txt): the saver and account sign-in go,
everything else stays, and two new parts are added. It reads the product state out of the request, so the
part ids it answers with are the ones the page server sent. No model is called and no network is used.
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

# stand-in words (picks page)
GOES = {"saver": ("iOS does not let an app read the clipboard in the background.", "The saver goes too then, and the alerts with it."),
        "sign-in": ("Copies go only between your own phone and laptop now, so sign-in is not needed.", "Then we don't need sign-in at all.")}
STAYS = {"pins": "I'd keep the pins.", "history": "keep the pins and the history",
         "laptop link": "The laptop link still works, but with no account."}


def suggestion(state):
    parts = []
    for p in state["parts"]:
        if p.get("under"):
            continue
        name = p["name"].lower()
        goes = next((v for k, v in GOES.items() if k in name), None)
        stays = next((v for k, v in STAYS.items() if k in name), "")
        parts.append({"part": p["id"], "keep": goes is None, "drop_reason": goes[0] if goes else "",
                      "quote": goes[1] if goes else stays})
    return {"fits": True, "why_not": "",
            "sentence": "You paste earlier copies from the keyboard, not from an app.",
            "reason": "iOS doesn't let an app read the clipboard in the background, so the app missed most copies. "
                      "The laptop link was built on sign-in, so it now needs no account.",
            "product": "Everything you copied today is one tap away, in a row above the keyboard. Copies you pin stay at the top, "
                       "and what you copy on your laptop shows up on your phone, with no account to sign in to.",
            "parts": parts,
            "new_parts": [{"title": "Keyboard row", "description": "A row above the keyboard shows your latest copies; tap one to paste it.",
                           "quote": "What if you just paste earlier copies from the keyboard?"},
                          {"title": "Pairing", "description": "Pair the phone and the laptop so each laptop is known without an account.",
                           "quote": "By pairing the phone and the laptop."}]}


def event_suggestion(pasted):
    lines = [l.strip() for l in pasted.splitlines()]
    scoring = []
    for l in lines:
        m = re.match(r"(.+?) \((\d+) points?\):", l)
        if m:
            scoring.append({"sentence": l, "name": m.group(1), "points": m.group(2)})
    items = []
    if "A complete submission includes:" in lines:
        for l in lines[lines.index("A complete submission includes:") + 1:]:
            if l.startswith("If your project uses") or not l:
                break
            items.append({"words": l})
    deadline = next(iter(re.findall(r"[A-Z][a-z]{2} \d{1,2}, \d{4} @ \d{1,2}:\d{2}[ap]m [A-Z]{3}", pasted)), "")
    name = "Relate by Neo4j Hackathon" if "Relate by Neo4j Hackathon" in pasted else ""
    return {"name": name, "deadline_words": deadline, "scoring": scoring, "items": items}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = body["messages"][0]["content"]
        if "scoring" in body["output_config"]["format"]["schema"]["properties"]:
            pasted = text.split("<pasted>\n", 1)[1].rsplit("\n</pasted>", 1)[0]
            answer = event_suggestion(pasted)
        else:
            state = json.loads(text.split("The product now:\n", 1)[1].split("\n\nWhat the team said", 1)[0])
            answer = suggestion(state)
        raw = json.dumps({"id": "msg_standin", "type": "message", "role": "assistant", "stop_reason": "end_turn",
                          "content": [{"type": "text", "text": json.dumps(answer)}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
