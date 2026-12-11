"""The desktop app's join helpers: `python -m gatekeeper.desktop switches | parse-line | invites LOGIN | set-aside HOME`
(HOME in a temporary folder, no process but those and one stand-in `up`). The node side (desktop/joinrun.js) is read by
desktop/test/joinrun.test.js."""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gatekeeper import copy as copy_mod, hooks, invitecodes, keys, start
from gatekeeper.name import PRODUCT_NAME

import test_always_on

ROOT = Path(__file__).resolve().parent.parent
KINDS = ROOT / "kinds" / "team.toml"
KINDS_SHA = hashlib.sha256(KINDS.read_bytes()).hexdigest()
OWNER_PUBLIC = keys.generate_keypair()[1]
LOGIN = "Emma-GH"


def run_desktop(home: Path, *args: str, stdin: bytes = b"", on: str | None = "join_paths", env: dict | None = None):
    """Run the subcommand with HOME in `home`. `on` is RELATE_SWITCHES_ON for the run (None leaves the
    `join_paths_off` fixture's environment as it is)."""
    base = dict(env if env is not None else test_always_on.ENV)
    base["HOME"] = str(home)
    if on is not None:
        base["RELATE_SWITCHES_ON"] = on
    return subprocess.run([sys.executable, "-m", "gatekeeper.desktop", *args], env=base, input=stdin, capture_output=True, timeout=120)


def answer(run) -> dict:
    assert run.returncode == 0, run.stderr.decode()
    return json.loads(run.stdout)


def homes_root(home: Path) -> Path:
    return home / ".local" / "share" / PRODUCT_NAME


def code_for(copy="emma-laptop", invite="0123456789abcdef", kinds=KINDS_SHA):
    return invitecodes.make_code(OWNER_PUBLIC, kinds, copy, invite)


# ---- switches ------------------------------------------------------------------------------------------

def test_switches_reflect_the_environment(tmp_path, join_paths_off):
    off = answer(run_desktop(tmp_path, "switches", on=""))
    assert off["join_paths"] is False
    on = answer(run_desktop(tmp_path, "switches", on="join_paths"))
    assert on["join_paths"] is True
    assert on.keys() == off.keys()


# ---- parse-line ----------------------------------------------------------------------------------------

def test_parse_line_accepts_a_bare_code_a_join_line_and_an_install_line(tmp_path):
    code = code_for()
    bare = answer(run_desktop(tmp_path, "parse-line", stdin=code.encode()))
    assert bare["ok"] is True and bare["code"] == code and bare["github"] is None and bare["person"] is None
    line = answer(run_desktop(tmp_path, "parse-line", stdin=f"join {code} --github {LOGIN} --person emma\n".encode()))
    assert (line["ok"], line["code"], line["github"], line["person"]) == (True, code, LOGIN, "emma")
    install = f"curl -fsSL {invitecodes.INSTALL_URL} | bash -s -- --join {code} --github {LOGIN} --person emma"
    got = answer(run_desktop(tmp_path, "parse-line", stdin=install.encode()))
    assert (got["ok"], got["code"], got["github"], got["person"]) == (True, code, LOGIN, "emma")
    assert "copy" in got and got["owner"] is None
    named = answer(run_desktop(tmp_path, "parse-line", stdin=invitecodes.make_code(
        keys.generate_keypair()[1], "0" * 64, "emma-laptop", "0123456789abcdef",
        release="v1.0.0", owner_copy="jonathan-laptop").encode()))
    assert named["ok"] is True and named["owner"] == "jonathan"


def test_parse_line_refuses_a_shell_line_and_an_overlong_one_with_exit_0(tmp_path):
    code = code_for()
    shell = answer(run_desktop(tmp_path, "parse-line", stdin=f"join {code}; rm -rf ~".encode()))
    assert shell["ok"] is False and isinstance(shell["reason"], str) and shell["reason"]
    sub = answer(run_desktop(tmp_path, "parse-line", stdin=f"join {code} $(whoami)".encode()))
    assert sub["ok"] is False
    long = answer(run_desktop(tmp_path, "parse-line", stdin=(code + " " * 5000 + "x").encode()))
    assert long == {"ok": False, "reason": invitecodes.LINE_WORDS["long"]}
    huge = answer(run_desktop(tmp_path, "parse-line", stdin=b"x" * 1_000_000))
    assert huge["ok"] is False
    empty = answer(run_desktop(tmp_path, "parse-line", stdin=b""))
    assert empty == {"ok": False, "reason": invitecodes.LINE_WORDS["empty"]}
    binary = answer(run_desktop(tmp_path, "parse-line", stdin=b"\xff\xfe"))
    assert binary["ok"] is False


# ---- invites -------------------------------------------------------------------------------------------

def publish(shared: Path, login=LOGIN, kinds=KINDS_SHA, invite="0123456789abcdef", made="2026-12-09T10:00:00Z"):
    code = code_for(invite=invite, kinds=kinds)
    entry = {"github": login, "person": "emma", "invite": invite, "created_at": made}
    return code, invitecodes.publish_invite(shared, code, entry, "jonathan")


def test_invites_with_the_switch_off_makes_and_lists_nothing(tmp_path, join_paths_off):
    got = answer(run_desktop(tmp_path, "invites", LOGIN, on=None))
    assert got == {"on": False, "shared": None, "invites": []}
    assert not homes_root(tmp_path).exists()


def test_invites_finds_a_published_invite_for_the_login_in_any_case(tmp_path):
    shared = homes_root(tmp_path) / "no-project" / "shared"
    shared.mkdir(parents=True)
    code, _path = publish(shared)
    got = answer(run_desktop(tmp_path, "invites", "emma-gh"))
    assert got["on"] is True and got["shared"] == str(shared) and "reason" not in got
    assert [i["code"] for i in got["invites"]] == [code]
    assert got["invites"][0]["github"] == LOGIN and got["invites"][0]["person"] == "emma"
    assert answer(run_desktop(tmp_path, "invites", "EMMA-GH"))["invites"][0]["code"] == code
    assert answer(run_desktop(tmp_path, "invites", "someone-else"))["invites"] == []


def test_invites_skips_an_invite_for_other_kinds_and_makes_the_shared_folder(tmp_path):
    got = answer(run_desktop(tmp_path, "invites", LOGIN))
    shared = homes_root(tmp_path) / "no-project" / "shared"
    assert got == {"on": True, "shared": str(shared), "invites": []}
    assert shared.is_dir() and (shared.parent.stat().st_mode & 0o777) == 0o700
    publish(shared, kinds="b" * 64)
    assert answer(run_desktop(tmp_path, "invites", LOGIN))["invites"] == []


def test_invites_with_a_bad_login_answers_a_reason(tmp_path):
    got = answer(run_desktop(tmp_path, "invites", "not a login"))
    assert got["on"] is True and got["invites"] == [] and got["reason"] and got["shared"].startswith(str(tmp_path))


# ---- homes lists a no-project joiner ---------------------------------------------------------------

def test_homes_lists_a_no_project_joiner_with_a_null_project(tmp_path):
    home = homes_root(tmp_path) / "no-project"
    (home / "copy").mkdir(parents=True)
    (home / "join.json").write_text(json.dumps({"version": 1, "role": "joiner", "project": None, "person": None}))
    found = answer(run_desktop(tmp_path, "homes"))
    assert found == [{"kind": "join", "project": None, "person": None, "copy_dir": str(home / "copy"),
                      "home": str(home), "port": None}]


# ---- set-aside -----------------------------------------------------------------------------------------

def joiner_home(tmp_path: Path, name="no-project", role="joiner", helper="emma-laptop-helper", slip=False) -> Path:
    """A joiner home with a real copy; `slip` installs the owner's helper slip in it."""
    home = homes_root(tmp_path) / name
    home.mkdir(parents=True)
    owner_private, owner_public = keys.generate_keypair()
    pub = tmp_path / "owner.pub"
    keys.save_public_key(owner_public, pub)
    folder = copy_mod.init_copy(home / "copy", "emma-laptop", pub, KINDS)
    (home / "shared").mkdir()
    (home / "shared" / "keep.txt").write_text("shared stays")
    (home / "join.json").write_text(json.dumps({"version": 1, "role": role, "project": None, "person": None,
                                                "helper": helper, "copy": "emma-laptop"}))
    if slip:
        from gatekeeper import slips
        copy = copy_mod.Copy.open(folder)
        _priv, carrier = keys.generate_keypair()
        path = tmp_path / "helper.toml"
        path.write_bytes(start.helper_slip_text(helper, keys.public_key_b64(carrier), "emma-laptop", hooks.SLIP_LINES))
        slips.sign_slip(path, owner_private, copy.kinds)
        copy_mod.install_slip(copy, path.read_bytes(), (tmp_path / "helper.toml.sig").read_text())
    return home


def test_set_aside_moves_an_unadmitted_joiners_copy_and_join_json(tmp_path):
    home = joiner_home(tmp_path)
    got = answer(run_desktop(tmp_path, "set-aside", str(home)))
    assert got["ok"] is True and len(got["moved"]) == 2
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    names = sorted(p.name for p in home.iterdir())
    assert names == sorted(["shared", Path(got["moved"][0]).name, Path(got["moved"][1]).name])
    assert any(n.startswith(f"copy.set-aside-{stamp}") and n.endswith("Z") for n in names)
    assert any(n.startswith(f"join.set-aside-{stamp}") and n.endswith("Z.json") for n in names)
    assert not (home / "copy").exists() and not (home / "join.json").exists()
    assert (home / "shared" / "keep.txt").read_text() == "shared stays"
    assert any(Path(got["moved"][0]).iterdir())   # the copy's own files went with it


def test_set_aside_refuses_an_admitted_home(tmp_path):
    home = joiner_home(tmp_path, slip=True)
    got = answer(run_desktop(tmp_path, "set-aside", str(home)))
    assert got["ok"] is False and got["reason"]
    assert (home / "copy").is_dir() and (home / "join.json").is_file()


def test_set_aside_refuses_an_owners_home_and_a_folder_that_is_not_a_home(tmp_path):
    home = joiner_home(tmp_path, name="team-1a2b3c4d", role="owner")
    got = answer(run_desktop(tmp_path, "set-aside", str(home)))
    assert got["ok"] is False
    assert (home / "copy").is_dir() and (home / "join.json").is_file()
    started = joiner_home(tmp_path, name="started-1")
    (started / "start.json").write_text(json.dumps({"project": "/p", "person": "jonathan", "port": 8771}))
    assert answer(run_desktop(tmp_path, "set-aside", str(started)))["ok"] is False
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "join.json").write_text(json.dumps({"role": "joiner"}))
    assert answer(run_desktop(tmp_path, "set-aside", str(outside)))["ok"] is False
    assert (outside / "join.json").is_file()
    assert answer(run_desktop(tmp_path, "set-aside", str(homes_root(tmp_path) / "missing")))["ok"] is False


def write_up_state(home: Path, pid: int):
    (home / "copy" / "state.json").write_text(json.dumps({"up": True, "pid": pid}))


def test_set_aside_refuses_a_home_whose_up_runs_and_ignores_a_fake_pid(tmp_path):
    home = joiner_home(tmp_path)
    # a recorded pid that is not `up` counts as not running: this process is not `gatekeeper up <copy> --shared`
    write_up_state(home, os.getpid())
    assert answer(run_desktop(tmp_path, "set-aside", str(home)))["ok"] is True
    home2 = joiner_home(tmp_path, name="second-home")
    # a stand-in whose command line is the one the stop rule looks for
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "gatekeeper", "up", str(home2 / "copy"), "--shared", str(home2 / "shared")])
    try:
        write_up_state(home2, child.pid)
        assert start.up_pid(home2 / "copy") == child.pid
        got = answer(run_desktop(tmp_path, "set-aside", str(home2)))
        assert got["ok"] is False and "up" in got["reason"]
        assert (home2 / "copy").is_dir() and (home2 / "join.json").is_file()
    finally:
        child.terminate()
        child.wait(timeout=10)
