"""The committed Relate store (demo/store/graph) holds the same graph as the played example."""

import importlib.util
import json
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REMAKE = ("demo/store/graph no longer matches demo/sessions/example: remake it with "
          "PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/store/make_store.py and commit it")


def _make_store():
    spec = importlib.util.spec_from_file_location("make_store", ROOT / "demo" / "store" / "make_store.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _show(x) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def differences(committed: Path, played: Path, dump) -> list[str]:
    """What differs between two stores, as short lines; empty when the graphs are the same."""
    out = []
    for what, mine, theirs in zip(("item", "link"), dump(committed), dump(played)):
        mine, theirs = [_show(x) for x in mine], [_show(x) for x in theirs]
        out += [f"only in the committed store, {what}: {x}" for x in mine if x not in theirs]
        out += [f"only in the played example, {what}: {x}" for x in theirs if x not in mine]
        if not out and len(mine) != len(theirs):
            out.append(f"{what} counts differ: committed {len(mine)}, played {len(theirs)}")
    return out


def _check(committed: Path) -> list[str]:
    make = _make_store()
    with tempfile.TemporaryDirectory(prefix="committed-store-") as tmp:
        return differences(committed, make.play_example(Path(tmp)), make.dump)


def _fail(diff: list[str]):
    diff = [line if len(line) <= 220 else line[:217] + "..." for line in diff]
    shown = diff[:6] + ([f"... and {len(diff) - 6} more"] if len(diff) > 6 else [])
    pytest.fail(REMAKE + "\n" + "\n".join(shown), pytrace=False)


def test_committed_store_matches_the_played_example():
    diff = _check(ROOT / "demo" / "store" / "graph")
    if diff:
        _fail(diff)


def test_an_altered_store_fails_with_the_remake_line(tmp_path):
    import shutil
    make = _make_store()
    altered = tmp_path / "graph"
    play = tmp_path / "play"
    play.mkdir()
    shutil.copytree(make.play_example(play), altered)
    import relate
    conn = relate.connect(str(altered))
    try:
        conn.execute("MATCH (v:Version {id: 'version-jonathan-2'}) SET v.sentence = 'changed'")
    finally:
        conn.close()
    diff = _check(altered)
    assert diff and any("changed" in line for line in diff)
    with pytest.raises(pytest.fail.Exception) as e:
        _fail(diff)
    assert str(e.value).startswith(REMAKE)
