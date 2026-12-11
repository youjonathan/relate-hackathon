"""A stand-in for Anthropic's messages address, for the talk box's tests and checks (no model, no key).

    python3 tests/talk_standin.py PORT

answers `POST /v1/messages` on 127.0.0.1 in the real response shape. A talk request is known by its
`<asked>` tags; anything else gets a 400. The answer follows fixed rules on the question, read from the
user message the talk box builds (its numbered facts `f<n>: line`, its product state, its question):

- a question about who has (not) heard: one sentence for each fact that says a helper has not heard,
  citing it (at most 4); when none says so, one sentence citing the facts that say who heard;
- "drop <part>" or "cut <part>" with a part of the product state: a sentence citing the line about that
  part, and a change that drops that main part and keeps every other;
- with no product state (no plan yet) and a question that starts "We are building" or "We're building": a first
  plan, `wants_plan` true: `idea` the words after "building" up to the first full stop (cut to 80), `sentence`
  the first sentence, `product` the first two sentences, one part for each line that starts with "- ", quotes
  empty, one sentence citing the fact that says there is no plan; with no "- " line, `answered` false;
- "hand <part> to <laptop>" or "take <part> back" with a part of the product state: a sentence citing the line
  about that part (else the first line), and, when the request's schema has `handout`, an offer of that part
  to that laptop (the words after "to" with a trailing "'s laptop" or " laptop" left off; "" for "take back");
- "tell <helper> to <words>", "ask <helper> to <words>" or "send <helper> <words>" with a helper whose id is in the
  request's `message.agent` enum (the helper's name with its punctuation left out matches the id's): a sentence
  citing the line about that helper (else the first line), and, when the schema has `message`, an offer of the
  words to that helper (the first letter capital);
- anything else: `answered` false, no sentences, no change (and no plan).

When the request lists the tool `look_back` and `look` (a list of tool inputs) is set, the stand-in plays a model
that looks back: it answers each request with a `tool_use` of the next input until every one has been called
(an item of `look` that is a list is several calls in one request, as the real model makes them; a call the
program refused is still a call), then gives its answer. After a look-back, a looked-back line
"<Name> said at <HH:MM>: “<words>”" (in a tool result that is not an error) is answered as a line the plan does
not hold: one sentence citing it and, with a product state, a change that adds a part with those words, its
reason "<Name> said at <HH:MM>: “<words>”". `reply` may be a function of the request body.

A Notes request (the user message holds `<notes>` and `<turns>`, src/gatekeeper/noteswrites.py) is answered with `notes_reply`
when the test sets one (a dict, or a function of the request body; a talk test's `reply` is never used), else with the fixed
Notes answer of `notes_rule` (the same two lists for any turns, so a second write over notes that already hold them is
unchanged). Notes requests are kept in `notes_seen` and are not counted in `calls` or `seen`. The Notes words are test data only.

A sorting of a helper's question (the user message holds `<helper_question>`) is answered with `reply` (a dict, or a
function of the request body, so a test can make it point at chosen ids, an invalid id, a team key, nothing, or carry
its own sentence in an extra field) and by default points at nothing: `{"plan_lines": [], "team_line": null}`.

When the request's schema has `team_call` or `decided`, every answer carries them with `is` and `wants` false and
empty fields, unless the test's `reply` holds its own.

When the request's schema has `research` (the shelf's reports are offered), every answer carries one (`kind` "", empty
question and reports unless a rule offers one). The facts `Report <id> "<title>", written at ...` are the reports. A rule reads the
person's own last line of the question, after the lines that quote a passage ("The person quotes this passage from the
report "<title>": ...") or pick reports ("The person picked these reports: "<a>", "<b>""):
- "research <words>" or "look into <words>": a sentence citing the first fact and `kind` "ask", `question` the words,
  `follows_up` the report the person's line names by title, else the quoted report, else "";
- a quoted passage and a line with "overhyped" or "feels": `kind` "view", one sentence citing the quoted report's fact;
- "compare" with two or more reports named by title in the line or picked: `kind` "compare", `reports` their ids, one
  sentence citing their facts.

When the request's schema has `handout`, every answer carries one (`wants` false, empty part and laptop unless
a rule above offers one); when it has `message`, every answer carries one (`wants` false, empty agent and words
unless a rule above offers one).

`StandIn` starts in a thread on a free port for a test. Its `mode` makes it fail the way the real one
can ("401", "429", "500", "refusal", "max_tokens", "garbage"), `reply` (a dict) replaces the rules'
answer, `calls` counts the requests it got and `seen` keeps them (a Notes request is kept in `notes_seen` and not counted).
"""

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EMPTY_PLAN = {"idea": "", "sentence": "", "reason": "", "product": "", "parts": []}
EMPTY_CHANGE = {"fits": False, "why_not": "", "sentence": "", "reason": "", "product": "",
                "parts": [], "new_parts": []}


def message(text: str, stop: str = "end_turn") -> dict:
    return {"id": "msg_talk_test", "type": "message", "role": "assistant", "stop_reason": stop,
            "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": text}]}


def read_request(content: str):
    """(facts as {id: line}, state or None, asked) from the talk box's user message."""
    lines = dict(re.findall(r"(?m)^(f\d+): (.*)$", content))
    m = re.search(r"drafting a change:\n(.*?)\n\nThe question", content, re.S)
    state = json.loads(m.group(1)) if m and m.group(1).startswith("{") else None
    asked = re.search(r"<asked>\n(.*)\n</asked>", content, re.S).group(1)
    return lines, state, asked


def first_plan(facts: dict, asked: str) -> dict:
    """The answer for a team with no plan: a plan from the words, or `answered` false."""
    out = {"answered": False, "sentences": [], "wants_plan": False, "plan": EMPTY_PLAN}
    m = re.match(r"\s*we(?: a|')re building\s*(.*)", asked, re.S | re.I)
    parts = [ln[2:].strip() for ln in asked.splitlines() if ln.startswith("- ") and ln[2:].strip()]
    none = next((i for i, l in facts.items() if l.startswith("There is no plan yet")), None)
    if not m or not parts or none is None:
        return out
    sentences = [x.strip() for x in re.split(r"(?<=\.)\s+", asked.split("\n- ")[0].strip()) if x.strip()]
    out.update(answered=True, wants_plan=True, sentences=[
        {"text": "A first plan is drafted from your words. Nothing changes until a person confirms it.",
         "facts": [none]}],
        plan={"idea": m.group(1).split(".")[0].strip()[:80], "sentence": sentences[0][:200],
              "reason": "", "product": " ".join(sentences[:2])[:2000],
              "parts": [{"title": t[:80], "description": "", "quote": ""} for t in parts]})
    return out


def hand_offer(facts: dict, state, asked: str):
    """(sentence, offer) for a request to hand a part over or take it back, else None."""
    if state is None:
        return None
    m = re.match(r"\s*hand\s+(.+?)\s+to\s+(.+?)\s*[.!?]?\s*$", asked, re.I)
    back = re.match(r"\s*take\s+(.+?)\s+back\b.*$", asked, re.I)
    if not (m or back):
        return None
    name = (m or back).group(1).lower()
    laptop = re.sub(r"(?i)(?:'s)?\s+laptop$", "", m.group(2).strip()) if m else ""
    part = next((p for p in state["parts"] if p["name"].lower() == name), None)
    if part is None:
        return None
    cite = next((i for i, l in facts.items() if part["name"] in l), next(iter(facts), None))
    text = (f'{part["name"]} would go to {laptop}\'s laptop. Nothing is handed over until a person clicks.' if laptop
            else f'{part["name"]} would be taken back from every laptop. Nothing is handed over until a person clicks.')
    return {"text": text, "facts": [cite]}, {"wants": True, "part": part["id"], "laptop": laptop,
                                    "brief": f'{part["name"]} is a part of the plan. Done when it works.' if laptop else ""}


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def message_offer(facts: dict, schema, asked: str):
    """(sentence, offer) for a request to tell, ask or send a helper something, else None."""
    agents = (((schema or {}).get("properties") or {}).get("message") or {}).get("properties", {}).get("agent", {}).get("enum", [])
    m = (re.match(r"\s*(?:tell|ask)\s+(\S+)\s+to\s+(.+?)\s*$", asked, re.I | re.S)
         or re.match(r"\s*send\s+(\S+)\s+(.+?)\s*$", asked, re.I | re.S))
    if not m:
        return None
    agent = next((a for a in agents if a and _plain(m.group(1)) in (_plain(a), _plain(re.sub(r"^agent-", "", a)))), None)
    if agent is None:
        return None
    words = m.group(2)[:1].upper() + m.group(2)[1:]
    cite = next((i for i, l in facts.items() if m.group(1).lower() in l.lower()), next(iter(facts), None))
    return ({"text": f"A message to {m.group(1)} is drafted. Nothing is sent until a person clicks.", "facts": [cite]},
            {"wants": True, "agent": agent, "words": words})


def research_rule(facts: dict, schema, asked: str):
    """(sentence, research) for the research rules in the docstring, else None."""
    props = (((schema or {}).get("properties") or {}).get("research") or {}).get("properties")
    if props is None:
        return None
    ids = props["follows_up"]["enum"]
    titles = {}   # report id -> (title, fact id)
    for fid, line in facts.items():
        m = re.match(r'Report (\S+) "(.*?)", written at', line)
        if m:
            titles[m.group(1)] = (m.group(2), fid)
    lines = asked.splitlines()
    own = lines[-1]
    quoted = re.search(r'quotes this passage from the report "(.*?)": ', asked)
    picked = re.findall(r'"(.*?)"', asked.split("picked these reports: ")[1].splitlines()[0]) if "picked these reports: " in asked else []
    named = lambda text: [i for i, (t, _) in titles.items() if i and t.lower() in text.lower()]   # noqa: E731
    first = next(iter(facts), None)
    want = re.match(r"\s*(?:research|look into)\s+(.+?)\s*$", own, re.I)
    if want:
        follows = (named(own) or named(quoted.group(1) if quoted else ""))[:1]
        return ({"text": "Researchers will look into that. They are sent now.", "facts": [first]},
                {"kind": "ask", "question": want.group(1), "follows_up": follows[0] if follows else "", "reports": []})
    if quoted and re.search(r"overhyped|feels", own, re.I):
        got = named(quoted.group(1))
        return ({"text": "That is kept as your view of the passage.", "facts": [titles[got[0]][1] if got else first]},
                {"kind": "view", "question": "", "follows_up": "", "reports": []})
    pair = [i for i, (t, _) in titles.items() if i and (t in picked or t.lower() in own.lower())]
    if re.search(r"compar", own, re.I) and len(pair) >= 2:
        return ({"text": "Both reports were read side by side.", "facts": [titles[i][1] for i in pair]},
                {"kind": "compare", "question": "", "follows_up": "", "reports": pair})
    return None


NOTES_WHO = ["People who copy several things on an iPhone and paste them later, in another app.",
             "People who type fast and will not stop to open an app."]
NOTES_UNDECIDED = ["How long a copy is kept without a pin: the helpers chose 8 hours; the team has not.",
                   "Whether images are saved at all."]
NOTES_SAID = "Wrote who it is for and two open questions from what Jonathan pasted."


def is_notes(content: str) -> bool:
    return "<notes>" in content and "<turns>" in content


def notes_rule(content: str) -> dict:
    """The fixed Notes answer for the Clipboard example, whatever the turns say."""
    return {"who": list(NOTES_WHO), "undecided": list(NOTES_UNDECIDED), "said": NOTES_SAID}


def rules(content: str, schema=None) -> dict:
    facts, state, asked = read_request(content)
    if state is None and "There is no plan yet" in content.split("<asked>")[0]:
        return first_plan(facts, asked)
    low = asked.lower()
    out = {"answered": False, "sentences": [], "wants_change": False}
    if "heard" in low:
        silent = [(i, l) for i, l in facts.items() if " has not heard " in l]
        if silent:
            out["answered"] = True
            out["sentences"] = [{"text": f'{l.split(" has not heard ")[0]} has not heard the change yet.',
                                 "facts": [i]} for i, l in silent[:4]]
        else:
            heard = [i for i, l in facts.items() if " heard version " in l][:6]
            if heard:
                out["answered"] = True
                out["sentences"] = [{"text": "Every helper has heard the change.", "facts": heard}]
    drop = re.match(r"\s*(?:drop|cut)\s+(.+?)\s*[.!?]?\s*$", asked, re.I)
    change = dict(EMPTY_CHANGE)
    if drop and state is not None:
        name = drop.group(1).lower()
        mains = [p for p in state["parts"] if p["under"] is None]
        gone = next((p for p in mains if p["name"].lower() == name), None)
        cite = next((i for i, l in facts.items() if gone and gone["name"] in l), None)
        if gone and cite:
            out["answered"] = True
            out["sentences"] = [{"text": f'{gone["name"]} would be dropped. Nothing changes until a person '
                                         "confirms the drafted change.", "facts": [cite]}]
            out["wants_change"] = True
            change = {"fits": True, "why_not": "", "sentence": f'Drop {gone["name"]}.',
                      "reason": f'A person asked to drop {gone["name"]}.',
                      "product": f'{state["product"]} (Without {gone["name"]}.)',
                      "parts": [{"part": p["id"], "keep": p["id"] != gone["id"],
                                 "drop_reason": "" if p["id"] != gone["id"] else "A person asked for it to go.",
                                 "quote": ""} for p in mains],
                      "new_parts": []}
    if state is not None:
        out["change"] = change
    wanted = {"wants": False, "part": "", "laptop": "", "brief": ""}
    hand = hand_offer(facts, state, asked)
    if hand and hand[0]["facts"][0]:
        out["answered"], out["sentences"], wanted = True, [hand[0]], hand[1]
    if "handout" in ((schema or {}).get("properties") or {}):
        out["handout"] = wanted
    said = {"wants": False, "agent": "", "words": ""}
    tell = message_offer(facts, schema, asked)
    if tell and tell[0]["facts"][0]:
        out["answered"], out["sentences"], said = True, [tell[0]], tell[1]
    if "message" in ((schema or {}).get("properties") or {}):
        out["message"] = said
    if "research" in ((schema or {}).get("properties") or {}):
        out["research"] = {"kind": "", "question": "", "follows_up": "", "reports": []}
        found = research_rule(facts, schema, asked)
        if found and found[0]["facts"][0]:
            out["answered"], out["sentences"], out["research"] = True, [found[0]], found[1]
    return out


def earlier_line(body: dict, out: dict) -> dict:
    """`out` changed to answer from the first looked-back line "<Name> said at <HH:MM>: “<words>”", when one came back."""
    found = None
    for m in body["messages"][1:]:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if b.get("type") == "tool_result" and not b.get("is_error") and found is None:
                for fid, line in re.findall(r"(?m)^(f\d+): (.*)$", str(b["content"])):
                    q = re.fullmatch(r"(\w+) said at (\d\d:\d\d): “(.*)”", line)
                    if q and found is None:
                        found = (fid, *q.groups())
    if found is None:
        return out
    fid, who, at, words = found
    _, state, _ = read_request(body["messages"][0]["content"])
    said = f"{who} said at {at}: \u201c{words}\u201d."   # only what the cited line says, never a cause
    if state is not None:
        said += " A change is drafted that adds it to the plan. Nothing changes until a person confirms it in New change."
    out.update(answered=True, sentences=[{"text": said, "facts": [fid]}], wants_change=state is not None)
    if state is not None:
        mains = [p for p in state["parts"] if p["under"] is None]
        out["change"] = {"fits": True, "why_not": "", "sentence": f"Add: {words}"[:200],
                         "reason": f"{who} said at {at}: “{words}”", "product": f'{state["product"]} {words}.',
                         "parts": [{"part": p["id"], "keep": True, "drop_reason": "", "quote": ""} for p in mains],
                         "new_parts": [{"title": "Message limit", "description": words, "quote": words}]}
    return out


class StandIn:
    """The stand-in on a free 127.0.0.1 port, in a thread."""

    def __init__(self, port: int = 0):
        self.mode = "ok"
        self.reply = None
        self.look = []
        self.calls = 0
        self.seen = []
        self.notes_seen = []
        self.notes_reply = None
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                try:
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                except (ValueError, KeyError, TypeError):
                    body = None
                kept = (self.path, {k.lower(): v for k, v in self.headers.items()}, body)
                if is_notes(str(((body or {}).get("messages") or [{}])[0].get("content", "")) if isinstance(body, dict) else ""):
                    outer.notes_seen.append(kept)   # a Notes request is counted apart: it comes from the writer, not from a talk turn
                else:
                    outer.calls += 1
                    outer.seen.append(kept)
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
        helper = "<helper_question>" in content   # the talk box's sorting of a helper's question (talkanswers.py)
        notes = is_notes(content)   # the Notes writer's request (noteswrites.py)
        if "<asked>" not in content and not helper and not notes:
            return 400, json.dumps({"type": "error", "error": {"message": "not a talk request"}}).encode()
        m = self.mode
        if m in ("401", "429", "500"):
            return int(m), json.dumps({"type": "error", "error": {"message": "stand-in failure"}}).encode()
        if m == "refusal":
            return 200, json.dumps(message("", stop="refusal")).encode()
        if m == "max_tokens":
            return 200, json.dumps(message('{"answered": tr', stop="max_tokens")).encode()
        if m == "garbage":
            return 200, b"<html>"
        step = None if helper or notes else self.look_step(body)
        if step is not None:
            return 200, json.dumps(step).encode()
        schema = (body.get("output_config") or {}).get("format", {}).get("schema")
        if notes:   # a Notes request never meets a talk test's `reply`: `notes_reply` (a dict or a function of the body) is its own
            answer = self.notes_reply(body) if callable(self.notes_reply) else (
                self.notes_reply if self.notes_reply is not None else notes_rule(content))
        elif callable(self.reply):
            answer = self.reply(body)
        elif self.reply is not None:
            answer = self.reply
        elif helper:
            answer = {"plan_lines": [], "team_line": None}
        else:
            answer = earlier_line(body, rules(content, schema)) if self.look else rules(content, schema)
        props = (schema or {}).get("properties") or {}
        if isinstance(answer, dict):   # a plan's answer has neither; a reply that holds them keeps its own
            if "team_call" in props:
                answer.setdefault("team_call", {"is": False, "class": "", "ask": {
                    "wants": False, "title": "", "options": [], "under": ""}})
            if "decided" in props:
                answer.setdefault("decided", {"wants": False, "chose": "", "why": "", "rests": []})
        return 200, json.dumps(message(json.dumps(answer))).encode()

    def look_step(self, body):
        """The next `tool_use` message when the request lists `look_back` and calls are left in `look`."""
        if not self.look or "look_back" not in [t.get("name") for t in body.get("tools") or []]:
            return None
        used = sum(1 for m in body["messages"] if m["role"] == "assistant")
        if used >= len(self.look):
            return None
        step = self.look[used]
        inputs = step if isinstance(step, list) else [step]   # a list is several calls in one request
        return {"id": "msg_talk_tool", "type": "message", "role": "assistant", "stop_reason": "tool_use",
                "content": [{"type": "text", "text": "Looking back."},
                            *({"type": "tool_use", "id": f"toolu_{used}_{j}", "name": "look_back", "input": one}
                              for j, one in enumerate(inputs))]}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python3 tests/talk_standin.py PORT")
    s = StandIn(int(sys.argv[1]))
    print(f"talk stand-in on {s.url}", flush=True)
    try:
        s.thread.join()
    except KeyboardInterrupt:
        s.close()
