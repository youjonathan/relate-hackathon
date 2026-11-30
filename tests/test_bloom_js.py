"""Bloom's layout, read by node's own test runner (tests/js/bloom.test.cjs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST = ROOT / "tests" / "js" / "bloom.test.cjs"


def test_bloom_layout_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom layout tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
