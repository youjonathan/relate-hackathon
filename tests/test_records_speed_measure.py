"""The measurement script (tools/records-speed/measure.py), end to end with a local bare git repository and `local:` as the
other laptop: it makes the team, runs two real `up` and bridge pairs, signs changes on one side, times each until the other
side has it, prints each time, the median and the slowest, and stops everything it started. Three changes here; the real
measurement makes twenty through GitHub (docs/sync.md "Speed")."""
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "records-speed" / "measure.py"


def test_it_times_each_signed_change_and_stops_what_it_started(tmp_path):
    remote, other = tmp_path / "remote.git", tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    done = subprocess.run([sys.executable, str(SCRIPT), "--remote", f"file://{remote}", "--other", f"local:{other}", "--changes", "3"],
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    times = [float(m.group(1)) for m in (re.fullmatch(r"change +\d+: +([0-9.]+) s", x) for x in lines) if m]
    assert len(times) == 3 and all(0 < t < 30 for t in times), done.stdout
    assert any(re.fullmatch(r"median +: [0-9.]+ s", x) for x in lines) and any(x.startswith("slowest :") for x in lines), done.stdout
    assert list(other.iterdir()) == []   # its home on the other side is removed
    heads = subprocess.run(["git", "--git-dir", str(remote), "for-each-ref", "refs/heads"], capture_output=True, text=True).stdout
    assert heads.strip() == ""   # and the two records branches it made are deleted
    time.sleep(1)
    left = subprocess.run(["ps", "-axo", "pid,command"], capture_output=True, text=True).stdout
    assert str(tmp_path) not in left and "records-speed-" not in left, left   # nothing it started is still running
