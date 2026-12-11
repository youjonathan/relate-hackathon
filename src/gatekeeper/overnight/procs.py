"""Starting and stopping helper processes: always by process id or group id, never by name."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .. import oscompat
from . import safety
from . import layout
from .layout import HelperPaths, read_json
from .stamp import started_of  # noqa: F401  the one `started_of` (the wrapper compares its text)

KILL = getattr(signal, "SIGKILL", signal.SIGTERM)  # Windows has no SIGKILL


def watch_args(paths: HelperPaths) -> list[str]:
    """The wrapper's own arguments that tie a helper to its run: the stop time and the runner's process id and
    start time (from the run's `run.json`, two folders up, which the wrapper also reads again for the stop time). Arguments, never the environment the helper sees.
    Empty when there is no such run (a helper started on its own)."""
    run_json = paths.root.parent.parent / "run.json"
    data = read_json(run_json) or {}
    until = (data.get("settings") or {}).get("until")
    args: list[str] = ["--until", str(until)] if until else []
    if data:   # the wrapper reads the run's stop time again at each look, so a later or earlier one reaches it
        args += ["--run-json", str(run_json)]
    pid, began = data.get("runner_pid"), data.get("runner_started")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and began:
        args += ["--runner-pid", str(pid), "--runner-started", str(began)]
    return args


def key_args(values: dict) -> list[str]:
    """The wrapper's arguments for reading the kit's keys again during the night: the copy folder and the
    config folder, as paths (no secret in them; a helper may see them in `ps`). Empty with no copy."""
    copy = values.get("RELATE_COPY")
    return ["--keys-copy", str(copy), "--keys-config", str(safety.config_folder())] if copy else []


def spawn_stamped(argv: list[str], cwd: Path, env: dict, paths: HelperPaths) -> int:
    """Starts `argv` under the stamping wrapper as the leader of a new process group. Returns the
    wrapper's process id, which is also the group id."""
    paths.root.mkdir(parents=True, exist_ok=True)
    src = str(Path(__file__).resolve().parents[2])
    child_env = dict(env)
    child_env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # `-P` keeps the helper's folder out of the wrapper's imports; the wrapper hands its environment on, so
    # the program it starts gets `env` as it was given (no `PYTHONSAFEPATH`, and `PYTHONPATH` only as it was)
    back = [f"PYTHONPATH={env['PYTHONPATH']}"] if env.get("PYTHONPATH") else ["-u", "PYTHONPATH"]
    # the kit's key texts go to the wrapper on a pipe (never an argument or the environment), read once at its start
    values = layout.hooks.read_kit(cwd) or {}
    texts = safety.key_texts(values.get("RELATE_COPY") or None)
    read_end, write_end = os.pipe()
    command = [sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(paths.stream),
               "--err", str(paths.stderr), "--exit", str(paths.exit), *watch_args(paths),
               "--keys-fd", str(read_end), *key_args(values), "--", "/usr/bin/env", "-u", "PYTHONSAFEPATH", *back, *argv]
    try:
        proc = oscompat.popen_group(command, cwd=str(cwd), env=child_env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, outlive=True,
                                    pass_fds=(read_end,))
    finally:
        os.close(read_end)
    try:
        with os.fdopen(write_end, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(texts))
    except OSError:
        pass
    return proc.pid


def alive(pid) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if oscompat.IS_WINDOWS:   # `os.kill(pid, 0)` ends the process on Windows; None (could not tell) counts as alive
        return oscompat.pid_alive(pid) is not False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a process that ended but is not yet collected by its parent still answers; ps shows it as Z
    state = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def command_of(pid) -> str:
    """The process's command line (`ps -ww -p PID -o command=`: without `-ww` procps on Linux cuts a piped line at 80 characters); empty when it is gone."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return ""
    try:
        return subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def group_alive(pgid: int) -> bool:
    try:
        oscompat.kill_group(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_group(pid: int, must_contain: str, grace: float = 10.0) -> bool:
    """Stops the process group led by `pid`, only when the leader's command line contains
    `must_contain` (a guard against a reused process id): SIGTERM, then SIGKILL after `grace`
    seconds. True when it stopped something."""
    if not must_contain or must_contain not in command_of(pid):
        return False
    try:
        oscompat.kill_group(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and any_left(pid):
        time.sleep(0.05)
    if any_left(pid):
        try:
            oscompat.kill_group(pid, KILL)
        except ProcessLookupError:
            pass
        end = time.monotonic() + 5
        while time.monotonic() < end and any_left(pid):
            time.sleep(0.05)
    return True


def any_left(pgid: int) -> bool:
    """True while some live process is still in the group (ended-but-uncollected ones do not count)."""
    out = subprocess.run(["ps", "-ax", "-o", "pgid=,stat="], capture_output=True, text=True).stdout.splitlines()
    for line in out:
        parts = line.split()
        if len(parts) == 2 and parts[0] == str(pgid) and not parts[1].startswith("Z"):
            return True
    return False


def read_stamped(path: Path) -> list[tuple[str, str]]:
    """The stamped lines of a stream file as (time, line) pairs; a line with no tab has an empty time."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        when, tab, rest = line.partition("\t")
        out.append((when, rest) if tab else ("", line))
    return out


def last_stamped(path: Path) -> tuple[str, str] | None:
    lines = read_stamped(path)
    return lines[-1] if lines else None
