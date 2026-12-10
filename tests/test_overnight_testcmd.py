"""The test command is found from the project's files, in a fixed order, without running anything."""
import json
import os
import sys
from pathlib import Path

import pytest

from gatekeeper.overnight import testcmd

NONE = (None, "no test command was found in a Makefile, package.json, the Python settings or a CI file")


def put(root: Path, name: str, text: str = "") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_makefile_test_target(tmp_path):
    put(tmp_path, "Makefile", "build:\n\tcc x.c\n\ntest :\n\t./run\n")
    assert testcmd.find(tmp_path) == ("make test", "from the Makefile's test target")


@pytest.mark.parametrize("name", ["makefile", "GNUmakefile"])
def test_makefile_other_names(tmp_path, name):
    put(tmp_path, name, ".PHONY: test\ntest:\n\techo hi\n")
    assert testcmd.find(tmp_path)[0] == "make test"


def test_makefile_without_test_target_is_skipped(tmp_path):
    put(tmp_path, "Makefile", "build:\n\tcc x.c\n.PHONY: test\ntest_all_things:\n\techo\n\ttest: nope\n")
    assert testcmd.find(tmp_path) == NONE


def test_package_json_script(tmp_path):
    put(tmp_path, "package.json", json.dumps({"scripts": {"test": "vitest"}}))
    assert testcmd.find(tmp_path) == ("npm test", "from package.json's test script")


def test_package_json_placeholder_is_skipped(tmp_path):
    put(tmp_path, "package.json", json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}))
    assert testcmd.find(tmp_path) == NONE


@pytest.mark.parametrize("text", ["{not json", "[]", '{"scripts": []}', '{"scripts": {"test": 5}}', '{"scripts": {}}'])
def test_package_json_bad_is_skipped(tmp_path, text):
    put(tmp_path, "package.json", text)
    assert testcmd.find(tmp_path) == NONE


def test_order_makefile_then_npm_then_python_then_ci(tmp_path):
    put(tmp_path, ".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: cargo test\n")
    assert testcmd.find(tmp_path)[0] == "cargo test"
    put(tmp_path, "pytest.ini", "[pytest]\n")
    assert testcmd.find(tmp_path)[0] == "PYTHONPATH=. python3 -m pytest -q"
    put(tmp_path, "package.json", json.dumps({"scripts": {"test": "jest"}}))
    assert testcmd.find(tmp_path)[0] == "npm test"
    put(tmp_path, "Makefile", "test:\n\techo\n")
    assert testcmd.find(tmp_path)[0] == "make test"


@pytest.mark.parametrize("name,text,clause", [
    ("pyproject.toml", "[tool.pytest.ini_options]\nx = 1\n", "from pyproject.toml's pytest settings"),
    ("pyproject.toml", "[tool.pytest]\n", "from pyproject.toml's pytest settings"),
    ("pytest.ini", "", "from pytest.ini"),
    ("tox.ini", "[pytest]\n", "from tox.ini's pytest settings"),
    ("setup.cfg", "[tool:pytest]\n", "from setup.cfg's pytest settings"),
    ("tests/test_a.py", "", "from the tests/ folder"),
    ("test/b_test.py", "", "from the test/ folder"),
])
def test_python_sources(tmp_path, name, text, clause):
    put(tmp_path, name, text)
    assert testcmd.find(tmp_path) == ("PYTHONPATH=. python3 -m pytest -q", clause + ", with the laptop's python3")


def test_python_without_settings_or_test_files_is_skipped(tmp_path):
    put(tmp_path, "pyproject.toml", "[project]\nname = 'x'\n")
    put(tmp_path, "tox.ini", "[tox]\n")
    put(tmp_path, "tests/helper.py", "")
    assert testcmd.find(tmp_path) == NONE


def test_venv_python_is_used_by_absolute_path_with_the_code_first(tmp_path):
    put(tmp_path, "pytest.ini", "[pytest]\n")
    put(tmp_path, ".venv/bin/python", "")
    command, clause = testcmd.find(tmp_path)
    assert command == f"PYTHONPATH=. {tmp_path.resolve()}/.venv/bin/python -m pytest -q"
    assert clause == "from pytest.ini"


def test_src_folder_puts_src_first(tmp_path):
    put(tmp_path, "pytest.ini", "[pytest]\n")
    (tmp_path / "src").mkdir()
    assert testcmd.find(tmp_path)[0] == "PYTHONPATH=src python3 -m pytest -q"


def test_venv_path_is_quoted(tmp_path):
    project = tmp_path / "my project"
    put(project, "pytest.ini", "[pytest]\n")
    put(project, ".venv/bin/python", "")
    assert testcmd.find(project)[0] == f"PYTHONPATH=. '{project.resolve()}/.venv/bin/python' -m pytest -q"


def test_venv_python_may_be_a_link_out_of_the_project(tmp_path):
    project = tmp_path / "p"
    put(project, "pytest.ini", "[pytest]\n")
    (project / ".venv" / "bin").mkdir(parents=True)
    (project / ".venv" / "bin" / "python").symlink_to(Path(sys.executable))
    assert testcmd.find(project)[0] == f"PYTHONPATH=. {project.resolve()}/.venv/bin/python -m pytest -q"


@pytest.mark.parametrize("line,command", [
    ("      - run: pytest -x", "pytest -x"),
    ("        run:   python -m pytest tests  ", "python -m pytest tests"),
    ("      - run: npm run test", "npm run test"),
    ("      - run: make test", "make test"),
    ("      - run: go test ./...", "go test ./..."),
    ("      - run: cargo test --all", "cargo test --all"),
    ("      - run: cd app && npm test", "cd app && npm test"),
    ("      - run: CI=1 PYTHONPATH=src pytest -q", "CI=1 PYTHONPATH=src pytest -q"),
])
def test_ci_commands(tmp_path, line, command):
    put(tmp_path, ".github/workflows/ci.yaml", f"on: push\njobs:\n  t:\n    steps:\n{line}\n")
    assert testcmd.find(tmp_path) == (command, "from the CI file ci.yaml")


def test_ci_skips_multiline_expression_and_other_commands(tmp_path):
    put(tmp_path, ".github/workflows/a.yml", "steps:\n  - run: |\n      pytest\n  - run: pytest ${{ matrix.x }}\n"
                                              "  - run: npm install\n  - run: echo pytest-is-nice\n")
    assert testcmd.find(tmp_path) == NONE
    put(tmp_path, ".github/workflows/b.yml", "steps:\n  - run: go test ./...\n")
    assert testcmd.find(tmp_path) == ("go test ./...", "from the CI file b.yml")


@pytest.mark.parametrize("command", [
    "pip install pytest", "python -m pip install --upgrade pip pytest", "uv pip install pytest",
    "echo run make test later", "pip install pytest && pytest", "pytest && pip install x", "sudo pytest",
])
def test_ci_install_and_other_lines_that_do_not_start_with_the_test_tool_are_skipped(tmp_path, command):
    put(tmp_path, ".github/workflows/a.yml", f"steps:\n  - run: {command}\n")
    assert testcmd.find(tmp_path) == NONE


@pytest.mark.parametrize("char", ["\x85", "\u202e", "\u200f", "\u2066", "\u2028"])
def test_ci_command_with_hidden_direction_or_c1_characters_is_dropped(tmp_path, char):
    put(tmp_path, ".github/workflows/a.yml", f"steps:\n  - run: pytest {char} -x\n  - run: make test\n")
    assert testcmd.find(tmp_path) == ("make test", "from the CI file a.yml")


def test_a_deeply_nested_package_json_is_skipped_and_the_search_goes_on(tmp_path):
    put(tmp_path, "package.json", "[" * 200_000 + "]" * 200_000)
    put(tmp_path, "pytest.ini", "[pytest]\n")
    assert testcmd.find(tmp_path) == ("PYTHONPATH=. python3 -m pytest -q", "from pytest.ini, with the laptop's python3")


def test_ci_files_in_name_order(tmp_path):
    put(tmp_path, ".github/workflows/z.yml", "steps:\n  - run: make test\n")
    put(tmp_path, ".github/workflows/a.yml", "steps:\n  - run: cargo test\n")
    assert testcmd.find(tmp_path) == ("cargo test", "from the CI file a.yml")


def test_ci_command_with_control_character_is_skipped(tmp_path):
    put(tmp_path, ".github/workflows/a.yml", "steps:\n  - run: pytest \x07 -x\n")
    assert testcmd.find(tmp_path) == NONE


def test_missing_and_non_folder_projects(tmp_path):
    assert testcmd.find(tmp_path / "nope") == NONE
    file = put(tmp_path, "file.txt", "x")
    assert testcmd.find(file) == NONE


def test_unreadable_folder(tmp_path):
    put(tmp_path, "Makefile", "test:\n")
    tmp_path.chmod(0)
    try:
        if os.access(tmp_path, os.R_OK):
            pytest.skip("permissions are not enforced here")
        assert testcmd.find(tmp_path) == NONE
    finally:
        tmp_path.chmod(0o755)


def test_unreadable_file_is_skipped(tmp_path):
    path = put(tmp_path, "Makefile", "test:\n")
    path.chmod(0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("permissions are not enforced here")
        assert testcmd.find(tmp_path) == NONE
    finally:
        path.chmod(0o644)


def test_huge_files_are_not_read(tmp_path):
    put(tmp_path, "Makefile", "test:\n" + "# pad\n" * 300_000)
    put(tmp_path, "package.json", json.dumps({"scripts": {"test": "x" * 1_100_000}}))
    assert testcmd.find(tmp_path) == NONE


def test_symlinks_out_of_the_project_are_not_followed(tmp_path):
    outside = tmp_path / "outside"
    put(outside, "Makefile", "test:\n")
    put(outside, "tests/test_x.py", "")
    put(outside, "wf/ci.yml", "steps:\n  - run: pytest\n")
    project = tmp_path / "project"
    project.mkdir()
    (project / "Makefile").symlink_to(outside / "Makefile")
    (project / "tests").symlink_to(outside / "tests")
    (project / ".github").mkdir()
    (project / ".github" / "workflows").symlink_to(outside / "wf")
    assert testcmd.find(project) == NONE


def test_symlink_inside_the_project_is_followed(tmp_path):
    put(tmp_path, "real/Makefile", "test:\n")
    (tmp_path / "Makefile").symlink_to(tmp_path / "real" / "Makefile")
    assert testcmd.find(tmp_path)[0] == "make test"


def test_this_repo_gives_the_pytest_command():
    root = Path(__file__).resolve().parent.parent
    command, clause = testcmd.find(root)
    assert command.startswith("PYTHONPATH=src ") and command.endswith("python -m pytest -q") or command == "PYTHONPATH=src python3 -m pytest -q"
    assert clause.startswith("from pyproject.toml's pytest settings")
