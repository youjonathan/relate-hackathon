"""The catch-all table `[steps."*"]` of the demo tests file (docs/demo-tests.md): the test of any step with no table of
its own. Tiny scripts in temporary folders; the one test that runs the Clipboard template's own `shoot.py` needs a browser
and is skipped where there is none."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import demotests, designshot, pictures, pins
from gatekeeper.demotests import DemoTestsError, Test, load_tests, test_for as find_test   # renamed so pytest does not collect it as a test
from test_design_hooks import PY, git, project

REPO = Path(__file__).resolve().parent.parent
TEMPLATE = REPO / "templates" / "clipboard"
OWN = "demostep-jonathan-s1"
OTHER = "demostep-laptop-0123abcd"


@pytest.fixture(autouse=True)
def lock_folder(tmp_path_factory, monkeypatch):
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path_factory.mktemp("locks") / "demo-tests"))


def write(folder, text):
    (folder / "demo-tests").mkdir(parents=True, exist_ok=True)
    (folder / "demo-tests" / "tests.toml").write_text(text, encoding="utf-8")


def test_the_catch_all_table_loads_and_serves_a_step_with_no_table(tmp_path):
    write(tmp_path, f'[steps."{OWN}"]\nrun = "true"\nlimit = 5\n\n[steps."*"]\nrun = "echo any"\nlimit = 7\n')
    tests = load_tests(tmp_path)
    assert set(tests) == {OWN, "*"}
    got = find_test(tests, OTHER)
    assert got == Test(OTHER, "echo any", 7)   # the real step id is filled in
    assert find_test(tests, OWN) == Test(OWN, "true", 5)   # a step's own table wins


def test_no_catch_all_means_no_test_for_an_unknown_step(tmp_path):
    write(tmp_path, f'[steps."{OWN}"]\nrun = "true"\n')
    assert find_test(load_tests(tmp_path), OTHER) is None


@pytest.mark.parametrize("table, word", [
    ('run = ""', "empty run"),
    ('run = "a\\nb"', "one line"),
    ('run = "true"\nlimit = 0', "limit"),
    ('run = "true"\nlimit = 99999', "limit"),
    ('run = "true"\nextra = 1', "extra"),
    ('limit = 5', "needs run"),
])
def test_a_bad_catch_all_table_is_refused_in_a_plain_line(tmp_path, table, word):
    write(tmp_path, f'[steps."*"]\n{table}\n')
    with pytest.raises(DemoTestsError) as e:
        load_tests(tmp_path)
    assert "step *" in str(e.value) and word in str(e.value) and "\n" not in str(e.value)


def test_other_keys_that_are_not_step_ids_are_still_refused(tmp_path):
    write(tmp_path, '[steps."demostep-"]\nrun = "true"\n')
    with pytest.raises(DemoTestsError):
        load_tests(tmp_path)
    write(tmp_path, '[steps."**"]\nrun = "true"\n')
    with pytest.raises(DemoTestsError) as e:
        load_tests(tmp_path)
    assert "is not a demo step id" in str(e.value)


def test_a_design_version_gets_its_picture_from_the_catch_all(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    calls = []

    def store_bytes(copy_dir, data):
        return {"hash": "h" * 8, "ext": "png", "width": 1, "height": 1}

    monkeypatch.setattr(pictures, "store_bytes", store_bytes)
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: calls.append(kw) or "picture-copy-0000000000000001")
    folder = project(tmp_path, None, "any")   # a project with a colour file and show.py (it saves a PNG), no tests file
    write(folder, f'[steps."*"]\nrun = "\'{PY}\' show.py"\nlimit = 60\n')
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "catch-all")
    rnd = {"id": "designround-laptop-0123456789abcdef", "picture": {"step": OTHER}, "parts": [{"id": "choice-x", "title": "X"}]}
    assert designshot.shoot(copy, rnd, folder, "agent-laptop-x") == "picture-copy-0000000000000001"
    assert calls and calls[0]["source"] == "design-version"


def _browser():
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        pass
    return bool(any(os.path.exists(p) for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                                                "/Applications/Chromium.app/Contents/MacOS/Chromium"))
                or any(shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser")))


@pytest.mark.skipif(not _browser(), reason="needs Playwright or Chrome to open the page")
def test_the_templates_own_shoot_script_saves_a_png(tmp_path):
    still = tmp_path / "still.png"
    out = subprocess.run([sys.executable, "demo-tests/shoot.py"], cwd=TEMPLATE, capture_output=True, text=True, timeout=90,
                         env={**os.environ, "DEMO_TEST_STILL": str(still)})
    assert out.returncode == 0, out.stdout + out.stderr
    assert still.read_bytes().startswith(demotests.PNG_MAGIC)


def test_shoot_says_one_plain_line_when_there_is_no_web_build(tmp_path):
    out = subprocess.run([sys.executable, str(TEMPLATE / "demo-tests" / "shoot.py")], capture_output=True, text=True, timeout=30,
                         env={**os.environ, "DEMO_TEST_CHECKOUT": str(tmp_path), "DEMO_TEST_STILL": str(tmp_path / "s.png")})
    assert out.returncode == 1 and len(out.stdout.strip().splitlines()) == 1 and "dist/index.html is missing" in out.stdout
