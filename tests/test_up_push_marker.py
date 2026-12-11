"""`up --push-marker FILE` (git mode, given by `start` and `join`): after any accepted signed record (a person's change or a helper's
record) has been shared, `up` writes the file so the bridge pushes at once, at most once every 2 seconds. Without the option (folder mode) `up` writes nothing new anywhere."""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_always_on import ENV, Up, add_agent, ups, wait_for  # noqa: F401  (ups is the fixture)
from test_changes import World, first, L, JONATHAN


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


class MarkedUp(Up):
    def __init__(self, root, shared, helper, marker, every="0.3"):
        self.root, self.helper = Path(root), helper
        self.log = self.root.parent / f"{self.root.name}-up-marked-{time.monotonic_ns()}.log"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "gatekeeper", "up", str(root), "--shared", str(shared), "--helper", helper, "--every", every,
             *(["--push-marker", str(marker)] if marker else [])],
            env=ENV, stdout=subprocess.DEVNULL, stderr=open(self.log, "w"))
        self.pid = self.proc.pid


def files_under(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file() and p.suffix != ".log")


def sign_change(world, up):
    text = first()
    return up.call({"op": "change", "person": JONATHAN, "statement": text,
                    "assertion": world.sign(text), "credential": world.credential()})


def test_up_leaves_the_marker_after_every_accepted_record_and_after_no_refused_one(world, tmp_path):
    marker = tmp_path / "home" / "push-now"
    up = MarkedUp(world.laptop, world.shared, L, marker, every="30").ready()
    try:
        bad = up.call({"op": "change", "person": JONATHAN, "statement": first(), "assertion": {}, "credential": "x"})
        assert not (bad["ok"] and bad["outcome"]["outcome"] == "accepted")  # a refused one leaves nothing
        time.sleep(1.5)
        assert not marker.exists()
        assert add_agent(up, 1)["outcome"] == "accepted"  # a helper's accepted record goes at once too
        wait_for(marker.exists, "the marker after a helper's record", timeout=15)
        assert (world.shared / "laptop.jsonl").exists()  # the record was shared before the marker
        assert marker.stat().st_size < 100  # a time, nothing secret
        assert str(marker).startswith(str(tmp_path / "home")) and not str(marker).startswith(str(world.shared))
        first_marker = marker.stat().st_mtime_ns
        time.sleep(2.2)
        answer = sign_change(world, up)
        assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
        wait_for(lambda: marker.stat().st_mtime_ns != first_marker, "the marker after a person's change", timeout=15)
    finally:
        up.stop()


def test_a_burst_of_records_leaves_at_most_one_marker_every_two_seconds(world, tmp_path):
    marker = tmp_path / "home" / "push-now"
    up = MarkedUp(world.laptop, world.shared, L, marker, every="30").ready()
    seen = set()
    try:
        for n in range(1, 9):
            assert add_agent(up, n)["outcome"] == "accepted"
        end = time.monotonic() + 6.0
        while time.monotonic() < end:
            if marker.exists():
                st = marker.stat()
                seen.add((st.st_ino, st.st_mtime_ns))
            time.sleep(0.05)
        assert 1 <= len(seen) <= 3, seen  # 8 records in well under 2 seconds, over 6 seconds: not 8 markers
        text = (world.shared / "laptop.jsonl").read_text()
        assert len(text.splitlines()) >= 8  # the last marker came after every record was shared
    finally:
        up.stop()


def test_up_without_the_option_writes_nothing_new_after_a_persons_change(world, tmp_path):
    ref = MarkedUp(world.laptop, world.shared, L, None).ready()
    try:
        sign_change(world, ref)
        time.sleep(1.5)
    finally:
        ref.stop()
    names = files_under(tmp_path)
    assert not [n for n in names if "push" in n.lower()], names


def test_start_and_join_give_up_and_the_bridge_the_same_marker_in_the_home_in_git_mode_only(tmp_path, monkeypatch):
    from gatekeeper import join, start
    home = start.Home(tmp_path / "kit")
    (home.root / "logs").mkdir(parents=True)
    marker = start.push_marker_path(home)
    assert marker == home.root / "push-now" and home.shared not in marker.parents  # never in the folder the bridge carries
    seen = []

    def fake_spawn(argv, log_path, cwd, drop=()):
        seen.append(argv)
        raise start.StartError("stop here")
    monkeypatch.setattr(start, "spawn", fake_spawn)
    copy = type("C", (), {"state_path": tmp_path / "none", "socket_path": tmp_path / "none"})()
    for call in (lambda m: start.start_up(home, copy, "helper", tmp_path, m),
                 lambda m: join.start_up_without_project(home, copy, "helper", m)):
        for given in (marker, None):
            with pytest.raises(start.StartError, match="stop here"):
                call(given)
            argv = seen[-1]
            if given is None:
                assert "--push-marker" not in argv  # folder mode: `up` is not told where
            else:
                assert argv[argv.index("--push-marker") + 1] == str(marker)
    with pytest.raises(start.StartError, match="stop here"):
        start.start_bridge(home, "alpha", "a" * 24, "file:///x/remote.git", [])
    argv = seen[-1]
    assert argv[argv.index("--push-marker") + 1] == str(marker)
