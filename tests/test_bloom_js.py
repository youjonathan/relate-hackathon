"""Bloom's layout, read by node's own test runner (tests/js/bloom.test.cjs)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST = ROOT / "tests" / "js" / "bloom.test.cjs"
SHAPES_TEST = ROOT / "tests" / "js" / "bloom_shapes.test.cjs"


def test_bloom_layout_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom layout tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_bloom_layout_on_generated_shapes_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom shape tests do not run")
    # 30 generated graphs (the baseline file covers those) so the sweep fits the timeout
    env = dict(os.environ, BLOOM_SHAPES="30")
    run = subprocess.run([node, "--test", str(SHAPES_TEST)], cwd=ROOT, capture_output=True, text=True, timeout=1500, env=env)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


@pytest.mark.realtime
def test_bloom_layout_time_limit_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom time check does not run")
    env = dict(os.environ, BLOOM_SHAPES="30", BLOOM_REALTIME="1")
    run = subprocess.run([node, "--test", str(SHAPES_TEST)], cwd=ROOT, capture_output=True, text=True, timeout=1500, env=env)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
