"""The wrapper decides "the runner is gone" by comparing the runner's start time as `ps -o lstart=` shows it. That
text follows the language setting, so every such call runs in the C locale and one `started_of` serves both the
runner (which saves the text) and the wrapper (which compares it)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from gatekeeper.overnight import procs, stamp

SRC = str(Path(__file__).resolve().parents[1] / "src")
GERMAN = "de_DE.UTF-8"


def test_there_is_one_started_of_and_it_does_not_follow_the_language(monkeypatch):
    assert procs.started_of is stamp.started_of
    monkeypatch.setenv("LC_ALL", "C")
    plain = stamp.started_of(os.getpid())
    monkeypatch.setenv("LC_ALL", GERMAN)
    monkeypatch.setenv("LANG", GERMAN)
    assert plain and stamp.started_of(os.getpid()) == plain
    assert procs.started_of(0) == "" and procs.started_of(True) == "" and procs.started_of("x") == ""


def test_a_wrapper_in_another_language_than_its_runner_keeps_its_helper(tmp_path):
    runner_pid = os.getpid()  # stands for a live runner, which saved its start time in English
    began = procs.started_of(runner_pid)
    env = {**os.environ, "PYTHONPATH": SRC, "LC_ALL": GERMAN, "LANG": GERMAN}
    out, err, ex = tmp_path / "out", tmp_path / "err", tmp_path / "exit.json"
    wrapper = subprocess.Popen([sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(out),
                                "--err", str(err), "--exit", str(ex), "--runner-pid", str(runner_pid),
                                "--runner-started", began, "--", "/bin/sleep", "5"], env=env,
                               start_new_session=True)
    try:
        wrapper.wait(timeout=40)
    finally:
        if wrapper.poll() is None:
            os.killpg(wrapper.pid, 9)
            wrapper.wait(10)
    note = json.loads(ex.read_text())
    assert note["code"] == 0 and "by_wrapper" not in note
