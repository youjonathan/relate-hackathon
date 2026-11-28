"""Talking to a running `up` on a copy (docs/always-on.md): the local command channel.

A hook uses only this module. `call` sends one request and returns the answer, or raises
`GatekeeperDown` when the socket is missing, refuses the connection or does not answer in
time. A caller that must not lose a helper request then writes it down with `note`, and the
next `up` takes it in.
"""

import contextlib
import fcntl
import json
import os
import secrets
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

SOCKET_NAME = "gatekeeper.sock"
PENDING_NAME = "pending.jsonl"
PENDING_LOCK_NAME = ".pending.lock"
MAX_LINE = 1_000_000  # bytes; the longest request or answer line
_SHORT_PATH = 100  # a Unix socket path must fit in about 104 bytes


class GatekeeperDown(Exception):
    """No running gatekeeper answered on this copy's socket."""


@contextlib.contextmanager
def socket_address(socket_path: Path):
    """A path to the socket that fits a Unix socket's length limit: the real one if it is short
    enough, else one through a short-lived link to its folder."""
    path = str(socket_path)
    if len(path.encode()) <= _SHORT_PATH:
        yield path
        return
    link = f"/tmp/gk-{secrets.token_hex(6)}"
    os.symlink(socket_path.parent.resolve(), link)
    try:
        yield f"{link}/{socket_path.name}"
    finally:
        with contextlib.suppress(OSError):
            os.unlink(link)


def call(copy_dir, request: dict, timeout: float = 2.0) -> dict:
    """Send one request (a JSON object with an `op`) and return the answer. Raises
    `GatekeeperDown` if nobody answers within `timeout` seconds."""
    deadline = time.monotonic() + timeout
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        try:
            with socket_address(Path(copy_dir) / SOCKET_NAME) as address:
                sock.connect(address)
            data = json.dumps(request, allow_nan=False).encode("utf-8") + b"\n"
        except (ValueError, TypeError):
            raise GatekeeperDown("the request cannot be written as JSON") from None
        except OSError:
            raise GatekeeperDown("no gatekeeper is listening on this copy") from None
        try:
            sock.sendall(data)
            buf = b""
            while b"\n" not in buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                sock.settimeout(left)
                chunk = sock.recv(65536)
                if not chunk:
                    raise GatekeeperDown("the gatekeeper closed the channel without answering")
                buf += chunk
                if len(buf) > 8 * MAX_LINE:
                    raise GatekeeperDown("the gatekeeper's answer is too long")
            return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        except (TimeoutError, socket.timeout):
            raise GatekeeperDown(f"the gatekeeper did not answer within {timeout} seconds") from None
        except (OSError, ValueError):
            raise GatekeeperDown("the gatekeeper's answer could not be read") from None
    finally:
        sock.close()


def note(copy_dir, request: dict) -> None:
    """Write a request down in `pending.jsonl` for the next `up` to take in: one JSON line
    holding the time it was noted and the request, appended and flushed to disk. Only helper
    requests (`{"op": "submit", "request": ...}`) are taken in; anything else is refused."""
    root = Path(copy_dir)
    line = json.dumps({"noted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "request": request}, separators=(",", ":"), allow_nan=False) + "\n"
    lock = os.open(root / PENDING_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)  # `up` takes the file away under this same lock
        fd = os.open(root / PENDING_NAME, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(lock)
