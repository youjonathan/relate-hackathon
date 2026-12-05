#!/usr/bin/env python3
"""Run one real-session helper on the machine it lives on (tools/real-session/PROTOCOL.md, "How a
helper is run"). Standard library only, so a plain `python3` runs it on either machine.

  helper.py --name H1 --n 1 --worktree W --prompt-file F --claim LINE --session UUID --model M
            --out SIDE_DIR [--resume] [--persist] [--claude CMD] [--max-turns 40] [--scrub-auth]

Fills `{{CLAIM}}` in the prompt file (`--claim -` leaves a prompt with no claim line as it is), runs
`claude -p` in W, stamps every stdout line with the UTC time it was read on this machine's clock
(`SIDE_DIR/transcripts/H1-1.jsonl`), keeps stderr (`logs/`), and writes `helpers/H1-1.json` at the start
and at the end. Its first stdout line is `pid <its own pid>`. On SIGTERM it stops its child by the
child's pid (SIGTERM, then SIGKILL after 10 seconds) and records `end_reason` `cap`. It never stops
anything by name. With `--scrub-auth` the child's environment has no ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL,
CLAUDECODE or CLAUDE_CODE_* name (provider switches included) except CLAUDE_CODE_OAUTH_TOKEN, so the token it was started
with is what `claude` logs in with, and it sets CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1 (claude 2.1.314 strips credentials from
its hooks' and Bash commands' environment then); the token is never in an argument, a record or a log.
"""

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

KILL_AFTER = 10  # seconds between the child's SIGTERM and SIGKILL
KEEP = "CLAUDE_CODE_OAUTH_TOKEN"
# the other ways of logging in or of changing where `claude` goes; every one wins over the token. Besides these, every
# CLAUDE_CODE_* name (the provider switches CLAUDE_CODE_USE_BEDROCK, _VERTEX, _FOUNDRY, _MANTLE ... and whatever a Claude
# desktop session sets) and CLAUDECODE go too, so a run started from a desktop session and one from a Terminal get the same environment.
AUTH_NAMES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY", "CLAUDECODE",
              "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE",
              "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD", "CLAUDE_CODE_USE_GATEWAY")
SUBPROCESS_SCRUB = ("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB", "1")   # claude strips credentials from its hooks' and Bash commands' environment


def dropped_names(environ) -> list:
    """The names to remove from `environ` so the token is the only way in."""
    return sorted({*AUTH_NAMES, *(k for k in environ if k.startswith("CLAUDE_CODE_"))} - {KEEP}
                  - {SUBPROCESS_SCRUB[0]})


def child_env(environ, scrub_auth=False) -> dict:
    env = {**environ, "DO_NOT_TRACK": "1"}
    if scrub_auth:
        for name in dropped_names(environ):
            env.pop(name, None)
        env[SUBPROCESS_SCRUB[0]] = SUBPROCESS_SCRUB[1]
    return env


def stamp() -> str:
    d = datetime.now(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def build_argv(args, prompt: str) -> list:
    """The protocol's command, word for word (`claude --help` on 2.1.314 lists every flag but
    `--max-turns`, which that version accepts and the earlier real checks used)."""
    argv = [*shlex.split(args.claude), "-p", prompt, "--model", args.model, "--max-turns", str(args.max_turns)]
    argv += ["--resume", args.session] if args.resume else ["--session-id", args.session]
    argv += ["--output-format", "stream-json", "--verbose", "--include-hook-events"]
    if not args.persist:
        argv.append("--no-session-persistence")
    argv += ["--setting-sources", "local,project", "--tools", "Read,Write,Edit,Bash",
             "--allowedTools", "Read", "Write", "Edit", "Bash(python -m unittest*)",
             "Bash(*gatekeeper.hooks claim*)", "Bash(*gatekeeper.hooks say-back*)", "--disable-slash-commands"]
    return argv


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def end_reason_of(capped: bool, code, result) -> str:
    if capped:
        return "cap"
    if isinstance(result, dict) and result.get("subtype") == "error_max_turns":   # the result line first: the exit code is 1 for it
        return "max-turns"
    if code != 0 or not isinstance(result, dict):
        return "error"
    return "error" if result.get("is_error") or result.get("subtype") != "success" else "finished"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--worktree", required=True)
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--claim", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--persist", action="store_true")
    ap.add_argument("--claude", default="claude")
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--scrub-auth", action="store_true")
    args = ap.parse_args(argv)

    print(f"pid {os.getpid()}", flush=True)
    given_at = stamp()
    out = Path(args.out)
    for d in ("prompts", "transcripts", "logs", "helpers", "pids"):
        (out / d).mkdir(parents=True, exist_ok=True)
    tag = f"{args.name}-{args.n}"
    template = Path(args.prompt_file)
    prompt = template.read_text(encoding="utf-8")
    if args.claim != "-":
        prompt = prompt.replace("{{CLAIM}}", args.claim)
    (out / "prompts" / f"{tag}.from-{template.stem}.md").write_text(prompt, encoding="utf-8")   # the name shows the template
    argv_ = build_argv(args, prompt)
    record = {"name": args.name, "n": args.n, "prompt_file": template.name, "given_at": given_at, "started_at": None,
              "ended_at": None, "exit_code": None, "end_reason": None, "argv": argv_, "child_pid": None}
    info = out / "helpers" / f"{tag}.json"

    state = {"capped": False, "child": None}

    def on_term(signum, frame):
        state["capped"] = True
        child = state["child"]
        if child is not None and child.poll() is None:
            child.terminate()  # by the child's own pid
            t = threading.Timer(KILL_AFTER, lambda: child.poll() is None and child.kill())
            t.daemon = True
            t.start()

    signal.signal(signal.SIGTERM, on_term)
    # stop reading and asking the child to go on, but still write the end of the record
    signal.signal(signal.SIGINT, on_term)

    stderr = open(out / "logs" / f"{tag}.stderr", "w", encoding="utf-8")
    try:
        child = subprocess.Popen(argv_, cwd=args.worktree, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=stderr, text=True, encoding="utf-8", errors="replace",
                                 env=child_env(os.environ, args.scrub_auth))
    except OSError as e:
        stderr.write(f"helper.py: could not start {argv_[0]}: {e}\n")
        stderr.close()
        record.update(started_at=stamp(), ended_at=stamp(), exit_code=None, end_reason="error")
        write_json(info, record)
        return 1
    state["child"] = child
    (out / "pids" / f"{tag}.pid").write_text(f"{child.pid}\n")
    record.update(started_at=stamp(), child_pid=child.pid)
    write_json(info, record)
    if state["capped"]:  # a SIGTERM that came before the child existed
        on_term(signal.SIGTERM, None)

    last_result = {}

    def read():
        with open(out / "transcripts" / f"{tag}.jsonl", "a", encoding="utf-8") as tf:
            for raw in child.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                tf.write(json.dumps({"read_at": stamp(), "line": line}) + "\n")
                tf.flush()
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("type") == "result":
                    last_result.clear()
                    last_result.update(obj)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    code = child.wait()
    reader.join(timeout=5)  # a grandchild that keeps the pipe open does not hold the record back
    stderr.close()
    record.update(ended_at=stamp(), exit_code=code,
                  end_reason=end_reason_of(state["capped"], code, last_result or None))
    write_json(info, record)
    return 0


if __name__ == "__main__":
    sys.exit(main())
