"""tools/real-session/modal_machine.py, with a fake `modal` client (no network, no Modal, no ssh to anywhere). The
Sandbox itself was tried by hand (`tools/real-session/README.md`, "The trial")."""

import importlib.util
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("modal_machine", REPO / "tools" / "real-session" / "modal_machine.py")
mm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mm)

STATE = {"sandbox_id": "sb-1", "host": "r1.modal.host", "port": 41234, "user": "root", "base": "/root/relate",
         "key": "/t/m.json.key", "known_hosts": "/t/m.json.known_hosts"}


def test_the_options_and_the_other_argument_come_from_the_state():
    assert mm.other_arg(STATE) == "ssh:root@r1.modal.host:/root/relate"
    opts = mm.ssh_options(STATE)
    assert opts == ["Port=41234", "IdentityFile=/t/m.json.key", "IdentitiesOnly=yes",
                    "UserKnownHostsFile=/t/m.json.known_hosts", "StrictHostKeyChecking=accept-new"]
    argv = mm.ssh_argv(STATE, "true")
    assert argv[0] == "ssh" and argv[-2:] == ["root@r1.modal.host", "true"] and "BatchMode=yes" in argv


def test_the_options_fit_run_py_and_machines():
    sys.path.insert(0, str(REPO / "tools" / "real-session"))
    import machines
    assert machines.parse_other(mm.other_arg(STATE)) == ("ssh", "root@r1.modal.host", Path("/root/relate"))
    assert machines.ssh_base(mm.ssh_options(STATE))[-2:] == ["-o", "StrictHostKeyChecking=accept-new"]


def test_sshd_takes_only_the_key():
    cmd = mm.sshd_command("ssh-ed25519 AAAA test")
    script = cmd[2]
    for must in ("PasswordAuthentication=no", "KbdInteractiveAuthentication=no", "PermitRootLogin=prohibit-password",
                 "AuthenticationMethods=publickey", "-D", "AllowUsers=root"):
        assert must in script
    assert cmd[-1] == "ssh-ed25519 AAAA test" and "AAAA" not in script     # the key travels as an argument
    assert subprocess.run(["bash", "-n", "-c", script]).returncode == 0


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed here")
def test_make_key_makes_a_private_key_mode_600_and_refuses_to_overwrite(tmp_path):
    key = tmp_path / "m.json.key"
    mm.make_key(key)
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600 and Path(str(key) + ".pub").read_text().startswith("ssh-ed25519 ")
    with pytest.raises(mm.MachineToolError):
        mm.make_key(key)


def test_the_defaults_are_small():
    a = mm.build_parser().parse_args(["up"])
    assert (a.hours, a.cpu, a.memory) == (6, 2, 4096) and mm.MAX_HOURS == 23
    assert a.state == "~/.relate-real-session/machine.json"


# ---- the state path ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["/tmp/a b/m.json", str(REPO / "m.json"), "~/.local/share/relate-hackathon/m.json",
                                 "~/.config/relate-hackathon/x/m.json"])
def test_a_state_path_with_whitespace_in_the_repo_or_in_his_live_folders_is_refused(bad):
    with pytest.raises(mm.MachineToolError):
        mm.check_state_path(bad)


def test_a_good_state_path_is_accepted(tmp_path):
    assert mm.check_state_path(tmp_path / "m.json") == (tmp_path / "m.json").resolve()


# ---- a fake modal client -------------------------------------------------------------------------------------------

class FakeStream:
    def __init__(self, text=""):
        self.text = text

    def read(self):
        return self.text


class FakeProc:
    def __init__(self, out="", rc=0):
        self.stdout, self.stderr, self.returncode = FakeStream(out), FakeStream(), rc

    def wait(self):
        pass


class FakeSandbox:
    created = []
    fail_terminate = False
    tunnels_hook = None

    def __init__(self, i="sb-new"):
        self.object_id, self.tags, self.terminated, self.detached, self.code = i, {}, False, False, None

    def set_tags(self, tags):
        self.tags = tags

    def get_tags(self):
        return self.tags

    def tunnels(self, timeout=None):
        if FakeSandbox.tunnels_hook:
            FakeSandbox.tunnels_hook()
        return {22: types.SimpleNamespace(tcp_socket=("h.modal.host", 4321))}

    def exec(self, *argv, **kw):
        return FakeProc("ssh-ed25519 AAAAKEY root@sandbox\n")

    def detach(self):
        self.detached = True

    def terminate(self):
        if FakeSandbox.fail_terminate:
            raise ConnectionError("network is unreachable")
        self.terminated, self.code = True, 137

    def poll(self):
        return self.code


@pytest.fixture
def fake(monkeypatch, tmp_path):
    FakeSandbox.created, FakeSandbox.fail_terminate, FakeSandbox.tunnels_hook = [], False, None
    live = {}

    def create(*argv, **kw):
        sb = FakeSandbox("sb-new")
        sb.tags = dict(kw.get("tags") or {})
        FakeSandbox.created.append((argv, kw, sb))
        live[sb.object_id] = sb
        return sb

    gone = set()

    class Image:
        @staticmethod
        def debian_slim(**kw):
            return types.SimpleNamespace(apt_install=lambda *a: "image")

    class NotFoundError(Exception):
        pass

    def from_id(i):
        if i in gone:
            raise NotFoundError(f"no sandbox {i}")
        return live.setdefault(i, FakeSandbox(i))

    fm = types.SimpleNamespace(
        exception=types.SimpleNamespace(NotFoundError=NotFoundError), gone=gone, Image=Image, App=types.SimpleNamespace(lookup=lambda *a, **k: "app"),
        Sandbox=types.SimpleNamespace(create=create, from_id=from_id, list=lambda tags=None: [s for s in live.values() if all(s.tags.get(k) == v for k, v in (tags or {}).items())]))
    monkeypatch.setattr(mm, "modal", lambda: fm)
    monkeypatch.setattr(mm, "wait_for_login", lambda state, tries=40: True)

    def make_key(key):
        for f in (key, Path(str(key) + ".pub")):
            f.write_text("k")
    monkeypatch.setattr(mm, "make_key", make_key)
    monkeypatch.setattr(mm.time, "sleep", lambda s: None)
    monkeypatch.setattr(mm, "time_ssh", lambda state: 1.2)     # no ssh to anywhere: a normal round trip
    fm.live = live
    return fm


def files(d):
    return sorted(p.name for p in Path(d).iterdir())


def test_up_writes_the_state_tags_detaches_and_prints_the_arguments(fake, tmp_path, capsys):
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st), "--hours", "2"]) == 0
    state = json.loads(st.read_text())
    sb = FakeSandbox.created[0][2]
    assert state["sandbox_id"] == "sb-new" and state["host"] == "h.modal.host" and state["port"] == 4321 and state["ready"] is True
    assert sb.detached and sb.tags["tool"] == mm.APP_NAME and "made_at" in sb.tags
    assert (tmp_path / "m.json.known_hosts").read_text() == "[h.modal.host]:4321 ssh-ed25519 AAAAKEY\n"
    out = capsys.readouterr().out
    assert "--other ssh:root@h.modal.host:/root/relate" in out and "--ssh-option Port=4321" in out


def test_the_image_has_tzdata_and_up_sets_the_zone_of_the_mac_or_the_one_asked_for(fake, tmp_path, monkeypatch, capsys):
    assert "tzdata" in mm.APT
    monkeypatch.setattr(mm.machines_module(), "mac_zone", lambda: "America/Los_Angeles")
    assert mm.main(["up", "--state", str(tmp_path / "a.json"), "--hours", "2"]) == 0
    script = FakeSandbox.created[0][0][2]
    assert "ln -sf /usr/share/zoneinfo/America/Los_Angeles /etc/localtime" in script and "SetEnv=TZ=America/Los_Angeles" in script
    assert json.loads((tmp_path / "a.json").read_text())["tz"] == "America/Los_Angeles"
    assert "time zone America/Los_Angeles" in capsys.readouterr().out
    assert mm.main(["up", "--state", str(tmp_path / "b.json"), "--tz", "Europe/Paris"]) == 0
    assert "zoneinfo/Europe/Paris /etc/localtime" in FakeSandbox.created[1][0][2]
    assert subprocess.run(["bash", "-n", "-c", FakeSandbox.created[1][0][2]]).returncode == 0


@pytest.mark.parametrize("bad", ["../etc/passwd", "/abs", "a b", "x;rm -rf /", ""])
def test_up_refuses_a_zone_name_that_is_not_a_zone_name_before_anything_is_made(fake, tmp_path, bad):
    if bad:
        assert mm.main(["up", "--state", str(tmp_path / "m.json"), "--tz", bad]) == 1
    else:
        with pytest.raises(mm.MachineToolError):
            mm.sshd_command("k", bad)
    assert not FakeSandbox.created and files(tmp_path) == []


def test_up_refuses_a_zone_the_mac_has_no_file_for_before_making_a_sandbox(fake, tmp_path, capsys):
    assert mm.main(["up", "--state", str(tmp_path / "m.json"), "--tz", "Nowhere/Land"]) == 1
    assert "not known on this Mac" in capsys.readouterr().err and not FakeSandbox.created and files(tmp_path) == []


def test_up_with_the_wrong_python_leaves_no_key_files(monkeypatch, tmp_path, capsys):
    def no_modal():
        raise mm.MachineToolError("the `modal` client is missing")
    monkeypatch.setattr(mm, "modal", no_modal)
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    assert files(tmp_path) == []


def test_up_that_fails_ends_the_sandbox_and_leaves_no_files(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mm, "wait_for_login", lambda state, tries=40: False)
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    assert FakeSandbox.created[0][2].terminated and files(tmp_path) == []
    assert "did not accept the key login" in capsys.readouterr().err


def test_up_stopped_by_sigterm_ends_the_sandbox_and_cleans_up(fake, tmp_path, capsys):
    FakeSandbox.tunnels_hook = lambda: os.kill(os.getpid(), signal.SIGTERM)
    before = signal.getsignal(signal.SIGTERM)
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    assert FakeSandbox.created[0][2].terminated and files(tmp_path) == []
    assert signal.getsignal(signal.SIGTERM) == before


def test_up_whose_terminate_fails_keeps_the_state_so_down_can_end_it(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mm, "wait_for_login", lambda state, tries=40: False)
    FakeSandbox.fail_terminate = True
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    state = json.loads((tmp_path / "m.json").read_text())
    assert state["sandbox_id"] == "sb-new" and state["ready"] is False
    assert "down --id sb-new" in capsys.readouterr().err


def test_a_sandbox_is_recorded_before_the_tunnel(fake, tmp_path):
    seen = {}
    FakeSandbox.tunnels_hook = lambda: seen.setdefault("state", json.loads((tmp_path / "m.json").read_text()))
    mm.main(["up", "--state", str(tmp_path / "m.json")])
    assert seen["state"]["sandbox_id"] == "sb-new" and seen["state"]["ready"] is False


# ---- the ssh round trip: slow sandboxes are replaced ------------------------------------------------------------------

@pytest.fixture
def rtt(fake, monkeypatch):
    """Sandboxes sb-1, sb-2, ... whose ssh calls take the seconds a test lists per sandbox (the fake timer reads the
    state's own sandbox id, so it times the sandbox the call would go to)."""
    count = iter(range(1, 100))
    speeds = {}

    def create(*argv, **kw):
        sb = FakeSandbox(f"sb-{next(count)}")
        sb.tags = dict(kw.get("tags") or {})
        FakeSandbox.created.append((argv, kw, sb))
        fake.live[sb.object_id] = sb
        return sb
    fake.Sandbox.create = create
    monkeypatch.setattr(mm, "time_ssh", lambda state: speeds[state["sandbox_id"]].pop(0))
    return speeds


def five(x):
    return [x, x + 0.02, x - 0.02, x + 0.01, x - 0.01]


def test_a_fast_first_sandbox_is_kept(rtt, tmp_path, capsys):
    rtt["sb-1"] = five(1.24)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 0
    out = capsys.readouterr().out
    assert "ssh round trip: median 1.24 s of 5 (normal is under 1.8 s)" in out
    assert len(FakeSandbox.created) == 1 and not FakeSandbox.created[0][2].terminated and FakeSandbox.created[0][2].detached
    state = json.loads(st.read_text())
    assert state["sandbox_id"] == "sb-1" and state["ready"] is True and "ended_sandboxes" not in state and "also_running" not in state


def test_slow_then_fast_ends_the_first_and_keeps_the_second(rtt, tmp_path, capsys):
    rtt["sb-1"], rtt["sb-2"] = five(2.4), five(1.3)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 0
    first, second = (c[2] for c in FakeSandbox.created)
    assert first.terminated and not second.terminated and second.detached and len(FakeSandbox.created) == 2
    state = json.loads(st.read_text())
    assert state["sandbox_id"] == "sb-2" and state["ssh_rtt_median_s"] == 1.3 and "also_running" not in state
    assert [e["sandbox_id"] for e in state["ended_sandboxes"]] == ["sb-1"] and state["ended_sandboxes"][0]["ssh_rtt_median_s"] == 2.4
    assert files(tmp_path) == ["m.json", "m.json.key", "m.json.key.pub", "m.json.known_hosts"]     # the winner's known_hosts is in its place
    out = capsys.readouterr().out
    print(out)
    assert out.count("ssh round trip:") == 2 and "slow" in out and "run.py:   --other ssh:root@h.modal.host:/root/relate" in out


def test_all_slow_keeps_the_fastest_and_ends_the_others(rtt, tmp_path, capsys):
    rtt["sb-1"], rtt["sb-2"], rtt["sb-3"] = five(2.5), five(2.0), five(2.3)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 0
    sbs = [c[2] for c in FakeSandbox.created]
    assert [s.terminated for s in sbs] == [True, False, True] and sbs[1].detached
    state = json.loads(st.read_text())
    assert state["sandbox_id"] == "sb-2" and state["ready"] is True and len(state["ended_sandboxes"]) == 2
    assert "all 3 sandboxes were slow; kept the fastest (median 2.00 s); its travel numbers will be slower" in capsys.readouterr().out
    assert files(tmp_path) == ["m.json", "m.json.key", "m.json.key.pub", "m.json.known_hosts"]
    assert "sb-2" in (tmp_path / "m.json").read_text() and (tmp_path / "m.json.known_hosts").exists()


def test_never_more_than_two_run_at_once_and_only_one_at_the_end(rtt, tmp_path):
    rtt["sb-1"], rtt["sb-2"], rtt["sb-3"] = five(2.5), five(2.0), five(2.3)
    mm.main(["up", "--state", str(tmp_path / "m.json")])
    assert sum(not c[2].terminated for c in FakeSandbox.created) == 1


def test_the_state_file_holds_the_median_and_the_five_values(rtt, tmp_path):
    rtt["sb-1"] = [1.1, 1.5, 1.2, 1.3, 1.4]
    st = tmp_path / "m.json"
    mm.main(["up", "--state", str(st)])
    state = json.loads(st.read_text())
    assert state["ssh_rtt_median_s"] == 1.3 and state["ssh_rtt_s"] == [1.1, 1.5, 1.2, 1.3, 1.4]


def test_tries_1_keeps_the_first_whatever_its_speed_and_says_it_is_slow(rtt, tmp_path, capsys):
    rtt["sb-1"] = five(2.4)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st), "--tries", "1"]) == 0
    assert len(FakeSandbox.created) == 1 and not FakeSandbox.created[0][2].terminated
    out = capsys.readouterr().out
    assert "ssh round trip: median 2.40 s of 5" in out and "that sandbox is slow (2.40 s" in out and "--tries 1: kept" in out
    assert json.loads(st.read_text())["sandbox_id"] == "sb-1"


def test_max_rtt_moves_the_limit_and_tries_below_1_is_refused(rtt, tmp_path, capsys):
    rtt["sb-1"] = five(2.4)
    assert mm.main(["up", "--state", str(tmp_path / "m.json"), "--max-rtt", "3"]) == 0
    assert len(FakeSandbox.created) == 1 and "normal is under 3 s" in capsys.readouterr().out
    assert mm.main(["up", "--state", str(tmp_path / "n.json"), "--tries", "0"]) == 1
    assert len(FakeSandbox.created) == 1 and "at least 1" in capsys.readouterr().err


def test_a_slow_sandbox_that_cannot_be_ended_stops_up_and_ends_what_it_can(rtt, tmp_path, capsys):
    rtt["sb-1"], rtt["sb-2"] = five(2.4), five(1.3)
    FakeSandbox.tunnels_hook = lambda: setattr(FakeSandbox, "fail_terminate", len(FakeSandbox.created) == 2)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 1
    err = capsys.readouterr().err
    assert "down --id sb-1" in err and "down --id sb-2" in err and json.loads(st.read_text())["sandbox_id"] == "sb-2"


def test_status_measures_the_round_trip(fake, tmp_path, monkeypatch, capsys):
    st = write_state(tmp_path)
    fake.live["sb-REAL"] = FakeSandbox("sb-REAL")
    calls = []
    monkeypatch.setattr(mm, "time_ssh", lambda state: calls.append(1) or 1.24)
    st.write_text(json.dumps({**json.loads(st.read_text()), "ends_at": "2999-01-01T00:00:00Z"}))
    assert mm.main(["status", "--state", str(st)]) == 0
    assert len(calls) == 5 and "ssh round trip: median 1.24 s of 5 (normal is under 1.8 s)" in capsys.readouterr().out


def test_time_ssh_times_the_bridges_clock_command_with_the_bridges_ssh_options(monkeypatch):
    seen = {}
    monkeypatch.setattr(mm.subprocess, "run", lambda argv, **kw: seen.update(argv=argv) or types.SimpleNamespace(returncode=0, stdout="1.0\n"))
    assert mm.time_ssh(STATE) >= 0
    argv = seen["argv"]
    assert argv[-3:] == ["python3", "-c", "'import time;print(time.time())'"] and argv[-4] == "root@r1.modal.host"
    assert "ConnectTimeout=10" in argv and "ConnectTimeout=15" not in argv and "BatchMode=yes" in argv
    assert all(f"-o {o}" in " ".join(argv) for o in mm.ssh_options(STATE))
    sys.path.insert(0, str(REPO / "tools" / "shared-bridge"))     # the same command and options as the bridge's own
    src = (REPO / "tools" / "shared-bridge" / "bridge.py").read_text()
    assert '"python3", "-c", "\'import time;print(time.time())\'"' in src and '"-o", "ConnectTimeout=10"' in src


def test_a_retry_that_fails_to_come_up_is_ended_and_the_working_sandbox_is_kept(rtt, tmp_path, capsys):
    rtt["sb-1"] = five(2.4)
    def hook():
        if len(FakeSandbox.created) == 2:
            raise ConnectionError("no tunnel")
    FakeSandbox.tunnels_hook = hook
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 0
    first, second = (c[2] for c in FakeSandbox.created)
    assert second.terminated and not first.terminated and first.detached and len(FakeSandbox.created) == 2
    out = capsys.readouterr().out
    assert "try 2 failed (the tunnel for port 22 did not come up in 2 minutes); keeping sb-1, ssh round trip median 2.40 s" in out
    state = json.loads(st.read_text())
    assert state["sandbox_id"] == "sb-1" and state["ready"] is True and "also_running" not in state
    assert files(tmp_path) == ["m.json", "m.json.key", "m.json.key.pub", "m.json.known_hosts"]


def test_up_fails_when_no_sandbox_ever_worked(rtt, tmp_path, capsys):
    FakeSandbox.tunnels_hook = lambda: (_ for _ in ()).throw(ConnectionError("no tunnel"))
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    assert FakeSandbox.created[0][2].terminated and files(tmp_path) == []


def test_down_ends_the_second_sandbox_up_left_running_and_status_and_list_name_it(rtt, tmp_path, capsys, monkeypatch):
    rtt["sb-1"], rtt["sb-2"] = five(2.4), five(1.3)
    FakeSandbox.tunnels_hook = lambda: setattr(FakeSandbox, "fail_terminate", len(FakeSandbox.created) == 2)
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 1
    state = json.loads(st.read_text())
    assert state["sandbox_id"] == "sb-2" and state["also_running"] == ["sb-1"]
    FakeSandbox.fail_terminate = False
    monkeypatch.setattr(mm, "time_ssh", lambda state: 1.2)
    capsys.readouterr()
    assert mm.main(["status", "--state", str(st)]) in (0, 2)
    assert "also running: sandbox sb-1" in capsys.readouterr().out
    assert mm.main(["list", "--state", str(st)]) == 0
    out = capsys.readouterr().out
    assert "sb-1" in out and "also running, named in the state file" in out and "the state file's sandbox" in out
    assert mm.main(["down", "--state", str(st)]) == 0
    out = capsys.readouterr().out
    assert all(c[2].terminated for c in FakeSandbox.created)
    assert "sandbox sb-2 terminated" in out and "sandbox sb-1 terminated (it was also running)" in out
    assert files(tmp_path) == ["m.json"] and "also_running" not in json.loads(st.read_text())


def test_down_that_cannot_end_the_second_sandbox_keeps_the_key_files(rtt, tmp_path, capsys):
    st = write_state(tmp_path, also_running=["sb-2"])
    fail = {"sb-2"}
    real = mm.terminate
    def terminate(m, sid, only_ours=False):
        if sid in fail:
            raise mm.MachineToolError(f"sandbox {sid} could not be ended")
        return real(m, sid, only_ours)
    mm.terminate, orig = terminate, mm.terminate
    try:
        assert mm.main(["down", "--state", str(st)]) == 1
    finally:
        mm.terminate = orig
    assert len(files(tmp_path)) == 4 and "ended_at" not in json.loads(st.read_text())


# ---- down, status, list ---------------------------------------------------------------------------------------------

def write_state(d, **extra):
    for f in ("m.json.key", "m.json.key.pub", "m.json.known_hosts"):
        (d / f).write_text("x")
    state = {"sandbox_id": "sb-REAL", "host": "h", "port": 1, "user": "root", "base": "/root/relate", "key": str(d / "m.json.key"),
             "known_hosts": str(d / "m.json.known_hosts"), "ends_at": "2026-12-05T12:00:00Z", **extra}
    (d / "m.json").write_text(json.dumps(state))
    return d / "m.json"


def test_down_ends_the_sandbox_then_deletes_the_keys_and_writes_ended_at(fake, tmp_path, capsys):
    st = write_state(tmp_path)
    assert mm.main(["down", "--state", str(st)]) == 0
    assert fake.live["sb-REAL"].terminated and files(tmp_path) == ["m.json"]
    assert "ended_at" in json.loads(st.read_text())


def test_down_whose_terminate_fails_changes_nothing_and_exits_1(fake, tmp_path, capsys):
    st = write_state(tmp_path)
    FakeSandbox.fail_terminate = True
    assert mm.main(["down", "--state", str(st)]) == 1
    assert "ended_at" not in json.loads(st.read_text()) and len(files(tmp_path)) == 4
    assert "may still be running" in capsys.readouterr().err
    assert mm.main(["down", "--state", str(st)]) == 1          # a second down still tries, it does not trust the file


def test_down_of_a_sandbox_modal_says_has_stopped_is_done(fake, tmp_path):
    st = write_state(tmp_path)
    FakeSandbox.fail_terminate = True
    fake.live["sb-REAL"] = FakeSandbox("sb-REAL")
    fake.live["sb-REAL"].code = 0
    assert mm.main(["down", "--state", str(st)]) == 0


def test_down_by_id_needs_no_state_file_for_a_sandbox_of_this_tool(fake, tmp_path, capsys):
    fake.live["sb-escaped"] = FakeSandbox("sb-escaped")
    fake.live["sb-escaped"].tags = {"tool": mm.APP_NAME}
    assert mm.main(["down", "--id", "sb-escaped"]) == 0
    assert fake.live["sb-escaped"].terminated and "sb-escaped" in capsys.readouterr().out


@pytest.mark.parametrize("tags", [{"project": "village-life"}, {}])
def test_down_by_id_refuses_a_sandbox_this_tool_did_not_make(fake, tmp_path, capsys, tags):
    other = fake.live["sb-other"] = FakeSandbox("sb-other")
    other.tags = tags
    assert mm.main(["down", "--id", "sb-other"]) == 1
    assert not other.terminated and "not made by this tool" in capsys.readouterr().err


def test_down_treats_a_sandbox_modal_no_longer_knows_as_ended(fake, tmp_path, capsys):
    st = write_state(tmp_path)
    fake.gone.add("sb-REAL")
    assert mm.main(["down", "--state", str(st)]) == 0
    assert "ended_at" in json.loads(st.read_text()) and files(tmp_path) == ["m.json"]
    assert mm.main(["down", "--id", "sb-REAL"]) == 0           # by id too: nothing to end
    assert "not known to Modal" in capsys.readouterr().out


def test_up_after_a_down_moves_the_ended_record_aside_and_works(fake, tmp_path, capsys):
    st = tmp_path / "m.json"
    assert mm.main(["up", "--state", str(st)]) == 0
    assert mm.main(["up", "--state", str(st)]) == 1               # a running machine's file is not touched
    assert json.loads(st.read_text())["ready"] is True
    assert mm.main(["down", "--state", str(st)]) == 0
    assert mm.main(["up", "--state", str(st)]) == 0
    assert json.loads(st.read_text())["ready"] is True and "ended_at" not in json.loads(st.read_text())
    aside = [f for f in files(tmp_path) if f.startswith("m.") and f.endswith(".json") and f != "m.json"]
    assert len(aside) == 1 and "ended_at" in json.loads((tmp_path / aside[0]).read_text())


def test_up_never_deletes_key_files_that_were_there_before(fake, tmp_path, capsys):
    (tmp_path / "m.json.key").write_text("OLD")
    (tmp_path / "m.json.key.pub").write_text("OLDPUB")
    assert mm.main(["up", "--state", str(tmp_path / "m.json")]) == 1
    assert "exists already" in capsys.readouterr().err
    assert (tmp_path / "m.json.key").read_text() == "OLD" and (tmp_path / "m.json.key.pub").read_text() == "OLDPUB"
    assert not FakeSandbox.created


def test_the_sandbox_is_tagged_when_it_is_created(fake, tmp_path):
    mm.main(["up", "--state", str(tmp_path / "m.json")])
    tags = FakeSandbox.created[0][1]["tags"]
    assert tags["tool"] == mm.APP_NAME and tags["made_at"] and tags["ends_at"]


def test_down_with_a_missing_state_file_says_so(tmp_path, capsys):
    assert mm.main(["down", "--state", str(tmp_path / "none.json")]) == 1
    assert "run `up` first" in capsys.readouterr().err


def test_status_asks_modal_even_when_the_file_says_ended(fake, tmp_path, capsys):
    st = write_state(tmp_path, ended_at="2026-12-05T10:00:00Z")
    assert mm.main(["status", "--state", str(st)]) == 2
    out = capsys.readouterr().out
    assert "Modal shows it running" in out


def test_list_shows_running_sandboxes_of_this_tool_with_their_age(fake, capsys):
    a = FakeSandbox("sb-A")
    a.tags = {"tool": mm.APP_NAME, "made_at": "2026-12-05T09:00:00Z", "ends_at": "2026-12-05T13:00:00Z"}
    done = FakeSandbox("sb-B")
    done.tags, done.code = a.tags, 0
    fake.live.update({"sb-A": a, "sb-B": done})
    assert mm.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "sb-A" in out and "minutes old" in out and "sb-B" not in out


# ---- install-claude ---------------------------------------------------------------------------------------------------

class LocalSandbox:
    """Runs each script with bash here, with /root and /usr/local/bin moved under a scratch folder and the installer
    replaced by one laid out like Claude's native one (a versioned file and a link in ~/.local/bin)."""

    def __init__(self, R):
        self.R, self.scripts, self.stdins = R, [], []
        (R / "usr/local/bin").mkdir(parents=True, exist_ok=True)
        (R / "root").mkdir(exist_ok=True)

    def poll(self):
        return None

    def remap(self, s):
        R = self.R
        install = (f"mkdir -p {R}/root/.local/share/claude/versions {R}/root/.local/bin; "
                   f"printf '#!/bin/sh\\necho \"9.9.9 (Claude Code)\"\\n' > {R}/root/.local/share/claude/versions/9.9.9; "
                   f"chmod 755 {R}/root/.local/share/claude/versions/9.9.9; ln -sfn {R}/root/.local/share/claude/versions/9.9.9 {R}/root/.local/bin/claude")
        s = s.replace("/usr/local/bin/", f"{R}/usr/local/bin/").replace("/root/", f"{R}/root/")
        s = s.replace("curl -fsSL https://claude.ai/install.sh | bash", install)
        return f"{R}/usr/local/bin/claude --version" if s.strip() == "claude --version" else s

    def exec(self, *argv, timeout=None):
        assert argv[:2] == ("bash", "-lc")
        self.scripts.append(argv[2])
        sb = self
        script = self.remap(argv[2])

        class P:
            stdin = types.SimpleNamespace(buf=io.BytesIO(), write=lambda s, b: None, write_eof=lambda s: None, drain=lambda s: None)
            done = None

            def __init__(p):
                p.stdin = types.SimpleNamespace(write=lambda b: p.buf.write(b), write_eof=lambda: None, drain=lambda: None)
                p.buf = io.BytesIO()

            def run(p):
                if p.done is None:
                    p.done = subprocess.run(["bash", "-c", script], input=p.buf.getvalue(), capture_output=True, timeout=10)
                    sb.stdins.append(p.buf.getvalue())
                return p.done

            @property
            def stdout(p):
                return FakeStream(p.run().stdout.decode())

            @property
            def stderr(p):
                return FakeStream(p.run().stderr.decode())

            @property
            def returncode(p):
                return p.run().returncode

            def wait(p):
                p.run()
        return P()


TOKEN = "sk-ant-oat01-FAKETOKENFAKETOKEN"


@pytest.fixture
def local_sb(monkeypatch, tmp_path):
    sb = LocalSandbox(tmp_path / "sbx")
    monkeypatch.setattr(mm, "modal", lambda: types.SimpleNamespace(Sandbox=types.SimpleNamespace(from_id=lambda i: sb)))
    (tmp_path / "m.json").write_text(json.dumps({"sandbox_id": "sb-x"}))
    sb.state = str(tmp_path / "m.json")
    return sb


def install(sb, monkeypatch, token):
    monkeypatch.setattr(mm.getpass, "getpass", lambda prompt="": token)
    return mm.main(["install-claude", "--state", sb.state, "--no-token"] if token is None else ["install-claude", "--state", sb.state])


def version(sb):
    return subprocess.run([str(sb.R / "usr/local/bin/claude"), "--version"], capture_output=True, text=True, timeout=5).stdout.strip()


def test_install_claude_without_a_token_links_claude_and_it_runs(local_sb, monkeypatch, capsys):
    assert install(local_sb, monkeypatch, None) == 0
    assert (local_sb.R / "usr/local/bin/claude").is_symlink() and version(local_sb) == "9.9.9 (Claude Code)"
    assert not (local_sb.R / "root/.relate-claude-token").exists()


def test_the_token_goes_by_stdin_only_into_a_file_and_a_wrapper(local_sb, monkeypatch, capsys):
    assert install(local_sb, monkeypatch, TOKEN) == 0
    assert not any(TOKEN in s for s in local_sb.scripts)                     # in no script, so no argument
    assert TOKEN.encode() in local_sb.stdins
    tok = local_sb.R / "root/.relate-claude-token"
    assert tok.read_text() == TOKEN and stat.S_IMODE(tok.stat().st_mode) == 0o600
    claude = local_sb.R / "usr/local/bin/claude"
    assert not claude.is_symlink() and claude.read_text().startswith("#!/bin/sh\n") and ".relate-claude-token" in claude.read_text()
    assert version(local_sb) == "9.9.9 (Claude Code)"
    assert TOKEN not in capsys.readouterr().out


def test_install_claude_twice_in_any_order_leaves_a_working_claude(local_sb, monkeypatch, capsys):
    versioned = local_sb.R / "root/.local/share/claude/versions/9.9.9"
    for order in ([None, TOKEN], [TOKEN, None], [None, None], [TOKEN, TOKEN], [None, TOKEN, None, TOKEN]):
        for tok in order:
            assert install(local_sb, monkeypatch, tok) == 0
            assert version(local_sb) == "9.9.9 (Claude Code)", (order, tok)
            assert "#!/bin/sh\necho" in versioned.read_text()              # the real binary was never overwritten
            has_token = (local_sb.R / "root/.relate-claude-token").exists()
            assert has_token == bool(tok)
            assert (local_sb.R / "usr/local/bin/claude").is_symlink() == (not tok)


def test_install_claude_asks_with_getpass_not_the_environment(local_sb, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "from-the-environment")
    asked = []
    monkeypatch.setattr(mm.getpass, "getpass", lambda prompt="": asked.append(prompt) or "")
    assert mm.main(["install-claude", "--state", local_sb.state]) == 0
    assert asked and not (local_sb.R / "root/.relate-claude-token").exists()


def test_install_claude_from_the_keychain_asks_nothing_and_sends_the_token_by_stdin(local_sb, monkeypatch, capsys):
    def no_prompt(prompt=""):
        raise AssertionError("a token taken from the Keychain is never asked for")
    monkeypatch.setattr(mm.getpass, "getpass", no_prompt)
    monkeypatch.setattr(mm, "read_keychain_token", lambda: TOKEN)
    assert mm.main(["install-claude", "--state", local_sb.state, "--token-from-keychain"]) == 0
    assert not any(TOKEN in s for s in local_sb.scripts) and TOKEN.encode() in local_sb.stdins
    assert (local_sb.R / "root/.relate-claude-token").read_text() == TOKEN and TOKEN not in capsys.readouterr().out


def test_install_claude_from_the_keychain_with_no_token_stored_stops_and_changes_nothing(local_sb, monkeypatch, capsys):
    monkeypatch.setattr(mm, "read_keychain_token", lambda: None)
    assert mm.main(["install-claude", "--state", local_sb.state, "--token-from-keychain"]) == 1
    assert "claude_token.py store" in capsys.readouterr().err and not local_sb.scripts


def test_token_from_keychain_and_no_token_cannot_be_given_together(local_sb):
    with pytest.raises(SystemExit):
        mm.main(["install-claude", "--state", local_sb.state, "--token-from-keychain", "--no-token"])



def test_the_wrapper_leaves_the_token_as_the_only_way_in(local_sb, monkeypatch, tmp_path):
    assert install(local_sb, monkeypatch, TOKEN) == 0
    probe = local_sb.R / "root/.local/bin/claude"
    probe.unlink()
    probe.write_text('#!/bin/sh\necho "token=${CLAUDE_CODE_OAUTH_TOKEN:-none} key=${ANTHROPIC_API_KEY:-none} foundry=${CLAUDE_CODE_USE_FOUNDRY:-none} '
                     'cc=${CLAUDECODE:-none} entry=${CLAUDE_CODE_ENTRYPOINT:-none}"\n')
    probe.chmod(0o755)
    out = subprocess.run([str(local_sb.R / "usr/local/bin/claude")], capture_output=True, text=True, timeout=10,
                         env={**os.environ, "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_USE_FOUNDRY": "1", "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "desktop",
                              "CLAUDE_CODE_OAUTH_TOKEN": "someone-elses"})
    assert out.stdout.strip() == f"token={TOKEN} key=none foundry=none cc=none entry=none"
