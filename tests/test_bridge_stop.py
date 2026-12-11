"""A stop request ends the git-mode bridge's work at once, in every state, including a child that was started while the
stop request arrived (the signal handler runs inside `subprocess.Popen`, before the bridge knows the child)."""
import importlib.util
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parent.parent / "tools" / "shared-bridge" / "bridge.py"


def load_bridge():
    spec = importlib.util.spec_from_file_location("relate_bridge_stop_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bare_bridge(mod, tmp_path):
    """A real GitBridge, built as `main` builds it (nothing is run: no `check_start`)."""
    args = mod.parse_args([str(tmp_path), "git:file:///nowhere.git", "--mine", "alpha", "--git-store", str(tmp_path / "plan.git"),
                           "--home-id", "home-alpha-0001", "--owner-pub", str(tmp_path / "owner.pub")])
    b = mod.GitBridge(args, mod.Logger(None))
    assert isinstance(b.stop, mod.StopFlag)   # a bridge's stop must be the one that is safe in a signal handler
    return b


def test_a_stop_that_arrives_while_the_child_is_being_started_still_ends_it(monkeypatch, tmp_path):
    mod = load_bridge()
    b = bare_bridge(mod, tmp_path)
    real_popen = subprocess.Popen

    def popen_then_stop(*a, **kw):
        p = real_popen(*a, **kw)
        b.request_stop()   # what the SIGTERM handler does when the signal lands inside Popen: self.child is not set yet
        return p

    monkeypatch.setattr(mod.subprocess, "Popen", popen_then_stop)
    started = time.monotonic()
    with pytest.raises(mod.Stopped):
        b.run([sys.executable, "-c", "import time; time.sleep(120)"], timeout=120)
    assert time.monotonic() - started < 15
    assert b.child is None


def test_a_stop_while_a_child_runs_ends_it_within_seconds(tmp_path):
    mod = load_bridge()
    b = bare_bridge(mod, tmp_path)
    threading.Timer(0.5, b.request_stop).start()
    started = time.monotonic()
    with pytest.raises(mod.Stopped):
        b.run([sys.executable, "-c", "import time; time.sleep(120)"], timeout=120)
    assert time.monotonic() - started < 15


CHILD = """
import importlib.util, signal, sys
spec = importlib.util.spec_from_file_location("relate_bridge_stop_child", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
b = mod.GitBridge(mod.parse_args([sys.argv[2], "git:file:///nowhere.git", "--mine", "alpha", "--git-store", sys.argv[2] + "/plan.git",
                                  "--home-id", "home-alpha-0001", "--owner-pub", sys.argv[2] + "/owner.pub"]), mod.Logger(None))
for sig in (signal.SIGTERM, signal.SIGINT):
    signal.signal(sig, lambda *_: b.request_stop())
print("ready", flush=True)
while not b.stop.is_set():
    b.stop.wait(0)   # the bridge's wait between rounds, here with no pause, so the signal lands inside it often
"""


def test_a_stop_signal_that_lands_inside_the_wait_never_leaves_the_bridge_hanging(tmp_path):
    """`threading.Event.set` takes the Event's lock; a signal handler that calls it while the same thread is inside `Event.wait`
    waits for a lock that thread holds, forever. The stop flag takes no lock, so the process always ends."""
    stuck = []
    for trial in range(30):
        p = subprocess.Popen([sys.executable, "-c", CHILD, str(BRIDGE), str(tmp_path)], stdout=subprocess.PIPE, text=True)
        try:
            assert p.stdout.readline().strip() == "ready"
            time.sleep(0.02 + 0.01 * (trial % 7))
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                stuck.append(trial)
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
    assert not stuck, f"the bridge ignored its stop in trials {stuck}"
