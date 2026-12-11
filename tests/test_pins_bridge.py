"""The shared-folder bridge carries pictures (pictures/<sha256 hex>.<png|jpg>): local copy, rsync and git mode."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_shared_bridge import BRIDGE, lines, put, run
from test_shared_bridge_git import World, git  # noqa: F401  (git is used by the world fixture's helpers)

# a valid 1x1 PNG
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
PNG2 = PNG + b"\0"


def name_of(data, ext="png"):
    return f"{hashlib.sha256(data).hexdigest()}.{ext}"


@pytest.fixture
def sides(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    return a, b


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def warnings(log):
    return [x["warning"] for x in lines(log) if x["event"] == "warning"]


def test_folder_mode_carries_a_good_picture_both_ways_and_never_replaces(sides, tmp_path):
    a, b = sides
    put(a, f"pictures/{name_of(PNG)}", PNG)
    put(b, f"pictures/{name_of(PNG2, 'jpg')}", PNG2)
    log = tmp_path / "log"
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert (b / "pictures" / name_of(PNG)).read_bytes() == PNG
    assert (a / "pictures" / name_of(PNG2, "jpg")).read_bytes() == PNG2
    # a held file is never replaced: its time stays as it was
    held = b / "pictures" / name_of(PNG)
    os.utime(held, (1, 1))
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert int(held.stat().st_mtime) == 1
    assert warnings(log) == []


def test_folder_mode_refuses_a_mismatched_name_a_link_and_an_over_size_file(sides, tmp_path):
    a, b = sides
    wrong = "0" * 64 + ".png"
    put(a, f"pictures/{wrong}", PNG)
    big = b"x" * (5 * 1024 * 1024 + 1)
    put(a, f"pictures/{name_of(big)}", big)
    put(a, "target.bin", PNG)
    (a / "pictures" / name_of(PNG, "jpg")).symlink_to(a / "target.bin")
    put(a, f"pictures/{name_of(PNG2)}", PNG2)  # the one good file
    log = tmp_path / "log"
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert sorted(os.listdir(b / "pictures")) == [name_of(PNG2)]
    ws = warnings(log)
    for n in (wrong, name_of(big), name_of(PNG, "jpg")):
        assert len([w for w in ws if n in w]) == 1, ws
    # a bad file on the far side is not pulled either
    put(b, f"pictures/{'1' * 64}.jpg", PNG)
    assert run(a, b, "alpha", "--log", str(log)).returncode == 0
    assert not (a / "pictures" / ("1" * 64 + ".jpg")).exists()


def test_a_bad_file_that_changes_between_listing_and_copy_is_not_put_in_place(sides, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bridge_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    a, b = sides
    p = put(a, f"pictures/{name_of(PNG)}", PNG)
    bridge = mod.Bridge(mod.parse_args([str(a), str(b), "--mine", "alpha", "--once"]), mod.Logger(str(tmp_path / "log")))
    p.write_bytes(b"changed after the listing")
    bridge.local_copy(str(a), str(b), [f"pictures/{name_of(PNG)}"])
    assert not (b / "pictures" / name_of(PNG)).exists()
    assert os.listdir(b / "pictures") == []


@pytest.mark.skipif(not shutil.which("rsync"), reason="rsync is not on the PATH here (the Modal image has none)")
def test_rsync_mode_carries_pictures_that_pass_the_sending_check(sides, tmp_path):
    a, b = sides
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "ssh").write_text('#!/bin/sh\nwhile [ "$1" = "-o" ]; do shift 2; done\nshift\nexec sh -c "$*"\n')
    (fake / "ssh").chmod(0o755)
    put(a, f"pictures/{name_of(PNG)}", PNG)
    put(a, f"pictures/{'0' * 64}.png", PNG)
    put(b, f"pictures/{name_of(PNG2, 'jpg')}", PNG2)
    put(b, f"pictures/{'2' * 64}.jpg", PNG)
    log = tmp_path / "log"
    cmd = [sys.executable, str(BRIDGE), str(a), f"fakehost:{b}", "--mine", "alpha", "--once", "--log", str(log)]
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    assert subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60).returncode == 0
    assert (b / "pictures" / name_of(PNG)).read_bytes() == PNG
    assert (a / "pictures" / name_of(PNG2, "jpg")).read_bytes() == PNG2
    assert not (b / "pictures" / ("0" * 64 + ".png")).exists()
    assert not (a / "pictures" / ("2" * 64 + ".jpg")).exists()
    assert len([w for w in warnings(log) if "0" * 64 in w]) == 1


def test_git_mode_carries_a_picture_between_homes_and_refuses_a_mismatched_one(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    (b["shared"] / "beta.jsonl").write_text("b1\n")
    put(a["shared"], f"pictures/{name_of(PNG)}", PNG)
    put(b["shared"], f"pictures/{name_of(PNG2, 'jpg')}", PNG2)
    put(a["shared"], f"pictures/{'0' * 64}.png", PNG)  # wrong name: never pushed
    for lap in (a, b, a, b):
        r = world.run(lap)
        assert r.returncode == 0, r.stderr
    assert (b["shared"] / "pictures" / name_of(PNG)).read_bytes() == PNG
    assert (a["shared"] / "pictures" / name_of(PNG2, "jpg")).read_bytes() == PNG2
    assert not (b["shared"] / "pictures" / ("0" * 64 + ".png")).exists()
    tree = git("ls-tree", "-r", "--name-only", "refs/heads/relate/alpha", cwd=world.remote).stdout.split()
    assert f"pictures/{name_of(PNG)}" in tree and f"pictures/{'0' * 64}.png" not in tree
    # add-only: a held file is not replaced
    held = b["shared"] / "pictures" / name_of(PNG)
    held.write_bytes(b"mine")
    world.run(b)
    assert held.read_bytes() == b"mine"


def test_git_mode_does_not_take_a_junk_picture_off_another_branch(world):
    b = world.laptop("beta")
    big = b"x" * (5 * 1024 * 1024 + 1)
    world.junk_branch("relate/alpha", {
        "alpha.jsonl": "a1\n",
        f"pictures/{'0' * 64}.png": PNG,           # name does not match
        f"pictures/{name_of(big)}": big,            # over 5 MB
        f"pictures/{name_of(PNG)}": PNG,            # good
    })
    assert world.run(b).returncode == 0
    assert os.listdir(b["shared"] / "pictures") == [name_of(PNG)]
    ws = world.warnings(b)
    assert len([w for w in ws if "0" * 64 in w]) == 1
    assert len([w for w in ws if name_of(big) in w]) == 1


def test_git_mode_puts_each_picture_in_one_branch_of_a_home_only(world):
    lap = world.laptop("alpha")
    put(lap["shared"], f"pictures/{name_of(PNG)}", PNG)
    for c in ("alpha", "beta"):
        (lap["shared"] / f"{c}.jsonl").write_text("x\n")
    r = subprocess.run([sys.executable, str(BRIDGE), str(lap["shared"]), world.url, "--mine", "beta,alpha",
                        "--git-store", str(lap["store"]), "--home-id", lap["home"], "--owner-pub", str(world.pub),
                        "--python", sys.executable, "--log", str(lap["log"]), "--once"],
                       capture_output=True, text=True, timeout=120, env=os.environ | {"GIT_CONFIG_GLOBAL": "/dev/null"})
    assert r.returncode == 0, r.stderr
    n = {c: f"pictures/{name_of(PNG)}" in git("ls-tree", "-r", "--name-only", f"refs/heads/relate/{c}", cwd=world.remote).stdout.split()
         for c in ("alpha", "beta")}
    assert n == {"alpha": True, "beta": False}
