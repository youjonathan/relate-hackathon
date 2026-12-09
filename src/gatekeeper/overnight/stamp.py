"""The stamping wrapper: runs a helper's command and writes every line it prints with the time.

    python -m gatekeeper.overnight.stamp --out OUT --err ERR --exit EXIT [--grace SECONDS]
        [--until UTC] [--runner-pid PID --runner-started LSTART] -- ARGV...

The child gets the same environment and no stdin. Each stdout line goes to OUT and each stderr line to
ERR as `<UTC with milliseconds>\\t<line>`, flushed per line. When the child ends, EXIT gets
`{"code", "at"}` (atomic) and this process exits with the child's code. On SIGTERM or SIGINT the child
gets SIGTERM by its process id, then SIGKILL after the grace time. With `--until` the helper is stopped, its
whole process group, `UNTIL_SLACK` seconds after that time (the runner stops it first when it can); with
`--runner-pid` and `--runner-started` it is stopped within a few seconds of the runner's going (the process id
no longer names a process that began at that time: a reused id does not count). `EXIT` then also says
`"by_wrapper": "stop-time"` or `"runner-gone"`. Standard library only."""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone


def stamp() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def token_in_environment() -> str | None:
    """The Claude token this process holds, when it is a real one (20 characters or more)."""
    value = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or ""
    return value if len(value) >= 20 else None


def pump(source, path: str) -> None:
    token = token_in_environment()
    with open(path, "a", encoding="utf-8", errors="replace") as out:
        for raw in iter(source.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if token:
                line = line.replace(token, "[token]")
            out.write(f"{stamp()}\t{line}\n")
            out.flush()


UNTIL_SLACK = 6.0   # seconds the runner has to stop its helpers at the stop time before the wrapper does
WATCH_EVERY = 2.0   # seconds between looks at the stop time and the runner


def started_of(pid: int) -> str:
    """When process `pid` began, as `ps -o lstart=` shows it; empty when there is none."""
    try:
        done = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(done.stdout.split())


def runner_gone(pid: int | None, began: str | None) -> bool:
    if not pid or not began:
        return False
    found = started_of(pid)
    return found != " ".join(began.split())


def time_up(until: str | None) -> bool:
    if not until:
        return False
    try:
        when = datetime.fromisoformat(until.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc).timestamp() >= when.timestamp() + UNTIL_SLACK


def write_exit(path: str, code: int, by: str | None = None) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        body = {"code": code, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        if by:
            body["by_wrapper"] = by
        json.dump(body, handle)
        handle.write("\n")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gatekeeper.overnight.stamp")
    parser.add_argument("--out", required=True)
    parser.add_argument("--err", required=True)
    parser.add_argument("--exit", required=True, dest="exit_path")
    parser.add_argument("--grace", type=float, default=10.0)
    parser.add_argument("--until", default=None)
    parser.add_argument("--runner-pid", type=int, default=None)
    parser.add_argument("--runner-started", default=None)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("no command after --")
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
    except OSError as error:
        with open(args.err, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp()}\tcannot start: {error}\n")
        write_exit(args.exit_path, 127)
        return 127
    stopping = threading.Event()
    by: list[str] = []

    def watch() -> None:
        while child.poll() is None and not stopping.is_set():
            why = "stop-time" if time_up(args.until) else (
                "runner-gone" if runner_gone(args.runner_pid, args.runner_started) else None)
            if why:
                by.append(why)
                stop(signal.SIGTERM, None)
                return
            time.sleep(WATCH_EVERY)

    def stop(signum, frame) -> None:
        if stopping.is_set():
            return
        stopping.set()

        def kill_later() -> None:
            try:
                child.send_signal(signal.SIGTERM)
            except OSError:
                return
            deadline = time.monotonic() + args.grace
            while time.monotonic() < deadline and child.poll() is None:
                time.sleep(0.05)
            if child.poll() is None:
                try:
                    child.kill()
                except OSError:
                    pass
        threading.Thread(target=kill_later, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if args.until or args.runner_pid:
        threading.Thread(target=watch, daemon=True).start()
    threads = [threading.Thread(target=pump, args=(child.stdout, args.out), daemon=True),
               threading.Thread(target=pump, args=(child.stderr, args.err), daemon=True)]
    for thread in threads:
        thread.start()
    while True:
        try:
            code = child.wait()
            break
        except InterruptedError:
            continue
    for thread in threads:
        thread.join(timeout=5)
    write_exit(args.exit_path, code, by[0] if by else None)
    if by and os.getpgrp() == os.getpid():  # what the helper left running in its group goes with it
        try:
            os.killpg(os.getpgrp(), signal.SIGKILL)
        except OSError:
            pass
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
