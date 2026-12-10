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
        # after the failure: Matthew's helper is not heard (dark), every other helper is heard (lit)
        after = result["points"]["during"]["helpers"]
        assert after[darkline.WHO["matthew"]]["heard"] is False and after[darkline.WHO["matthew"]]["lit"] is False
        assert [w for w, r in after.items() if w != darkline.WHO["matthew"] and not (r["heard"] and r["lit"])] == []
        assert "not heard, line dark" in text and "RESULT: PASS" in text
        # after it is back: told before its next action, in Jonathan's words, and its line lights
        assert result["told_has_jonathan_words"], result["told"]
        assert "You paste earlier copies from the keyboard, not from an app." in result["told"]
        end = result["points"]["after_told"]["helpers"][darkline.WHO["matthew"]]
        assert end["heard"] is True and end["lit"] is True
        mid = result["points"]["after_back"]["helpers"][darkline.WHO["matthew"]]
        assert mid["heard"] is False  # told only at its next step, not by the gatekeeper's return
        matthew = [w for w in result["works"] if w["who"] == darkline.WHO["matthew"]]
        if kind == "gatekeeper":
            meanwhile = [w for w in matthew if w["files"] == ["alerts.swift", "clipboard.py"]]
            assert len(meanwhile) == 1 and meanwhile[0]["label"] == labels.BEFORE_HEARD
        else:
            assert [w["label"] for w in matthew] == [labels.BEFORE_CHANGE]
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


@pytest.mark.parametrize("kind", darkline.KINDS)
def test_the_scene_works_in_a_folder_whose_path_has_spaces(kind, tmp_path):
    root = tmp_path / "Obsidian Vault" / "Application Support" / "scene"
    lines: list[str] = []
    result = darkline.run_scene(root, kind, say=lines.append)
    assert result["ok"], "\n".join(lines)
    assert not [p for p in result["pids"]["up"] + result["pids"]["helper"] if alive(p)]
    assert result["left_running"] == [] and processes_under(root) == []


def test_a_gatekeeper_that_fails_to_start_leaves_the_other_one_stopped(tmp_path, monkeypatch):
    real, seen = darkline._start_up, []

    def start(copy, shared, helper, log, track):
        if copy.name == "matthew":
            raise DarkLineError("Matthew's gatekeeper did not start (made for this test)")
        proc = real(copy, shared, helper, log, track)
        seen.append(proc)
        return proc

    monkeypatch.setattr(darkline, "_start_up", start)
    with pytest.raises(DarkLineError, match="did not start"):
        darkline.run_scene(tmp_path / "scene", "gatekeeper", say=lambda _: None)
    assert len(seen) == 1 and seen[0].poll() is not None and not alive(seen[0].pid)
    assert processes_under(tmp_path / "scene") == []


def test_the_dark_check_needs_matthews_line_to_exist(tmp_path, monkeypatch):
    real = darkline._read

    def without_matthew(jonathan, names):
        got = real(jonathan, names)
        got["helpers"].pop(darkline.WHO["matthew"], None)
        return got

    monkeypatch.setattr(darkline, "_read", without_matthew)
    lines: list[str] = []
    result = darkline.run_scene(tmp_path / "scene", "helper", say=lines.append)
    dark = "after the failure Matthew's helper is not heard (dark) on Jonathan's copy"
    assert result["checks"][dark] is False and result["ok"] is False
    assert "RESULT: FAIL" in "\n".join(lines)
    assert processes_under(tmp_path / "scene") == []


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


def real_helper(folder: Path, copy: Path) -> subprocess.Popen:
    """A helper program as the scene starts it; it waits for steps on its input."""
    return subprocess.Popen(
        [sys.executable, "-m", "gatekeeper.darkline", "helper-program", "--copy", str(copy), "--folder", str(folder),
         "--person", "matthew", "--session", "s1", "--mode", "tell"],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=darkline.ENV)


def end_helper(*procs):
    for p in procs:
        if p.poll() is None:
            p.stdin.close()
        p.wait(timeout=30)


def test_command_of_returns_a_command_line_longer_than_80_characters_whole(tmp_path):
    words = [f"word-{i:03d}" for i in range(40)]
    long_one = decoy(*words)
    try:
        want = " ".join(words)
        deadline = time.monotonic() + 30
        while want not in (darkline.command_of(long_one.pid) or ""):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        got = darkline.command_of(long_one.pid)
        assert len(got) > 300 and got.endswith(want)
    finally:
        stop(long_one)


def test_miss_helper_stops_only_the_checked_process_in_a_folder_with_spaces(tmp_path):
    folder = tmp_path / "Application Support" / "matthew"
    folder.mkdir(parents=True)
    other = tmp_path / "Application Support" / "jonathan"
    other.mkdir()
    target, elsewhere = real_helper(folder, tmp_path), real_helper(other, tmp_path)
    plain = decoy("-m", "something", "else")
    # a program with the right words later on the line, not right after the program name
    sneaky = decoy("-m", "gatekeeper.darkline", "helper-program", "--copy", str(tmp_path), "--folder", str(folder),
                   "--person", "matthew", "--session", "s1", "--mode", "tell")
    try:
        deadline = time.monotonic() + 30
        while darkline.command_of(target.pid) is None or "helper-program" not in darkline.command_of(target.pid):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        for pid, why in ((os.getpid(), "is not the helper program"), (plain.pid, "is not the helper program"),
                         (elsewhere.pid, "is not the helper program"), (sneaky.pid, "is not the helper program"),
                         (99999999, "is not running"), (None, "a process id is needed")):
            with pytest.raises(DarkLineError, match=why):
                darkline.miss_helper(pid, folder)
        assert alive(target.pid) and alive(elsewhere.pid) and alive(plain.pid) and alive(sneaky.pid)
        line = darkline.miss_helper(target.pid, folder)
        assert f"process id {target.pid}" in line and "SIGKILL" in line
        assert target.wait(timeout=30) == -signal.SIGKILL
        assert alive(elsewhere.pid) and alive(plain.pid) and alive(sneaky.pid)
    finally:
        end_helper(target, elsewhere)
        stop(plain, sneaky)


def test_the_up_command_line_is_matched_whole_never_split_at_spaces(tmp_path, monkeypatch):
    prog = os.path.realpath(sys.executable)
    copy = tmp_path / "Obsidian Vault" / "matthew"
    copy.mkdir(parents=True)
    shared = tmp_path / "Obsidian Vault" / "shared"
    shared.mkdir()
    good = f"{prog} -m gatekeeper up {copy} --shared {shared} --helper matthew-helper --every 30"
    assert darkline.parse_up(good, copy) == {"copy": str(copy), "shared": str(shared), "helper": "matthew-helper",
                                             "every": "30", "project": None}
    assert darkline.parse_up(f"{prog} -m gatekeeper up {copy} --shared {shared} --helper h", copy)["every"] is None
    assert darkline.parse_up(f"{prog} -m gatekeeper up {copy} --shared {shared} --helper h", copy)["project"] is None
    with_project = f"{prog} -m gatekeeper up {copy} --shared {shared} --helper h --project /work/Our Project"
    assert darkline.parse_up(with_project, copy)["project"] == "/work/Our Project"
    every_project = f"{prog} -m gatekeeper up {copy} --shared {shared} --helper h --every 30 --project /work/p"
    assert darkline.parse_up(every_project, copy)["every"] == "30"
    # a relative or short name is not the copy, even when it names the same folder from the current folder
    monkeypatch.chdir(copy.parent)
    assert darkline.parse_up(f"{prog} -m gatekeeper up matthew --shared {shared} --helper h", copy) is None
    assert darkline.parse_up(f"{prog} -m gatekeeper up ../Obsidian Vault/matthew --shared {shared} --helper h", copy) is None
    # another copy's folder, the words anywhere but right after the program, a different command
    other = tmp_path / "Obsidian Vault" / "jonathan"
    assert darkline.parse_up(good, other) is None
    assert darkline.parse_up(f"{prog} -c print(1) -m gatekeeper up {copy} --shared {shared} --helper h", copy) is None
    assert darkline.parse_up(f"{prog} -m gatekeeper serve {copy} --shared {shared} --helper h", copy) is None
    assert darkline.parse_up(f"/no/such/python -m gatekeeper up {copy} --shared {shared} --helper h", copy) is None
    assert darkline.parse_up(good + " extra", copy) is None
    assert darkline.parse_up(None, copy) is None


def saved_for(copy: Path, shared: Path, **over):
    held = {"copy": str(copy.resolve()), "shared": str(shared), "helper": "matthew-helper", "every": 30,
            "stopped_pid": 1}
    held.update(over)
    darkline.saved_path(copy.resolve()).write_text(json.dumps(held))


def test_back_refuses_without_what_miss_saved_and_never_runs_saved_code(tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    with pytest.raises(DarkLineError, match="nothing saved to start again"):
        darkline.back_gatekeeper(copy)
    marker = tmp_path / "ran"
    code = f"open({str(marker)!r}, 'w')"
    bad = [
        {"copy": str(copy.resolve()), "argv": ["python", "-c", code, "-m", "gatekeeper", "up", str(copy)]},  # old form
        {"copy": str(tmp_path / "elsewhere"), "shared": str(shared), "helper": "h", "every": 30},
        {"copy": str(copy.resolve()), "shared": "relative/shared", "helper": "h", "every": 30},
        {"copy": str(copy.resolve()), "shared": str(tmp_path / "missing"), "helper": "h", "every": 30},
        {"copy": str(copy.resolve()), "shared": str(shared), "helper": "h -c " + code, "every": 30},
        {"copy": str(copy.resolve()), "shared": str(shared), "helper": "H", "every": 30},
        {"copy": str(copy.resolve()), "shared": str(shared), "helper": "h", "every": "30; echo"},
        {"copy": str(copy.resolve()), "shared": str(shared), "helper": "h", "every": 0},
        {"copy": str(copy.resolve()), "shared": str(shared), "helper": "h", "every": 1.5},
        "not an object",
    ]
    for held in bad:
        darkline.saved_path(copy.resolve()).write_text(json.dumps(held))
        with pytest.raises(DarkLineError, match="does not hold the arguments"):
            darkline.back_gatekeeper(copy)
    # good parts plus an extra saved command line carrying code: the line is never used
    saved_for(copy, shared, argv=[sys.executable, "-c", code, "-m", "gatekeeper", "up", str(copy)])
    with pytest.raises(DarkLineError, match="exited with"):  # there is no copy here, so the real `up` stops at once
        darkline.back_gatekeeper(copy)
    assert not marker.exists()
    assert "nothing to restart" in darkline.back_helper()


def test_back_starts_up_again_with_the_project_miss_saved(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    project = tmp_path / "our project"
    project.mkdir()
    started = []
    real = subprocess.Popen

    def popen(argv, **kw):  # records the command and exits at once, so `back` stops there
        started.append(argv)
        return real([sys.executable, "-c", "pass"])

    monkeypatch.setattr(darkline.subprocess, "Popen", popen)
    for held, tail in (({"project": str(project)}, ["--project", str(project)]), ({}, [])):
        saved_for(copy, shared, **held)
        with pytest.raises(DarkLineError, match="exited with"):
            darkline.back_gatekeeper(copy)
        assert started[-1][-len(tail):] == tail if tail else "--project" not in started[-1]
    saved_for(copy, shared, project="relative/project")
    with pytest.raises(DarkLineError, match="does not hold the arguments"):
        darkline.back_gatekeeper(copy)


def test_back_that_does_not_answer_stops_the_gatekeeper_it_started(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    saved_for(copy, shared)
    started = []
    real = subprocess.Popen

    def popen(argv, **kw):  # a gatekeeper that never answers: the real thing is replaced by a sleeper
        p = real([sys.executable, "-c", "import time; time.sleep(300)"], **{k: v for k, v in kw.items() if k != "env"})
        started.append(p)
        return p

    monkeypatch.setattr(darkline.subprocess, "Popen", popen)
    monkeypatch.setattr(darkline, "WAIT", 1.0)
    try:
        with pytest.raises(DarkLineError, match="did not answer.*it was stopped"):
            darkline.back_gatekeeper(copy)
        assert len(started) == 1 and started[0].poll() is not None
    finally:
        for p in started:
            if p.poll() is None:
                p.kill()
                p.wait()


def test_a_scene_needs_a_new_empty_folder_and_a_known_kind(tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x")
    with pytest.raises(DarkLineError, match="not empty"):
        darkline.run_scene(tmp_path / "full", "gatekeeper")
    with pytest.raises(DarkLineError, match="--kind"):
        darkline.run_scene(tmp_path / "new", "other")
