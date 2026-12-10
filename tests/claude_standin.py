#!/usr/bin/env python3
"""A stand-in for the person's own `claude` for the tests of src/gatekeeper/claudecode.py: the flags and the
`--output-format json` result of the real command, no model, no login, no network. It is not a test file.

Answers `--version`, `auth status` and `-p` runs. Behaviour comes from environment variables:
  CLAUDE_STANDIN_SIGNED_IN   "0" for not signed in (default "1")
  CLAUDE_STANDIN_LOG         a file; every call is appended as one JSON line: argv, the environment names and values
                             that matter, stdin, the working folder and the process id
  CLAUDE_STANDIN_ANSWER      a file holding the structured answer a `-p` run gives (JSON)
  CLAUDE_STANDIN_KIND        "notes", "event", "talk" or "talknext" (a run of the Notes writer, whose message holds <notes> and <turns>,
                             always gets the Notes sections of tests/talk_standin.py): a good answer built from the run's own schema or
                             stdin (talk and talknext by the rules of tests/talk_standin.py and talknext_standin.py),
                             when no file
  CLAUDE_STANDIN_FAIL        "not_signed_in", "limit", "garbage", "text_result", "exit1" or "hang" for a `-p` run
  CLAUDE_STANDIN_STATUS_SLEEP  seconds `auth status` waits before it answers
  CLAUDE_STANDIN_NOTES_SLEEP seconds a `-p` run of the Notes writer (its message holds <notes> and <turns>) waits before it answers
  CLAUDE_STANDIN_RUN_SLEEP   seconds a `-p` run waits before it answers (a test that must see "writing")
"""

import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGGED = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY", "CLAUDECODE",
          "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "CLAUDE_CODE_DISABLE_CLAUDE_MDS", "PATH")


def log(argv, stdin=""):
    path = os.environ.get("CLAUDE_STANDIN_LOG")
    if not path:
        return
    entry = {"argv": argv, "stdin": stdin, "cwd": os.getcwd(), "pid": os.getpid(), "listing": sorted(os.listdir(".")),
             "env": {k: os.environ[k] for k in LOGGED if k in os.environ},
             "env_names": sorted(k for k in os.environ if k.startswith(("ANTHROPIC_", "CLAUDE"))),
             "signed_in": os.environ.get("CLAUDE_STANDIN_SIGNED_IN", "1") != "0"}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def good_notes(schema):
    mains = schema["properties"]["parts"]["items"]["properties"]["part"]["enum"]
    return {"fits": True, "why_not": "", "sentence": "You paste earlier copies from the keyboard.",
            "reason": "Nobody opens a clipboard app in the middle of typing.",
            "product": "You paste earlier copies from the keyboard, not from an app.",
            "parts": [{"part": p, "keep": i != 0, "drop_reason": "" if i else "The keyboard row replaces it.",
                       "quote": ""} for i, p in enumerate(mains)],
            "new_parts": [{"title": "Paste row", "description": "Tap a copy above the keyboard to paste it.", "quote": ""}]}


def good_event(stdin):
    spec = importlib.util.spec_from_file_location("standin_anthropic", ROOT / "tools" / "screen-stills" / "standin_anthropic.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pasted = stdin.split("<pasted>\n", 1)[1].rsplit("\n</pasted>", 1)[0]
    return mod.event_suggestion(pasted.replace("\uff20", "@"))   # a model reads the full-width sign as the plain one


def good_talk(stdin, schema):
    """The answer of tests/talk_standin.py's rules to the talk box's message, with what its server adds by the schema."""
    sys.path.insert(0, str(ROOT / "tests"))
    import talk_standin
    answer = talk_standin.rules(stdin, schema)
    props = (schema or {}).get("properties") or {}
    if "team_call" in props:
        answer.setdefault("team_call", {"is": False, "class": "", "ask": {"wants": False, "title": "", "options": [], "under": ""}})
    if "decided" in props:
        answer.setdefault("decided", {"wants": False, "chose": "", "why": "", "rests": []})
    return answer


def good_notes_edit(stdin):
    sys.path.insert(0, str(ROOT / "tests"))
    import talk_standin
    return talk_standin.notes_rule(stdin)


def good_talknext(stdin):
    sys.path.insert(0, str(ROOT / "tests"))
    import talknext_standin
    return talknext_standin.news_rule(stdin) if "numbered lines:\nn1: " in stdin else talknext_standin.rule(stdin)


def value_of(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


def result(**fields):
    return {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 5, "num_turns": 1,
            "session_id": "standin", "total_cost_usd": 0.0,
            "usage": {"input_tokens": 3, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                      "output_tokens": 7}, **fields}


def main(argv):
    if "--version" in argv:
        print("2.1.314 (Claude Code stand-in)")
        return 0
    if argv[:2] == ["auth", "status"]:
        log(argv)
        time.sleep(float(os.environ.get("CLAUDE_STANDIN_STATUS_SLEEP", "0")))
        signed = os.environ.get("CLAUDE_STANDIN_SIGNED_IN", "1") != "0"
        print(json.dumps({"loggedIn": signed, "authMethod": "stand-in" if signed else "none"}))
        return 0 if signed else 1
    if "-p" not in argv:
        print("stand-in: unknown arguments", file=sys.stderr)
        return 2
    stdin = sys.stdin.read()
    log(argv, stdin)
    fail = os.environ.get("CLAUDE_STANDIN_FAIL", "")
    if os.environ.get("CLAUDE_STANDIN_SIGNED_IN", "1") == "0" or fail == "not_signed_in":
        print(json.dumps(result(is_error=True, subtype="success", result="Not logged in · Please run /login",
                                total_cost_usd=0)))
        return 1
    if fail == "limit":
        print(json.dumps(result(is_error=True, result="Claude AI usage limit reached|1760000000")))
        return 1
    if fail == "garbage":
        print("<html>not json at all")
        return 0
    if fail == "exit1":
        print("something broke", file=sys.stderr)
        return 1
    if fail == "hang":
        time.sleep(600)
        return 0
    time.sleep(float(os.environ.get("CLAUDE_STANDIN_RUN_SLEEP", "0")))
    schema = json.loads(value_of(argv, "--json-schema") or "{}")
    kind = os.environ.get("CLAUDE_STANDIN_KIND", "")
    if "<notes>" in stdin and "<turns>" in stdin:   # the Notes writer's request
        kind = "notes_edit"
        time.sleep(float(os.environ.get("CLAUDE_STANDIN_NOTES_SLEEP", "0")))
    path = os.environ.get("CLAUDE_STANDIN_ANSWER")
    if path:
        answer = json.loads(Path(path).read_text(encoding="utf-8"))
    elif kind == "notes":
        answer = good_notes(schema)
    elif kind == "notes_edit":
        answer = good_notes_edit(stdin)
    elif kind == "event":
        answer = good_event(stdin)
    elif kind == "talk":
        answer = good_talk(stdin, schema)
    elif kind == "talknext":
        answer = good_talknext(stdin)
    else:
        answer = {"ok": True}
    if fail == "text_result":
        print(json.dumps(result(result=json.dumps(answer))))
    else:
        print(json.dumps(result(result="", structured_output=answer)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
