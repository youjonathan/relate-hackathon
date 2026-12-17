"""The live frame's terminal socket (docs/product-live.md, section "The terminal"): takes over one WebSocket upgrade on
`GET /api/product/live/term`, runs the team's own command-line tool in a pseudo-terminal and streams it to the page's terminal.
Standard library only (RFC 6455 by hand); ConPTY through pywinpty on Windows. Nothing typed or printed is logged. After the
upgrade checks pass the session runs in a thread of its own on the connection's detached socket, so the page server's handler
returns at once and the server keeps handling one request at a time."""

import base64
import codecs
import hashlib
import hmac
import json
import os
import select
import shlex
import signal
import socket
import struct
import tempfile
import threading
import time
from datetime import datetime, timezone

from . import demotests, productlive

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME = 1024 * 1024        # a frame or a joined message over this is refused with close 1009
BATCH_SECONDS = 0.015          # output is sent in batches of this age ...
BATCH_BYTES = 16 * 1024        # ... or this size
PROC_WAIT_SECONDS = 2         # how long the end of a session waits for the program to exit after the kill
PUMP_JOIN_SECONDS = 5          # how long a session waits for its output thread to end
KILL_AFTER = 5.0               # seconds between the stop signal and the kill
SEND_TIMEOUT = 10.0            # a send to a page that stopped reading gives up after this, and the session ends
CAPTURE_FILE = "cli-capture.json"
CAPTURE_MAX = 2000             # characters of the opening run's output kept
DEFAULT_SIZE = (80, 24)
PENDING_MAX = 1024 * 1024      # typed or pasted input waiting for a program that is not reading; more is dropped

_current = {}                  # id(runner) -> the one live Session of that page server
_current_lock = threading.Lock()


class Closed(Exception):
    """The socket is gone."""


# ---- the upgrade ---------------------------------------------------------------------------------------------------

def _refuse(conn, status="403 Forbidden"):
    body = b"forbidden" if status.startswith("403") else b"bad request"
    head = (f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode("ascii")
    try:
        conn.sendall(head + body)
    except OSError:
        pass


def _allowed(headers, port, token) -> bool:
    """Host and Origin are the page server's own and exactly `an-live` and `an-token.<token>` are offered."""
    host = (headers.get("Host") or "").strip().lower()
    ok_host = host in (f"localhost:{port}", f"127.0.0.1:{port}")
    ok_origin = (headers.get("Origin") or "") == f"http://localhost:{port}"
    offered = [p.strip() for p in (headers.get("Sec-WebSocket-Protocol") or "").split(",")]
    has_live = len(offered) == 2 and offered.count("an-live") == 1
    other = next((p for p in offered if p != "an-live"), "")
    given = other[len("an-token."):] if other.startswith("an-token.") else None
    ok_token = given is not None and hmac.compare_digest(given.encode("utf-8"), str(token).encode("utf-8"))
    return bool(ok_host and ok_origin and has_live and ok_token and token)


def _upgrade(handler, token):
    """Answer the upgrade (101) or refuse it (403 or 400, no upgrade); returns the socket or None."""
    conn = handler.connection
    headers = handler.headers
    port = handler.server.server_address[1]
    if not _allowed(headers, port, token):
        _refuse(conn)
        return None
    key = (headers.get("Sec-WebSocket-Key") or "").strip()
    if ("websocket" not in (headers.get("Upgrade") or "").lower() or "upgrade" not in (headers.get("Connection") or "").lower()
            or headers.get("Sec-WebSocket-Version") != "13" or not key):
        _refuse(conn, "400 Bad Request")
        return None
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
    conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Accept: {accept}\r\nSec-WebSocket-Protocol: an-live\r\n\r\n").encode("ascii"))
    return conn


# ---- the frames ----------------------------------------------------------------------------------------------------

def frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


class FrameReader:
    """Takes bytes as they come; `next()` gives (opcode, payload) for a whole message or control frame, None when more
    bytes are needed, or raises `Protocol(code)` for a close that must be sent."""

    def __init__(self):
        self.buf = bytearray()
        self.opcode = None
        self.parts = []
        self.size = 0

    def feed(self, data: bytes):
        self.buf += data

    def next(self):
        while True:
            buf = self.buf
            if len(buf) < 2:
                return None
            b0, b1 = buf[0], buf[1]
            fin, rsv, op = b0 & 0x80, b0 & 0x70, b0 & 0x0F
            masked, n, pos = b1 & 0x80, b1 & 0x7F, 2
            if rsv or not masked:
                raise Protocol(1002)
            if n == 126:
                if len(buf) < 4:
                    return None
                n, pos = struct.unpack(">H", bytes(buf[2:4]))[0], 4
            elif n == 127:
                if len(buf) < 10:
                    return None
                n, pos = struct.unpack(">Q", bytes(buf[2:10]))[0], 10
            if n > MAX_FRAME or (op < 8 and self.size + n > MAX_FRAME):
                raise Protocol(1009)
            if op >= 8 and (n > 125 or not fin):
                raise Protocol(1002)
            if len(buf) < pos + 4 + n:
                return None
            mask = bytes(buf[pos:pos + 4])
            raw = bytes(buf[pos + 4:pos + 4 + n])
            del buf[:pos + 4 + n]
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(raw)) if n else b""
            if op >= 8:
                return op, payload
            if op in (1, 2):
                if self.opcode is not None:
                    raise Protocol(1002)
                self.opcode = op
            elif op == 0:
                if self.opcode is None:
                    raise Protocol(1002)
            else:
                raise Protocol(1002)
            self.parts.append(payload)
            self.size += n
            if fin:
                op, data = self.opcode, b"".join(self.parts)
                self.opcode, self.parts, self.size = None, [], 0
                return op, data


class Protocol(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ---- the program in a pseudo-terminal ------------------------------------------------------------------------------

def _take_terminal():
    """In the child, after its new session starts: the pseudo-terminal becomes its controlling terminal, so a window size
    change reaches it as SIGWINCH and Ctrl-C (typed as a key) reaches it as SIGINT."""
    import fcntl
    import termios
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


class PosixProgram:
    """The tool in its own session and process group, on a pseudo-terminal."""

    def __init__(self, argv, cwd, env, cols, rows):
        import pty
        import subprocess
        import fcntl
        master, slave = pty.openpty()
        self.master = master
        fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)   # a write never waits on the tool
        self.pending = bytearray()
        self.pending_lock = threading.Lock()
        self.overflowed = False
        self.closed = False
        self.set_size(cols, rows)
        try:
            self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=slave, stdout=slave, stderr=slave,
                                         start_new_session=True, close_fds=True, preexec_fn=_take_terminal)
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        self.pgid = self.proc.pid

    def set_size(self, cols, rows):
        import fcntl
        import termios
        try:
            with self.pending_lock:   # the master is never used once it is closed: its number may belong to another file
                if not self.closed:
                    fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def read(self, timeout):
        """Bytes, b"" at the end, None when nothing came in time. Waiting for the master to be writable too, it also sends the
        input the tool has not taken yet."""
        try:
            with self.pending_lock:
                want_write = bool(self.pending)
            ready, writable, _ = select.select([self.master], [self.master] if want_write else [], [], timeout)
            if writable:
                self._flush()
            if not ready:
                return None
            return os.read(self.master, 65536)
        except OSError:
            return b""

    def _flush(self):
        with self.pending_lock:
            if self.closed:
                self.pending.clear()
                return
            while self.pending:
                try:
                    n = os.write(self.master, bytes(self.pending[:65536]))
                except BlockingIOError:
                    return
                except OSError:
                    self.pending.clear()
                    return
                del self.pending[:n]
            self.overflowed = False

    def write(self, data: bytes):
        """Never waits: what the tool does not take now is kept (up to PENDING_MAX) and sent when it can. True when input had
        to be dropped for the first time since the tool last caught up."""
        with self.pending_lock:
            if self.closed:   # after the close the number may be another file's: nothing is written
                return False
            room = PENDING_MAX - len(self.pending)
            self.pending += data[:max(room, 0)]
            dropped = len(data) > max(room, 0)
            first = dropped and not self.overflowed
            if dropped:
                self.overflowed = True
        self._flush_quietly()
        return first

    def _flush_quietly(self):
        try:
            self._flush()
        except Exception:
            pass

    def poll(self):
        code = self.proc.poll()
        if code is None:
            return None
        return 128 - code if code < 0 else code

    def signal_group(self, sig):
        try:
            os.killpg(self.pgid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def terminate(self):
        self.signal_group(signal.SIGTERM)

    def kill(self):
        self.signal_group(signal.SIGKILL)

    def close(self):
        with self.pending_lock:   # the same lock as write and _flush: none of them can use the number after this
            if not self.closed:
                self.closed = True
                self.pending.clear()
                try:
                    os.close(self.master)
                except OSError:
                    pass
        try:
            self.proc.wait(timeout=PROC_WAIT_SECONDS)
        except Exception:
            pass


class WindowsProgram:  # not testable on this laptop: ConPTY through pywinpty, the same small interface
    def __init__(self, argv, cwd, env, cols, rows):
        import queue
        from winpty import PtyProcess
        self.proc = PtyProcess.spawn(list(argv), cwd=cwd, env=env, dimensions=(rows, cols))
        self.queue = queue.Queue()
        self.queue_empty = queue.Empty
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            while True:
                self.queue.put(self.proc.read(65536).encode("utf-8"))
        except Exception:
            self.queue.put(b"")

    def set_size(self, cols, rows):
        try:
            self.proc.setwinsize(rows, cols)
        except Exception:
            pass

    def read(self, timeout):
        try:
            return self.queue.get(timeout=timeout)
        except self.queue_empty:
            return None

    def write(self, data: bytes):
        try:
            self.proc.write(data.decode("utf-8", errors="replace"))
        except Exception:
            pass

    def poll(self):
        return None if self.proc.isalive() else (self.proc.exitstatus or 0)

    def terminate(self):
        try:
            self.proc.terminate()
        except Exception:
            pass

    def kill(self):
        try:
            self.proc.terminate(force=True)
        except Exception:
            pass

    def close(self):
        try:
            self.proc.close()
        except Exception:
            pass


def _windows_ok() -> bool:
    try:
        import winpty  # noqa: F401
        return True
    except ImportError:
        return False


# ---- one terminal ----------------------------------------------------------------------------------------------------

class Session:
    def __init__(self, conn, runner, token):
        self.conn = conn
        self.runner = runner
        self.send_lock = threading.Lock()
        self.lock = threading.Lock()
        self.found = None
        self.cwd = None
        self.cols, self.rows = DEFAULT_SIZE
        self.prog = None
        self.pump = None
        self.stopping = False
        self.dead = threading.Event()
        self.last_input = time.monotonic()
        self.first_run_done = False
        self.thread = None

    # sending
    def _raw(self, data: bytes):
        with self.send_lock:
            if self.dead.is_set():
                raise Closed()
            try:
                self.conn.sendall(data)
            except OSError:
                self.dead.set()
                raise Closed()

    def send(self, obj):
        try:
            self._raw(frame(1, json.dumps(obj, ensure_ascii=False).encode("utf-8")))
        except Closed:
            pass

    def close_socket(self, code=1000, drain=False):
        try:
            self._raw(frame(8, struct.pack(">H", code)))
        except Closed:
            pass
        if drain:   # let the sender finish, so the close frame is not lost to a reset
            try:
                self.conn.shutdown(socket.SHUT_WR)
                end = time.monotonic() + 2
                while time.monotonic() < end and select.select([self.conn], [], [], 0.2)[0] and self.conn.recv(65536):
                    pass
            except (OSError, ValueError):
                pass
        self.dead.set()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    # the program
    def stop_program(self, grace=True):
        """Stop the running program's whole group: stop signal, the kill after `KILL_AFTER` (at once when not `grace`)."""
        with self.lock:
            prog = self.prog
        if prog is None:
            return
        self.stopping = True
        if not grace:
            prog.kill()
            return
        prog.terminate()

        def later():
            end = time.monotonic() + KILL_AFTER
            while time.monotonic() < end and self.prog is prog and prog.poll() is None:
                time.sleep(0.05)
            if self.prog is prog:
                prog.kill()
        threading.Thread(target=later, daemon=True).start()

    def end(self, why=None):
        """Leave: say why (when asked), stop the program at once, close the socket."""
        if why:
            self.send({"t": "bye", "why": why})
        self.stop_program(grace=False)
        self.close_socket()

    def run(self, line):
        try:
            words = shlex.split(line)
        except ValueError:
            return self.send({"t": "error", "line": "the line has a quote that is not closed"})  # stand-in words (picks page)
        if self.found.argv and self.found.argv[0] == "make" and words:
            return self.send({"t": "error", "line": "this tool takes no arguments here"})  # stand-in words (picks page)
        argv = list(self.found.argv) + words
        extra = {"TERM": "xterm-256color", "COLUMNS": str(self.cols), "LINES": str(self.rows)}
        if "-c" in self.found.argv and os.path.basename(self.found.argv[0]).startswith("python"):
            extra["PYTHONPATH"] = f"{self.cwd}/src{os.pathsep}{self.cwd}"   # a python -c tool imports the checkout
        env = productlive.clean_env(extra)
        with self.lock:
            if self.prog is not None:
                return
            try:
                kind = WindowsProgram if os.name == "nt" else PosixProgram
                prog = kind(argv, str(self.cwd), env, self.cols, self.rows)
            except Exception:
                return self.send({"t": "error", "line": "the tool could not be started"})  # stand-in words (picks page)
            self.prog = prog
            self.stopping = False
            first = not self.first_run_done
            self.first_run_done = True
            self.pump = threading.Thread(target=self._pump, args=(prog, line if first else None), daemon=True)
        self.pump.start()
        if first:
            mark = getattr(self.runner, "mark_live", None)
            if mark is not None:
                try:
                    mark()
                except Exception:
                    pass   # the picture's bookkeeping never stops the tool

    def _pump(self, prog, capture_line):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        kept = bytearray()
        pending, deadline = "", None

        def flush():
            nonlocal pending, deadline
            if pending:
                self.send({"t": "out", "d": pending})
            pending, deadline = "", None

        def take(data):
            nonlocal pending, deadline
            if capture_line is not None:
                kept.extend(data)
                del kept[:-(demotests.BUFFER - 1)]
            pending += decoder.decode(data)
            if pending and deadline is None:
                deadline = time.monotonic() + BATCH_SECONDS
            if len(pending) >= BATCH_BYTES:
                flush()

        while True:
            wait = 0.1 if deadline is None else max(0.0, deadline - time.monotonic())
            data = prog.read(wait)
            if data is None:
                if deadline is not None and time.monotonic() >= deadline:
                    flush()
                if prog.poll() is not None:
                    break
                continue
            if data == b"":
                break
            take(data)
        for _ in range(64):   # what the program wrote just before it ended
            data = prog.read(0)
            if not data:
                break
            take(data)
        pending += decoder.decode(b"", final=True)
        flush()
        deadline_exit = time.monotonic() + 2
        while prog.poll() is None and time.monotonic() < deadline_exit:
            time.sleep(0.02)
        code = prog.poll()
        prog.kill()   # nothing of the group stays behind
        with self.lock:   # first: typed keys find no program before its master is closed or any other file is opened
            if self.prog is prog:
                self.prog = None
        prog.close()
        if capture_line is not None:
            self._write_capture(capture_line, bytes(kept))
        self.send({"t": "exit", "code": code if code is not None else 0})

    def _write_capture(self, line, raw):
        try:
            copy = getattr(self.runner, "copy_dir", None)
            if copy is None:
                return
            folder = productlive.state_dir(copy)
            folder.mkdir(parents=True, exist_ok=True)
            record = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "line": demotests.clean_output(line.encode("utf-8"))[-CAPTURE_MAX:],
                      "output": demotests.clean_output(raw)[-CAPTURE_MAX:]}
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=".cli-capture-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(record, out)
            os.replace(tmp, folder / CAPTURE_FILE)
        except Exception:
            pass   # the capture is a nicety; never a message that could carry what was typed

    # the messages
    def message(self, msg):
        kind = msg.get("t")
        if kind == "run" and isinstance(msg.get("line"), str):
            self.last_input = time.monotonic()
            if self.prog is None:
                self.run(msg["line"])
        elif kind == "in" and isinstance(msg.get("d"), str):
            self.last_input = time.monotonic()
            prog = self.prog
            if prog is not None and prog.write(msg["d"].encode("utf-8")):
                self.send({"t": "error", "line": "the tool is not reading its input, so more of it was dropped"})  # stand-in words (picks page)
        elif kind == "size":
            cols, rows = msg.get("cols"), msg.get("rows")
            if isinstance(cols, int) and isinstance(rows, int) and 1 <= cols <= 1000 and 1 <= rows <= 1000:
                self.cols, self.rows = cols, rows
                prog = self.prog
                if prog is not None:
                    prog.set_size(cols, rows)
        elif kind == "stop":
            self.stop_program()

    def ready(self):
        """Look at what is found; True when the terminal can run it."""
        try:
            found = self.runner.found(fresh=True)   # Run looks at the project again at once (the runner's own cache is up to 10 s old)
        except Exception:
            found = None
        if found is None or found.kind != "cli":
            self.send({"t": "error", "line": "there is no command-line tool to run here"})  # stand-in words (picks page)
            return False
        if found.missing:
            self.send({"t": "error", "line": found.missing})  # stand-in words (picks page)
            return False
        if os.name == "nt" and not _windows_ok():
            self.send({"t": "error", "line": "the live terminal needs pywinpty on Windows"})  # stand-in words (picks page)
            return False
        try:
            self.cwd = self.runner.checkout()
        except Exception as e:
            self.send({"t": "error", "line": (str(e) or "the tool could not be prepared")})  # stand-in words (picks page)
            return False
        self.found = found
        self.send({"t": "ready", "prompt": f"$ {found.name} "})
        return True

    def serve(self):
        if not self.ready():
            return self.close_socket()
        reader = FrameReader()
        try:
            while not self.dead.is_set():
                if time.monotonic() - self.last_input > productlive.IDLE_SECONDS:
                    return self.end("idle")
                try:
                    ready, _, _ = select.select([self.conn], [], [], 0.1)
                    data = self.conn.recv(65536) if ready else None
                except (OSError, ValueError):
                    return
                if data == b"":
                    return
                if data:
                    reader.feed(data)
                while True:
                    item = reader.next()
                    if item is None:
                        break
                    op, payload = item
                    if op == 8:
                        return self.close_socket(struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 1000)
                    if op == 9:
                        try:
                            self._raw(frame(10, payload))
                        except Closed:
                            return
                    elif op == 10:
                        pass
                    elif op == 2:
                        return self.close_socket(1003)
                    else:
                        try:
                            msg = json.loads(payload.decode("utf-8"))
                        except (UnicodeDecodeError, ValueError):
                            return self.close_socket(1007)
                        if isinstance(msg, dict):
                            self.message(msg)
        except Protocol as e:
            self.close_socket(e.code, drain=True)

    def finish(self):
        self.end()
        pump = self.pump
        if pump is not None and pump is not threading.current_thread():
            pump.join(timeout=PUMP_JOIN_SECONDS)
        try:   # the one place the socket is closed
            self.conn.close()
        except OSError:
            pass


def handle(handler, runner, token) -> None:
    """The upgrade (the checks all come first), then the terminal runs in a daemon thread on the connection's detached
    socket and this returns at once: the page server's own close of its request socket cannot end the session, and the server
    keeps serving. A refused upgrade answers on the handler's connection as before."""
    conn = _upgrade(handler, token)
    if conn is None:
        return
    sock = socket.socket(fileno=conn.detach())
    sock.settimeout(SEND_TIMEOUT)   # a page that stops reading cannot hold a send, or the one that ends it, for ever
    session = Session(sock, runner, token)
    key = id(runner)
    with _current_lock:
        old = _current.get(key)
        _current[key] = session
    # the old one ends on the new terminal's own thread, outside the lock, never on the page server's request thread; the
    # list lets that thread drop its hold on the old session once it has ended
    session.thread = threading.Thread(target=_run, args=(session, key, [old]), daemon=True, name="product live terminal")
    session.thread.start()


def _run(session, key, olds) -> None:
    old = olds.pop()
    if old is not None:
        old.end("replaced")
        if old.pump is not None:
            old.pump.join(timeout=PUMP_JOIN_SECONDS)
        old = None
    try:
        session.serve()
    finally:
        session.finish()
        with _current_lock:
            if _current.get(key) is session:
                del _current[key]


def stop_all(runner=None) -> None:
    """A page server is closing: its session ends, and its program's whole group with it. `runner` is that page server's
    runner (the one it passes to `handle`); with none, every session of this process ends."""
    with _current_lock:
        sessions = list(_current.values()) if runner is None else [s for k, s in _current.items() if k == id(runner)]
    for session in sessions:
        session.end()
    for session in sessions:
        for t in (session.thread, session.pump):
            if t is not None and t is not threading.current_thread():
                t.join(timeout=PUMP_JOIN_SECONDS)
