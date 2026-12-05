"""`python -m gatekeeper.desktop homes` (HOME in a temporary folder) and the desktop app's pure parts,
read by node's own test runner (desktop/test/*.test.js)."""
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper.name import PRODUCT_NAME

ROOT = Path(__file__).resolve().parent.parent


def homes_with(tmp_path: Path, states: dict[str, str | None]) -> list[dict]:
    """Run `homes` with HOME in tmp_path; `states` maps a home folder name to start.json's text (None: no file)."""
    root = tmp_path / ".local" / "share" / PRODUCT_NAME
    for name, text in states.items():
        (root / name / "copy").mkdir(parents=True)
        if text is not None:
            (root / name / "start.json").write_text(text)
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
    run = subprocess.run([sys.executable, "-m", "gatekeeper.desktop", "homes"], env=env, capture_output=True,
                         text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_no_homes(tmp_path):
    assert homes_with(tmp_path, {}) == []


def test_one_home(tmp_path):
    state = json.dumps({"project": "/p/team", "person": "maya", "port": 8771})
    found = homes_with(tmp_path, {"team-1": state, "half-made": None, "broken-2": "{not json"})
    home = tmp_path / ".local" / "share" / PRODUCT_NAME / "team-1"
    assert found == [{"project": "/p/team", "person": "maya", "copy_dir": str(home / "copy"), "home": str(home),
                      "port": 8771}]


def test_two_homes_in_order_and_person_may_be_missing(tmp_path):
    found = homes_with(tmp_path, {"b-2": json.dumps({"project": "/p/b", "port": 8772}),
                                  "a-1": json.dumps({"project": "/p/a", "person": "", "port": 8771})})
    assert [h["project"] for h in found] == ["/p/a", "/p/b"]
    assert [h["person"] for h in found] == [None, None]


def test_desktop_parts_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the desktop app's tests do not run")
    files = sorted(glob.glob(str(ROOT / "desktop" / "test" / "*.test.js")))
    run = subprocess.run([node, "--test", *files], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
