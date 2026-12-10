"""The night sky: its pure parts in node (tests/js/sky.test.cjs), what the files say, and the contrast check
(tools/look-check/check.py) when a headless Chromium is found."""
import glob
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "gatekeeper" / "app"
TEST = ROOT / "tests" / "js" / "sky.test.cjs"
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")


def test_the_sky_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the sky tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_no_rule_names_inter_or_linears_weights():
    for f in sorted(APP.glob("*")):
        if f.suffix not in (".css", ".js", ".html"):
            continue
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"\bInter\b", text), f.name + " still names Inter"
        assert not re.search(r"(font-weight:\s*|font:\s*)(510|590)\b", text), f.name + " still has a 510 or 590 weight"


def test_the_faces_sit_behind_variables_and_the_page_loads_its_own_fonts_and_the_sky():
    look = (APP / "look.css").read_text(encoding="utf-8")
    assert re.search(r"--font-heading:\s*\"PT Serif Caption\"", look)
    assert re.search(r"--font-text:\s*\"Atkinson Hyperlegible Next\"", look)
    for f in APP.glob("*.css"):
        if f.name != "look.css":
            assert "Atkinson" not in f.read_text(encoding="utf-8"), f.name + " names the face itself"
    index = (APP / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in index and "Atkinson" in look and "fonts/atkinson-hyperlegible-next/" in look
    assert index.index("/app/bloom.js") < index.index("/app/sky.js") < index.index("/app/app.js")
    assert "/app/sky.css" in index


def test_the_sky_files_are_served():
    from gatekeeper import pageserver
    assert pageserver.APP_FILES["sky.js"] == "text/javascript" and pageserver.APP_FILES["sky.css"] == "text/css"


def _browser():
    found = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", "chrome-headless-shell-mac-arm64", "chrome-headless-shell")))
    return found[-1] if found else None


def _python_with_playwright():
    for py in ("/opt/miniconda3/bin/python", shutil.which("python3") or ""):
        if py and os.path.isfile(py) and subprocess.run([py, "-c", "import playwright, PIL"], capture_output=True).returncode == 0:
            return py
    return None


def test_every_piece_of_text_holds_aa_over_the_sky_at_every_hour(tmp_path):
    browser, py = _browser(), _python_with_playwright()
    if browser is None or py is None:
        pytest.skip("no headless Chromium (or no Python with Playwright and Pillow) here, so the contrast check does not run")
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), RELATE_NO_BROWSER="1")
    run = subprocess.run([py, "tools/look-check/check.py", "--browser", browser, "--out", str(tmp_path / "out")],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    out = run.stdout[-3000:] + run.stderr[-1500:]
    assert run.returncode == 0, out
    assert "Summary: 0 piece(s) of text below AA" in run.stdout, out
