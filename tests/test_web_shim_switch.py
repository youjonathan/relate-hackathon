"""The judges' page turns on one switch, `demo_tests`, from the app's own `switches.json` (web/shim.js): the context it
gives `RelateAnswers.event` carries `switches: {demo_tests: <value>}`, read once when the page loads and off when the
file cannot be read. Run in node on the saved example, with a stand-in for the page's fetch. The page still answers no
`/api/switches`."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "web" / "sessions" / "example" / "replay.json"
CHECK_JS = ROOT / "tests" / "js" / "web_shim_switch_check.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")


def _run(mode: str) -> dict:
    proc = subprocess.run([NODE, str(CHECK_JS), str(REPLAY), mode], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_the_app_switch_file_has_demo_tests():
    assert "demo_tests" in json.loads((ROOT / "src" / "gatekeeper" / "app" / "switches.json").read_text(encoding="utf-8"))


def test_with_demo_tests_true_the_answer_carries_the_results():
    out = _run("true")
    ev = out["event"]
    assert ev["tests"]["on"] is True
    assert any(s["test"] for s in ev["steps"])
    assert all(set(s) == {"id", "title", "state", "test", "test_again"} for s in ev["steps"])
    assert out["fetched"] == ["../src/gatekeeper/app/switches.json"]   # read once, and only that file
    assert out["switches"] == 501   # no /api/switches answer


@pytest.mark.parametrize("mode", ["false", "missing", "throws", "other", "nokey"])
def test_with_demo_tests_false_missing_or_unreadable_the_answer_has_no_results(mode):
    out = _run(mode)
    ev = out["event"]
    assert "tests" not in ev
    assert all(set(s) == {"id", "title"} for s in ev["steps"])
    assert out["switches"] == 501
