"""The live terminal's server side (src/gatekeeper/liveterm.py, docs/product-live.md, section "The terminal"): the WebSocket upgrade and its
refusals, the frames, running the team's tool in a pseudo-terminal (typed words, never a shell), input, window size, stop,
idle, the socket closing, a tool that never reads its input, the page server closing, the environment, the opening capture and the
one-terminal-at-a-time rule. A small socket server
with a minimal handler stands in for the page server; the runner is a fake with `found()`, `checkout()` and `copy_dir`."""

import base64
import http.server
import json
import os
import socket
import struct
import sys
import textwrap
import threading
import time

import pytest

from gatekeeper import liveterm, productlive

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the pseudo-terminal tests need a POSIX system")

TOOL = textwrap.dedent('''
    import json, os, signal, subprocess, sys, time
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "args":
        print("\\x1b[31mred\\x1b[0m")
        print("ARGS=" + "|".join(sys.argv[2:]), flush=True)
    elif mode == "echo":
        print("type:", flush=True)
        print("got:" + input(), flush=True)
    elif mode == "size":
        print("SIZE=%d,%d" % tuple(os.get_terminal_size()), flush=True)
        print("ENVSIZE=%s,%s" % (os.environ.get("COLUMNS"), os.environ.get("LINES")), flush=True)
    elif mode == "winch":
        signal.signal(signal.SIGWINCH, lambda *a: print("WINCH=%d,%d" % tuple(os.get_terminal_size()), flush=True))
        print("waiting", flush=True)
        time.sleep(60)
    elif mode == "sleep":
        print("started pid=%d" % os.getpid(), flush=True)
        time.sleep(60)
    elif mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print("started", flush=True)
        time.sleep(60)
    elif mode == "spawn":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        print("started pid=%d child=%d" % (os.getpid(), child.pid), flush=True)
        time.sleep(60)
    elif mode == "env":
        print("ENV=" + json.dumps(sorted(os.environ)), flush=True)
    elif mode == "secret":
        print("key sk-ant-api03-abcdef1234567890", flush=True)
    elif mode == "big":
        sys.stdout.write("x" * 100000 + "END\\n")
        sys.stdout.flush()
''')


class Runner:
    def __init__(self, tmp_path, found="ok"):
        self.copy_dir = tmp_path / "copy"
        self.work = tmp_path / "checkout"
        self.work.mkdir()
        (self.work / "tool.py").write_text(TOOL)
        self.value = found
        self.fresh = []

    def found(self, fresh=False):
        self.fresh.append(fresh)
        if self.value == "ok":
            return productlive.Found(kind="cli", how="tool", argv=(sys.executable, "tool.py"), static_dir="", build=(),
                                     subdir="", source="test", name="clip", native_bridge=False, missing="")
        return self.value

    def checkout(self):
        return self.work


class Page:
    """A tiny server whose one handler calls `liveterm.handle` the way the page server does."""

    def __init__(self, runner, token="tok-123"):
        outer = self
        self.runner, self.token = runner, token

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                try:
                    liveterm.handle(self, outer.runner, outer.token)
                finally:
                    self.close_connection = True

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def rfc_accept(key):
    # RFC 6455 section 1.3: SHA-1 of the key and the fixed GUID, base64; the GUID is written out here, not taken from liveterm
    import hashlib
    return base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode()


def test_accept_value_is_the_one_in_rfc_6455():
    assert rfc_accept("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
    assert liveterm.GUID == "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
    import hashlib
    got = base64.b64encode(hashlib.sha1(("dGhlIHNhbXBsZSBub25jZQ==" + liveterm.GUID).encode("ascii")).digest()).decode()
    assert got == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


class Client:
    def __init__(self, page, protocols=None, origin="default", host="default", token=None):
        self.sock = socket.create_connection(("127.0.0.1", page.port), timeout=10)
        token = page.token if token is None else token
        protocols = protocols if protocols is not None else ["an-live", f"an-token.{token}"]
        origin = f"http://localhost:{page.port}" if origin == "default" else origin
        host = f"localhost:{page.port}" if host == "default" else host
        key = base64.b64encode(os.urandom(16)).decode()
        lines = ["GET /api/product/live/term HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade",
                 "Sec-WebSocket-Key: " + key, "Sec-WebSocket-Version: 13"]
        if origin:
            lines.append(f"Origin: {origin}")
        if protocols:
            lines.append("Sec-WebSocket-Protocol: " + ", ".join(protocols))
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            self.buf += chunk
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        self.head = head.decode()
        self.upgraded = self.head.startswith("HTTP/1.1 101")
        if self.upgraded:   # a browser refuses a wrong accept value, so every upgrade here checks it the way a browser does
            got = [ln.split(":", 1)[1].strip() for ln in self.head.split("\r\n") if ln.lower().startswith("sec-websocket-accept:")]
            assert got == [rfc_accept(key)], f"Sec-WebSocket-Accept {got} is not {rfc_accept(key)}"
        self.msgs = []

    def send_frame(self, opcode, payload, fin=True):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([(0x80 if fin else 0) | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        try:
            self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        except OSError:
            pass   # the server may close on the header of a refused frame

    def send(self, obj):
        self.send_frame(1, json.dumps(obj).encode())

    def frame(self, timeout=10):
        self.sock.settimeout(timeout)
        while True:
            if len(self.buf) >= 2:
                n, pos = self.buf[1] & 0x7F, 2
                if n == 126 and len(self.buf) >= 4:
                    n, pos = struct.unpack(">H", self.buf[2:4])[0], 4
                elif n == 127 and len(self.buf) >= 10:
                    n, pos = struct.unpack(">Q", self.buf[2:10])[0], 10
                elif n >= 126:
                    pos = None
                if pos is not None and len(self.buf) >= pos + n:
                    op, payload = self.buf[0] & 0x0F, self.buf[pos:pos + n]
                    self.buf = self.buf[pos + n:]
                    return op, bytes(payload)
            try:
                chunk = self.sock.recv(65536)
            except (socket.timeout, ConnectionError):
                return None
            if not chunk:
                return None
            self.buf += chunk

    def until(self, pred, timeout=10):
        """Read messages until `pred(all messages so far)`; returns them (fails the test on time out or close)."""
        end = time.monotonic() + timeout
        while not pred(self.msgs):
            got = self.frame(max(0.05, end - time.monotonic()))
            if got is None:
                pytest.fail(f"socket closed or timed out; messages: {self.msgs}")
            op, payload = got
            if op == 1:
                self.msgs.append(json.loads(payload))
            elif op == 8:
                pytest.fail(f"closed by server ({payload[:2].hex()}); messages: {self.msgs}")
        return self.msgs

    def has(self, t):
        return lambda msgs: any(m["t"] == t for m in msgs)

    def text(self):
        return "".join(m["d"] for m in self.msgs if m["t"] == "out").replace("\r\n", "\n")

    def run(self, line, timeout=10):
        start = len(self.msgs)
        self.send({"t": "run", "line": line})
        self.until(lambda m: any(x["t"] in ("exit", "error") for x in m[start:]), timeout)
        return self.msgs[start:]

    def closed(self, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got = self.frame(max(0.05, end - time.monotonic()))
            if got is None:
                return True
            if got[0] == 1:
                self.msgs.append(json.loads(got[1]))
        return False

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def wait_gone(*pids, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(liveterm, "KILL_AFTER", 0.5)
    runner = Runner(tmp_path)
    page = Page(runner)
    clients = []

    def connect(**kw):
        c = Client(page, **kw)
        clients.append(c)
        return c

    def ready(**kw):
        c = connect(**kw)
        assert c.upgraded, c.head
        c.until(c.has("ready"))
        return c

    page.connect, page.ready, page.runner = connect, ready, runner
    yield page
    for c in clients:
        c.close()
    page.close()


# ---- the upgrade ----------------------------------------------------------------------------------------------------

def test_upgrade_answers_101_with_the_one_subprotocol(world):
    c = world.connect()
    assert c.upgraded
    assert "Sec-WebSocket-Protocol: an-live" in c.head
    assert "an-token" not in c.head
    c.until(c.has("ready"))
    assert c.msgs[0] == {"t": "ready", "prompt": "$ clip "}


@pytest.mark.parametrize("what", ["no_token", "wrong_token", "no_protocol", "extra_protocol", "only_token", "wrong_origin",
                                  "no_origin", "origin_127", "wrong_host", "wrong_host_port", "no_host_port"])
def test_upgrade_refusals_are_a_plain_403(world, what):
    p = world.port
    kw = {
        "no_token": dict(protocols=["an-live"]),
        "wrong_token": dict(protocols=["an-live", "an-token.nope"]),
        "no_protocol": dict(protocols=[], origin="default"),
        "extra_protocol": dict(protocols=["an-live", "an-token.tok-123", "other"]),
        "only_token": dict(protocols=["an-token.tok-123"]),
        "wrong_origin": dict(origin="http://evil.example"),
        "no_origin": dict(origin=""),
        "origin_127": dict(origin=f"http://127.0.0.1:{p}"),
        "wrong_host": dict(host=f"evil.example:{p}"),
        "wrong_host_port": dict(host=f"localhost:{p + 1}"),
        "no_host_port": dict(host="localhost"),
    }[what]
    c = world.connect(**kw)
    assert c.head.startswith("HTTP/1.1 403"), c.head
    assert not c.upgraded and "Sec-WebSocket-Accept" not in c.head


def test_nothing_of_the_token_or_typing_is_printed(world, capsys):
    c = world.ready()
    c.run("args hidden-typed-word")
    world.connect(protocols=["an-live", "an-token.wrong-secret"])
    out = capsys.readouterr()
    for text in (out.out, out.err):
        assert "tok-123" not in text and "wrong-secret" not in text and "hidden-typed-word" not in text


# ---- ready ----------------------------------------------------------------------------------------------------------

def test_nothing_found_or_not_a_tool_is_one_error_line_then_close(world):
    world.runner.value = None
    c = world.connect()
    c.until(c.has("error"))
    assert c.closed()
    world.runner.value = productlive.Found(kind="website", how="static", argv=(), static_dir="d", build=(), subdir="",
                                           source="s", name="n", native_bridge=False, missing="")
    c = world.connect()
    c.until(c.has("error"))
    assert c.closed()


def test_the_ready_step_asks_for_a_fresh_find(world):
    world.ready()
    assert world.runner.fresh and all(world.runner.fresh)


def test_missing_is_the_error_line(world):
    world.runner.value = productlive.Found(kind="cli", how="tool", argv=("x",), static_dir="", build=(), subdir="",
                                           source="s", name="n", native_bridge=False,
                                           missing="Node isn't installed on this laptop")
    c = world.connect()
    c.until(c.has("error"))
    assert c.msgs[-1] == {"t": "error", "line": "Node isn't installed on this laptop"}
    assert c.closed()


def test_a_checkout_error_is_one_error_line(world):
    def boom():
        raise productlive.LiveError("the project has no main branch")
    world.runner.checkout = boom
    c = world.connect()
    c.until(c.has("error"))
    assert c.msgs[-1]["line"] == "the project has no main branch"
    assert c.closed()


# ---- running --------------------------------------------------------------------------------------------------------

def test_run_prints_colour_and_arguments_and_exits(world):
    c = world.ready()
    got = c.run("args one two")
    assert got[-1] == {"t": "exit", "code": 0}
    assert "\x1b[31mred\x1b[0m" in c.text()
    assert "ARGS=one|two" in c.text()


def test_typed_words_are_arguments_never_a_shell(world):
    c = world.ready()
    c.run('args "a|b;c" ; && > out.txt')
    assert "ARGS=a|b;c|;|&&|>|out.txt" in c.text()
    assert not (world.runner.work / "out.txt").exists()
    c.run("args $(touch made.txt) `touch made2.txt` *")
    assert "ARGS=$(touch|made.txt)|`touch|made2.txt`|*" in c.text()
    assert not (world.runner.work / "made.txt").exists() and not (world.runner.work / "made2.txt").exists()


def test_an_unbalanced_quote_runs_nothing(world):
    c = world.ready()
    got = c.run('args "abc')
    assert got[0]["t"] == "error"
    assert "ARGS" not in c.text()
    assert c.run("args fine")[-1] == {"t": "exit", "code": 0}


def test_make_takes_no_arguments(world):
    world.runner.found = lambda fresh=False: productlive.Found(kind="cli", how="tool", argv=("make", "run"), static_dir="", build=(),
                                                  subdir="", source="s", name="run", native_bridge=False, missing="")
    c = world.ready()
    got = c.run("something")
    assert got == [{"t": "error", "line": "this tool takes no arguments here"}]


def test_a_missing_program_is_an_error_line(world):
    world.runner.found = lambda fresh=False: productlive.Found(kind="cli", how="tool", argv=("no-such-program-xyz",), static_dir="",
                                                  build=(), subdir="", source="s", name="n", native_bridge=False, missing="")
    c = world.ready()
    assert c.run("")[0]["t"] == "error"


def test_interactive_input(world):
    c = world.ready()
    c.send({"t": "run", "line": "echo"})
    c.until(lambda m: "type:" in c.text())
    c.send({"t": "in", "d": "hello there\n"})
    c.until(c.has("exit"))
    assert "got:hello there" in c.text()


def test_ctrl_c_typed_as_a_key_interrupts_the_program(world):
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    c.send({"t": "in", "d": "\x03"})
    c.until(c.has("exit"))
    assert c.msgs[-1]["code"] != 0


def test_input_with_nothing_running_is_ignored(world):
    c = world.ready()
    c.send({"t": "in", "d": "ls\n"})
    assert c.run("args x")[-1] == {"t": "exit", "code": 0}


def test_window_size_reaches_the_program_and_changes(world):
    c = world.ready()
    c.send({"t": "size", "cols": 100, "rows": 30})
    c.run("size")
    assert "SIZE=100,30" in c.text() and "ENVSIZE=100,30" in c.text()
    c.send({"t": "run", "line": "winch"})
    c.until(lambda m: "waiting" in c.text())
    c.send({"t": "size", "cols": 60, "rows": 20})
    c.until(lambda m: "WINCH=60,20" in c.text())
    c.send({"t": "stop"})
    c.until(c.has("exit"))


def test_a_default_size_when_none_was_sent(world):
    c = world.ready()
    c.run("size")
    assert "SIZE=80,24" in c.text()


def test_large_output_arrives_whole_in_batches(world):
    c = world.ready()
    c.run("big")
    assert c.text().replace("\n", "").endswith("END") and c.text().count("x") == 100000
    assert sum(1 for m in c.msgs if m["t"] == "out") >= 2


def test_stop_ends_the_program_and_the_prompt_runs_again(world):
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    c.send({"t": "stop"})
    c.until(c.has("exit"))
    assert c.msgs[-1]["code"] == 143
    assert c.run("args again")[-1] == {"t": "exit", "code": 0}


def test_stop_kills_what_ignores_the_stop_signal(world):
    c = world.ready()
    c.send({"t": "run", "line": "stubborn"})
    c.until(lambda m: "started" in c.text())
    c.send({"t": "stop"})
    c.until(c.has("exit"))
    assert c.msgs[-1]["code"] == 137


def test_socket_close_leaves_nothing_running(world):
    c = world.ready()
    c.send({"t": "run", "line": "spawn"})
    c.until(lambda m: "child=" in c.text())
    text = c.text()
    pid = int(text.split("pid=")[1].split()[0])
    child = int(text.split("child=")[1].split()[0])
    assert alive(pid) and alive(child)
    c.close()
    assert wait_gone(pid, child)


def test_a_close_frame_stops_the_group_too(world):
    c = world.ready()
    c.send({"t": "run", "line": "spawn"})
    c.until(lambda m: "child=" in c.text())
    text = c.text()
    pid = int(text.split("pid=")[1].split()[0])
    child = int(text.split("child=")[1].split()[0])
    c.send_frame(8, struct.pack(">H", 1000))
    assert wait_gone(pid, child)


def test_the_program_exiting_leaves_no_child_behind(world):
    c = world.ready()
    c.send({"t": "run", "line": "spawn"})
    c.until(lambda m: "child=" in c.text())
    child = int(c.text().split("child=")[1].split()[0])
    c.send({"t": "stop"})
    c.until(c.has("exit"))
    assert wait_gone(child)


def test_idle_ends_the_program_and_the_socket(world, monkeypatch):
    monkeypatch.setattr(productlive, "IDLE_SECONDS", 0.7)
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    pid = int(c.text().split("pid=")[1].split()[0])
    c.until(lambda m: {"t": "bye", "why": "idle"} in m)
    assert c.closed()
    assert wait_gone(pid)


def test_input_keeps_it_from_idling(world, monkeypatch):
    monkeypatch.setattr(productlive, "IDLE_SECONDS", 1.0)
    c = world.ready()
    for _ in range(4):
        time.sleep(0.4)
        c.send({"t": "in", "d": "x"})
    assert {"t": "bye", "why": "idle"} not in c.msgs
    c.until(lambda m: {"t": "bye", "why": "idle"} in m, timeout=5)


def test_the_environment_holds_no_keys(world, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-should-not-pass")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_shouldnotpass")
    c = world.ready()
    c.run("env")
    line = next(l for l in c.text().split("\n") if l.startswith("ENV="))
    names = json.loads(line[4:])
    assert "ANTHROPIC_API_KEY" not in names and "GITHUB_TOKEN" not in names
    assert "TERM" in names and "COLUMNS" in names


# ---- the capture ----------------------------------------------------------------------------------------------------

def test_the_first_run_is_captured_and_cleaned(world):
    c = world.ready()
    c.run("secret")
    path = productlive.state_dir(world.runner.copy_dir) / "cli-capture.json"
    data = json.loads(path.read_text())
    assert set(data) == {"at", "line", "output"} and data["line"] == "secret"
    assert "sk-ant" not in data["output"] and "[hidden]" in data["output"]
    assert "\x1b" not in data["output"] and data["at"].endswith("Z")
    c.run("args second")
    assert json.loads(path.read_text())["line"] == "secret"          # only the first run of a session
    c2 = world.ready()
    c2.run("args next session")
    assert json.loads(path.read_text())["line"] == "args next session"   # the next session replaces it


def test_a_secret_typed_in_the_line_is_hidden_in_the_capture(world):
    c = world.ready()
    c.run("args sk-ant-api03-typedsecret99")
    data = json.loads((productlive.state_dir(world.runner.copy_dir) / "cli-capture.json").read_text())
    assert "typedsecret99" not in json.dumps(data)


def test_a_stopped_first_run_is_captured(world):
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    c.send({"t": "stop"})
    c.until(c.has("exit"))
    data = json.loads((productlive.state_dir(world.runner.copy_dir) / "cli-capture.json").read_text())
    assert data["line"] == "sleep" and "started" in data["output"]


def test_the_capture_keeps_the_last_two_thousand_characters(world):
    c = world.ready()
    c.run("big")
    data = json.loads((productlive.state_dir(world.runner.copy_dir) / "cli-capture.json").read_text())
    assert len(data["output"]) <= 2000


# ---- one terminal at a time and the frames ---------------------------------------------------------------------------

def test_a_second_connection_replaces_the_first(world):
    a = world.ready()
    a.send({"t": "run", "line": "sleep"})
    a.until(lambda m: "started" in a.text())
    pid = int(a.text().split("pid=")[1].split()[0])
    b = world.ready()
    a.until(lambda m: {"t": "bye", "why": "replaced"} in m)
    assert a.closed()
    assert wait_gone(pid)
    assert b.run("args mine")[-1] == {"t": "exit", "code": 0}


def test_ping_gets_a_pong(world):
    c = world.ready()
    c.send_frame(9, b"hi")
    assert c.frame() == (10, b"hi")


def test_fragmented_messages_are_joined(world):
    c = world.ready()
    data = json.dumps({"t": "run", "line": "args joined"}).encode()
    c.send_frame(1, data[:7], fin=False)
    c.send_frame(9, b"mid")
    c.send_frame(0, data[7:15], fin=False)
    c.send_frame(0, data[15:], fin=True)
    c.until(c.has("exit"))
    assert "ARGS=joined" in c.text()


def test_a_frame_over_a_megabyte_is_refused_with_1009(world):
    c = world.ready()
    c.send_frame(1, b"x" * (1024 * 1024 + 1))
    got = c.frame()
    while got and got[0] != 8:
        got = c.frame()
    assert got and struct.unpack(">H", got[1][:2])[0] == 1009


def test_an_unmasked_client_frame_is_refused(world):
    c = world.ready()
    c.sock.sendall(bytes([0x81, 2]) + b"{}")
    got = c.frame()
    while got and got[0] != 8:
        got = c.frame()
    assert got and struct.unpack(">H", got[1][:2])[0] == 1002


def test_a_close_frame_is_answered(world):
    c = world.ready()
    c.send_frame(8, struct.pack(">H", 1000))
    got = c.frame()
    assert got and got[0] == 8


def test_the_first_run_marks_the_product_live_once(world):
    marks = []
    world.runner.mark_live = lambda: marks.append(1)
    c = world.ready()
    assert c.run("args a")[-1] == {"t": "exit", "code": 0}
    assert marks == [1]
    c.run("args b")
    assert marks == [1]


def test_a_runner_without_mark_live_still_runs(world):
    assert not hasattr(world.runner, "mark_live")
    assert world.ready().run("args a")[-1] == {"t": "exit", "code": 0}


def test_a_tool_that_never_reads_and_a_big_paste_still_stops(world):
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    pid = int(c.text().split("pid=")[1].split()[0])
    for _ in range(4):
        c.send({"t": "in", "d": "a" * (512 * 1024)})
    c.send({"t": "stop"})
    c.until(lambda m: any(x["t"] == "exit" for x in m), timeout=10)
    assert wait_gone(pid)


def test_input_a_tool_does_not_take_is_kept_to_a_limit_and_reported_once():
    import fcntl
    r, w = os.pipe()   # a master nobody reads: it takes 64 KB and then would block
    fcntl.fcntl(w, fcntl.F_SETFL, fcntl.fcntl(w, fcntl.F_GETFL) | os.O_NONBLOCK)
    prog = object.__new__(liveterm.PosixProgram)
    prog.master, prog.pending, prog.pending_lock, prog.overflowed, prog.closed = w, bytearray(), threading.Lock(), False, False
    try:
        start = time.monotonic()
        firsts = [prog.write(b"a" * (512 * 1024)) for _ in range(4)]
        assert time.monotonic() - start < 2
        assert firsts == [False, False, True, False]   # one report, at the first drop
        assert len(prog.pending) <= liveterm.PENDING_MAX
        def drain():   # the tool catches up: what was kept flows
            for _ in range(40):
                os.read(r, 1 << 20)
                prog._flush()
                if not prog.pending:
                    return
        drain()
        assert not prog.pending and prog.overflowed is False   # the report is armed again
        assert prog.write(b"b" * (2 * 1024 * 1024)) is True   # a later overflow is reported again
        assert prog.write(b"c") is False   # the same overflow is not
        drain()
        assert prog.write(b"d" * (2 * 1024 * 1024)) is True
    finally:
        os.close(r)
        os.close(w)


def test_a_tool_that_never_reads_still_ends_on_close(world):
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    pid = int(c.text().split("pid=")[1].split()[0])
    for _ in range(4):
        c.send({"t": "in", "d": "a" * (512 * 1024)})
    c.close()
    assert wait_gone(pid)


def test_a_tool_that_never_reads_still_ends_on_idle(world, monkeypatch):
    monkeypatch.setattr(productlive, "IDLE_SECONDS", 1.0)
    c = world.ready()
    c.send({"t": "run", "line": "sleep"})
    c.until(lambda m: "started" in c.text())
    pid = int(c.text().split("pid=")[1].split()[0])
    for _ in range(4):
        c.send({"t": "in", "d": "a" * (512 * 1024)})
    c.until(lambda m: {"t": "bye", "why": "idle"} in m, timeout=10)
    assert wait_gone(pid)
    assert c.closed()


def test_a_write_after_the_close_goes_nowhere(tmp_path):
    import tempfile
    prog = liveterm.PosixProgram([sys.executable, "-c", "import time; time.sleep(30)"], str(tmp_path), dict(os.environ), 80, 24)
    master = prog.master
    prog.kill()
    prog.close()
    prog.set_size(10, 10)
    # a file that now gets the same number must stay empty
    fd, name = tempfile.mkstemp(dir=tmp_path)
    try:
        if fd != master:   # make the number ours so a stray write would land in this file
            os.dup2(fd, master)
        assert prog.write(b"typed keys") is False
        prog._flush()
        os.lseek(master, 0, os.SEEK_SET)
        assert os.read(master, 100) == b""
        assert os.path.getsize(name) == 0
    finally:
        os.close(fd)
        if fd != master:
            os.close(master)


def test_the_socket_is_closed_by_the_session_and_a_replaced_session_is_freed(world):
    import gc
    import warnings
    import weakref
    a = world.ready()
    a.send({"t": "run", "line": "args x"})
    a.until(lambda m: any(x["t"] == "exit" for x in m))
    with liveterm._current_lock:
        first = next(iter(liveterm._current.values()))
    ref, conn = weakref.ref(first), first.conn
    del first
    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        b = world.ready()   # replaces the first
        a.until(lambda m: {"t": "bye", "why": "replaced"} in m)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and conn.fileno() != -1:
            time.sleep(0.05)
        assert conn.fileno() == -1   # closed by the session itself
        conn = None
        while time.monotonic() < deadline and (gc.collect() or ref() is not None):
            time.sleep(0.05)
        assert ref() is None
    assert b.run("args mine")[-1] == {"t": "exit", "code": 0}


def test_replacing_a_terminal_does_not_wait_on_the_old_one(world):
    a = world.ready()
    a.send({"t": "run", "line": "sleep"})
    a.until(lambda m: "started" in a.text())
    with liveterm._current_lock:
        old = next(iter(liveterm._current.values()))
    old.send_lock.acquire()   # the old page has stopped reading: a send to it would wait
    try:
        start = time.monotonic()
        b = world.connect()   # the page server's thread comes back at once
        assert b.upgraded
        assert time.monotonic() - start < 3
    finally:
        old.send_lock.release()
    b.until(b.has("ready"))


def test_stop_all_ends_every_session_and_its_group(world):
    c = world.ready()
    c.send({"t": "run", "line": "spawn"})
    c.until(lambda m: "child=" in c.text())
    text = c.text()
    pid = int(text.split("pid=")[1].split()[0])
    child = int(text.split("child=")[1].split()[0])
    liveterm.stop_all()
    assert wait_gone(pid, child)
    assert c.closed()
    assert liveterm._current == {}


def test_stop_all_with_a_runner_ends_only_that_ones_sessions(world, tmp_path):
    (tmp_path / "other").mkdir()
    other = Page(Runner(tmp_path / "other"))
    theirs = Client(other)
    try:
        mine = world.ready()
        theirs.until(theirs.has("ready"))
        liveterm.stop_all(world.runner)
        assert mine.closed()
        with liveterm._current_lock:
            assert list(liveterm._current) == [id(other.runner)]   # the other page's terminal is still there
            assert not next(iter(liveterm._current.values())).dead.is_set()
        liveterm.stop_all()
        assert theirs.closed()
    finally:
        theirs.close()
        other.close()
