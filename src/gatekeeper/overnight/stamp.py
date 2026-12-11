"""The stamping wrapper: runs a helper's command and writes every line it prints with the time.

    python -m gatekeeper.overnight.stamp --out OUT --err ERR --exit EXIT [--grace SECONDS]
        [--until UTC] [--run-json PATH] [--runner-pid PID --runner-started LSTART] [--keys-fd FD]
        [--keys-copy COPY --keys-config FOLDER [--keys-every SECONDS]] -- ARGV...

The child gets the same environment and no stdin. Each stdout line goes to OUT and each stderr line to
ERR as `<UTC with milliseconds>\\t<line>`, flushed per line. When the child ends, EXIT gets
`{"code", "at"}` (atomic) and this process exits with the child's code. On SIGTERM or SIGINT the child
gets SIGTERM by its process id, then SIGKILL after the grace time. With `--until` the helper is stopped, its
whole process group, `UNTIL_SLACK` seconds after that time (the runner stops it first when it can); with
`--runner-pid` and `--runner-started` it is stopped within a few seconds of the runner's going (the process id
no longer names a process that began at that time: a reused id does not count). With `--run-json` the stop
time follows the run: at each look the wrapper reads `settings.until` from that file again (only when the file has
changed; a missing or half-written file keeps the last good value), so a stop time moved later or earlier by a
change made in Talk reaches the helper; it is never later than `HARD_HOURS` after the wrapper began, and with the
runner gone the last known stop time still stops it. `EXIT` then also says
`"by_wrapper": "stop-time"` or `"runner-gone"`. With `--keys-fd` the kit's key texts (a JSON list) are read from
that descriptor once and shown as `[key]`, as the token is as `[token]`, before a line is written. With `--keys-copy` (the kit's copy folder; paths only, no secret) the wrapper
also reads the kit's keys again every `--keys-every` seconds (60) the way the runner does (`safety.key_texts`, `--keys-config`
the config folder), so a key added during the night is hidden from then on; the list lives only in this process, and a text
once known stays hidden. Standard library only, apart from that read."""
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

from .. import oscompat


def stamp() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def token_in_environment() -> str | None:
    """The Claude token this process holds, when it is a real one (20 characters or more)."""
    value = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or ""
    return value if len(value) >= 20 else None


def keys_from(fd: int | None) -> list[str]:
    """The key texts the runner handed over on file descriptor `fd` (a JSON list, read once, the longest first so
    a short piece never leaves the rest of a longer one showing); none when there is no descriptor or it holds
    nothing usable. Never an argument or the environment: those show in `ps` and reach the helper."""
    if fd is None:
        return []
    try:
        with os.fdopen(fd, "r", encoding="utf-8", closefd=True) as handle:
            found = json.loads(handle.read() or "[]")
    except (OSError, ValueError):
        return []
    return sorted({t for t in found if isinstance(t, str) and t} if isinstance(found, list) else (),
                  key=lambda t: -len(t))


KEYS_EVERY = 60.0  # seconds between the wrapper's own reads of the kit's keys


class Keys:
    """The key texts to hide: `known` (the list the runner handed over at the start) and, with `copy`, what
    `safety.key_texts` finds there now, read again when `every` seconds have passed (checked as each line is
    written, so a quiet helper costs nothing). The union only grows; longest first. Held in this process only."""

    def __init__(self, known: list[str] | None = None, copy: str | None = None, config: str | None = None,
                 every: float = KEYS_EVERY):
        self.texts = sorted(set(known or ()), key=lambda t: -len(t))
        self.copy, self.config, self.every = copy, config, every
        self.checked = float("-inf")  # the first line written reads them too
        self.lock = threading.Lock()

    def current(self) -> list[str]:
        if self.copy and time.monotonic() - self.checked >= self.every:
            with self.lock:
                if time.monotonic() - self.checked >= self.every:
                    self.checked = time.monotonic()
                    try:
                        from . import safety  # late: the first read needs nothing else of the wrapper
                        found = safety.key_texts(self.copy, self.config)
                    except Exception:  # a read that fails keeps the list as it was
                        found = []
                    self.texts = sorted(set(self.texts) | {t for t in found if t}, key=lambda t: -len(t))
        return self.texts


def pump(source, path: str, keys: "list[str] | Keys | None" = None) -> None:
    token = token_in_environment()
    if not isinstance(keys, Keys):
        keys = Keys(keys)
    with open(path, "a", encoding="utf-8", errors="replace") as out:
        for raw in iter(source.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if token:
                line = line.replace(token, "[token]")
            for key in keys.current():
                line = line.replace(key, "[key]")
            out.write(f"{stamp()}\t{line}\n")
            out.flush()


UNTIL_SLACK = 6.0   # seconds the runner has to stop its helpers at the stop time before the wrapper does
WATCH_EVERY = 2.0   # seconds between looks at the stop time and the runner


def started_of(pid) -> str:
    """When process `pid` began, as `ps -o lstart=` shows it (always in the C locale: the text follows the
    language setting, and this is compared with text another process wrote); empty when there is none. With the
    process id it names one process: a reused id has another start time. The one copy: `procs` uses it too."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return ""
    try:
        done = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True, timeout=10,
                              env={**os.environ, "LC_ALL": "C", "LANG": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(done.stdout.split())


def runner_gone(pid: int | None, began: str | None) -> bool:
    if not pid or not began:
        return False
    found = started_of(pid)
    return found != " ".join(began.split())


def _when(until: str | None) -> float | None:
    """A stop time as seconds since the epoch; None when there is none or it cannot be read."""
    if not until or not isinstance(until, str):
        return None
    try:
        when = datetime.fromisoformat(until.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def time_up(until: str | None) -> bool:
    when = _when(until)
    return when is not None and time.time() >= when + UNTIL_SLACK


HARD_HOURS = 24.0   # a helper's stop time is never later than this long after its wrapper began (a change moves a run's stop time by at most this much)


class StopTime:
    """The stop time the wrapper holds: `until` as given, and, with `run_json`, the run's own `settings.until`,
    read again whenever the file's modification time or size has changed. A file that is missing, half written or
    holds no usable time keeps the last good value. Never later than `HARD_HOURS` after `began` (a clock reading)."""

    def __init__(self, until: str | None, run_json: str | None = None, began: float | None = None):
        self.until = until
        self.run_json = run_json
        self.began = time.time() if began is None else began
        self.seen: tuple | None = None

    def current(self) -> str | None:
        if self.run_json:
            try:
                info = os.stat(self.run_json)
                mark = (info.st_mtime_ns, info.st_size, info.st_ino)
                if mark != self.seen:
                    with open(self.run_json, "r", encoding="utf-8") as handle:
                        found = ((json.load(handle) or {}).get("settings") or {}).get("until")
                    self.seen = mark
                    if isinstance(found, str) and _when(found) is not None:
                        self.until = found
            except Exception:   # whatever a file holds (even nesting too deep to read): the last good value stays, and it is tried again at the next look
                pass
        return self.until

    def up(self) -> bool:
        when = _when(self.current())
        if when is None:
            return False
        when = min(when, self.began + HARD_HOURS * 3600)
        return time.time() >= when + UNTIL_SLACK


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
    parser.add_argument("--run-json", default=None)
    parser.add_argument("--runner-pid", type=int, default=None)
    parser.add_argument("--runner-started", default=None)
    parser.add_argument("--keys-fd", type=int, default=None)
    parser.add_argument("--keys-copy", default=None)
    parser.add_argument("--keys-config", default=None)
    parser.add_argument("--keys-every", type=float, default=KEYS_EVERY)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    keys = Keys(keys_from(args.keys_fd), args.keys_copy, args.keys_config, args.keys_every)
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
    stop_time = StopTime(args.until, args.run_json)

    def watch() -> None:
        while child.poll() is None and not stopping.is_set():
            why = "stop-time" if stop_time.up() else (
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
    if args.until or args.run_json or args.runner_pid:
        threading.Thread(target=watch, daemon=True).start()
    threads = [threading.Thread(target=pump, args=(child.stdout, args.out, keys), daemon=True),
               threading.Thread(target=pump, args=(child.stderr, args.err, keys), daemon=True)]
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
    if by and oscompat.group_id(os.getpid()) == os.getpid():  # what the helper left running in its group goes with it
        try:
            oscompat.kill_group(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
        except OSError:
            pass
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
