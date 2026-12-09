"""The one place that runs the person's own Claude Code for an answer (docs/assistant.md, docs/talk.md).

Talk, the Notes assistant, the Talk news suggestion and the event fill-in each make their model call as one
`claude -p` run of the Claude Code installed on this laptop, whatever it is signed in to. Nothing here reads,
stores or passes on a credential: the run's environment is `crew.child_env()` (no key, no other sign-in name), so
the person's own login is the only way in. The page server turns this on with `--claude-code` (`enable`), so no test
or tool that starts a page server can reach the real `claude` by accident.

`ask` takes the same request body as `assistant._anthropic_answer` and gives the same parsed answer. It raises
`assistant.SuggestionError` with one plain line, never the program's own output.
"""

import contextlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import assistant, crew, crewwrites

COMMAND_ENV = "RELATE_ASSISTANT_CLAUDE"  # the command that runs `claude`, for tests (the stand-in); wins over the crew's
INSTALL_PLACES = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
CHECK_EVERY = 60       # seconds before a page read asks `claude auth status` again (in the background)
CHECK_LIMIT = 30       # seconds `claude auth status` may take
MAX_TURNS = "3"        # the structured answer is a tool call of its own, so one turn may not be enough
OUTPUT_LIMIT = 4_000_000  # bytes of the program's output that are read

NOT_SIGNED_IN = "Claude Code on this laptop is not signed in. Open Terminal, run claude once and sign in."
NOT_FOUND = "Claude Code is not installed on this laptop, so it cannot write an answer."
BUSY = "Claude Code has used its limit or is busy. Try again in a minute."
TIMED_OUT = "Claude Code did not answer in time. Try again in a minute."
UNREADABLE = "Claude Code's answer could not be read."
COULD_NOT = "Claude Code could not write an answer. Try again in a minute."

# What keeps the person's own setup out of a print-mode run without dropping their login (never `--bare`: it
# ignores the login). `--safe-mode` turns off their CLAUDE.md files, skills, plugins, hooks, MCP servers, agents,
# output styles and themes and keeps auth, model choice and permissions; `--restricted` ignores their user, project
# and local settings files; the two environment names stop auto-memory and CLAUDE.md discovery.
ISOLATION_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"}

_lock = threading.Lock()
_enabled = False
_signed = False
_checked_at: float | None = None   # when the last check began; None before the first
_checking = False


def enable() -> None:
    """Turn it on (the page server's `--claude-code`) and start the first sign-in check in the background."""
    global _enabled
    _enabled = True
    _refresh()


def enabled() -> bool:
    return _enabled


def _reset() -> None:
    """Back to the start: off, not signed in, nothing checked (for tests)."""
    global _enabled, _signed, _checked_at, _checking
    with _lock:
        _enabled, _signed, _checked_at, _checking = False, False, None, False


def command() -> list[str] | None:
    """The command for `claude`: the tests' stand-ins, else `claude` on the PATH, else the usual install places
    (a page server started from the Dock has a short PATH). None when there is none."""
    for name in (COMMAND_ENV, crewwrites.CLAUDE_ENV):
        value = os.environ.get(name, "").strip()
        if value:
            with contextlib.suppress(ValueError):
                parts = shlex.split(value)
                if parts:
                    return parts
    found = shutil.which("claude")
    if found:
        return [found]
    for place in INSTALL_PLACES:
        path = Path(place).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return [str(path)]
    return None


def _environment(cmd: list[str], **extra) -> dict:
    """`crew.child_env()` with the program's own folder first on the PATH (an npm-installed `claude` needs the
    `node` beside it)."""
    env = crew.child_env(**extra)
    folder = os.path.dirname(cmd[0])
    if folder:
        env["PATH"] = folder + os.pathsep + env.get("PATH", "")
    return env


def _check() -> None:
    """One `claude auth status`; keeps whether it says `loggedIn` true. Runs on a thread of its own."""
    global _signed, _checking
    signed = False
    try:
        cmd = command()
        if cmd is not None:
            out = subprocess.run([*cmd, "auth", "status"], capture_output=True, text=True, timeout=CHECK_LIMIT,
                                 env=_environment(cmd), stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir())
            status = json.loads(out.stdout)
            signed = isinstance(status, dict) and status.get("loggedIn") is True
    except (OSError, subprocess.SubprocessError, ValueError):
        signed = False
    with _lock:
        _signed, _checking = signed, False


def _refresh() -> None:
    """Start a check in the background unless one is running."""
    global _checking, _checked_at
    with _lock:
        if _checking:
            return
        _checking, _checked_at = True, time.monotonic()
    threading.Thread(target=_check, daemon=True).start()


def signed_in() -> bool:
    """True when the last check said Claude Code here is signed in. Never waits: a check older than a minute is
    started in the background, and the answer before the first check ends is False."""
    if not _enabled:
        return False
    if _checked_at is None or time.monotonic() - _checked_at > CHECK_EVERY:
        _refresh()
    return _signed


def argv_for(cmd: list[str], request: dict) -> list[str]:
    """The run's arguments. The user's message is not among them (it goes on stdin)."""
    schema = request["output_config"]["format"]["schema"]
    return [*cmd, "-p", "--output-format", "json", "--model", request["model"],
            "--system-prompt", request["system"], "--json-schema", json.dumps(schema, ensure_ascii=False),
            "--tools", "", "--disallowedTools", "mcp__*", "--max-turns", MAX_TURNS,
            "--no-session-persistence", "--restricted", "--strict-mcp-config", "--disable-slash-commands",
            "--safe-mode"]


def _run(argv: list[str], env: dict, message: str, cwd: str, timeout: float) -> tuple[int, str] | None:
    """(exit code, stdout) of one run in its own process group, or None when it ran past `timeout`; the group is
    then stopped by the program's process id."""
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        out, _ = proc.communicate(message.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        return None
    except BaseException:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        raise
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, signal.SIGKILL)   # nothing it started outlives it
    return proc.returncode, out[:OUTPUT_LIMIT].decode("utf-8", errors="replace")


def _result_of(out: str) -> dict | None:
    """The `result` object of `--output-format json`: the one object, or the last `result` in a list."""
    try:
        data = json.loads(out)
    except ValueError:
        return None
    if isinstance(data, list):
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), None)
    return data if isinstance(data, dict) else None


def _failure(result: dict | None, code: int) -> str:
    """The one plain line for a run that did not give an answer."""
    text = ""
    if result is not None:
        text = " ".join(str(result.get(k) or "") for k in ("result", "subtype", "error")).lower()
    if any(w in text for w in ("not logged in", "/login", "log in", "authenticat", "invalid api key", "unauthorized",
                               "expired")):
        return NOT_SIGNED_IN
    if any(w in text for w in ("limit", "overloaded", "busy", "quota", "529", "429")):
        return BUSY
    if "error_max_turns" in text or "max_turns" in text:
        return COULD_NOT
    return UNREADABLE if result is not None and code == 0 else COULD_NOT


def ask(request: dict, *, timeout: float = assistant.TIMEOUT) -> dict:
    """One `claude -p` run for `request` (a Messages request body); the parsed JSON answer, not yet validated.
    Raises `assistant.SuggestionError` with one plain line."""
    cmd = command()
    if cmd is None:
        raise assistant.SuggestionError(NOT_FOUND)
    try:
        message = request["messages"][0]["content"]
        argv = argv_for(cmd, request)
    except (KeyError, IndexError, TypeError):
        raise assistant.SuggestionError(COULD_NOT) from None
    if len(message.encode("utf-8")) > assistant.LIMITS["max_body_bytes"]:
        raise assistant.SuggestionError("This text and product are too long to send in one request.")
    folder = tempfile.mkdtemp(prefix="relate-claude-")
    try:
        ran = _run(argv, _environment(cmd, **ISOLATION_ENV), message, folder, timeout)
    except OSError:
        raise assistant.SuggestionError(COULD_NOT) from None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if ran is None:
        raise assistant.SuggestionError(TIMED_OUT)
    code, out = ran
    result = _result_of(out)
    if result is not None and result.get("is_error") is not True and code == 0:
        answer = result.get("structured_output")
        if isinstance(answer, dict):
            return answer
        text = result.get("result")
        if isinstance(text, str):
            try:
                answer = json.loads(text)
            except ValueError:
                raise assistant.SuggestionError(UNREADABLE) from None
            if isinstance(answer, dict):
                return answer
        raise assistant.SuggestionError(UNREADABLE)
    line = _failure(result, code)
    if line == NOT_SIGNED_IN and _enabled:
        global _signed
        _signed = False
        _refresh()   # a fresh check, so the screen stops offering what cannot work
    raise assistant.SuggestionError(line)
