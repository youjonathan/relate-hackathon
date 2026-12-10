import atexit
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from gatekeeper.store import Store

# No test, and no process a test starts, may open a browser on the machine (start.open_in_browser).
os.environ["RELATE_NO_BROWSER"] = "1"

# No test, and no process a test starts, may write the demo tests' lock files into the real home: one temporary
# folder for the whole session, set here so every `up` a test starts inherits it (test_always_on.ENV copies this
# environment).
_LOCK_DIR = Path(tempfile.mkdtemp(prefix="demo-tests-locks-"))
atexit.register(shutil.rmtree, _LOCK_DIR, ignore_errors=True)
os.environ["RELATE_DEMO_TESTS_DIR"] = str(_LOCK_DIR / "demo-tests")


# No test, and no process a test starts, may run the real `codex` (it would read ~/.codex): a stub `codex`
# that does nothing is first on the PATH of every test and of every program a test starts (test_always_on.ENV
# copies this environment). A test that needs a recording `codex` puts its own in front.
_STUB_DIR = Path(tempfile.mkdtemp(prefix="stub-codex-"))
atexit.register(shutil.rmtree, _STUB_DIR, ignore_errors=True)
(_STUB_DIR / "codex").write_text("#!/bin/sh\necho 'stub codex: no test runs the real codex' >&2\nexit 0\n")
(_STUB_DIR / "codex").chmod(0o755)
os.environ["PATH"] = f"{_STUB_DIR}{os.pathsep}{os.environ.get('PATH', '')}"


# No test, and no process a test starts, may run the real `claude` for an answer (src/gatekeeper/claudecode.py): the
# command it runs is a stub that says `auth status` is not signed in and fails anything else. A test that needs Claude
# Code puts tests/claude_standin.py there instead (RELATE_ASSISTANT_CLAUDE).
_STUB_CLAUDE = _STUB_DIR / "claude-stub"
_STUB_CLAUDE.write_text("#!/bin/sh\n"
                        "if [ \"$1\" = \"auth\" ]; then echo '{\"loggedIn\": false}'; exit 1; fi\n"
                        "echo 'stub claude: no test runs the real claude' >&2\nexit 1\n")
_STUB_CLAUDE.chmod(0o755)
os.environ["RELATE_ASSISTANT_CLAUDE"] = str(_STUB_CLAUDE)

# No test may post to the real Anthropic address: the default is a closed local port. A test that wants a server sets
# its own `RELATE_ANTHROPIC_URL` (monkeypatch), which wins.
os.environ.setdefault("RELATE_ANTHROPIC_URL", "http://127.0.0.1:9/")


@pytest.fixture(autouse=True)
def _no_held_key(monkeypatch):
    """A page server built in the test process moves its made-up key into `assistant._HELD_KEY` (`hold_key`); no later
    test may see it. Every test starts with none, and monkeypatch puts the old value back."""
    from gatekeeper import assistant
    monkeypatch.setattr(assistant, "_HELD_KEY", "")


@pytest.fixture
def store(tmp_path):
    s = Store.open(tmp_path / "store")
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def make_store(tmp_path):
    """Open any number of fresh stores; all are closed at the end."""
    opened = []

    def make():
        s = Store.open(tmp_path / f"store{len(opened)}")
        opened.append(s)
        return s

    yield make
    for s in opened:
        s.close()


def _switches_off(monkeypatch, tmp_path_factory, *names):
    from test_always_on import ENV

    from gatekeeper import switches
    folder = tmp_path_factory.mktemp("switches-off")
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    (folder / "switches.json").write_text(json.dumps({**shipped, **{n: False for n in names}}), encoding="utf-8")
    (folder / "sitecustomize.py").write_text(
        "import pathlib\nfrom gatekeeper import switches\n"
        f"switches.FILE = pathlib.Path({str(folder / 'switches.json')!r})\n", encoding="utf-8")
    monkeypatch.setitem(ENV, "PYTHONPATH", f"{folder}{os.pathsep}{ENV['PYTHONPATH']}")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "")
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setattr(switches, "FILE", folder / "switches.json")


@pytest.fixture
def off(monkeypatch, tmp_path_factory):
    """The `talk` switch off, every other switch as the shipped file has it, for this process and for every `up`,
    hook and command a test starts through `test_always_on.ENV`: a `sitecustomize` first on their PYTHONPATH reads the
    switches from a file of the test's own. A test that checks the off case of `talk` uses this and does not rely on
    the shipped file; one that needs another switch off too uses `decided_off` or says so itself."""
    _switches_off(monkeypatch, tmp_path_factory, "talk")


@pytest.fixture
def decided_off(monkeypatch, tmp_path_factory):
    """The `decided` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`.
    A test that needs both off asks for `off` and `decided_off` together (the second file wins, so it sets both)."""
    _switches_off(monkeypatch, tmp_path_factory, "decided")


@pytest.fixture
def invite_off(monkeypatch, tmp_path_factory):
    """The `invite` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "invite")


@pytest.fixture
def join_paths_off(monkeypatch, tmp_path_factory):
    """The `join_paths` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "join_paths")


@pytest.fixture
def invite_talk_off(monkeypatch, tmp_path_factory):
    """The `invite_talk` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "invite_talk")


@pytest.fixture
def demo_tests_off(monkeypatch, tmp_path_factory):
    """The `demo_tests` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "demo_tests")


@pytest.fixture
def wake_off(monkeypatch, tmp_path_factory):
    """The `wake` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "wake")


_TEAM_FILE = Path(__file__).resolve().parent.parent / "kinds" / "team.toml"
_UNSIGNED_DIR = Path(tempfile.mkdtemp(prefix="unsigned-team-"))
atexit.register(shutil.rmtree, _UNSIGNED_DIR, ignore_errors=True)


def unsigned_team_kinds() -> Path:
    """A copy of kinds/team.toml without its [signed] table, so tests of other rules (add-only,
    ids, named kinds, sync) can still add Ideas, Versions and their links through a slip.
    Tests of the [signed] table itself use kinds/team.toml."""
    text = _TEAM_FILE.read_text()
    cut = text.index("\n# what only a person's signed change of mind may write")
    path = _UNSIGNED_DIR / "team.toml"
    path.write_text(text[:cut] + "\n")
    return path


# The quick set: whole test modules, listed by file name. A builder runs `pytest -m quick` plus its own
# test files at every merge (a test file named on the command line also counts as quick); the default `pytest` run is still every test.
# The list is the core safety checks: signatures, permission slips, refusals, replay at start and rebuild,
# and sync arrival.
QUICK_MODULES = {
    "test_actions.py", "test_assistant.py", "test_changes.py", "test_clashes.py", "test_committed_store.py", "test_copy.py", "test_cypher.py",
    "test_demo_statements.py",
    "test_gatekeeper.py", "test_github_sign.py", "test_github_slips.py", "test_githubkeys.py",
    "test_keys.py", "test_kinds.py", "test_kinds_files.py", "test_labels.py",
    "test_name.py", "test_passkeys.py", "test_permissions.py", "test_permissions_fixes.py",
    "test_records.py", "test_refusal_graph.py", "test_schema.py", "test_slips.py", "test_store.py",
    "test_slip_sharing.py", "test_sync.py", "test_team_records.py",
    "test_webreplay.py", "test_web_answers.py", "test_web_event.py",
}


def _named_test_files(config):
    """The test files named on the command line (`x.py`, `./x.py`, an absolute path or `x.py::name`)."""
    base = Path(config.invocation_params.dir)
    named = set()
    for arg in config.invocation_params.args:
        if str(arg).startswith("-"):
            continue
        path = (base / str(arg).split("::", 1)[0]).resolve()
        if path.is_file():
            named.add(path)
    return named


def pytest_configure(config):
    # A file named on the command line limits what pytest collects, so with `-m quick` the quick modules
    # are added to the arguments next to it.
    named = _named_test_files(config)
    if named and "quick" in (config.option.markexpr or ""):
        here = Path(__file__).resolve().parent
        for module in sorted(QUICK_MODULES):
            if here / module not in named:
                config.args.append(str(here / module))


def pytest_collection_modifyitems(config, items):
    named = _named_test_files(config)
    for item in items:
        if item.path.name in QUICK_MODULES or item.path.resolve() in named:
            item.add_marker(pytest.mark.quick)
    # `realtime` tests stay out of every run that does not name them in its -m expression. (pyproject.toml
    # has no default -m, because a second `-m quick` on the command line would replace it.)
    if "realtime" in (config.option.markexpr or ""):
        return
    kept = [i for i in items if i.get_closest_marker("realtime") is None]
    if len(kept) != len(items):
        config.hook.pytest_deselected(items=[i for i in items if i not in kept])
        items[:] = kept
