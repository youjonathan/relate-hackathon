"""tools/real-session/modal_machine.py: the pieces that need no Modal and no network (the Sandbox itself is tried by hand,
with `up`, in the trial the README names)."""

import importlib.util
import json
import os
import shlex
import stat
import subprocess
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
    import sys
    sys.path.insert(0, str(REPO / "tools" / "real-session"))
    import machines
    assert machines.parse_other(mm.other_arg(STATE)) == ("ssh", "root@r1.modal.host", Path("/root/relate"))
    argv = machines.ssh_base(mm.ssh_options(STATE))
    assert argv[-2:] == ["-o", "StrictHostKeyChecking=accept-new"]


def test_sshd_takes_only_the_key():
    cmd = mm.sshd_command("ssh-ed25519 AAAA test")
    script = cmd[2]
    for must in ("PasswordAuthentication=no", "KbdInteractiveAuthentication=no", "PermitRootLogin=prohibit-password",
                 "AuthenticationMethods=publickey", "-D", "AllowUsers=root"):
        assert must in script
    assert cmd[-1] == "ssh-ed25519 AAAA test" and "AAAA" not in script     # the key travels as an argument
    assert subprocess.run(["bash", "-n", "-c", script]).returncode == 0


def test_make_key_makes_a_private_key_mode_600_and_refuses_to_overwrite(tmp_path):
    key = tmp_path / "m.json.key"
    mm.make_key(key)
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600 and Path(str(key) + ".pub").read_text().startswith("ssh-ed25519 ")
    with pytest.raises(mm.MachineToolError):
        mm.make_key(key)


def test_hours_over_the_limit_and_a_used_state_file_are_refused(tmp_path, capsys):
    assert mm.main(["up", "--state", str(tmp_path / "s.json"), "--hours", "24"]) == 1
    assert "--hours" in capsys.readouterr().err
    (tmp_path / "s.json").write_text("{}")
    assert mm.main(["up", "--state", str(tmp_path / "s.json")]) == 1
    assert "exists already" in capsys.readouterr().err


def test_down_with_a_missing_state_file_says_so(tmp_path, capsys):
    assert mm.main(["status", "--state", str(tmp_path / "none.json")]) == 1
    assert "run `up` first" in capsys.readouterr().err


def test_the_defaults_are_small():
    a = mm.build_parser().parse_args(["up", "--state", "x"])
    assert (a.hours, a.cpu, a.memory) == (4, 2, 4096) and mm.MAX_HOURS == 23
