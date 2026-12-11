"""`start` and `join` run for real without a pseudo-terminal, so they run on Windows too (docs/windows.md).

The pty tests (test_start.py, test_join.py, ...) type the owner key's passphrase on a pseudo-terminal, which Windows
does not have. Here the same programs run as ordinary child processes with their input and output on pipes. The child
is `gatekeeper.start` or `gatekeeper.join` started by a few driver lines that (1) make `isatty()` say yes on the two
streams, so the programs take the same "a person is here" path, and (2) read the passphrase from one line of that
input instead of from the terminal (`getpass`). Nothing in the product code is changed for this: the prompts, the
questions, the key, the slips, the page server and `up` are the real ones. The tests run on every system, so Linux
(Modal) shows the driver is right and Windows shows the programs work there.

  * start: a fresh git project, the owner key made and encrypted, the passkey admitted on the page, the slips signed,
    the page server and `up` running, the hooks installed, then `--stop`.
  * join: the owner's machine invites, a second copy joins with the code, the owner admits it, and a record written
    on each side arrives on the other."""

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gatekeeper import client, copy as copy_mod, hooks, keys, passkeys, start
from gatekeeper.copy import Copy
from test_join import (NEW_COPY, OWNER_COPY, PASSPHRASE as JOIN_PASSPHRASE, TEST_FOLDERS as JOIN_FOLDERS,  # noqa: F401
                       World as JoinWorld, add_agent, answer_question, home_is_a_temporary_folder, received_from,  # noqa: F401
                       wait_for)
from test_start import PASSPHRASE as START_PASSPHRASE, PERSON, TEST_FOLDERS as START_FOLDERS, World as StartWorld, first_run  # noqa: F401

REPO = Path(__file__).resolve().parent.parent

# What starts the program: the passphrase prompt reads a line of input, and both streams say they are a terminal.
DRIVER = r'''
import importlib, sys

class Terminal:
    """The real stream, except that it says it is a terminal (and flushes at every write)."""
    def __init__(self, stream):
        self._stream = stream
    def isatty(self):
        return True
    def write(self, text):
        n = self._stream.write(text)
        self._stream.flush()
        return n
    def __getattr__(self, name):
        return getattr(self._stream, name)

sys.stdin = Terminal(sys.stdin)
sys.stdout = Terminal(sys.stdout)

def ask_passphrase(prompt):
    from gatekeeper.cli import CliError
    sys.stdout.write(prompt)
    line = sys.stdin.readline()
    if not line:
        raise CliError("no passphrase was typed")
    return line.rstrip("\r\n")

module = importlib.import_module(sys.argv[1])
for name in ("cli", "start", "join"):
    try:
        target = importlib.import_module("gatekeeper." + name)
    except ImportError:
        continue
    if hasattr(target, "_ask_passphrase"):
        target._ask_passphrase = ask_passphrase
sys.exit(module.main(sys.argv[2:]))
'''


class DriverRun:
    """One `start` or `join` run on pipes: `expect` waits for text in what it printed, `send` types a line. The
    same calls as the pty tests' Run, so the same steps can be copied."""

    def __init__(self, module, argv, cwd, home_dir, env_extra=None):
        env = {**os.environ, "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1", "PYTHONPATH": str(REPO / "src"),
               "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
               "HOME": str(home_dir), "USERPROFILE": str(home_dir), **(env_extra or {})}
        self.proc = subprocess.Popen([sys.executable, "-c", DRIVER, module, *argv], cwd=cwd, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.seen = ""
        self.mark = 0
        self.code = None
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        for chunk in iter(lambda: self.proc.stdout.read1(65536), b""):
            with self._lock:
                self.seen += chunk.decode("utf-8", "replace").replace("\r", "")

    def flat(self):
        return " ".join(self.seen.split())

    def expect(self, text, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                at = self.seen.find(text, self.mark)
                if at >= 0:
                    self.mark = at + len(text)
                    return
                gone = self.proc.poll() is not None and not self._reader.is_alive()
            if gone:
                break
            time.sleep(0.05)
        with self._lock:
            raise AssertionError(f"waited for {text!r}; saw:\n{self.seen[self.mark:]}")

    def send(self, line):
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()

    def finish(self, timeout=120):
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise AssertionError(f"the command did not end; saw:\n{self.seen[self.mark:]}") from None
        self._reader.join(timeout=30)
        self.code = self.proc.returncode
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        return self.code, self.seen

    def abandon(self):
        if self.proc.poll() is None:
            with contextlib.suppress(OSError):
                self.proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=30)
        with contextlib.suppress(OSError):
            self.proc.stdin.close()


class DriverStartWorld(StartWorld):
    def run(self, extra=(), args=None, cwd=None, env_extra=None):
        r = DriverRun("gatekeeper.start", (args if args is not None else self.args) + list(extra),
                      cwd or self.project, self.fake_home, env_extra)
        self.runs.append(r)
        return r


class DriverJoinWorld(JoinWorld):
    def run(self, argv, cwd):
        module = "gatekeeper.join"
        r = DriverRun(module, argv, cwd, self.fake_home)
        self.runs.append(r)
        return r


@pytest.fixture
def start_world():
    w = DriverStartWorld()
    try:
        yield w
    finally:
        w.cleanup()


@pytest.fixture
def join_world():
    w = DriverJoinWorld()
    try:
        yield w
    finally:
        w.cleanup()


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    # no `ps` on Windows: the worlds stop the processes they started by their recorded process ids
    left = []
    for folder in START_FOLDERS + JOIN_FOLDERS:
        for kind in ("pageserver.json", "state.json"):
            for path in Path(folder).rglob(kind):
                with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                    data = json.loads(path.read_text())
                    if data.get("up") is True and not start.pid_gone(int(data["pid"])):
                        left.append((int(data["pid"]), str(path)))
    for pid, _path in left:
        with contextlib.suppress(OSError):
            os.kill(pid, 9 if os.name != "nt" else 15)
    assert not left, f"processes of this run's test folders were left running: {left}"


def test_start_makes_the_copy_and_runs_the_page_and_up_and_stop_ends_them(start_world):
    world = start_world
    passkey = passkeys.SoftwarePasskey()
    out = first_run(world, passkey)   # the owner key's passphrase twice, the passkey on the page, "yes", the slips' passphrase
    assert START_PASSPHRASE not in out

    state = json.loads((world.home / "start.json").read_text())
    assert state["project"] == str(world.project) and state["person"] == PERSON and state["port"] == world.port
    assert keys.is_encrypted(world.key) and START_PASSPHRASE not in json.dumps(state)
    copy = Copy.open(world.copy_dir)
    book, errors = copy_mod.load_slipbook(copy)
    assert errors == []
    person_slip, helper_slip = book.current(PERSON), book.current("jonathan-laptop-helper")
    assert person_slip.is_person and person_slip.passkey == passkeys.b64u_encode(passkey.public_key_spki_der)
    assert helper_slip is not None and not helper_slip.is_person

    pids = world.pids()   # the page server and `up` are running, and both answer
    assert set(pids) == {"page", "up"}
    assert client.call(world.copy_dir, {"op": "ping"}, timeout=30) == {"ok": True, "pong": True, "copy": "jonathan-laptop"}
    assert world.get("/api/changes")[0] == 200
    settings = (world.project / hooks.SHARED_SETTINGS).read_text()   # the hooks: written in the project, nothing of this machine in them
    assert json.dumps(hooks.SHARED_CLAUDE_COMMAND)[1:-1] in settings and str(world.copy_dir) not in settings
    assert (world.project / hooks.LAUNCHER_PATH).is_file()
    kit = hooks.read_kit(world.project)
    assert kit["RELATE_COPY"] == str(world.copy_dir.resolve()) and kit["RELATE_PERSON"] == PERSON

    code, out = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=120)
    assert code == 0, out
    wait_for(lambda: all(start.pid_gone(p) for p in pids.values()), "the page server and up to end", timeout=60)


def test_a_second_copy_joins_with_the_invite_code_and_records_travel_both_ways(join_world):
    world = join_world
    world.make_owner(with_up=True)
    inv = world.invite()
    code = world.code_of(inv)
    assert JOIN_PASSPHRASE not in inv.seen

    jn = world.join(code)   # the joining machine: its own copy and helper key; it says its key id and waits
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Waiting for the owner to admit")
    request = json.loads(world.request_path(world.jh).read_text())
    assert request["copy"] == NEW_COPY and request["helper"] == NEW_COPY + "-helper"
    assert not list(world.jh.root.rglob("owner.key"))   # the joining machine never holds the owner key

    world.carry()   # the stand-in for the bridge: the request reaches the owner, who compares the key id and says yes
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(JOIN_PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0, out
    assert JOIN_PASSPHRASE not in out
    owner_copy = Copy.open(world.oh.copy)
    book, errors = copy_mod.load_slipbook(owner_copy)
    slip = book.current(NEW_COPY + "-helper")
    assert errors == [] and slip is not None and slip.copy == NEW_COPY and not slip.is_person

    world.carry()   # the slips reach the joining machine, which starts up and says it is ready
    jn.expect("these sentences to")
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    code_, out = jn.finish()
    assert code_ == 0, out
    joiner_copy = Copy.open(world.jh.copy)
    book, errors = copy_mod.load_slipbook(joiner_copy)
    assert errors == [] and book.current(NEW_COPY + "-helper") is not None
    assert book.current(OWNER_COPY + "-helper") is not None and book.current("jonathan").is_person
    assert start.up_pid(world.jh.copy) is not None and start.up_pid(world.oh.copy) is not None

    add_agent(world.jh.copy, "joiner helper")   # a record on each side arrives on the other
    add_agent(world.oh.copy, "owner helper")

    def both_arrived():
        world.carry()
        return received_from(world.oh.copy, NEW_COPY) and received_from(world.jh.copy, OWNER_COPY)
    wait_for(both_arrived, "both records to arrive", timeout=120, step=1.0)
    assert "joiner helper" in json.dumps(received_from(world.oh.copy, NEW_COPY))
    assert "owner helper" in json.dumps(received_from(world.jh.copy, OWNER_COPY))

    code_, out = world.run(["--stop", "--home", str(world.jh.root)], world.joiner_project).finish(timeout=120)
    assert code_ == 0 and "stopped" in out, out


# ---- the lines a person pastes: POSIX as before, PowerShell on Windows (run on every system by switching the flag) ---

def test_pasted_words_on_posix_are_shlex_quoted_as_before(monkeypatch):
    from gatekeeper import cli
    monkeypatch.setattr(cli.oscompat, "IS_WINDOWS", False)
    assert cli.shell_quote("/a b/it's") == "'/a b/it'\"'\"'s'" and cli.shell_quote("/plain/path") == "/plain/path"
    assert cli.script_command("/a b/start") == "'/a b/start'"
    assert cli.cd_then("/a b", "x --y") == "cd '/a b' && x --y"


def test_pasted_words_on_windows_are_for_powershell_and_name_the_cmd_twin(monkeypatch):
    from gatekeeper import cli
    monkeypatch.setattr(cli.oscompat, "IS_WINDOWS", True)
    assert cli.shell_quote(r"C:\Users\a\x") == r"C:\Users\a\x"
    assert cli.shell_quote(r"C:\Users\a b\x") == r'"C:\Users\a b\x"'
    assert cli.shell_quote('a"b$c') == '"a`"b`$c"'
    assert cli.script_command(r"C:\Users\a\All-Nighter\start") == r"C:\Users\a\All-Nighter\start.cmd"
    assert cli.script_command(r"C:\Users\a b\All-Nighter\join") == r'& "C:\Users\a b\All-Nighter\join.cmd"'
    assert cli.cd_then(r"C:\p q", "x") == r'cd "C:\p q"; x'


def test_the_second_key_example_is_the_whole_path_on_windows(monkeypatch, tmp_path):
    from gatekeeper import cli
    monkeypatch.setattr(cli.oscompat, "IS_WINDOWS", True)
    key = tmp_path / "relate-hackathon" / "owner.key"
    key.parent.mkdir()
    key.write_bytes(b"x")
    assert cli.new_key_example(key, "jonathan") == cli.shell_quote(key.parent / "jonathan" / "owner.key")


# ---- stopping on Windows ends the launcher's whole tree --------------------------------------------------------------

def test_stop_process_on_posix_sends_sigterm_as_before(monkeypatch):
    monkeypatch.setattr(start.oscompat, "IS_WINDOWS", False)
    sent = []
    monkeypatch.setattr(start.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(start.subprocess, "run", lambda *a, **k: pytest.fail("taskkill is for Windows"))
    start.stop_process(4242)
    assert sent == [(4242, 15)]


def test_stop_process_on_windows_calls_taskkill_for_the_whole_tree(monkeypatch):
    monkeypatch.setattr(start.oscompat, "IS_WINDOWS", True)
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, b"", b"")
    monkeypatch.setattr(start.subprocess, "run", run)
    monkeypatch.setattr(start.os, "kill", lambda *a: pytest.fail("os.kill ends only the launcher"))
    start.stop_process(4242)
    (cmd, kw), = calls
    assert cmd == ["taskkill", "/T", "/F", "/PID", "4242"] and kw["timeout"] > 0


def test_stop_process_on_windows_maps_taskkill_answers_to_the_errors_os_kill_gives(monkeypatch):
    monkeypatch.setattr(start.oscompat, "IS_WINDOWS", True)
    answer = {}
    monkeypatch.setattr(start.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, answer["code"], b"", b"denied"))
    answer["code"] = 128
    with pytest.raises(ProcessLookupError):
        start.stop_process(1)
    answer["code"] = 1
    with pytest.raises(OSError, match="denied"):
        start.stop_process(1)

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 30)
    monkeypatch.setattr(start.subprocess, "run", slow)
    with pytest.raises(OSError, match="taskkill"):
        start.stop_process(1)


@pytest.mark.skipif(os.name != "nt", reason="Windows only: a launcher starting the real program as its child")
def test_stopping_a_launcher_ends_its_child_too(tmp_path):
    child_pid_file = tmp_path / "child.pid"
    launcher_code = (
        "import subprocess, sys, time\n"
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        f"open({str(child_pid_file)!r}, 'w').write(str(c.pid))\n"
        "time.sleep(120)\n")
    launcher = subprocess.Popen([sys.executable, "-c", launcher_code], stdin=subprocess.DEVNULL)
    try:
        wait_for(child_pid_file.exists, "the stand-in launcher to start its child", timeout=30)
        wait_for(lambda: child_pid_file.read_text() != "", "the child's id", timeout=30)
        child = int(child_pid_file.read_text())
        assert not start.pid_gone(child)
        start.stop_process(launcher.pid)
        wait_for(lambda: start.pid_gone(launcher.pid) and start.pid_gone(child), "the launcher and its child to end", timeout=30)
    finally:
        launcher.kill()
        launcher.wait(timeout=30)
        with contextlib.suppress(Exception):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(launcher.pid)], capture_output=True, timeout=30)
