"""A stand-in for Anthropic's messages address, for the talk box's "one thing at a time" tests (no model, no key).

    python3 tests/talknext_standin.py PORT

answers `POST /v1/messages` on 127.0.0.1 in the real response shape. A suggestion request is known by its numbered
lines ("Option <id>: title", "The note “title” supports|contradicts|is about option <id>."); anything else gets a 400.
The answer follows one fixed rule: the option with the most notes that support it, less the notes that contradict
it, wins when it is strictly ahead of every other; its reason is one sentence citing the supporting notes' lines
(at most 3); a tie, or no notes, answers option "" and no reasons.

A news request (the numbered lines "n1: ..." of "Since you last looked") is known by "numbered lines:\nn1: ". Its rule:
one sentence for each of the newest 4 lines, newest first, each the line's own words (a line's Check included) and
citing that line; `news_reply` (a dict) replaces it.

It is `talk_standin.StandIn` with another rule: `mode` ("401", "429", "500", "refusal", "max_tokens", "garbage"),
`reply` (a dict that replaces the rule's answer), `calls` and `seen` work the same.
"""

import json
import re
import sys

from talk_standin import StandIn, message


def rule(content: str) -> dict:
    lines = dict(re.findall(r"(?m)^(f\d+): (.*)$", content))
    options = {m.group(1): m.group(2) for l in lines.values() for m in [re.match(r"Option (\S+): (.*)", l)] if m}
    score = {o: 0 for o in options}
    cites = {o: [] for o in options}
    for fid, line in lines.items():
        m = re.match(r"The note “.*” (supports|contradicts|is about) option (\S+?)\.", line)
        if m and m.group(2) in score:
            if m.group(1) == "supports":
                score[m.group(2)] += 1
                cites[m.group(2)].append(fid)
            elif m.group(1) == "contradicts":
                score[m.group(2)] -= 1
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    if not ranked or (len(ranked) > 1 and ranked[0][1] == ranked[1][1]) or ranked[0][1] <= 0:
        return {"option": "", "because": []}
    best = ranked[0][0]
    return {"option": best, "because": [{"text": f"The notes favour {options[best]}.", "rests": cites[best][:3]}]}


def news_rule(content: str) -> dict:
    lines = re.findall(r"(?m)^(n\d+): (.*)$", content)
    return {"sentences": [{"text": text[:300], "rests": [nid]} for nid, text in reversed(lines[-4:])]}


class TalkNextStandIn(StandIn):
    news_reply = None

    def answer(self, path: str, body):
        if path != "/v1/messages" or not isinstance(body, dict):
            return 404, b"{}"
        content = body.get("messages", [{}])[0].get("content", "")
        news = "numbered lines:\nn1: " in content
        if "numbered facts:\nf1: " not in content and not news:
            return 400, json.dumps({"type": "error", "error": {"message": "not a suggestion request"}}).encode()
        m = self.mode
        if m in ("401", "429", "500"):
            return int(m), json.dumps({"type": "error", "error": {"message": "stand-in failure"}}).encode()
        if m == "refusal":
            return 200, json.dumps(message("", stop="refusal")).encode()
        if m == "max_tokens":
            return 200, json.dumps(message('{"option": "', stop="max_tokens")).encode()
        if m == "garbage":
            return 200, b"<html>"
        if news:
            return 200, json.dumps(message(json.dumps(self.news_reply if self.news_reply is not None else news_rule(content)))).encode()
        return 200, json.dumps(message(json.dumps(self.reply if self.reply is not None else rule(content)))).encode()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python3 tests/talknext_standin.py PORT")
    s = TalkNextStandIn(int(sys.argv[1]))
    print(f"talk next stand-in on {s.url}", flush=True)
    try:
        s.thread.join()
    except KeyboardInterrupt:
        s.close()
