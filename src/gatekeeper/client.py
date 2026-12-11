"""Talking to a running `up` on a copy (docs/always-on.md): the local command channel.

A hook uses only this module. `call` sends one request and returns the answer, or raises
`GatekeeperDown` when nothing was delivered (no socket, connection refused, closed before the
request was sent). A caller that must not lose a helper request then writes it down with
`note`, and the next `up` takes it in. If the request was sent but no answer came, `call`
raises `NoAnswer` instead, and the request is never noted: it may have been applied.
"""

import contextlib
import json
import os
import secrets
import socket
import tomllib
import time
from datetime import datetime, timezone
from pathlib import Path

from . import actions
from . import oscompat

SOCKET_NAME = "gatekeeper.sock"
PENDING_NAME = "pending.jsonl"
PENDING_LOCK_NAME = ".pending.lock"
MAX_LINE = 1_000_000  # bytes; the longest request or answer line
_SHORT_PATH = 100  # a Unix socket path must fit in about 104 bytes


class GatekeeperDown(Exception):
    """Nothing was delivered: there is no socket, the connection was refused, or it closed
    before the request was sent. Only after this may a caller `note` the request."""


class NoAnswer(Exception):
    """The request was sent but no answer came back in time (or the answer could not be
    read). The gatekeeper may have applied it. Never `note` a request after this."""


def copy_name(copy_dir) -> str | None:
    """The copy's name from its copy.toml, or None if it cannot be read."""
    try:
        name = tomllib.loads((Path(copy_dir) / "copy.toml").read_text(encoding="utf-8")).get("name")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return name if isinstance(name, str) else None


def with_item_id(copy_dir, request):
    """A socket request in which a `submit` of an `add_item` with no `item_id` has one,
    `<lowercase kind>-<copy>-<8 hex>`, so that sending or noting it twice is refused the
    second time ("already taken") and never makes a second item. The id is put into the
    caller's own request dict, so the same dict sent or noted again carries the same id.
    Anything else is left unchanged."""
    if not (isinstance(request, dict) and request.get("op") == "submit"):
        return request
    inner = request.get("request")
    if not (isinstance(inner, dict) and inner.get("action") == "add_item"
            and "item_id" not in inner and isinstance(inner.get("kind"), str)):
        return request
    name = copy_name(copy_dir)
    if name is None:
        return request
    try:
        item_id = actions.new_item_id(inner["kind"], name)
    except Exception:
        return request  # a bad kind: the gatekeeper will say so
    inner["item_id"] = item_id
    return request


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
    """Send one request (a JSON object with an `op`) and return the answer. An `add_item`
    submit with no `item_id` is given one first (`with_item_id`).

    Raises `GatekeeperDown` if nothing was delivered (then the request may be noted), and
    `NoAnswer` if it was sent but no answer came within `timeout` seconds (then it may have
    been applied: never note it)."""
    request = with_item_id(copy_dir, request)
    if oscompat.IS_WINDOWS:
        return _call_pipe(copy_dir, request, timeout)
    deadline = time.monotonic() + timeout
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        try:
            data = json.dumps(request, allow_nan=False).encode("utf-8") + b"\n"
        except (ValueError, TypeError):
            raise GatekeeperDown("the request cannot be written as JSON") from None
        try:
            with socket_address(Path(copy_dir) / SOCKET_NAME) as address:
                sock.connect(address)
        except OSError:
            raise GatekeeperDown("All-Nighter is not listening on this copy") from None
        try:
            sock.sendall(data)
        except OSError:
            raise GatekeeperDown("All-Nighter closed the channel before the request "
                                 "was sent") from None
        try:
            buf = b""
            while b"\n" not in buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                sock.settimeout(left)
                chunk = sock.recv(65536)
                if not chunk:
                    raise NoAnswer("All-Nighter closed the channel without answering")
                buf += chunk
                if len(buf) > 8 * MAX_LINE:
                    raise NoAnswer("All-Nighter's answer is too long")
            return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        except (TimeoutError, socket.timeout):
            raise NoAnswer(f"All-Nighter did not answer within {timeout} seconds") from None
        except (OSError, ValueError):
            raise NoAnswer("All-Nighter's answer could not be read") from None
    finally:
        sock.close()


def _call_pipe(copy_dir, request: dict, timeout: float) -> dict:
    """`call` on Windows: the same line out and line back over the named pipe (`oscompat.ipc_call`), with the same
    errors."""
    try:
        data = json.dumps(request, allow_nan=False).encode("utf-8") + b"\n"
    except (ValueError, TypeError):
        raise GatekeeperDown("the request cannot be written as JSON") from None
    address = oscompat.ipc_address(Path(copy_dir) / SOCKET_NAME)
    try:
        answer = oscompat.ipc_call(address, data, timeout, 8 * MAX_LINE)
    except FileNotFoundError:
        raise GatekeeperDown("All-Nighter is not listening on this copy") from None
    except (TimeoutError, socket.timeout):
        raise NoAnswer(f"All-Nighter did not answer within {timeout} seconds") from None
    except OSError:
        raise NoAnswer("All-Nighter's answer could not be read") from None
    try:
        return json.loads(answer.split(b"\n", 1)[0].decode("utf-8"))
    except ValueError:
        raise NoAnswer("All-Nighter's answer could not be read") from None


def note(copy_dir, request: dict) -> None:
    """Write a request down in `pending.jsonl` for the next `up` to take in: one JSON line
    holding the time it was noted and the request, appended and flushed to disk. Only helper
    requests (`{"op": "submit", "request": ...}`) are taken in; anything else is refused."""
    root = Path(copy_dir)
    request = with_item_id(root, request)
    line = json.dumps({"noted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "request": request}, separators=(",", ":"), allow_nan=False) + "\n"
    lock = os.open(root / PENDING_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        oscompat.flock(lock, oscompat.LOCK_EX)  # `up` takes the file away under this same lock
        fd = os.open(root / PENDING_NAME, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        os.close(lock)
