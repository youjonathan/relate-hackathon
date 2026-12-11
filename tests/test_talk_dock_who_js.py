"""The Talk dock's line of which one answers (src/gatekeeper/app/talk-dock.js), read by node's own test runner (tests/js/talk_dock_who.test.cjs)."""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "talk_dock_who.test.cjs"


def test_talk_dock_who_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the talk dock tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
