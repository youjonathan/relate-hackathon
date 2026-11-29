import atexit
import shutil
import tempfile
from pathlib import Path

import pytest

from gatekeeper.store import Store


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
# test files at every merge; the default `pytest` run is still every test.
# The list is the core safety checks: signatures, permission slips, refusals, replay at start and rebuild,
# and sync arrival.
QUICK_MODULES = {
    "test_actions.py", "test_changes.py", "test_clashes.py", "test_copy.py", "test_cypher.py",
    "test_gatekeeper.py", "test_keys.py", "test_kinds.py", "test_kinds_files.py", "test_labels.py",
    "test_name.py", "test_passkeys.py", "test_permissions.py", "test_permissions_fixes.py",
    "test_records.py", "test_refusal_graph.py", "test_schema.py", "test_slips.py", "test_store.py",
    "test_sync.py", "test_team_records.py",
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.path.name in QUICK_MODULES:
            item.add_marker(pytest.mark.quick)
    # `realtime` tests stay out of every run that does not name them in its -m expression. (pyproject.toml
    # has no default -m, because a second `-m quick` on the command line would replace it.)
    if "realtime" in (config.option.markexpr or ""):
        return
    kept = [i for i in items if i.get_closest_marker("realtime") is None]
    if len(kept) != len(items):
        config.hook.pytest_deselected(items=[i for i in items if i not in kept])
        items[:] = kept
