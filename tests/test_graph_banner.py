"""The Graph's banner and the drawing's fit around it, read by node's own test runner (tests/js/graph_banner.test.cjs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEST = ROOT / "tests" / "js" / "graph_banner.test.cjs"


def test_graph_banner_clears_the_drawing_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Graph banner tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
