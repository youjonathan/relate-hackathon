"""Every saved session under demo/sessions/ plays cleanly and holds no private key; each one with a
committed store matches it; make_store.py makes a store of any saved session."""

import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from gatekeeper import session
from test_committed_store import differences

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = ROOT / "demo" / "sessions"
MAKE_STORE = ROOT / "demo" / "store" / "make_store.py"
# The copy each committed store was made from; the real session's copy name is added the day it is saved.
STORE_COPY = {"example": "maya"}
FOUND = sorted(p.parent.name for p in SESSIONS.glob("*/session.toml"))


def _make_store():
    spec = importlib.util.spec_from_file_location("make_store", MAKE_STORE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def committed_store(name: str) -> Path:
    """Where a session's committed store is: demo/store/graph for the example, demo/store/<name>/graph otherwise."""
    return ROOT / "demo" / "store" / ("graph" if name == "example" else f"{name}/graph")


def _git_status() -> str:
    return subprocess.run(["git", "status", "--porcelain", "demo/"], cwd=ROOT, capture_output=True,
                          text=True, check=True).stdout


def test_the_example_is_found():
    assert "example" in FOUND


@pytest.mark.parametrize("name", FOUND)
def test_a_saved_session_plays_with_nothing_refused(name, tmp_path):
    summary = session.play(SESSIONS / name, tmp_path, pace="instant")
    assert summary.ok, " ".join(summary.lines())
    assert summary.count("refused") == 0 and summary.count("stopped") == 0


@pytest.mark.parametrize("name", FOUND)
def test_a_saved_session_holds_no_private_key(name):
    files = [p for p in (SESSIONS / name).rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert not path.name.endswith(".key"), path
        data = path.read_bytes()
        assert b"PRIVATE" not in data and b"relate-encrypted-key" not in data, path
    assert not any(p.name == "keys" for p in (SESSIONS / name).rglob("*"))


@pytest.mark.parametrize("name", FOUND)
def test_the_committed_store_of_a_saved_session_matches_it(name):
    store = committed_store(name)
    if name not in STORE_COPY:
        assert name == "example" or not store.exists(), f"{store} exists: add {name!r} to STORE_COPY"
        pytest.skip(f"{name} has no committed store")
    assert store.exists(), f"{store} is missing: make it with make_store.py --session demo/sessions/{name} --copy {STORE_COPY[name]} --to {store.relative_to(ROOT)}"
    make = _make_store()
    with tempfile.TemporaryDirectory(prefix="saved-session-") as tmp:
        graph = make.play_session(SESSIONS / name, STORE_COPY[name], Path(tmp))
        diff = differences(store, graph, make.dump)
    assert not diff, "\n".join(diff[:6])


def test_make_store_makes_a_store_of_any_saved_session(tmp_path):
    saved = tmp_path / "saved"
    shutil.copytree(SESSIONS / "example", saved)
    out = tmp_path / "out" / "graph"
    before = _git_status()
    run = subprocess.run([sys.executable, str(MAKE_STORE), "--session", str(saved), "--copy", "maya", "--to", str(out)],
                         cwd=ROOT, capture_output=True, text=True, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"})
    assert run.returncode == 0, run.stdout + run.stderr
    assert not list(out.rglob(".cypherlite.writer")) and list(out.rglob(".cypherlite.lock"))
    make = _make_store()
    with tempfile.TemporaryDirectory(prefix="saved-session-") as tmp:
        diff = differences(out, make.play_session(saved, "maya", Path(tmp)), make.dump)
    assert not diff, "\n".join(diff[:6])
    assert _git_status() == before


@pytest.mark.parametrize("args", [
    ["--session", "NOPE", "--copy", "maya", "--to", "OUT"],
    ["--session", "EXAMPLE", "--copy", "nobody", "--to", "OUT"],
    ["--session", "EXAMPLE", "--copy", "maya"],
])
def test_make_store_refuses_a_bad_session_or_copy_with_one_line(args, tmp_path):
    out = tmp_path / "out"
    args = [str(out) if a == "OUT" else str(tmp_path / "none") if a == "NOPE" else str(SESSIONS / "example") if a == "EXAMPLE" else a for a in args]
    run = subprocess.run([sys.executable, str(MAKE_STORE), *args], cwd=ROOT, capture_output=True, text=True,
                         env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"})
    assert run.returncode == 1
    assert len(run.stdout.strip().splitlines()) == 1
    assert not out.exists()
