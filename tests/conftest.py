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
