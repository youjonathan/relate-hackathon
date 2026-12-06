import atexit
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from gatekeeper.store import Store

# No test, and no process a test starts, may open a browser on the machine (start.open_in_browser).
os.environ["RELATE_NO_BROWSER"] = "1"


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


def reads_the_real_keychain_item(module_name: str) -> bool:
    """The All-Nighter's test modules never read the real Keychain item: `tests/test_overnight_*.py` and `tests/test_agentroutes.py`."""
    return module_name.startswith("test_overnight_") or module_name == "test_agentroutes"


def never_asked_for_the_default(asked: list) -> None:
    from gatekeeper.overnight import safety
    assert safety.claude_token.SERVICE not in asked, "a test read the real Keychain item (the default service)"


@pytest.fixture(autouse=True)
def all_nighter_tests_never_read_the_real_keychain(request, monkeypatch):
    """In an All-Nighter test module the stored-token service is a made-up name that holds nothing, and a read
    of the real default service fails the test that made it. Other modules are left as they are."""
    if not reads_the_real_keychain_item(request.module.__name__.rsplit(".", 1)[-1]):
        yield None
        return
    from gatekeeper.overnight import safety
    claude_token = safety.claude_token
    monkeypatch.setenv(claude_token.SERVICE_ENV, "relate-all-nighter-test-holds-nothing")
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    asked, real_name = [], claude_token.service_name

    def guarded_service_name(service=None):
        found = real_name(service)
        asked.append(found)
        if found == claude_token.SERVICE:  # raised here, before `security find-generic-password` can run
            raise AssertionError("a test is about to read the real Keychain item (the default service)")
        return found

    monkeypatch.setattr(claude_token, "service_name", guarded_service_name)
    yield asked  # the guard's own test reads and clears it
    never_asked_for_the_default(asked)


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
