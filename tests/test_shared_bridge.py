"""The shared-folder bridge (tools/shared-bridge/bridge.py): local mode, plus ssh when this machine allows it."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parent.parent / "tools" / "shared-bridge" / "bridge.py"
SLIP = "helper-a.v1.abcdef0123.toml"


def run(local, remote, mine="alpha", *extra, once=True, timeout=60):
    cmd = [sys.executable, str(BRIDGE), str(local), str(remote), "--mine", mine, *extra]
    if once:
        cmd.append("--once")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def put(root, name, data=b"x"):
    p = Path(root) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


@pytest.fixture
def sides(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    return a, b


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


def test_jsonl_travels_only_from_its_own_side(sides):
    a, b = sides
    put(a, "alpha.jsonl", "mine\n")
    put(b, "beta.jsonl", "theirs\n")
    put(b, "alpha.jsonl", "stale copy on the wrong side\n")
    put(a, "beta.jsonl", "forged on the wrong side\n")
    r = run(a, b)
    assert r.returncode == 0, r.stderr
    assert (b / "alpha.jsonl").read_text() == "mine\n"
    assert (a / "beta.jsonl").read_text() == "theirs\n"


def test_slip_pair_travels_both_ways_and_is_never_replaced(sides, tmp_path):
    a, b = sides
    put(a, f"slips/{SLIP}", "one")
    put(a, f"slips/{SLIP}.sig", "sig1")
    put(b, "slips/helper-b.v2.00ff.toml", "two")
    log = tmp_path / "log"
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert (b / "slips" / SLIP).read_text() == "one"
    assert (b / "slips" / (SLIP + ".sig")).read_text() == "sig1"
    assert (a / "slips" / "helper-b.v2.00ff.toml").read_text() == "two"
    put(b, f"slips/{SLIP}", "CHANGED")
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert (b / "slips" / SLIP).read_text() == "CHANGED"
    assert (a / "slips" / SLIP).read_text() == "one"
    assert any("differs" in x.get("warning", "") for x in lines(log))


def test_join_travels_from_its_copys_side_and_a_rewrite_replaces_it(sides):
    a, b = sides
    put(a, "joins/alpha.json", '{"v": 1}')
    put(b, "joins/beta.json", '{"b": 1}')
    assert run(a, b).returncode == 0
    assert (b / "joins" / "alpha.json").read_text() == '{"v": 1}'
    assert (a / "joins" / "beta.json").read_text() == '{"b": 1}'
    put(a, "joins/alpha.json", '{"v": 2}')
    put(b, "joins/beta.json", '{"b": 2}')
    assert run(a, b).returncode == 0
    assert (b / "joins" / "alpha.json").read_text() == '{"v": 2}'
    assert (a / "joins" / "beta.json").read_text() == '{"b": 2}'


def test_planted_join_on_the_other_side_does_not_travel_back(sides):
    a, b = sides
    put(a, "joins/alpha.json", '{"real": 1}')
    put(b, "joins/alpha.json", '{"planted": 1}')
    put(b, "joins/beta.json", '{"real": 1}')
    put(a, "joins/beta.json", '{"planted": 1}')
    assert run(a, b).returncode == 0
    assert (a / "joins" / "alpha.json").read_text() == '{"real": 1}'
    assert (b / "joins" / "alpha.json").read_text() == '{"real": 1}'  # the real one replaces the planted one
    assert (b / "joins" / "beta.json").read_text() == '{"real": 1}'
    assert (a / "joins" / "beta.json").read_text() == '{"real": 1}'


def test_missing_rsync_is_said_plainly(sides, tmp_path):
    a, b = sides
    put(a, "alpha.jsonl", "mine\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "ssh").write_text('#!/bin/sh\nwhile [ "$1" = "-o" ]; do shift 2; done\nshift\nexec /bin/sh -c "$*"\n')
    (fake / "ssh").chmod(0o755)
    (fake / "python3").symlink_to(sys.executable)
    env = {**os.environ, "PATH": str(fake)}  # a PATH with no rsync on it
    log = tmp_path / "log"
    cmd = [sys.executable, str(BRIDGE), str(a), f"fakehost:{b}", "--mine", "alpha", "--once", "--log", str(log)]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "rsync is not installed" in r.stderr
    assert any("rsync is not installed" in x.get("warning", "") for x in lines(log))


def test_other_files_folders_and_symlinks_do_not_travel(sides, tmp_path):
    a, b = sides
    put(a, "notes.txt")
    put(a, "alpha.jsonl.bak")
    put(a, "Bad_Name.jsonl")
    put(a, "other/alpha.jsonl")
    put(a, "slips/readme.txt")
    put(a, "slips/sub/x.v1.ab.toml")
    put(a, "joins/alpha.json.tmp")
    put(tmp_path, "outside.jsonl", "secret")
    os.symlink(tmp_path / "outside.jsonl", a / "alpha.jsonl")
    os.symlink(tmp_path / "outside.jsonl", a / "slips" / "link.v1.ab.toml")
    (a / "gone.jsonl").mkdir()
    assert run(a, b).returncode == 0
    assert sorted(p.relative_to(b).as_posix() for p in b.rglob("*")) == [] 


def test_linked_slips_folder_is_not_followed(sides, tmp_path):
    a, b = sides
    real = tmp_path / "real"
    put(real, f"{SLIP}", "x")
    os.symlink(real, a / "slips")
    assert run(a, b).returncode == 0
    assert not (b / "slips" / SLIP).exists()


INVITE = "emma-github.0123456789abcdef.json"


def test_invite_travels_both_ways_and_is_never_replaced(sides, tmp_path):
    a, b = sides
    put(a, f"invites/{INVITE}", '{"one": 1}')
    put(b, "invites/jonathan-1.fedcba9876543210.json", '{"two": 2}')
    log = tmp_path / "log"
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert (b / "invites" / INVITE).read_text() == '{"one": 1}'
    assert (a / "invites" / "jonathan-1.fedcba9876543210.json").read_text() == '{"two": 2}'
    put(b, f"invites/{INVITE}", '{"CHANGED": 1}')
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert (b / "invites" / INVITE).read_text() == '{"CHANGED": 1}'
    assert (a / "invites" / INVITE).read_text() == '{"one": 1}'
    assert any("differs" in x.get("warning", "") for x in lines(log))
    assert (a / "invites" / INVITE).read_text() == '{"one": 1}' and (b / "invites" / INVITE).read_text() == '{"CHANGED": 1}'


def test_bad_invite_names_folders_and_links_do_not_travel(sides, tmp_path):
    a, b = sides
    bad = [
        "Emma.0123456789abcdef.json",         # capital
        "emma_x.0123456789abcdef.json",       # underscore
        "emma--x.0123456789abcdef.json",      # double hyphen
        "-emma.0123456789abcdef.json",        # leading hyphen
        "emma-.0123456789abcdef.json",        # trailing hyphen
        "emma.0123456789abcde.json",          # 15 hex
        "emma.0123456789abcdef0.json",        # 17 hex
        "emma.0123456789ABCDEF.json",         # capital hex
        "emma.0123456789abcdef.json.tmp",
        "emma.json",
        f"{'a' * 40}.0123456789abcdef.json",  # login of 40
        "sub/emma.0123456789abcdef.json",     # folder inside invites/
    ]
    for n in bad:
        put(a, f"invites/{n}")
    put(tmp_path, "outside.json", "secret")
    os.symlink(tmp_path / "outside.json", a / "invites" / "link.0123456789abcdef.json")
    put(a, f"invites/{'a' * 39}.0123456789abcdef.json", "ok")  # 39 is allowed
    assert run(a, b).returncode == 0
    assert sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file()) == [f"invites/{'a' * 39}.0123456789abcdef.json"]


def test_linked_invites_folder_is_not_followed(sides, tmp_path):
    a, b = sides
    real = tmp_path / "real"
    put(real, INVITE, "x")
    os.symlink(real, a / "invites")
    assert run(a, b).returncode == 0
    assert not (b / "invites").exists()


@pytest.mark.parametrize("name", ["copy.toml", "keys", "start.json"])
def test_copy_or_home_is_refused(sides, name):
    a, b = sides
    for side in (a, b):
        if name == "keys":
            (side / name).mkdir()
        else:
            put(side, name)
        r = run(a, b) if side is a else run(b, a)
        assert r.returncode == 1 and "refused" in r.stderr
        r = run(a, b)
        assert r.returncode == 1
        if side is a:
            (a / name).unlink() if name != "keys" else (a / name).rmdir()


def test_not_a_folder_is_refused(sides, tmp_path):
    a, b = sides
    r = run(a, tmp_path / "missing")
    assert r.returncode == 1 and "not a folder" in r.stderr


def test_once_prints_pid_and_log_lines_parse(sides, tmp_path):
    a, b = sides
    put(a, "alpha.jsonl", "abc\n")
    log = tmp_path / "log"
    r = run(a, b, "alpha", "--log", str(log))
    assert r.returncode == 0 and r.stdout.startswith("pid ")
    recs = lines(log)
    rnd = [x for x in recs if x["event"] == "round"][0]
    assert rnd["pushed"] == 1 and rnd["pulled"] == 0 and rnd["bytes"] == 4 and rnd["t"].endswith("Z")
    clk = [x for x in recs if x["event"] == "clock"][0]
    assert clk["offset_s"] == 0.0 and "local" in clk["note"]
    assert not list(b.glob(".*"))  # no temporary files left behind


def test_stops_on_sigterm_and_survives_a_vanished_side(sides, tmp_path):
    a, b = sides
    log = tmp_path / "log"
    proc = subprocess.Popen([sys.executable, str(BRIDGE), str(a), str(b), "--mine", "alpha", "--every", "0.2",
                             "--log", str(log)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().startswith("pid ")
        import time
        time.sleep(0.5)
        b.rename(tmp_path / "b-away")
        time.sleep(0.8)
        assert proc.poll() is None
    finally:
        proc.terminate()
        assert proc.wait(timeout=10) == 0
    assert any("failed" in x.get("warning", "") for x in lines(log))


def _ssh_ok():
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", "localhost", "true"],
                              capture_output=True, timeout=10).returncode == 0
    except Exception:
        return False


@pytest.mark.skipif(not _ssh_ok(), reason="ssh -o BatchMode=yes -o ConnectTimeout=3 localhost true does not succeed here")
def test_over_ssh_to_localhost(sides, tmp_path):
    a, b = sides
    put(a, "alpha.jsonl", "mine\n")
    put(b, "beta.jsonl", "theirs\n")
    put(a, f"slips/{SLIP}", "one")
    log = tmp_path / "log"
    r = run(a, f"localhost:{b}", "alpha", "--log", str(log))
    assert r.returncode == 0, r.stderr
    assert (b / "alpha.jsonl").read_text() == "mine\n"
    assert (a / "beta.jsonl").read_text() == "theirs\n"
    assert (b / "slips" / SLIP).read_text() == "one"
    clk = [x for x in lines(log) if x["event"] == "clock"][0]
    assert abs(clk["offset_s"]) < 5 and clk["rtt_s"] > 0


@pytest.mark.skipif(not shutil.which("rsync"), reason="rsync is not on the PATH here (the Modal image has none)")
def test_rsync_path_with_a_stand_in_ssh(sides, tmp_path):
    """No ssh server needed: a stand-in `ssh` runs the remote command on this machine, so the rsync path is checked."""
    a, b = sides
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "ssh").write_text('#!/bin/sh\nwhile [ "$1" = "-o" ]; do shift 2; done\nshift\nexec sh -c "$*"\n')
    (fake / "ssh").chmod(0o755)
    put(a, "alpha.jsonl", "mine\n")
    put(b, "beta.jsonl", "theirs\n")
    put(a, f"slips/{SLIP}", "one")
    put(b, "joins/beta.json", "{}")
    put(a, "junk.txt")
    log = tmp_path / "log"
    cmd = [sys.executable, str(BRIDGE), str(a), f"fakehost:{b}", "--mine", "alpha", "--once", "--log", str(log)]
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    assert subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60).returncode == 0
    assert (b / "alpha.jsonl").read_text() == "mine\n" and (a / "beta.jsonl").read_text() == "theirs\n"
    assert (b / "slips" / SLIP).read_text() == "one" and (a / "joins" / "beta.json").read_text() == "{}"
    assert not (b / "junk.txt").exists()
    assert subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60).returncode == 0
    last = [x for x in lines(log) if x["event"] == "round"][-1]
    assert last["pushed"] == 0 and last["pulled"] == 0


def test_slips_are_copied_before_the_copies_jsonl_files_in_each_round(sides, monkeypatch):
    """A newer slip reaches a copy before the records written under it, both ways."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("shared_bridge_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    a, b = sides
    put(a, "alpha.jsonl", "mine\n")
    put(a, f"slips/{SLIP}", "one")
    put(b, "beta.jsonl", "theirs\n")
    put(b, "slips/helper-b.v2.00ff.toml", "two")
    seen = []
    real = mod.Bridge.local_copy

    def record(self, src_root, dst_root, names):
        seen.append(list(names))
        return real(self, src_root, dst_root, names)

    monkeypatch.setattr(mod.Bridge, "local_copy", record)
    assert mod.main([str(a), str(b), "--mine", "alpha", "--once"]) == 0
    flat = [n for names in seen for n in names]
    assert sorted(flat) == sorted(["alpha.jsonl", f"slips/{SLIP}", "beta.jsonl", "slips/helper-b.v2.00ff.toml"])
    last_slip = max(i for i, n in enumerate(flat) if n.startswith("slips/"))
    first_jsonl = min(i for i, n in enumerate(flat) if n.endswith(".jsonl"))
    assert last_slip < first_jsonl
    assert (b / "alpha.jsonl").read_text() == "mine\n" and (a / "beta.jsonl").read_text() == "theirs\n"
