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


# ---- the picture shows the code as it is now: rebuild dist/ when the source is newer ----

sys.path.insert(0, str(TEMPLATE / "demo-tests"))
import shoot   # noqa: E402


def app_repo(tmp_path):
    folder = tmp_path / "app"
    (folder / "src").mkdir(parents=True)
    (folder / "dist").mkdir()
    (folder / "package.json").write_text("{}", encoding="utf-8")
    (folder / "App.tsx").write_text("one", encoding="utf-8")
    (folder / "dist" / "index.html").write_text("<p>one</p>", encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    return folder


def test_dist_built_with_the_source_is_fresh(tmp_path):
    assert shoot.dist_is_stale(app_repo(tmp_path)) is False


def test_a_source_commit_after_the_build_makes_dist_stale(tmp_path):
    folder = app_repo(tmp_path)
    (folder / "App.tsx").write_text("two", encoding="utf-8")
    git(folder, "commit", "-q", "-am", "change the app")
    assert shoot.dist_is_stale(folder) is True


def test_a_build_committed_after_the_source_is_fresh_again(tmp_path):
    folder = app_repo(tmp_path)
    (folder / "src" / "a.ts").write_text("x", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "source")
    (folder / "dist" / "index.html").write_text("<p>two</p>", encoding="utf-8")
    git(folder, "commit", "-q", "-am", "rebuild")
    assert shoot.dist_is_stale(folder) is False


def test_a_change_outside_the_source_does_not_make_dist_stale(tmp_path):
    folder = app_repo(tmp_path)
    (folder / "README.md").write_text("words", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "docs")
    assert shoot.dist_is_stale(folder) is False


def test_an_uncommitted_source_edit_made_after_the_build_makes_dist_stale(tmp_path):
    folder = app_repo(tmp_path)
    old = (folder / "dist" / "index.html").stat().st_mtime - 100
    os.utime(folder / "dist" / "index.html", (old, old))
    (folder / "App.tsx").write_text("edited", encoding="utf-8")
    assert shoot.dist_is_stale(folder) is True


def test_with_no_git_the_file_times_decide(tmp_path):
    folder = tmp_path / "plain"
    (folder / "dist").mkdir(parents=True)
    (folder / "App.tsx").write_text("a", encoding="utf-8")
    (folder / "dist" / "index.html").write_text("a", encoding="utf-8")
    os.utime(folder / "App.tsx", (1000, 1000))
    os.utime(folder / "dist" / "index.html", (2000, 2000))
    assert shoot.dist_is_stale(folder) is False
    os.utime(folder / "App.tsx", (3000, 3000))
    assert shoot.dist_is_stale(folder) is True


def test_no_dist_at_all_is_stale(tmp_path):
    assert shoot.dist_is_stale(tmp_path) is True


def test_without_npm_the_picture_still_comes_from_the_last_build_with_one_plain_line(tmp_path):
    folder = app_repo(tmp_path)
    (folder / "App.tsx").write_text("two", encoding="utf-8")
    git(folder, "commit", "-q", "-am", "change the app")
    empty = tmp_path / "nobin"
    empty.mkdir()
    still = tmp_path / "s.png"
    out = subprocess.run([sys.executable, str(TEMPLATE / "demo-tests" / "shoot.py")], capture_output=True, text=True, timeout=60,
                         env={"PATH": str(empty), "HOME": str(tmp_path), "DEMO_TEST_CHECKOUT": str(folder), "DEMO_TEST_STILL": str(still)})
    first = out.stdout.splitlines()[0]
    assert first == "Could not rebuild the app's web build: node and npm are not installed; the picture shows the last build."
    assert "dist/index.html is missing" not in out.stdout   # it went on to photograph the existing dist/
