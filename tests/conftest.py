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
