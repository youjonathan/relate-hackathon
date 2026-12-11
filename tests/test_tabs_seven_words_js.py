"""The words of the Graph's pin tag with the switch tabs_seven on and off, read by node's own test runner (tests/js/tabs_seven_words.test.cjs)."""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "tabs_seven_words.test.cjs"


def test_tabs_seven_words_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the tabs_seven_words tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
