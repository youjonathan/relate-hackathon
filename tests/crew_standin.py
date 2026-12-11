#!/usr/bin/env python3
"""A stand-in for `claude -p` for the research crew's tests: the flags and stream-json shapes of the
real command, no model, no login, no network, no cost. It is not a test file.

It reads the crew's prompt (on standard input, as the crew sends it; an argument works too) for its job and round (the prompt's first two lines are `Job: NAME` and
`Round: N of M`), runs the job folder's installed hooks the way Claude Code does (through
`tools/real-session/standin_claude.py`'s session), runs the folder's `./note` wrapper for each note the
script gives that job in that round, and ends with the checklist line and a `result` line carrying
`total_cost_usd`. The editor's call (`Job: editor`) writes a JSON report built from the run's
`input.json` file.

Behaviour comes from a JSON script named by `CREW_STANDIN_SCRIPT`:
  {"jobs": {"<job>": {"<round>" or "default": {"notes": [{"title", "summary", "address" | "argument",
                                                          "supports": [...], "contradicts": [...], "concerns": [...], "extra_args": [...]}],
                                                "done": [checklist words] | "all", "left": [...], "marks": [...],
                                                "checks": [...], "facts": [...], "questions": [...],   (the judge's closing lists, as given)
                                                "cost": 0.5, "no_cost": true, "sleep": seconds, "ignore_term": true, "fail": true}}},
   "editor": {"text" (the short version), "valid": N, "nested_part": N, "bad_note": N, "bad_part": N, "bad_mark": N, "no_marks_key": true,
              "no_sections": true, "long_section": true, "bad_footnote": true, "title", "fail": true, "empty_object": true (the reply is `{}`)}}
The editor's report is the shelf's prose: a title, a short version, the three sections (each ends with footnote marks for the run's
first notes) and the suggestions and marks. A call with `reports` in its input file (the comparing editor) gets the compare sections.
Every call is appended to the file named by `CREW_STANDIN_LOG` (its arguments, folder, process id and
the result of each tool call)."""

import argparse
import importlib.util
import json
import os
import re
import shlex
import signal
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("standin_claude", REPO / "tools" / "real-session" / "standin_claude.py")
base = importlib.util.module_from_spec(_spec)
sys.modules["standin_claude"] = base
_spec.loader.exec_module(base)


class Recording(base.Session):
    """The stand-in's session, keeping what each tool call answered."""

    def __init__(self, args):
        super().__init__(args)
        self.tool_results: list = []

    def run_tool(self, name, tool_input):
        out = super().run_tool(name, tool_input)
        self.tool_results.append({"tool": name, "command": tool_input.get("command"), "text": out[0], "is_error": out[1]})
        return out


def entry_for(script: dict, job: str, round_no: int) -> dict:
    by_round = (script.get("jobs") or {}).get(job) or {}
    return by_round.get(str(round_no)) or by_round.get("default") or {}


def note_command(note: dict) -> str:
    parts = ["./note", "--title", note["title"], "--summary", note.get("summary", "a finding")]
    if "argument" in note:
        parts += ["--argument", note["argument"]]
    else:
        parts += ["--address", note.get("address", "https://example.org/" + re.sub(r"\W+", "-", note["title"]))]
    parts += list(note.get("extra_args", []))  # what a job might add: flags the wrapper must not let it override
    for stance in ("supports", "contradicts", "concerns"):
        if note.get(stance):
            parts += [f"--{stance}", *note[stance]]
    return " ".join(shlex.quote(p) for p in parts)


def editor_report(spec: dict, input_path: str) -> str:
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    comparing = "reports" in data
    notes = [n["id"] for n in data["notes"]]
    parts = data.get("top_level_parts") or [p["id"] for p in data.get("parts", [])]
    suggestions = []
    spec_n = (lambda k: 0 if comparing else int(spec.get(k, 0)))   # the comparing editor has no parts to suggest changes to
    for i in range(spec_n("valid")):
        suggestions.append({"sentence": f"Change {i + 1}: do the one thing well.", "reason": "the notes back it",
                            "goes": parts[i:i + 1], "based_on": notes[i:i + 1] or notes})
    for i in range(spec_n("bad_note")):
        suggestions.append({"sentence": "Rests on a note nobody saved.", "reason": "invented", "goes": parts[:1],
                            "based_on": ["researchnote-nobody-0000000000000000"]})
    for i in range(spec_n("nested_part")):
        nested = [p["id"] for p in data["parts"] if p["id"] not in parts]
        suggestions.append({"sentence": "Drops a part inside another part.", "reason": "nested", "goes": nested[:1],
                            "based_on": notes[:1]})
    for i in range(spec_n("bad_part")):
        suggestions.append({"sentence": "Drops a part that is not there.", "reason": "invented", "goes": ["choice-nobody-nothing"],
                            "based_on": notes[:1]})
    short = spec.get("text", "The stand-in editor's report: the notes mostly support the idea.")
    headings = (["What they agree on", "Where they differ", "What we suggest"] if comparing
                else ["What we found", "What it means for the product", "What we suggest"])
    sections = []
    for n, heading in enumerate(headings):
        mark = f" [^{notes[n]}]" if n < len(notes) else ""
        text = f"{heading}: the stand-in editor's words for this section.{mark}"
        if spec.get("bad_footnote") and n == 0:
            text += " [^researchnote-nobody-0000000000000000]"
        if spec.get("long_section") and n == 0:
            text = "A long section. " * 200 + mark
        sections.append({"heading": heading, "text": text})
    out = {"title": spec.get("title", "The stand-in editor's report"), "short": short}
    if not spec.get("no_sections"):
        out["sections"] = sections
    if not comparing:
        out["suggestions"] = suggestions
        if not spec.get("no_marks_key"):
            out["marks"] = [*data.get("judge_marks", []), *[{"thing": "not-a-part", "target": "not-a-line", "why": "invented"}
                                                             for _ in range(int(spec.get("bad_mark", 0)))]]
    return json.dumps(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("prompt", nargs="?")
    ap.add_argument("-p", "--print", action="store_true")
    ap.add_argument("--model")
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--max-budget-usd")
    ap.add_argument("--session-id")
    ap.add_argument("--resume")
    ap.add_argument("--output-format")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--include-hook-events", action="store_true")
    ap.add_argument("--no-session-persistence", action="store_true")
    ap.add_argument("--setting-sources")
    ap.add_argument("--restricted", action="store_true")
    ap.add_argument("--settings")
    ap.add_argument("--strict-mcp-config", action="store_true")
    ap.add_argument("--disable-slash-commands", action="store_true")
    ap.add_argument("--tools", nargs="*")
    ap.add_argument("--permission-mode")
    ap.add_argument("--permission-prompts")
    ap.add_argument("--add-dir", nargs="*")
    ap.add_argument("--allowedTools", "--allowed-tools", nargs="*")
    args, _ = ap.parse_known_args(argv)
    if args.prompt is None:
        args.prompt = sys.stdin.read()  # the crew sends the prompt on standard input
    if not args.prompt:
        print("crew_standin: no prompt", file=sys.stderr)
        return 1
    head = args.prompt.splitlines()[:2]
    job = head[0].removeprefix("Job: ").strip() if head else "?"
    round_no = int(re.match(r"Round: (\d+)", head[1]).group(1)) if len(head) > 1 and re.match(r"Round: (\d+)", head[1]) else 1
    script = json.loads(Path(os.environ["CREW_STANDIN_SCRIPT"]).read_text()) if os.environ.get("CREW_STANDIN_SCRIPT") else {}
    entry = entry_for(script, job, round_no) if job != "editor" else script.get("editor") or {}
    ns = SimpleNamespace(resume=args.resume, session_id=args.session_id, include_hook_events=args.include_hook_events,
                         max_turns=args.max_turns, model=args.model)
    s = Recording(ns)
    if os.environ.get("CREW_STANDIN_LOG"):
        with open(os.environ["CREW_STANDIN_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": sys.argv[1:], "cwd": s.cwd, "pid": os.getpid(), "job": job, "round": round_no,
                                "session": s.session, "prompt": args.prompt,
                                "env": sorted(k for k in os.environ if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDECODE")))}) + "\n")
    if entry.get("ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    t0 = time.monotonic()
    texts, _ = s.fire("SessionStart", extra={"source": "resume" if s.resumed else "startup"})
    s.pending += texts
    texts, _ = s.fire("UserPromptSubmit", extra={"prompt": args.prompt})
    s.pending += texts
    base.emit({"type": "system", "subtype": "init", "cwd": s.cwd, "session_id": s.session, "tools": ["Read"],
               "model": args.model or "standin", "permissionMode": args.permission_mode or "default",
               "claude_code_version": "crew-standin-1", "uuid": str(uuid.uuid4())})
    if entry.get("fail"):
        print("crew_standin: failing on purpose", file=sys.stderr)
        return 1
    slept = 0.0
    while slept < float(entry.get("sleep", 0)):
        time.sleep(0.1)
        slept += 0.1
    if job == "editor":
        input_path = (re.search(r"(\S+input\.json)", args.prompt) or [None, ""])[1]
        reply = "{}" if entry.get("empty_object") else editor_report(entry, input_path)
    else:
        for note in entry.get("notes", []):
            s.tool_call("Bash", {"command": note_command(note), "description": "Save a research note"}, 0)
        checklist = re.findall(r"^- \[ \] (.+)$", args.prompt, flags=re.M)
        done = checklist if entry.get("done") == "all" else list(entry.get("done", []))
        left = [c for c in checklist if c not in done] if "left" not in entry else list(entry["left"])
        closing = {"done": done, "left": left, **{k: entry[k] for k in ("marks", "checks", "facts", "questions") if k in entry}}
        reply = "Round finished.\n" + json.dumps(closing)
    s.say(reply)
    if os.environ.get("CREW_STANDIN_LOG"):
        with open(os.environ["CREW_STANDIN_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "job": job, "round": round_no, "tool_results": s.tool_results}) + "\n")
    result = {"type": "result", "subtype": "success", "is_error": False, "duration_ms": int((time.monotonic() - t0) * 1000),
              "num_turns": s.turns, "result": reply, "stop_reason": "end_turn", "session_id": s.session, "usage": {}}
    if not entry.get("no_cost"):
        result["total_cost_usd"] = entry.get("cost", 0)
    base.emit(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
