#!/usr/bin/env python3
"""A stand-in for `claude -p` for the video helpers' tests: the flags and stream-json shapes of the real command
(as `tests/crew_standin.py` has them), no model, no login, no network, no cost. It is not a test file.

Answers `--version` and `auth status` (so `crew.check_claude` passes), and a `-p` call: the prompt comes on standard
input; its first line is `Job: judge`, `Job: keep` or `Job: script`.
  judge: one valid note for each rule of the batch (`- R3 (frames): ...` lines), at second 1 (or the middle of a
         shorter video), on a picture it finds in its working folder; invalid ones too when the script asks.
  keep:  a proposal built from the note's words.
  script: lines made from `plan.json` in its working folder: an opening line, one "screen" line for each demo step
         (showing that step), and a closing line.

Behaviour comes from a JSON script named by `VIDEO_STANDIN_SCRIPT`:
  {"judge": {"<batch number>" or "default": {"bad": ["rule", "at_beyond", "at_text", "frame_missing", "frame_path",
                                               "says_empty", "says_long", "no_at"],
                                              "extra": N (more valid notes, to pass the limit of 20),
                                              "cost": 0.5, "no_cost": true, "sleep": seconds, "fail": true,
                                              "garbage": true}},
   "script": {"bad": "few" | "many" | "long_line" | "empty_line" | "bad_shows" | "bad_kind" | "over_limit" | "no_moment",
              "lines": [...] (these lines, as the helper's answer), "cost": 0.5, "fail": true, "garbage": true},
   "keep": {"keep": false, "words": "...", "why": "...", "check": "...", "bad": true, "cost": 0, "fail": true,
            "garbage": true}}
`VIDEO_STANDIN_LOG` names a file; every call is appended to it as one JSON line (arguments, folder, process id,
the folder's files, the prompt)."""

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def script() -> dict:
    path = os.environ.get("VIDEO_STANDIN_SCRIPT")
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else {}


def judge_reply(prompt: str, entry: dict) -> str:
    ids = re.findall(r"^- (\S+) \((?:frames|transcript|timing)\):", prompt, flags=re.M)
    seconds = float(re.search(r"^Length: ([0-9.]+) seconds", prompt, flags=re.M).group(1))
    files = sorted(f for f in os.listdir(".") if f.endswith(".jpg"))
    frame = next((f for f in files if f.startswith("t=")), files[0] if files else "transcript.txt")
    at = 1.0 if seconds > 2 else seconds / 2
    notes = [{"rule": rid, "at": at, "says": f"stand-in note for {rid}", "frame": frame} for rid in ids]
    first = ids[0] if ids else "R1"
    for kind in entry.get("bad", []):
        bad = {"rule": first, "at": at, "says": f"stand-in invalid note ({kind})", "frame": frame}
        if kind == "rule":
            bad["rule"] = "R999"
        elif kind == "at_beyond":
            bad["at"] = seconds + 50
        elif kind == "at_text":
            bad["at"] = "0:01"
        elif kind == "no_at":
            del bad["at"]
        elif kind == "frame_missing":
            bad["frame"] = "t=9999.00.jpg"
        elif kind == "frame_path":
            bad["frame"] = "../input.mp4"
        elif kind == "says_empty":
            bad["says"] = "  "
        elif kind == "says_long":
            bad["says"] = "x" * 301
        notes.append(bad)
    for i in range(int(entry.get("extra", 0))):
        notes.append({"rule": first, "at": at, "says": f"stand-in extra note {i}", "frame": frame})
    return "Judged.\n" + json.dumps({"notes": notes})


def keep_reply(prompt: str, entry: dict) -> str:
    words = re.search(r"^Note: (.*)$", prompt, flags=re.M).group(1).strip()
    proposal = {"keep": entry.get("keep", True), "words": entry.get("words", words),
                "why": entry.get("why", "the team said so in its own note"), "check": entry.get("check", "frames")}
    if entry.get("bad"):
        proposal["check"] = "code:cuts"
    return "Reviewed.\n" + json.dumps(proposal)


def script_reply(entry: dict) -> str:
    plan = json.loads(Path("plan.json").read_text(encoding="utf-8"))
    lines = [{"words": "This is the stand-in script's opening line.", "moment": {"kind": "words", "shows": ""}}]
    for step in plan["steps"]:
        lines.append({"words": f"Here the stand-in shows the step {step['id']}.", "moment": {"kind": "screen", "shows": step["id"]}})
    lines.append({"words": "This is the stand-in script's closing line.", "moment": {"kind": "ending", "shows": ""}})
    while len(lines) < 3:
        lines.insert(1, {"words": "One more stand-in line.", "moment": {"kind": "words", "shows": ""}})
    if "lines" in entry:
        lines = entry["lines"]
    bad = entry.get("bad")
    if bad == "few":
        lines = lines[:2]
    elif bad == "many":
        lines = [lines[1]] * 21
    elif bad == "long_line":
        lines[1]["words"] = "x" * 301
    elif bad == "empty_line":
        lines[1]["words"] = "  "
    elif bad == "bad_shows":
        lines[1]["moment"]["shows"] = "step-that-is-not-there"
    elif bad == "bad_kind":
        lines[1]["moment"]["kind"] = "dance"
    elif bad == "no_moment":
        del lines[1]["moment"]
    elif bad == "over_limit":
        for x in lines[:3]:
            x["words"] = " ".join(["a"] * 149)      # 297 characters, 149 words: about 60 seconds each
    return "Drafted.\n" + json.dumps({"lines": lines})


def zero_of(schema):
    """The emptiest value that fits a JSON schema of the kinds Talk uses (objects, arrays, text, true or false)."""
    kind = schema.get("type")
    if kind == "object":
        return {k: zero_of(v) for k, v in schema["properties"].items()}
    return {"array": [], "string": "", "boolean": False}.get(kind)


def talk_answer(schema: dict, facts: list, video: bool) -> dict:
    """A Talk answer that fits `schema` (as `talk.schema_for` made it) with one sentence resting on the first fact, no change,
    no offer, and `video.wants` as given when the schema has a `video` field. It stands in for the model in Talk tests."""
    out = zero_of(schema)
    out["answered"] = True
    out["sentences"] = [{"text": "The newest check of the video has notes.", "facts": [facts[0]["id"]]}]
    if "video" in out:
        out["video"] = {"wants": video}
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--version" in argv:
        print("2.1.314 (Claude Code stand-in for the video tests)")
        return 0
    if argv[:2] == ["auth", "status"]:
        signed = os.environ.get("VIDEO_STANDIN_SIGNED_IN", "1") != "0"
        print(json.dumps({"loggedIn": signed}))
        return 0 if signed else 1
    if "-p" not in argv:
        print("video_standin: unknown arguments", file=sys.stderr)
        return 2
    prompt = sys.stdin.read()
    job = prompt.splitlines()[0].removeprefix("Job: ").strip() if prompt else "?"
    batch = Path.cwd().name
    by_batch = script().get(job) or {}
    entry = by_batch.get(batch) or by_batch.get("default") or (by_batch if job in ("keep", "script") else {})
    if os.environ.get("VIDEO_STANDIN_LOG"):
        with open(os.environ["VIDEO_STANDIN_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "pid": os.getpid(), "job": job, "batch": batch,
                                "files": sorted(os.listdir(".")), "prompt": prompt}) + "\n")
    session = str(uuid.uuid4())
    emit({"type": "system", "subtype": "init", "cwd": os.getcwd(), "session_id": session, "tools": ["Read", "Glob"],
          "model": "standin", "claude_code_version": "video-standin-1", "uuid": str(uuid.uuid4())})
    if entry.get("fail"):
        print("video_standin: failing on purpose", file=sys.stderr)
        return 1
    slept = 0.0
    while slept < float(entry.get("sleep", 0)):
        time.sleep(0.1)
        slept += 0.1
    replies = {"judge": lambda: judge_reply(prompt, entry), "keep": lambda: keep_reply(prompt, entry), "script": lambda: script_reply(entry)}
    reply = "I cannot tell." if entry.get("garbage") else replies[job]()
    emit({"type": "assistant", "message": {"model": "standin", "id": "msg_" + uuid.uuid4().hex[:24], "type": "message",
                                           "role": "assistant", "content": [{"type": "text", "text": reply}],
                                           "stop_reason": "end_turn"},
          "parent_tool_use_id": None, "session_id": session, "uuid": str(uuid.uuid4())})
    result = {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 5, "num_turns": 1, "result": reply,
              "stop_reason": "end_turn", "session_id": session, "usage": {}}
    if not entry.get("no_cost"):
        result["total_cost_usd"] = entry.get("cost", 0)
    emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
