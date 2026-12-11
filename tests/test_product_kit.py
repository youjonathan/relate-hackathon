"""The product kit (src/gatekeeper/app/product-kit.js), read by node's own test runner (tests/js/product_kit.test.cjs):
frames render, every text is set as text, a region carries each part, a press calls onSelect, unknown blocks are ignored,
and the tag placement never covers content."""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "product_kit.test.cjs"


def test_product_kit_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the product kit tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
