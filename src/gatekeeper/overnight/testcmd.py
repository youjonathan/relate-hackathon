"""Find the project's own test command (docs/overnight.md)."""
import json
import os
import re
import shlex
from pathlib import Path

from ..runchange import _BAD_CHAR

_MAX_BYTES = 1_000_000
_NONE_CLAUSE = "no test command was found in a Makefile, package.json, the Python settings or a CI file"  # stand-in words (picks page)
_NPM_PLACEHOLDER = re.compile(r'^\s*echo\s+["\']?Error: no test specified["\']?\s*&&\s*exit\s+1\s*$')
_MAKE_TEST = re.compile(r"^test\s*:(?![=:])", re.M)
_PYTEST_TABLE = re.compile(r"^\s*\[tool\.pytest", re.M)
_CI_RUN = re.compile(r"^\s*(?:-\s+)?run:[ \t]+(\S.*?)\s*$")
_CI_TEST = re.compile(r"(?:cd[ \t]+\S+[ \t]*&&[ \t]*)?(?:\w+=\S*[ \t]+)*(?:pytest|python3? -m pytest|npm test|npm run test|make test|go test|cargo test)(?![\w-])")
_INSTALL = re.compile(r"\binstall\b")


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root)
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _read(root: Path, name: str) -> str | None:
    """The text of a regular file inside the project (not a link out of it, not over 1 MB), else None."""
    path = root / name
    try:
        if not path.is_file() or not _inside(root, path) or path.stat().st_size > _MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def _has_test_file(root: Path, folder: str) -> bool:
    top = root / folder
    try:
        if not top.is_dir() or not _inside(root, top):
            return False
        for here, dirs, files in os.walk(top):
            if Path(here).relative_to(top).parts[2:]:
                dirs[:] = []
                continue
            if any(f.startswith("test_") and f.endswith(".py") or f.endswith("_test.py") for f in files):
                return True
    except (OSError, ValueError):
        return False
    return False


def _clean(command: str) -> bool:
    return bool(command) and not _BAD_CHAR.search(command)


def _makefile(root: Path):
    for name in ("Makefile", "makefile", "GNUmakefile"):
        text = _read(root, name)
        if text is not None and _MAKE_TEST.search(text):
            return "make test", "from the Makefile's test target"  # stand-in words (picks page)
    return None


def _package_json(root: Path):
    text = _read(root, "package.json")
    if text is None:
        return None
    try:
        script = json.loads(text)["scripts"]["test"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(script, str) or not script.strip() or _NPM_PLACEHOLDER.match(script):
        return None
    return "npm test", "from package.json's test script"  # stand-in words (picks page)


def _python(root: Path):
    source = None
    pyproject = _read(root, "pyproject.toml")
    if pyproject is not None and _PYTEST_TABLE.search(pyproject):
        source = "pyproject.toml's pytest settings"
    elif (root / "pytest.ini").is_file() and _read(root, "pytest.ini") is not None:
        source = "pytest.ini"
    elif "[pytest]" in (_read(root, "tox.ini") or ""):
        source = "tox.ini's pytest settings"
    elif "[tool:pytest]" in (_read(root, "setup.cfg") or ""):
        source = "setup.cfg's pytest settings"
    else:
        for folder in ("tests", "test"):
            if _has_test_file(root, folder):
                source = f"the {folder}/ folder"
                break
    if source is None:
        return None
    venv = root / ".venv" / "bin" / "python"
    path = "src" if (root / "src").is_dir() else "."
    if venv.exists():
        return f"PYTHONPATH={path} {shlex.quote(str(venv))} -m pytest -q", f"from {source}"  # stand-in words (picks page)
    return f"PYTHONPATH={path} python3 -m pytest -q", f"from {source}, with the laptop's python3"  # stand-in words (picks page)


def _workflows(root: Path):
    folder = root / ".github" / "workflows"
    try:
        if not folder.is_dir() or not _inside(root, folder):
            return None
        names = sorted(f.name for f in folder.iterdir() if f.suffix in (".yml", ".yaml"))
    except OSError:
        return None
    for name in names:
        text = _read(root, f".github/workflows/{name}")
        for line in (text or "").replace("\r\n", "\n").split("\n"):   # not splitlines(): it also splits at U+0085 and U+2028
            m = _CI_RUN.match(line)
            if not m:
                continue
            command = m.group(1)
            if command[0] in "|>\"'#" or "${{" in command or not _CI_TEST.match(command) or _INSTALL.search(command) or not _clean(command):
                continue
            return command, f"from the CI file {name}"  # stand-in words (picks page)
    return None


def find(project) -> tuple[str | None, str]:
    """The test command found in the project folder and where it came from, as (command or None, one plain clause). Order: a Makefile `test` target (`make test`), a package.json `scripts.test` that is not npm's placeholder (`npm test`), Python tests (pyproject.toml with a [tool.pytest...] table, or pytest.ini, or setup.cfg [tool:pytest], or a tests/ folder of test_*.py: `PYTHONPATH=<src when the project has a src/ folder, else .> <python> -m pytest -q` where <python> is the project's own .venv/bin/python by its absolute path when it exists, else python3 and the clause says so, because the merge runs the command in a fresh copy of the code where a git-ignored .venv does not exist), then a one-line `run:` step of a GitHub Actions workflow (.github/workflows/*.yml|yaml) whose command starts with pytest, npm test, make test, go test or cargo test (after an optional `cd <dir> &&` or `X=1 `) and has no word `install`. The clause names the source, e.g. 'from the Makefile's test target'. With none: (None, 'no test command was found in a Makefile, package.json, the Python settings or a CI file')."""
    try:
        root = Path(project).resolve()
        if not root.is_dir():
            return None, _NONE_CLAUSE
        for source in (_makefile, _package_json, _python, _workflows):
            found = source(root)
            if found:
                return found
    except (OSError, ValueError, RuntimeError, TypeError):
        pass
    return None, _NONE_CLAUSE
