"""The dark line (docs/darkline.md): `miss` and `back` and the scene.

The scene runs the real gatekeepers, hooks, sorting, labels, sync and signing; only the helper is
scripted and the passkey is a software passkey (`passkeys.SoftwarePasskey`), so this shows the checks
work, not that a real passkey protects anyone. Every `up` and helper program a scene starts is
stopped by its process id, and each test checks that none is left."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import darkline, labels
from gatekeeper.darkline import DarkLineError, alive

RUNS = 5


def processes_under(folder: Path) -> list[str]:
    """Every running process whose command line names the folder (read only)."""
    out = subprocess.run(["ps", "-ax", "-o", "pid=,command="], capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if str(folder) in l and "ps -ax" not in l]


def decoy(*words) -> subprocess.Popen:
    """A process that only sleeps but has `words` on its command line."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", *words],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(*procs):
    for p in procs:
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
        p.wait(timeout=30)


@pytest.mark.parametrize("kind", darkline.KINDS)
def test_five_runs_in_a_row_give_the_same_result(kind, tmp_path):
    first = None
    for n in range(RUNS):
        root = tmp_path / f"run{n}"
        lines: list[str] = []
        result = darkline.run_scene(root, kind, say=lines.append)
        text = "\n".join(lines)
        # after the failure: Theo's helper is not heard (dark), every other helper is heard (lit)
        after = result["points"]["during"]["helpers"]
        assert after[darkline.WHO["theo"]]["heard"] is False and after[darkline.WHO["theo"]]["lit"] is False
        assert [w for w, r in after.items() if w != darkline.WHO["theo"] and not (r["heard"] and r["lit"])] == []
        assert "not heard, line dark" in text and "RESULT: PASS" in text
        # after it is back: told before its next action, in Maya's words, and its line lights
        assert result["told_has_maya_words"], result["told"]
        assert "by text message; no app for volunteers" in result["told"]
        end = result["points"]["after_told"]["helpers"][darkline.WHO["theo"]]
        assert end["heard"] is True and end["lit"] is True
        mid = result["points"]["after_back"]["helpers"][darkline.WHO["theo"]]
        assert mid["heard"] is False  # told only at its next step, not by the gatekeeper's return
        theo = [w for w in result["works"] if w["who"] == darkline.WHO["theo"]]
        if kind == "gatekeeper":
            meanwhile = [w for w in theo if w["files"] == ["app.py", "drag.py"]]
            assert len(meanwhile) == 1 and meanwhile[0]["label"] == labels.BEFORE_HEARD
        else:
            assert [w["label"] for w in theo] == [labels.BEFORE_CHANGE]
        assert result["ok"] and all(result["checks"].values())
        # the same result every time
        if first is None:
            first = result["summary"]
        assert result["summary"] == first, (n, result["summary"], first)
        # nothing is left running: every id the scene started is gone, and no process names its folder
        ids = result["pids"]["up"] + result["pids"]["helper"]
        assert ids and not [p for p in ids if alive(p)], [p for p in ids if alive(p)]
        assert result["left_running"] == []
        assert processes_under(root) == []


def write_state(copy: Path, **state):
    copy.mkdir(parents=True, exist_ok=True)
    (copy / "state.json").write_text(json.dumps(state))


def test_miss_gatekeeper_refuses_what_it_cannot_verify_and_stops_nothing(tmp_path):
    mine = os.getpid()
    other = tmp_path / "other"
    other.mkdir()
    sleeper = decoy("-m", "gatekeeper", "up", str(other))  # a real `up` of ANOTHER copy folder
    plain = decoy("-m", "something", "else")
    try:
        copy = tmp_path / "copy"
        # no state file
        with pytest.raises(DarkLineError, match="cannot be read"):
            darkline.miss_gatekeeper(copy)
        write_state(copy, up=False, pid=sleeper.pid)
        with pytest.raises(DarkLineError, match="does not say the gatekeeper is up"):
            darkline.miss_gatekeeper(copy)
        for pid, why in ((mine, "is not `gatekeeper up`"), (plain.pid, "is not `gatekeeper up`"),
                         (sleeper.pid, "is not `gatekeeper up`"), (99999999, "is not running"),
                         ("12", "no usable process id"), (1, "no usable process id")):
            write_state(copy, up=True, pid=pid)
            with pytest.raises(DarkLineError, match=why):
                darkline.miss_gatekeeper(copy)
        assert darkline.saved_path(copy.resolve()).exists() is False  # nothing saved when refused
        assert alive(mine) and alive(sleeper.pid) and alive(plain.pid)
        # the command line says it: a refusal is a plain line from the command
        done = subprocess.run([sys.executable, "-m", "gatekeeper.darkline", "miss", "--kind", "gatekeeper",
                               "--copy", str(copy)], capture_output=True, text=True,
                              env=darkline.ENV)
        assert done.returncode == 1 and done.stdout.startswith("refused: ") and done.stdout.count("\n") == 1
        assert alive(sleeper.pid) and alive(plain.pid)
    finally:
        stop(sleeper, plain)


def test_miss_helper_stops_only_the_checked_process(tmp_path):
    folder = tmp_path / "work" / "theo"
    folder.mkdir(parents=True)
    target = decoy("-m", "gatekeeper.darkline", "helper-program", "--folder", str(folder))
    elsewhere = decoy("-m", "gatekeeper.darkline", "helper-program", "--folder", str(tmp_path / "work" / "maya"))
    plain = decoy("-m", "something", "else")
    try:
        for pid, why in ((os.getpid(), "is not the helper program"), (plain.pid, "is not the helper program"),
                         (elsewhere.pid, "is not the helper program"), (99999999, "is not running"),
                         (None, "a process id is needed")):
            with pytest.raises(DarkLineError, match=why):
                darkline.miss_helper(pid, folder)
        assert alive(target.pid) and alive(elsewhere.pid) and alive(plain.pid)
        line = darkline.miss_helper(target.pid, folder)
        assert f"process id {target.pid}" in line and "SIGKILL" in line
        assert target.wait(timeout=30) == -signal.SIGKILL
        assert alive(elsewhere.pid) and alive(plain.pid)
    finally:
        stop(target, elsewhere, plain)


def test_back_refuses_without_what_miss_saved(tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(DarkLineError, match="nothing saved to start again"):
        darkline.back_gatekeeper(copy)
    saved = darkline.saved_path(copy.resolve())
    for held in ({"copy": str(copy.resolve()), "argv": ["python", "-m", "gatekeeper", "serve", str(copy)]},
                 {"copy": str(copy.resolve()), "argv": ["rm", "-rf", str(copy)]},
                 {"copy": str(tmp_path / "elsewhere"), "argv": ["python", "-m", "gatekeeper", "up", str(copy)]},
                 {"copy": str(copy.resolve()), "argv": "not a list"}):
        saved.write_text(json.dumps(held))
        with pytest.raises(DarkLineError, match="does not hold the arguments"):
            darkline.back_gatekeeper(copy)
    assert "nothing to restart" in darkline.back_helper()


def test_a_scene_needs_a_new_empty_folder_and_a_known_kind(tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x")
    with pytest.raises(DarkLineError, match="not empty"):
        darkline.run_scene(tmp_path / "full", "gatekeeper")
    with pytest.raises(DarkLineError, match="--kind"):
        darkline.run_scene(tmp_path / "new", "other")
