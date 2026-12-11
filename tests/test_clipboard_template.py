"""The Clipboard project (templates/clipboard/) matches the saved example's records: every live part is named in its
README, the files the records name exist, no file of a dropped part does, and the demo tests, the committed web build
and the package are in place. It reads files and starts nothing; the project's own tests run on Modal
(tools/clipboard-build/)."""
import importlib.util
import json
import re
import subprocess
import tomllib
from pathlib import Path

from gatekeeper import team_example as ex

REPO = Path(__file__).resolve().parent.parent
T = REPO / "templates" / "clipboard"
DIST = T / "dist"


def _load_maker():
    spec = importlib.util.spec_from_file_location("make_example_for_clipboard", REPO / "demo" / "sessions" / "make_example.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


maker = _load_maker()
PART_TITLES = {"keyboard-row": "Keyboard row", "laptop-link": "Laptop link", "pins": "Pins", "history": "History",
               "groundwork": "Groundwork"}


def _readme_parts() -> str:
    text = (T / "README.md").read_text()
    assert "\n## Parts" in text, "README has no Parts section"
    return text.split("\n## Parts", 1)[1]


def test_live_parts_are_named_in_the_readme_parts_section():
    assert set(maker.V2_PART_NOTES) == set(PART_TITLES)
    parts = _readme_parts()
    for key, title in PART_TITLES.items():
        assert title in parts, f"{title} is not named in the README's Parts section"


def test_readme_has_the_four_template_headings():
    text = (T / "README.md").read_text()
    for h in ("## Use case", "## How it uses Relate", "## Setup and run", "## Where the data lives"):
        assert h in text
    assert "The store is the directory" in text and "~/.clipboard-store" in text


def _live_files() -> set:
    live = {"keyboard-row", "laptop-link", "pins", "history", "groundwork"}
    files = {p for _, _, _, choice, paths in ex.WORK if choice in live for p in paths}
    files |= set(maker.NEW_TASK[4])
    return files


def test_files_the_records_name_for_live_parts_exist():
    files = _live_files()
    assert {"store.py", "pins.py", "clipboard.py", "search.py"} <= files
    for name in files:
        assert (T / name).is_file(), f"templates/clipboard/{name} is named by the records and missing"


def _dropped_files() -> set:
    """Files of parts version 2 cut: work of choices that are not live parts, and the work built before it heard."""
    live = set(PART_TITLES)
    files = {p for _, _, _, choice, paths in ex.WORK if choice not in live for p in paths}
    files |= set(maker.BEFORE_HEARD_WORK[4])
    return files - _live_files()


def test_no_file_of_a_dropped_part_exists():
    dropped = _dropped_files()
    assert {"account.py", "watcher.swift"} <= dropped
    for name in dropped:
        assert not list(T.rglob(name)), f"{name} belongs to a part version 2 dropped"
    assert not list(T.rglob("*.swift"))


def _tests_toml() -> dict:
    steps = tomllib.loads((T / "demo-tests" / "tests.toml").read_text())["steps"]
    return {k: v for k, v in steps.items() if k != "*"}   # "*" is the catch-all that takes a picture of any step


def test_demo_tests_file_has_the_four_step_ids_and_their_test_files():
    steps = _tests_toml()
    ids = [sid for sid, _, _ in maker.DEMO_STEPS]
    assert sorted(steps) == sorted(ids) and len(ids) == 4
    run_names = {}
    for run in maker.DEMO_TEST_RUNS:
        step, output = run[3], run[8]
        for f in re.findall(r"demo-tests/(test_\w+\.py)", output):
            run_names.setdefault(step, set()).add(f)
    assert set(run_names) == set(ids)
    for step, files in run_names.items():
        for f in files:
            assert f in steps[step]["run"], f"{step}: run line does not name {f}"
            assert (T / "demo-tests" / f).is_file()


def test_the_stories_tests_file_matches_the_templates():
    story = tomllib.loads((REPO / "demo" / "example-tests" / "demo-tests" / "tests.toml").read_text())["steps"]
    assert story == _tests_toml(), "the story's tests.toml and the template's differ in step ids, run lines or limits"


def test_failed_outputs_name_tests_that_exist():
    for output, path, name in ((maker.S2_FAILED, "test_pins.py", "test_pinned_on_top"),
                               (maker.S3_FAILED, "test_laptop_link.py", "test_copy_reaches_phone")):
        assert f"{path}::{name}" in output
        assert re.search(rf"^def {name}\(", (T / "demo-tests" / path).read_text(), re.M), f"{path} has no {name}"


def test_web_build_is_committed_and_complete():
    html = (DIST / "index.html").read_text()
    scripts = re.findall(r'(?:src|href)="(/_expo/[^"]+)"', html)
    assert scripts, "dist/index.html names no /_expo/ script"
    for s in scripts:
        assert (DIST / s.lstrip("/")).is_file(), f"dist/{s} is named by index.html and missing"
    assert sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file()) < 3 * 1024 * 1024


def test_no_node_modules_or_source_maps_are_tracked():
    try:   # a checkout lists its tracked files; a copy of them (no .git) is read as it is
        run = subprocess.run(["git", "ls-files", "templates/clipboard"], cwd=REPO, capture_output=True, text=True)
        files = run.stdout.splitlines() if run.returncode == 0 else None
    except FileNotFoundError:
        files = None
    if files is None:
        files = [str(p.relative_to(REPO)) for p in T.rglob("*") if p.is_file()]
    for f in files:
        assert "node_modules/" not in f and not f.endswith(".map"), f


def test_package_has_a_web_script_and_react_native_web():
    pkg = json.loads((T / "package.json").read_text())
    assert "web" in pkg["scripts"]
    assert "react-native-web" in {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
