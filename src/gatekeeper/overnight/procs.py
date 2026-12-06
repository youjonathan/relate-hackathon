"""Starting and stopping helper processes: always by process id or group id, never by name."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .layout import HelperPaths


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
    command = [sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(paths.stream),
               "--err", str(paths.stderr), "--exit", str(paths.exit), "--",
               "/usr/bin/env", "-u", "PYTHONSAFEPATH", *back, *argv]
    proc = subprocess.Popen(command, cwd=str(cwd), env=child_env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return proc.pid


def alive(pid) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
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
        os.killpg(pgid, 0)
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
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and any_left(pid):
        time.sleep(0.05)
    if any_left(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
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
