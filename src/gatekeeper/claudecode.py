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
import glob
import json
import ntpath
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import assistant, crew, crewwrites, oscompat

COMMAND_ENV = "RELATE_ASSISTANT_CLAUDE"  # the command that runs `claude`, for tests (the stand-in); wins over the crew's
INSTALL_PLACES = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
RECHECK_AFTER = 3      # seconds a "not signed in" answer is trusted: a person who has just signed in is not told to sign in
# Windows: the native installer's `claude.exe`, then the npm shim `claude.cmd` (`which` finds either on the PATH)
WINDOWS_INSTALL_PLACES = ("~/.local/bin/claude.exe", "~/.claude/local/claude.exe", "~/AppData/Roaming/npm/claude.cmd",
                          "~/AppData/Local/Programs/claude/claude.exe")
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)   # Windows has no SIGKILL; `kill_group` stops the whole job for any signal
CHECK_EVERY = 60       # seconds before a page read asks `claude auth status` again (in the background)
FIRST_CHECK_WAIT = 5   # seconds `enable` waits for the first check
CHECK_LIMIT = 30       # seconds `claude auth status` may take
MAX_TURNS = "3"        # the structured answer is a tool call of its own, so one turn may not be enough
OUTPUT_LIMIT = 4_000_000  # bytes of the program's output that are read

NOT_SIGNED_IN = "Claude Code on this laptop is not signed in. Open Terminal, run claude once and sign in."
NOT_FOUND = "Claude Code is not installed on this laptop. Install it, then ask again."
BUSY = "Claude Code has used its limit or is busy. Try again in a minute."
TIMED_OUT = "Claude Code did not answer in time. Try again in a minute."
UNREADABLE = "Claude Code's answer came back unreadable. Try again in a minute."
COULD_NOT = "Claude Code could not write an answer. Try again in a minute."
SHIM_UNSAFE = "Claude Code here starts through a script that cannot carry Talk's limits safely. Install Claude Code with its own installer, then ask again."  # stand-in words (picks page)
SHIM_TARGET = re.compile(r'"%dp0%\\([^"%\r\n]+\.(?:js|mjs|cjs|exe))"', re.IGNORECASE)   # npm's shim: `"%dp0%\...\cli.js" %*`

# What keeps the person's own setup out of a print-mode run without dropping their login (never `--bare`: it
# ignores the login). `--safe-mode` turns off their CLAUDE.md files, skills, plugins, hooks, MCP servers, agents,
# output styles and themes and keeps auth, model choice and permissions; `--restricted` ignores their user, project
# and local settings files; the two environment names stop auto-memory and CLAUDE.md discovery.
# `@path` in a prompt can attach a file, even outside the working folder, and the team's words go on stdin. Each lock:
# every `@` in the words becomes the full-width `＠` (U+FF20), which no `@`-mention reads; `--tools ""` offers the
# model no tool; `--disallowedTools` names every file, search and shell tool and `mcp__*`; the `--settings` JSON denies
# the bare names `Read`, `Edit`, `Bash`, `WebFetch` and `WebSearch`, and a bare name covers every path (a path
# pattern such as `Read(**)` is narrower, and `Write(**)` never matches in Claude Code's own rule check, so none is
# written); `CLAUDE_CODE_DISABLE_ATTACHMENTS=1` makes this Claude Code skip file attachments altogether.
AT_SIGN = "\uff20"
DENIED_TOOLS = "mcp__*,Read,Grep,Glob,LS,NotebookRead,Edit,Write,WebFetch,WebSearch,Bash"
SETTINGS = json.dumps({"permissions": {"deny": ["Read", "Edit", "Bash", "WebFetch", "WebSearch"]}})
ISOLATION_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
                 "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1"}

_lock = threading.Lock()
_running: set[int] = set()   # process ids of the runs in flight (each leads its own process group)
_generation = 0              # bumped by `_reset`: a check that began before it may not write its answer
_closing = False             # set by `stop_all` (the page server's exit): no new run starts after it
_enabled = False
_signed = False
_checked_at: float | None = None   # when the last check began; None before the first
_checking = False


def enable() -> None:
    """Turn it on (the page server's `--claude-code`), run the first sign-in check and wait for it (up to
    `FIRST_CHECK_WAIT` seconds, so the page's first read is true); later checks run in the background."""
    global _enabled
    _enabled = True
    first = _refresh()
    if first is not None:
        first.join(FIRST_CHECK_WAIT)   # the first screen must not say "not connected" for a check still running


def enabled() -> bool:
    return _enabled


def _reset() -> None:
    """Back to the start: off, not signed in, nothing checked (for tests)."""
    global _enabled, _signed, _checked_at, _checking, _closing, _generation
    with _lock:
        _generation += 1
        _enabled, _signed, _checked_at, _checking, _closing = False, False, None, False, False


def install_places() -> list[Path]:
    """Every place a Claude Code install lands that a page server started from the Dock (a short PATH) would miss:
    the native installer, Homebrew, nvm, fnm, volta, npm's global folder, and the Windows install paths."""
    home = Path("~").expanduser()
    places = [Path(p).expanduser() for p in (WINDOWS_INSTALL_PLACES if oscompat.IS_WINDOWS else INSTALL_PLACES)]
    for pattern in ("~/.nvm/versions/node/*/bin/claude", "~/.local/share/fnm/node-versions/*/installation/bin/claude",
                    "~/Library/Application Support/fnm/node-versions/*/installation/bin/claude"):
        places += sorted(Path(m) for m in glob.glob(str(Path(pattern).expanduser())))
    places += [home / ".volta" / "bin" / "claude", home / ".npm-global" / "bin" / "claude"]
    prefix = os.environ.get("NPM_CONFIG_PREFIX", "").strip()
    with contextlib.suppress(OSError):   # npm's `prefix=` line, read without running npm
        for line in (home / ".npmrc").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "prefix" and value.strip():
                prefix = value.strip().replace("${HOME}", str(home)).replace("~", str(home), 1)
    if prefix:
        places.append(Path(prefix) / "bin" / "claude")
    profile, appdata = os.environ.get("USERPROFILE", "").strip(), os.environ.get("APPDATA", "").strip()
    if profile:
        places.append(Path(profile) / ".local" / "bin" / "claude.exe")
    if appdata:
        places.append(Path(appdata) / "npm" / "claude.cmd")
    return places


def _split(value: str) -> list[str]:
    """`shlex.split` of the override. On Windows the backslashes of a path stay and the quotes around a part go, the
    double ones a PowerShell user types and the single ones `shlex.quote` gives (the tests' stand-in lines)."""
    if not oscompat.IS_WINDOWS:
        return shlex.split(value)
    return [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in shlex.split(value, posix=False)]


def command() -> list[str] | None:
    """The command for `claude`: the tests' stand-ins, else `claude` on the PATH, else the usual install places
    (a page server started from the Dock has a short PATH). None when there is none."""
    for name in (COMMAND_ENV, crewwrites.CLAUDE_ENV):
        value = os.environ.get(name, "").strip()
        if value:
            with contextlib.suppress(ValueError):
                parts = _split(value)
                if parts:
                    return parts
    found = shutil.which("claude")   # on Windows this adds PATHEXT: `claude.exe` and the npm `claude.cmd`
    if found:
        return [found]
    for path in install_places():
        if path.is_file() and os.access(path, os.X_OK):
            return [str(path)]
    return None


def shim_program(text: str, folder: str, *, isfile=os.path.isfile, which=shutil.which) -> list[str] | None:
    """The real program an npm `claude.cmd` shim runs, from the shim's own text: `["node", "<cli.js>"]` for a script
    (the `node.exe` beside the shim, else the one on the PATH) or `["<claude.exe>"]` for a binary. None when the text
    names no such file inside the shim's folder, or no `node` is to be found: the caller then refuses, because a
    `.cmd` run through cmd.exe loses everything after the first line break of an argument."""
    found = SHIM_TARGET.findall(text)
    if not found:
        return None
    parts = [q for q in found[-1].replace("/", "\\").split("\\") if q]
    if any(q in (".", "..") for q in parts):
        return None
    target = ntpath.join(folder, *parts)
    inside = ntpath.normcase(ntpath.normpath(folder)).rstrip("\\") + "\\"
    if not ntpath.normcase(ntpath.normpath(target)).startswith(inside):   # a drive letter in a part ("D:evil.exe") resets the join
        return None
    if not isfile(target):
        return None
    if target.lower().endswith(".exe"):
        return [target]
    beside = ntpath.join(folder, "node.exe")
    node = beside if isfile(beside) else which("node", path=folder + os.pathsep + os.environ.get("PATH", ""))
    return [node, target] if node else None


def launchable(cmd: list[str]) -> list[str]:
    """`cmd` as a list that can be started directly. Only on Windows, an npm `claude.cmd` (or `.bat`) first part is
    replaced by the program its shim runs (`shim_program`), because cmd.exe would cut a multi-line prompt at its first
    line break and drop every flag after it (`--tools ""`, `--restricted`, ...). Raises `assistant.SuggestionError`
    when the shim cannot be read safely. Everywhere else it is `cmd` itself."""
    if not oscompat.IS_WINDOWS or not cmd or not cmd[0].lower().endswith((".cmd", ".bat")):
        return cmd
    try:
        with open(cmd[0], encoding="utf-8", errors="replace") as handle:
            text = handle.read(65536)
    except OSError:
        raise assistant.SuggestionError(SHIM_UNSAFE) from None
    real = shim_program(text, os.path.dirname(cmd[0]))
    if real is None:
        raise assistant.SuggestionError(SHIM_UNSAFE)
    return [*real, *cmd[1:]]


def _environment(cmd: list[str], **extra) -> dict:
    """`crew.child_env()` with the program's own folder first on the PATH (an npm-installed `claude` needs the
    `node` beside it)."""
    env = crew.child_env(**extra)
    folder = os.path.dirname(cmd[0])
    if folder:
        env["PATH"] = folder + os.pathsep + env.get("PATH", "")
    return env


def auth_signed_in(cmd: list[str], limit: float = CHECK_LIMIT) -> bool:
    """Whether Claude Code itself says it is signed in: `claude auth status` (a command that asks no model; it prints
    JSON with `loggedIn` and exits 0 when signed in, 1 when not). Anything else (a program that is missing, an older
    Claude Code without the command, an answer that is not that JSON, no answer within `limit` seconds) is False."""
    env = _environment(cmd)   # from the first part as found: `launchable` may swap it for the shim's program
    folder = tempfile.mkdtemp(prefix="relate-claude-")   # `auth status` takes no `--restricted`: a fresh empty folder
    try:
        cmd = launchable(cmd)
        out = subprocess.run([*cmd, "auth", "status"], capture_output=True, text=True, timeout=limit,
                             env=env, stdin=subprocess.DEVNULL, cwd=folder)
        status = json.loads(out.stdout)
        return isinstance(status, dict) and status.get("loggedIn") is True
    except (OSError, subprocess.SubprocessError, ValueError, assistant.SuggestionError):
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _check(generation: int) -> None:
    """One sign-in check; keeps its answer. Runs on a thread of its own."""
    global _signed, _checking
    cmd = command()
    signed = cmd is not None and auth_signed_in(cmd)
    with _lock:
        if generation == _generation:
            _signed, _checking = signed, False


def _refresh() -> threading.Thread | None:
    """Start a check in the background unless one is running (then None)."""
    global _checking, _checked_at
    with _lock:
        if _checking:
            return None
        _checking, _checked_at = True, time.monotonic()
    thread = threading.Thread(target=_check, args=(_generation,), daemon=True)
    thread.start()
    return thread


def signed_in() -> bool:
    """True when the last check said Claude Code here is signed in. Never waits: a check older than a minute, or a
    "no" older than `RECHECK_AFTER` seconds, is started in the background and this read answers the last known value
    (False before the first check ends); the next read after that check ends has the new answer."""
    if not _enabled:
        return False
    age = None if _checked_at is None else time.monotonic() - _checked_at
    if age is None or age > CHECK_EVERY:
        _refresh()
    elif not _signed and age > RECHECK_AFTER:
        _refresh()   # a "no" is only trusted a moment: someone who has just signed in is soon told so
    return _signed


def argv_for(cmd: list[str], request: dict) -> list[str]:
    """The run's arguments. The user's message is not among them (it goes on stdin)."""
    schema = request["output_config"]["format"]["schema"]
    return [*cmd, "-p", "--output-format", "json", "--model", request["model"],
            "--system-prompt", request["system"], "--json-schema", json.dumps(schema, ensure_ascii=False),
            "--tools", "", "--disallowedTools", DENIED_TOOLS, "--settings", SETTINGS, "--max-turns", MAX_TURNS,
            "--no-session-persistence", "--restricted", "--strict-mcp-config", "--disable-slash-commands",
            "--safe-mode"]


def _run(argv: list[str], env: dict, message: str, cwd: str, timeout: float) -> tuple[int, str] | None:
    """(exit code, stdout) of one run in its own process group, or None when it ran past `timeout`; the group is
    then stopped by the program's process id."""
    proc = oscompat.popen_group(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    with _lock:
        closing = _closing
        if not closing:
            _running.add(proc.pid)
    if closing:   # the server is stopping: this run never starts
        with contextlib.suppress(OSError):
            oscompat.kill_group(proc.pid, KILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        raise assistant.SuggestionError(assistant.NOT_CONNECTED)
    try:
        return _wait(proc, message, timeout)
    finally:
        with _lock:
            _running.discard(proc.pid)


def stop_all() -> None:
    """Stop every run in flight, each process group by its process id (the page server's exit)."""
    global _closing
    with _lock:
        _closing = True
        pids = list(_running)
    for pid in pids:
        with contextlib.suppress(OSError):
            oscompat.kill_group(pid, KILL)


def _wait(proc: subprocess.Popen, message: str, timeout: float) -> tuple[int, str] | None:
    try:
        out, _ = proc.communicate(message.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            oscompat.kill_group(proc.pid, KILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        return None
    except BaseException:
        with contextlib.suppress(OSError):
            oscompat.kill_group(proc.pid, KILL)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        raise
    with contextlib.suppress(OSError):
        oscompat.kill_group(proc.pid, KILL)   # nothing it started outlives it
    return proc.returncode, out[:OUTPUT_LIMIT].decode("utf-8", errors="replace")


def fence(text: str) -> str:
    """The team's words with every `@` turned into `＠`: Claude Code reads `@path` as "attach this file", even outside
    the working folder, so no `@` of theirs may reach it. `restored` turns it back in the answer."""
    return text.replace("@", AT_SIGN)


def restored(value):
    """The answer with every `＠` turned back into `@`, so a quote the model copied from the team's words still
    matches the text it was copied from (the check on quotes is word for word)."""
    if isinstance(value, str):
        return value.replace(AT_SIGN, "@")
    if isinstance(value, list):
        return [restored(v) for v in value]
    if isinstance(value, dict):
        return {k: restored(v) for k, v in value.items()}
    return value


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
    if _closing:
        raise assistant.SuggestionError(assistant.NOT_CONNECTED)
    cmd = command()
    if cmd is None:
        raise assistant.SuggestionError(NOT_FOUND)
    run_cmd = launchable(cmd)   # a Windows npm shim becomes the program it runs, or this refuses
    try:
        message = request["messages"][0]["content"]
        argv = argv_for(run_cmd, request)
    except (KeyError, IndexError, TypeError):
        raise assistant.SuggestionError(COULD_NOT) from None
    if not isinstance(message, str):
        raise assistant.SuggestionError(COULD_NOT)
    message = fence(message)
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
            return restored(answer)
        text = result.get("result")
        if isinstance(text, str):
            try:
                answer = json.loads(text)
            except ValueError:
                raise assistant.SuggestionError(UNREADABLE) from None
            if isinstance(answer, dict):
                return restored(answer)
        raise assistant.SuggestionError(UNREADABLE)
    line = _failure(result, code)
    if line == NOT_SIGNED_IN and _enabled:
        global _signed
        _signed = False
        _refresh()   # a fresh check, so the screen stops offering what cannot work
    raise assistant.SuggestionError(line)
