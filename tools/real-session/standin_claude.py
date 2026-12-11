#!/usr/bin/env python3
"""A stand-in for `claude -p`, for rehearsals and tests: no model, no login, no network, no cost.

It takes the flags the real-session protocol gives `claude -p` (ignoring the ones it does not need),
reads its prompt, and behaves as a small, honest helper: it runs the prompt's claim command for real,
writes the part's two files in a few steps (Write, then Edit), runs the tests, and says "done". It runs
the hooks the worktree has installed (`.claude/settings.local.json` and `.claude/settings.json`) the way Claude Code does, and
prints stream-json lines in the real shape (`--output-format stream-json --verbose
--include-hook-events`). When a hook adds words that say its part is dropped, it stops writing that
part's files and, if the words name the say-back command, records one line with it. A prompt that speaks of a clash (the fifth
helper's, tools/real-session/prompts/H5-extras.md) makes it raise one when the words offer `--clash`: after its claim it runs
the say-back command with `--clash` and two ways, then stops; resumed later, it reads the words about the question that was
settled and says which way the team picked. Standard library only.

  standin_claude.py -p PROMPT [--model M] [--max-turns N] [--session-id UUID | --resume UUID] ...
                    [--standin-pause SECONDS]   (default 8; the environment variable STANDIN_PAUSE too)
"""

import argparse
import atexit
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

VERSION = "standin-1"
TOOLS = ["Read", "Write", "Edit", "Bash"]
DEFAULT_PAUSE = 8.0
RUN_TESTS = "python -m unittest discover -s tests"
# the sentence a stopped helper is told: the opening ends "Stop.", the facts say "For this helper (x): stop: ..."
STOP_FOR = re.compile(r"For this helper \([^)]*\): stop:")
STOP_OPEN = re.compile(r"(?:^|\. )Stop\.\s*$", re.M)
SAY_BACK_AT = re.compile(r"is recorded by running: (.+)$", re.M)
VERSION_IN = re.compile(r"A change is current: version (\S+?),")
BUILD_LIST = re.compile(r'"Part ([A-D]) build list"')
CLAIM_AT = re.compile(r"running exactly this command: (.+)$", re.M)
CLASH_OFFERED = "run the same command with --clash"          # the sentence the hooks add after the say-back command
CLASH_LINE = "The change says the tool sends no texts and my task sends each volunteer a text."
CLASH_WAYS = ("Print each volunteer's shift for the coordinator to read out on the phone", "Keep the texts as a switch the coordinator can turn on")
PICKED_AT = re.compile(r'picked "([^"]+)"')
DONE_WHEN_HEAD = "This part is finished only when every item below is true:"   # src/gatekeeper/overnight/prompt.py writes it
DONE_WHEN_ITEM = re.compile(r"^(\d+)\.\s+(.+?)\s*$")
TEST_DEF = re.compile(r"^\s*def (test\w*)\(", re.M)


def now_iso() -> str:
    d = datetime.now(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def emit(obj) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


class Session:
    def __init__(self, args):
        self.args = args
        self.cwd = os.getcwd()
        self.session = args.resume or args.session_id or str(uuid.uuid4())
        self.resumed = bool(args.resume)
        self.hook_events = args.include_hook_events
        self.turns = 0
        self.settings = self.read_settings()
        self.pending = []  # texts that hooks added, not yet acted on
        self.blocked = None
        self.background = []  # hooks run in the background (async / asyncRewake), stopped when the stand-in ends
        self.test_exit = None  # the exit code of the last real run of RUN_TESTS, None while it has not run

    def stop_background(self) -> None:
        """Stop every background hook this stand-in started, each by its own process group (its pid)."""
        for p in self.background:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except OSError:
                    pass
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
        self.background = []

    # -- the hooks the worktree has installed
    def read_settings(self) -> dict:
        """The hooks of `.claude/settings.local.json` and of the project's `.claude/settings.json` (what Claude Code reads with
        `--setting-sources local,project`), the groups of each event one after the other."""
        merged = {}
        for name in ("settings.local.json", "settings.json"):
            try:
                with open(os.path.join(self.cwd, ".claude", name), encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                continue
            hooks = data.get("hooks", {}) if isinstance(data, dict) else {}
            for event, groups in (hooks.items() if isinstance(hooks, dict) else []):
                if isinstance(groups, list):
                    merged.setdefault(event, []).extend(groups)
        return merged

    def handlers(self, event: str, tool: str | None) -> list:
        out = []
        groups = self.settings.get(event)
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher")
            if tool is not None and matcher not in (None, "", "*"):
                try:
                    if not re.fullmatch(matcher, tool):
                        continue
                except re.error:
                    continue
            out += [h for h in group.get("hooks", []) if isinstance(h, dict) and h.get("type") == "command"]
        seen, once = set(), []
        for h in out:   # the same command in both files runs once per moment
            if h.get("command") not in seen:
                seen.add(h.get("command"))
                once.append(h)
        return once

    def fire(self, event: str, tool: str | None = None, extra: dict | None = None):
        """Run every configured command for the event. Returns (texts the hooks added, block reason or None)."""
        texts, block = [], None
        if tool:
            name = f"{event}:{tool}"
        elif event == "SessionStart":
            name = "SessionStart:" + ("resume" if self.resumed else "startup")
        else:
            name = event
        data = {"session_id": self.session, "transcript_path": "", "cwd": self.cwd, "hook_event_name": event,
                **({"tool_name": tool} if tool else {}), **(extra or {})}
        for h in self.handlers(event, tool):
            hook_id = str(uuid.uuid4())
            if self.hook_events:
                emit({"type": "system", "subtype": "hook_started", "hook_id": hook_id, "hook_name": name,
                      "hook_event": event, "uuid": str(uuid.uuid4()), "session_id": self.session})
            if h.get("asyncRewake") or h.get("async"):
                # real Claude Code runs these in the background and does not wait; their output (an exit 2 wake) is not read back here
                try:
                    p = subprocess.Popen(h["command"], shell=True, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, text=True, cwd=self.cwd, start_new_session=True,
                                         env={**os.environ, "CLAUDE_PROJECT_DIR": self.cwd})
                    p.stdin.write(json.dumps(data))
                    p.stdin.close()
                    self.background.append(p)
                except OSError:
                    pass
                continue
            try:
                done = subprocess.run(h["command"], shell=True, input=json.dumps(data), capture_output=True, text=True,
                                      cwd=self.cwd, timeout=h.get("timeout", 60),
                                      env={**os.environ, "CLAUDE_PROJECT_DIR": self.cwd})
                out, err, code = done.stdout, done.stderr, done.returncode
            except (OSError, subprocess.TimeoutExpired) as e:
                out, err, code = "", str(e), 1
            outcome = "success" if code == 0 else ("blocking" if code == 2 else "error")
            if self.hook_events:
                emit({"type": "system", "subtype": "hook_response", "hook_id": hook_id, "hook_name": name,
                      "hook_event": event, "output": out + err, "stdout": out, "stderr": err, "exit_code": code,
                      "outcome": outcome, "uuid": str(uuid.uuid4()), "session_id": self.session})
            if code == 2:
                block = block or (err.strip() or "blocked by a hook")
            try:
                obj = json.loads(out) if out.strip() else None
            except ValueError:
                obj = None
            if isinstance(obj, dict):
                spec = obj.get("hookSpecificOutput") if isinstance(obj.get("hookSpecificOutput"), dict) else {}
                if spec.get("additionalContext"):
                    texts.append(spec["additionalContext"])
                if spec.get("permissionDecision") == "deny":
                    block = block or str(spec.get("permissionDecisionReason") or "denied by a hook")
                if obj.get("decision") == "block":
                    block = block or str(obj.get("reason") or "blocked by a hook")
        return texts, block

    # -- tools
    def run_tool(self, name: str, tool_input: dict):
        """Do the tool call for real. Returns (result text, is_error, tool_use_result)."""
        if name == "Write":
            path = tool_input["file_path"]
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(tool_input["content"])
            return (f"File created successfully at: {path}", False,
                    {"type": "create", "filePath": path, "content": tool_input["content"], "structuredPatch": []})
        if name == "Edit":
            path = tool_input["file_path"]
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if tool_input["old_string"] not in text:
                return ("String to replace not found in file.", True, None)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace(tool_input["old_string"], tool_input["new_string"], 1))
            return (f"The file {path} has been updated successfully.", False,
                    {"filePath": path, "oldString": tool_input["old_string"], "newString": tool_input["new_string"]})
        if name == "Bash":
            command = re.sub(r"^(\s*)python(\s)", lambda m: m.group(1) + sys.executable + m.group(2), tool_input["command"])
            try:
                done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=self.cwd, timeout=300)
                out, err, code = done.stdout, done.stderr, done.returncode
            except subprocess.TimeoutExpired:
                out, err, code = "", "timed out", 124
            if tool_input["command"].strip() == RUN_TESTS:
                self.test_exit = code
            text = (out + err).strip()
            if code:
                text = f"Exit code {code}\n{text}"
            return text, bool(code), {"stdout": out, "stderr": err, "interrupted": False, "isImage": False}
        return (f"unknown tool {name}", True, None)

    def tool_call(self, name: str, tool_input: dict, pause: float) -> bool:
        """One tool call, the way the real stream shows it. False when the call was refused by a hook."""
        if self.turns >= self.args.max_turns:
            raise MaxTurns
        self.turns += 1
        if pause > 0:
            time.sleep(pause)
        tid = "toolu_" + uuid.uuid4().hex[:24]
        emit({"type": "assistant", "message": {"model": self.args.model or VERSION, "id": "msg_" + uuid.uuid4().hex[:24],
                                               "type": "message", "role": "assistant",
                                               "content": [{"type": "tool_use", "id": tid, "name": name, "input": tool_input,
                                                            "caller": {"type": "direct"}}],
                                               "stop_reason": None}, "parent_tool_use_id": None,
              "session_id": self.session, "uuid": str(uuid.uuid4())})
        _, block = self.fire("PreToolUse", name, {"tool_input": tool_input})
        if block:
            self.blocked = block
            emit(self.result_line(tid, block, True, None))
            return False
        text, is_err, extra = self.run_tool(name, tool_input)
        texts, _ = self.fire("PostToolUse", name, {"tool_input": tool_input, "tool_response": extra or {"stdout": text}})
        self.pending += texts
        emit(self.result_line(tid, text, is_err, extra))
        return True

    def result_line(self, tid, text, is_err, extra):
        line = {"type": "user", "message": {"role": "user", "content": [{"tool_use_id": tid, "type": "tool_result",
                                                                         "content": text, "is_error": is_err}]},
                "parent_tool_use_id": None, "session_id": self.session, "uuid": str(uuid.uuid4()), "timestamp": now_iso()}
        if extra is not None:
            line["tool_use_result"] = extra
        return line

    def say(self, text: str) -> None:
        emit({"type": "assistant", "message": {"model": self.args.model or VERSION, "id": "msg_" + uuid.uuid4().hex[:24],
                                               "type": "message", "role": "assistant",
                                               "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"},
              "parent_tool_use_id": None, "session_id": self.session, "uuid": str(uuid.uuid4())})


class MaxTurns(Exception):
    pass


# ---- what a part's files hold ----------------------------------------------------------------------

def module_steps(path: str, name: str):
    """(tool, input) steps for the module and its test: Write a first part, then two Edits."""
    if path.startswith("tests/"):
        first = (f'import unittest\n\nfrom pantry import {name}\n\n\nclass Test{name.title()}(unittest.TestCase):\n'
                 f'    def test_name(self):\n        self.assertEqual({name}.NAME, "{name}")\n\n    # more tests below\n')
        edits = [("    # more tests below\n",
                  f'    def test_describe(self):\n        self.assertEqual({name}.describe(), "{name}")\n\n    # last test below\n'),
                 ("    # last test below\n", '    def test_describe_is_text(self):\n        self.assertIsInstance(' f'{name}.describe(), str)\n\n\nif __name__ == "__main__":\n    unittest.main()\n')]
    else:
        first = f'"""Pantry Weekend, {name} (written by the stand-in, not a model)."""\n\nNAME = "{name}"\n\n# more below\n'
        edits = [("# more below\n", f'def describe():\n    return NAME\n\n\n# last\n'),
                 ("# last\n", 'def main():\n    print(describe())\n\n\nif __name__ == "__main__":\n    main()\n')]
    return [("Write", {"file_path": path, "content": first}),
            *[("Edit", {"file_path": path, "old_string": o, "new_string": n}) for o, n in edits]]


def plan(prompt: str):
    """The steps this prompt asks for: (claim command or None, [(tool, input with a relative path)])."""
    m = CLAIM_AT.search(prompt)
    claim = m.group(1).strip() if m else None
    files = list(dict.fromkeys(re.findall(r"`((?:pantry|tests)/[\w./-]+\.py)`", prompt)))
    listed = BUILD_LIST.search(prompt)
    if listed:   # "the Part X build list in README.md": the files of that section, in its order
        try:
            with open("README.md", encoding="utf-8") as f:
                section = re.search(rf"^## Part {listed.group(1)} build list\n(.*?)(?=^## |\Z)", f.read(), re.M | re.S)
        except OSError:
            section = None
        if section:
            files = list(dict.fromkeys(re.findall(r"`((?:pantry|tests)/[\w./-]+\.py)`", section.group(1))))
    if not files and "PLAN-B.md" in prompt:
        return claim, [("Write", {"file_path": "PLAN-B.md",
                                  "content": "# Plan for part B, Stock count\n\nFunctions: add, remove, low_items.\n\n## Cases\n"}),
                       ("Edit", {"file_path": "PLAN-B.md", "old_string": "## Cases\n",
                                 "new_string": "## Cases\n- add a new item and an existing one\n- remove below zero\n- remove an item not in stock\n"})]
    steps = []
    for p in files:
        name = os.path.splitext(os.path.basename(p))[0].removeprefix("test_")
        steps += module_steps(p, name)
        if p.startswith("tests/"):   # the tests run after each test file
            steps.append(("Bash", {"command": RUN_TESTS, "description": "Run the tests"}))
    return claim, steps


def done_when_items(prompt: str) -> list:
    """The numbered items of the prompt's done-when block, in order ([] when the prompt has none)."""
    if DONE_WHEN_HEAD not in prompt:
        return []
    items = []
    for line in prompt.split(DONE_WHEN_HEAD, 1)[1].strip().splitlines():
        found = DONE_WHEN_ITEM.match(line)
        if not found or int(found.group(1)) != len(items) + 1:
            break
        items.append(found.group(2))
    return items


def test_names(todo: list) -> list:
    """The test functions the steps write for the part's test files, in the order they are written."""
    names = []
    for tool, tool_input in todo:
        if tool in ("Write", "Edit") and "/tests/" in tool_input["file_path"]:
            for n in TEST_DEF.findall(tool_input.get("content") or tool_input.get("new_string") or ""):
                if n not in names:
                    names.append(n)
    return names


def done_when_lines(items: list, names: list, test_exit) -> list:
    """One `DONE-WHEN <k>: ...` line per item, from the tests' real result: item k is the k-th test written. [] when the tests never ran."""
    if not items or test_exit is None:
        return []
    lines = []
    for k, _ in enumerate(items, 1):
        if k > len(names):
            lines.append(f"DONE-WHEN {k}: FAIL - no check written for this one")
        elif test_exit == 0:
            lines.append(f"DONE-WHEN {k}: PASS - checked by {names[k - 1]}, which passes")
        else:
            lines.append(f"DONE-WHEN {k}: FAIL - {names[k - 1]} fails")
    return lines


def blocks_of(text: str) -> list:
    return [b for b in text.split("\n\n") if b.strip()]


def stops_for(block: str) -> bool:
    return bool(STOP_FOR.search(block) or STOP_OPEN.search(block))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("prompt", nargs="?")
    ap.add_argument("-p", "--print", action="store_true")
    ap.add_argument("--model")
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--session-id")
    ap.add_argument("--resume")
    ap.add_argument("--output-format")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--include-hook-events", action="store_true")
    ap.add_argument("--no-session-persistence", action="store_true")
    ap.add_argument("--setting-sources")
    ap.add_argument("--tools", nargs="*")
    ap.add_argument("--allowedTools", "--allowed-tools", nargs="*")
    ap.add_argument("--disable-slash-commands", action="store_true")
    ap.add_argument("--standin-pause", type=float)
    args, _ = ap.parse_known_args(argv)
    if args.prompt is None:
        print("standin_claude: no prompt", file=sys.stderr)
        return 1
    pause = args.standin_pause if args.standin_pause is not None else float(os.environ.get("STANDIN_PAUSE", DEFAULT_PAUSE))
    s = Session(args)
    atexit.register(s.stop_background)   # also covers an error before the main try
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # a stop from the helper still runs the cleanup
    t0 = time.monotonic()
    texts, _ = s.fire("SessionStart", extra={"source": "resume" if s.resumed else "startup"})
    s.pending += texts
    texts, _ = s.fire("UserPromptSubmit", extra={"prompt": args.prompt})
    s.pending += texts
    emit({"type": "system", "subtype": "init", "cwd": s.cwd, "session_id": s.session, "tools": TOOLS,
          "model": args.model or VERSION, "permissionMode": "default", "claude_code_version": VERSION,
          "uuid": str(uuid.uuid4())})
    claim, steps = plan(args.prompt)
    todo = ([("Bash", {"command": claim, "description": "Record the task"})] if claim else [])
    todo += [(t, {**i, "file_path": os.path.join(s.cwd, i["file_path"])} if "file_path" in i else i) for t, i in steps]
    if any(t == "Write" and "/tests/" in i["file_path"] for t, i in todo):
        todo.append(("Bash", {"command": RUN_TESTS, "description": "Run the tests"}))   # and once more at the end
    written = list(todo)   # every step this helper plans, for the names of the tests it writes
    stopped, said = False, set()
    clash_cmd, raised, claimed, picked = None, False, not claim, None
    wants_clash = "clash" in args.prompt and not s.resumed
    try:
        while True:
            for text in s.pending:
                m = next((x for x in SAY_BACK_AT.finditer(text) if "say-back" in x.group(1)), None)   # not the claim command's line
                if wants_clash and CLASH_OFFERED in text and m and clash_cmd is None:
                    flags = " ".join(f'--option "{w}"' for w in CLASH_WAYS)
                    clash_cmd = re.sub(r'"one line"\s*$', f'--clash {flags} "{CLASH_LINE}"', m.group(1).strip())
                found = PICKED_AT.search(text) if "settles the question" in text else None
                if found:
                    picked = found.group(1)
            # what hooks added since the last step is read before the next one
            for text in s.pending:
                for block in blocks_of(text):
                    v = VERSION_IN.search(block)
                    if stops_for(block):
                        stopped = True
                    m = SAY_BACK_AT.search(block)
                    if m and v and stops_for(block) and v.group(1) not in said:
                        said.add(v.group(1))
                        line = "This change drops my part, so I have stopped writing its files."
                        cmd = re.sub(r'"one line"\s*$', f'"{line}"', m.group(1).strip())
                        s.say("A hook told me my part was dropped; I will record my reading of it.")
                        s.tool_call("Bash", {"command": cmd, "description": "Record my reading of the change"}, pause)
            s.pending = []
            if stopped or s.blocked:
                break
            if clash_cmd and claimed and not raised:   # a helper records its task first, then says what clashes
                raised = True
                s.say("A hook told me how to raise a clash; the change says the tool sends no texts and my task sends texts.")
                s.tool_call("Bash", {"command": clash_cmd, "description": "Raise the clash"}, pause)
                break
            if not todo:
                break
            tool, tool_input = todo.pop(0)
            claimed = True if tool == "Bash" and claim and tool_input.get("command") == claim else claimed
            if not s.tool_call(tool, tool_input, pause):
                break
        if raised:
            reply = "raised. The change says the tool sends no texts and my task sends them, so I raised a clash with two ways."
        elif picked:
            reply = f'done. Wrote the shift texts; the team picked "{picked}".'
        elif stopped or s.blocked:
            reply = "Stopped: the change dropped my part, so I stopped writing its files."
        else:
            reply = "done. Wrote the part's module and its tests."
            reported = done_when_lines(done_when_items(args.prompt), test_names(written), s.test_exit)
            if reported:
                reply += "\n" + "\n".join(reported)
        s.say(reply)
        emit({"type": "result", "subtype": "success", "is_error": False, "duration_ms": int((time.monotonic() - t0) * 1000),
              "num_turns": s.turns, "result": reply, "stop_reason": "end_turn", "session_id": s.session,
              "total_cost_usd": 0, "usage": {}, "uuid": str(uuid.uuid4())})
        return 0
    except MaxTurns:
        emit({"type": "result", "subtype": "error_max_turns", "is_error": True, "duration_ms": int((time.monotonic() - t0) * 1000),
              "num_turns": s.turns, "session_id": s.session, "total_cost_usd": 0, "usage": {}, "uuid": str(uuid.uuid4())})
        return 1
    finally:
        s.stop_background()


if __name__ == "__main__":
    sys.exit(main())
