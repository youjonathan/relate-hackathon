"""`up --push-marker FILE` (git mode, given by `start` and `join`): after a person's accepted change has been shared, `up` writes the
file so the bridge pushes at once. Without the option (folder mode) `up` writes nothing new anywhere."""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_always_on import ENV, Up, add_agent, ups, wait_for  # noqa: F401  (ups is the fixture)
from test_changes import World, first, L, MAYA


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
    return up.call({"op": "change", "person": MAYA, "statement": text,
                    "assertion": world.sign(text), "credential": world.credential()})


def test_up_leaves_the_marker_after_a_persons_accepted_change_only(world, tmp_path):
    marker = tmp_path / "home" / "push-now"
    up = MarkedUp(world.laptop, world.shared, L, marker).ready()
    try:
        assert add_agent(up, 1)["outcome"] == "accepted"  # a helper's request is not a person's change
        time.sleep(1.5)
        assert not marker.exists()
        bad = up.call({"op": "change", "person": MAYA, "statement": first(), "assertion": {}, "credential": "x"})
        assert not (bad["ok"] and bad["outcome"]["outcome"] == "accepted")  # a refused one leaves nothing
        time.sleep(1.0)
        assert not marker.exists()
        answer = sign_change(world, up)
        assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
        wait_for(marker.exists, "the marker", timeout=15)
        assert (world.shared / "laptop.jsonl").exists()  # the change was shared before the marker
        assert marker.stat().st_size < 100  # a time, nothing secret
        assert str(marker).startswith(str(tmp_path / "home")) and not str(marker).startswith(str(world.shared))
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
