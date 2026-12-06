import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

from gatekeeper.overnight import power
from gatekeeper.overnight.layout import RunPaths

AC = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged; 0:00 remaining present: true\n"
BATT = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t80%; discharging; 3:00 remaining\n"


@pytest.fixture
def run(tmp_path):
    return RunPaths(tmp_path / "run")


def beats(run, rows):
    run.root.mkdir(parents=True, exist_ok=True)
    run.heartbeat.write_text("".join(json.dumps({"at": a, "mono": m, "boot": b}) + "\n" for a, m, b in rows))


def utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def test_parse_batt():
    assert power.parse_batt(AC) is False
    assert power.parse_batt(BATT) is True
    assert power.parse_batt("No batteries available") is None
    assert power.parse_batt("") is None
    assert power.parse_batt(None) is None


def test_on_battery_uses_seam(monkeypatch):
    monkeypatch.setattr(power, "_batt_text", lambda: BATT)
    assert power.on_battery() is True
    monkeypatch.setattr(power, "_batt_text", lambda: None)
    assert power.on_battery() is None


def test_start_lines():
    on = power.start_lines(True)
    off = power.start_lines(False)
    assert power.LID_LINE in on and power.LID_LINE in off
    assert any(power.BATTERY_LINE in line for line in on)
    assert not any(power.BATTERY_LINE in line for line in off)
    assert power.start_lines(None) == off
    assert not any("?" in line for line in on + off)


def test_boot_time_parse_and_real(monkeypatch):
    monkeypatch.setattr(power, "_boot_text", lambda: "{ sec = 1795941204, usec = 500000 } Sun Nov 29 00:33:24 2026\n")
    assert power.boot_time() == 1795941204.5
    monkeypatch.setattr(power, "_boot_text", lambda: "junk")
    monkeypatch.setattr(power, "_proc_stat_text", lambda: None)
    assert power.boot_time() is None


def test_boot_time_on_linux_reads_btime_from_proc_stat(monkeypatch):
    monkeypatch.setattr(power, "_boot_text", lambda: None)
    monkeypatch.setattr(power, "_proc_stat_text", lambda: "cpu  1 2 3\nbtime 1795941204\nprocesses 99\n")
    assert power.boot_time() == 1795941204.0
    monkeypatch.setattr(power, "_proc_stat_text", lambda: "cpu  1 2 3\nbtime soon\n")
    assert power.boot_time() is None
    monkeypatch.setattr(power, "_proc_stat_text", lambda: "cpu  1 2 3\n")
    assert power.boot_time() is None


def test_the_macos_reading_wins_over_proc_stat(monkeypatch):
    monkeypatch.setattr(power, "_boot_text", lambda: "{ sec = 1000, usec = 0 }")
    monkeypatch.setattr(power, "_proc_stat_text", lambda: "btime 5\n")
    assert power.boot_time() == 1000.0


def test_a_boot_time_that_moved_a_few_seconds_is_the_same_boot():
    a, b = {"boot": 1000.0, "mono": 1.0}, {"boot": 1000.0 + power.BOOT_TOLERANCE, "mono": 400.0}
    assert power._gap_kind(a, b, 400.0) != "restarted"
    assert power._gap_kind(a, dict(b, boot=1000.0 + power.BOOT_TOLERANCE + 1), 400.0) == "restarted"


@pytest.mark.skipif(sys.platform != "darwin", reason="`sysctl kern.boottime` is a macOS tool")
def test_boot_time_real(monkeypatch):
    monkeypatch.undo()  # the fixture below stands in for the tool: this test reads the real one
    assert isinstance(power.boot_time(), float)


def test_boot_time_is_none_where_the_tool_is_missing(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(power.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("sysctl")))
    monkeypatch.setattr(power, "_proc_stat_text", lambda: None)
    assert power.boot_time() is None


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="`/proc/stat` is Linux's")
def test_boot_time_real_on_linux(monkeypatch):
    monkeypatch.undo()
    assert isinstance(power.boot_time(), float)


def test_heartbeat_lines(run, monkeypatch):
    monkeypatch.setattr(power, "_boot_text", lambda: "{ sec = 1000, usec = 0 }")
    power.heartbeat(run)
    power.heartbeat(run)
    lines = [json.loads(x) for x in run.heartbeat.read_text().splitlines()]
    assert len(lines) == 2
    assert set(lines[0]) == {"at", "mono", "boot"}
    assert lines[0]["boot"] == 1000.0 and isinstance(lines[0]["mono"], float)
    assert lines[0]["at"].endswith("Z")


@pytest.fixture(autouse=True)
def no_real_state(monkeypatch):
    monkeypatch.setattr(power, "_pmset_log_lines", lambda: iter(()))
    monkeypatch.setattr(power, "_boot_text", lambda: "{ sec = 1000, usec = 0 }")


def test_no_gap(run):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T10:00:30Z", 130, 1000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T10:01:00Z"))
    assert rep == {"last_heartbeat": "2026-12-05T10:00:30Z", "gaps": [], "restarted": False, "pmset": []}


def test_no_heartbeats(run):
    rep = power.sleep_report(run, now=utc("2026-12-05T10:01:00Z"))
    assert rep["last_heartbeat"] is None and rep["gaps"] == []


def test_sleep_gap(run):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T11:00:00Z", 130, 1000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T11:00:10Z"))
    assert [g["kind"] for g in rep["gaps"]] == ["slept"]
    assert rep["gaps"][0]["seconds"] == 3600
    assert rep["gaps"][0]["from"] == "2026-12-05T10:00:00Z" and rep["restarted"] is False


def test_stop_gap(run):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T10:05:00Z", 400, 1000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T10:05:10Z"))
    assert [g["kind"] for g in rep["gaps"]] == ["stopped"]


def test_restart_gap(run):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T10:10:00Z", 20, 2000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T10:10:10Z"))
    assert [g["kind"] for g in rep["gaps"]] == ["restarted"]
    assert rep["restarted"] is True


def test_final_gap_stopped_and_restarted(run, monkeypatch):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T10:05:00Z"))
    assert rep["gaps"] == [{"from": "2026-12-05T10:00:00Z", "to": "2026-12-05T10:05:00Z",
                            "seconds": 300, "kind": "stopped"}]
    assert power.sleep_report(run, now=utc("2026-12-05T10:02:00Z"))["gaps"][0]["kind"] == "stopped"
    assert power.sleep_report(run, now=utc("2026-12-05T10:01:20Z"))["gaps"] == []
    later = int(utc("2026-12-05T10:02:00Z").timestamp())
    monkeypatch.setattr(power, "_boot_text", lambda: "{ sec = %d, usec = 0 }" % later)
    rep = power.sleep_report(run, now=utc("2026-12-05T10:05:00Z"))
    assert rep["gaps"][0]["kind"] == "restarted" and rep["restarted"] is True


def test_pmset_lines_filtered_into_gap(run, monkeypatch):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T11:00:00Z", 130, 1000)])
    log = [
        "2026-12-05 01:59:00 -0800 Sleep   \tEntering Sleep state before the gap",
        "2026-12-05 02:10:00 -0800 Sleep   \tEntering Sleep state due to 'Idle Sleep'",
        "2026-12-05 02:10:05 -0800 Assertions \tPID 1 Released something",
        "2026-12-05 02:50:00 -0800 DarkWake \tDarkWake from Normal Sleep",
        "2026-12-05 02:55:00 -0800 Wake    \tWake from Normal Sleep",
        "2026-12-05 03:30:00 -0800 Wake    \tafter the gap",
        "2026-12-05 02:20:00 -0800 Assertions \tPID 9(Chrome) Created NoDisplaySleepAssertion \"Video Wake Lock\" Sleep ",
        "garbage line Sleep ",
    ]
    monkeypatch.setattr(power, "_pmset_log_lines", lambda: iter(log))
    rep = power.sleep_report(run, now=utc("2026-12-05T11:00:10Z"))
    assert len(rep["pmset"]) == 3
    assert "Entering Sleep state due to" in rep["pmset"][0]
    assert "DarkWake" in rep["pmset"][1] and "Wake from Normal Sleep" in rep["pmset"][2]


def test_start_caffeinate_follows_child():
    if not os.path.exists(power.CAFFEINATE):
        pytest.skip("no caffeinate")
    child = subprocess.Popen(["sleep", "2"])
    cpid = None
    try:
        cpid = power.start_caffeinate(child.pid)
        assert isinstance(cpid, int)
        time.sleep(0.3)
        assert os.waitpid(cpid, os.WNOHANG) == (0, 0)  # still running
        assert os.getpgid(cpid) == cpid  # its own process group
        child.wait()
        ended = False
        for _ in range(50):
            done, _status = os.waitpid(cpid, os.WNOHANG)
            if done == cpid:
                ended = True
                break
            time.sleep(0.1)
        assert ended
        cpid = None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if cpid is not None:
            try:
                os.kill(cpid, 15)
                os.waitpid(cpid, 0)
            except OSError:
                pass


def test_start_caffeinate_missing(monkeypatch):
    monkeypatch.setattr(power, "CAFFEINATE", "/nonexistent/caffeinate")
    assert power.start_caffeinate(1) is None


def test_an_end_time_stops_the_last_gap_there(run):
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T10:00:30Z", 130, 1000)])
    late = utc("2026-12-05T16:00:00Z")
    assert power.sleep_report(run, now=late)["gaps"][0]["kind"] == "stopped"
    assert power.sleep_report(run, now=late, end=utc("2026-12-05T10:01:00Z"))["gaps"] == []
    assert power.sleep_report(run, end=utc("2026-12-05T10:05:00Z"))["gaps"][0]["to"] == "2026-12-05T10:05:00Z"


def test_the_pmset_log_is_read_only_when_there_is_a_gap(run, monkeypatch):
    reads = []

    def lines():
        reads.append(1)
        return iter(["2026-12-05 02:10:00 -0800 Sleep   \tEntering Sleep state"])
    monkeypatch.setattr(power, "_pmset_log_lines", lines)
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T10:00:30Z", 130, 1000)])
    power.sleep_report(run, now=utc("2026-12-05T10:01:00Z"))
    assert reads == []
    beats(run, [("2026-12-05T10:00:00Z", 100, 1000), ("2026-12-05T11:00:00Z", 130, 1000)])
    rep = power.sleep_report(run, now=utc("2026-12-05T11:00:10Z"))
    assert reads == [1]
    assert rep["gaps"][0]["pmset"] == [{"at": "2026-12-05T10:10:00Z",
                                        "line": "2026-12-05 02:10:00 -0800 Sleep   \tEntering Sleep state"}]


def test_start_caffeinate_is_none_where_the_tool_is_missing(monkeypatch):
    monkeypatch.setattr(power, "CAFFEINATE", "/nonexistent/caffeinate")
    assert power.start_caffeinate(os.getpid()) is None


def test_the_power_questions_are_none_where_pmset_is_missing(monkeypatch):
    monkeypatch.setattr(power.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("pmset")))
    assert power.on_battery() is None
