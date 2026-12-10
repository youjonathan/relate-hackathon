"""A fixed stand-in for Anthropic's Messages API, for the assistant stills (tools/screen-stills/README.md).

Run: python tools/screen-stills/standin_anthropic.py PORT
It listens on 127.0.0.1 only and answers POST /v1/messages in four ways: a Talk question (`<asked>`) with a short
sentence, and with a drafted change (built from the design's team chat, tests/fixtures/assistant/pasted.txt: the saver
and account sign-in go, everything else stays, two new parts are added) when the question holds that chat; a Notes
request (`<notes>` and `<turns>`) with the same believable Clipboard lines as tests/talk_standin.py; the Event
screen's paste; and the sorting of a helper's question with nothing. It reads the product state out of the request, so
the part ids it answers with are the ones the page server sent. No model is called and no network is used.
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
            "new_parts": [{"title": "Paste from keyboard", "description": "Earlier copies paste from the keyboard itself, with no app to open first.",
                           "quote": "What if you just paste earlier copies from the keyboard?"},
                          {"title": "Pairing", "description": "Pair the phone and the laptop so each laptop is known without an account.",
                           "quote": "By pairing the phone and the laptop."}]}


# stand-in words (picks page)
NOTES_WHO = ["People who copy several things on an iPhone and paste them later, in another app.",
             "People who type fast and will not stop to open an app."]
NOTES_UNDECIDED = ["How long a copy is kept without a pin: the helpers chose 8 hours; the team has not.",
                   "Whether images are saved at all."]
NOTES_SAID = "Wrote who it is for and two open questions from what Jonathan pasted."
TALK_SAID = "Noted. Nothing in the signed product changes, so nothing waits to be confirmed."
TALK_DRAFT_SAID = "A change is drafted from what you said. Nothing changes until a person confirms it."
DRAFTS = "paste earlier copies from the keyboard"   # the words of the chat that changes the product


def empty_of(schema):
    """The emptiest value that fits a JSON schema (strings take "" when the enum allows it, else the first of it)."""
    kind = schema.get("type")
    if kind == "object":
        return {k: empty_of(v) for k, v in (schema.get("properties") or {}).items()}
    if kind == "array":
        return []
    if kind == "boolean":
        return False
    enum = schema.get("enum")
    return ("" if "" in enum else enum[0]) if enum else ""


def talk_answer(text, schema):
    """A Talk question's answer: one sentence citing the first numbered line; a drafted change when the chat asks for one."""
    state = None
    m = re.search(r"drafting a change:\n(.*?)\n\nThe question", text, re.S)
    if m and m.group(1).startswith("{"):
        state = json.loads(m.group(1))
    asked = re.search(r"<asked>\n(.*)\n</asked>", text, re.S).group(1)
    answer = empty_of(schema)
    cite = re.search(r"(?m)^(f\d+): ", text)
    answer["answered"] = True
    drafts = DRAFTS in asked and state is not None
    answer["sentences"] = [{"text": TALK_DRAFT_SAID if drafts else TALK_SAID, "facts": [cite.group(1)] if cite else []}]
    if drafts:
        answer["wants_change"] = True
        answer["change"] = suggestion(state)
    return answer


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
        schema = body["output_config"]["format"]["schema"]
        if "<notes>" in text and "<turns>" in text:
            answer = {"who": list(NOTES_WHO), "undecided": list(NOTES_UNDECIDED), "said": NOTES_SAID}
        elif "<asked>" in text:
            answer = talk_answer(text, schema)
        elif "<helper_question>" in text:
            answer = {"plan_lines": [], "team_line": None}
        elif "scoring" in schema["properties"]:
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
