"""The Settings screen (src/gatekeeper/app/screen-settings.js) with screen-rights.js and sky.js, read by node's own test runner (tests/js/settings.test.cjs)."""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "js" / "settings.test.cjs"


def test_settings_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the settings tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
