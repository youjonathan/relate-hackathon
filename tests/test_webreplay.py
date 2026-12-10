"""The exporter of the judges' no-install page (`gatekeeper.webreplay`): the committed replays equal a
fresh export, running a replay's statements into an empty store gives the played copy's graph (with the
Python client, and with the vendored WebAssembly build in node), and the vendored package is the one
`web/vendor/relate-wasm/SOURCE.md` names."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import relate

from gatekeeper import records, session, sorting, webreplay
from test_committed_store import differences

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "demo" / "sessions" / "example"
REPLAY = ROOT / "web" / "sessions" / "example" / "replay.json"
VENDOR = ROOT / "web" / "vendor" / "relate-wasm"
CHECK_JS = ROOT / "tests" / "js" / "web_replay_check.mjs"
NODE = shutil.which("node")
REMAKE = webreplay.REMAKE


def _make_store():
    spec = importlib.util.spec_from_file_location("make_store", ROOT / "demo" / "store" / "make_store.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _norm(x) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def _sorted(rows) -> list:
    return sorted(rows, key=_norm)


def _dump_conn(conn) -> tuple[list, list]:
    """The two queries of make_store.dump, on an open connection."""
    items = sorting.run(conn, "MATCH (n) RETURN labels(n) AS kind, properties(n) AS props")
    links = sorting.run(conn, "MATCH (a)-[r]->(b) RETURN type(r) AS type, labels(a) AS from_kind, "
                        "properties(a).id AS from_id, labels(b) AS to_kind, properties(b).id AS to_id, "
                        "properties(r) AS props")
    return _sorted(items), _sorted(links)


def _run_into_empty(replay: dict, upto: int | None = None) -> tuple[list, list]:
    conn = relate.connect()
    try:
        for step in replay["steps"][: None if upto is None else upto + 1]:
            for s in step["statements"]:
                conn.execute(s["q"], s["p"])
        return _dump_conn(conn)
    finally:
        conn.close()


@pytest.fixture(scope="module")
def committed() -> dict:
    return require_fresh()


@pytest.fixture(scope="module")
def fresh() -> dict:
    return webreplay.record_session(SESSION, "jonathan")


@pytest.fixture(scope="module")
def played(tmp_path_factory) -> Path:
    return _make_store().play_session(SESSION, "jonathan", tmp_path_factory.mktemp("played"))


# ---- the graph ----------------------------------------------------------------------

def test_the_statements_give_the_played_copys_graph(committed, played):
    make = _make_store()
    replayed = {"replayed": _run_into_empty(committed)}
    assert differences("played", "replayed", lambda p: make.dump(played) if p == "played" else replayed[p]) == []


def test_the_statements_give_the_committed_store(committed):
    make = _make_store()
    replayed = {"replayed": _run_into_empty(committed)}
    committed_store = ROOT / "demo" / "store" / "graph"
    assert differences("store", "replayed", lambda p: make.dump(committed_store) if p == "store" else replayed[p]) == []


@pytest.mark.skipif(NODE is None, reason="node is not on the PATH")
def test_the_wasm_build_in_node_gives_the_same_graph(committed):
    proc = subprocess.run([NODE, str(CHECK_JS), str(REPLAY)], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    last = _run_into_empty(committed)
    node_last = (_sorted(out["last"]["items"]), _sorted(out["last"]["links"]))
    assert _norm(node_last) == _norm(last)
    # back to a middle step and forward again
    assert out["count"] == len(committed["steps"]) and out["step"] == out["middle"]
    middle = _run_into_empty(committed, out["middle"])
    for key in ("back", "fresh"):
        assert _norm((_sorted(out[key]["items"]), _sorted(out[key]["links"]))) == _norm(middle), key
    assert _norm((_sorted(out["again"]["items"]), _sorted(out["again"]["links"]))) == _norm(last)
    at = committed["steps"][out["middle"]]["at"]  # steps that share a time: the last of them
    same_time = max(i for i, st in enumerate(committed["steps"]) if st["at"] is not None and st["at"] <= at)
    assert out["stepAtTime"] == [out["count"] - 1, 0, same_time]
    assert out["entries"] == sum(1 for s in committed["steps"] if s["entry"])
    assert out["runError"] and out["rowsThrew"] is True and out["seekThrew"] is True


# ---- the file -----------------------------------------------------------------------

def test_one_step_per_record_and_the_last_time(committed):
    saved = [json.loads(line) for c in committed["copies"]
             for line in (SESSION / "records" / f"{c}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(committed["steps"]) == len(saved) + 1
    assert [s["n"] for s in committed["steps"]] == list(range(len(saved) + 1))
    assert committed["steps"][0]["at"] is None and committed["steps"][0]["what"] == "the copy is made"
    assert committed["steps"][-1]["at"] == max(r["at"] for r in saved) == committed["last_at"]
    assert committed["first_at"] == committed["steps"][1]["at"]


def test_step_times_never_go_backwards_and_entries_parse(committed):
    times = [s["at"] for s in committed["steps"][1:]]
    assert times == sorted(times)
    for step in committed["steps"]:
        if step["entry"] is not None:
            assert records.parse_entry(records.entry_line(step["entry"])) == step["entry"]
            assert step["entry"]["at"] == step["at"]


def _stale(path: str) -> None:
    """The one-line failure of a stale file, as tests/test_committed_store.py gives for the store."""
    pytest.fail(f"{path} is stale (the session or the exporter changed): remake it with {REMAKE} and commit it",
                pytrace=False)


def require_fresh(replay_path: Path = REPLAY, folder: Path = SESSION) -> dict:
    """The committed replay, after the cheap freshness check: a replay made from an older session folder
    fails with the one stale line instead of the diff of the test that reads it. Other test files use it too."""
    saved = json.loads(replay_path.read_text(encoding="utf-8"))
    if saved["source_sha256"] != webreplay.source_hash(folder):
        _stale(replay_path.relative_to(ROOT).as_posix())
    return saved


def test_the_committed_files_are_not_stale():
    """Quick: each listed session's replay was made from the session folder as it is now (its source hash),
    and the queries file holds the modules' Cypher. The full byte comparison is the next test."""
    index = json.loads((ROOT / "web" / "sessions" / "index.json").read_text(encoding="utf-8"))
    for entry in index["sessions"]:
        path = f"web/sessions/{entry['name']}/replay.json"
        saved = json.loads((ROOT / path).read_text(encoding="utf-8"))
        if saved["source_sha256"] != webreplay.source_hash(webreplay._folder_of(ROOT, entry["name"])):
            _stale(path)
    if (ROOT / "web" / "queries.json").read_text(encoding="utf-8") != webreplay.dumps(webreplay.queries()):
        _stale("web/queries.json")


def test_the_committed_files_equal_a_fresh_export(fresh):
    if REPLAY.read_text(encoding="utf-8") != webreplay.dumps(fresh):
        _stale("web/sessions/example/replay.json")


def test_two_exports_are_byte_identical(fresh):
    assert webreplay.dumps(webreplay.record_session(SESSION, "jonathan")) == webreplay.dumps(fresh)


def test_no_private_key_in_a_replay():
    text = REPLAY.read_text(encoding="utf-8")
    assert "PRIVATE" not in text and "relate-encrypted-key" not in text
    assert ".key" not in text


def test_the_queries_file_holds_the_modules_cypher():
    data = json.loads((ROOT / "web" / "queries.json").read_text(encoding="utf-8"))
    assert set(data) == {"pagedata", "sorting", "eventstate", "researchstate"}
    assert "CHANGES" in data["pagedata"] and "VERSION" in data["sorting"] and "EVENT_FACTS" in data["eventstate"]
    assert "NOTES" in data["researchstate"] and "CITED_BY" in data["researchstate"]
    assert all(v.startswith(webreplay._CYPHER_START) for d in data.values() for v in d.values())


# ---- the vendored package -----------------------------------------------------------

def test_source_md_hashes_match_the_vendored_files():
    lines = [m for m in (re.fullmatch(r"([0-9a-f]{64})  (\S+)", l) for l in
                         (VENDOR / "SOURCE.md").read_text(encoding="utf-8").splitlines()) if m]
    named = {m.group(2): m.group(1) for m in lines}
    held = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file() and p.name != "SOURCE.md"}
    assert set(named) == held and "relate_bg.wasm" in held
    for name, digest in named.items():
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == digest, name
    text = (VENDOR / "SOURCE.md").read_text(encoding="utf-8")
    assert "1.3.0" in text and "Apache-2.0" in text and "sha512-" in text


# ---- the commands -------------------------------------------------------------------

def _tmp_repo(tmp_path, *, with_web=True) -> Path:
    """A repo-shaped folder: a copy of the example session and (optionally) the committed web files with
    every session the committed index lists."""
    if with_web:
        require_fresh()
    repo = tmp_path / "repo"
    shutil.copytree(SESSION, repo / "demo" / "sessions" / "example")
    if with_web:
        index = json.loads((ROOT / "web" / "sessions" / "index.json").read_text(encoding="utf-8"))
        for entry in index["sessions"]:
            folder = webreplay._folder_of(ROOT, entry["name"])
            if not (repo / "demo" / "sessions" / folder.name).exists():
                shutil.copytree(folder, repo / "demo" / "sessions" / folder.name)
        shutil.copytree(ROOT / "web" / "sessions", repo / "web" / "sessions")
        shutil.copy(ROOT / "web" / "queries.json", repo / "web" / "queries.json")
    return repo


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_check_passes_on_the_committed_files(tmp_path, capsys):
    repo = _tmp_repo(tmp_path)
    before = _tree(repo)
    assert webreplay.main(["--root", str(repo), "check"]) == 0
    assert capsys.readouterr().out == "" and _tree(repo) == before


def test_check_names_a_replay_changed_by_one_byte(tmp_path, capsys):
    repo = _tmp_repo(tmp_path)
    path = repo / "web" / "sessions" / "example" / "replay.json"
    data = bytearray(path.read_bytes())
    data[-3] ^= 1
    path.write_bytes(bytes(data))
    assert webreplay.main(["--root", str(repo), "check"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith("web/sessions/example/replay.json ")


def test_check_names_a_replay_when_the_session_changes(tmp_path, capsys):
    repo = _tmp_repo(tmp_path)
    with open(repo / "demo" / "sessions" / "example" / "slips" / "NOTE", "w") as f:
        f.write("one more file\n")
    assert webreplay.main(["--root", str(repo), "check"]) == 1
    assert "web/sessions/example/replay.json" in capsys.readouterr().out


def test_check_names_a_stale_queries_file(tmp_path, capsys):
    repo = _tmp_repo(tmp_path)
    (repo / "web" / "queries.json").write_text("{}\n")
    assert webreplay.main(["--root", str(repo), "check"]) == 1
    assert capsys.readouterr().out.startswith("web/queries.json ")


def test_make_with_no_index_makes_the_example(tmp_path):
    committed = require_fresh()
    repo = _tmp_repo(tmp_path, with_web=False)
    assert webreplay.main(["--root", str(repo), "make"]) == 0
    index = {"format": 1, "default": "example", "sessions": [
        {"name": "example", "copy": "jonathan", "title": webreplay.EXAMPLE[2], "note": committed["note"]}]}
    assert _tree(repo / "web") == {
        "sessions/example/replay.json": REPLAY.read_bytes(),
        "sessions/index.json": webreplay.dumps(index).encode("utf-8"),
        "queries.json": (ROOT / "web" / "queries.json").read_bytes()}


def test_add_writes_the_replay_and_the_index_line(tmp_path, capsys):
    repo = _tmp_repo(tmp_path, with_web=False)
    shutil.copytree(repo / "demo" / "sessions" / "example", repo / "demo" / "sessions" / "other")
    assert webreplay.main(["--root", str(repo), "add", "--session", str(repo / "demo/sessions/other"),
                           "--copy", "matthew", "--title", "Other", "--default"]) == 0
    index = json.loads((repo / "web/sessions/index.json").read_text())
    assert index["default"] == "other" and [s["name"] for s in index["sessions"]] == ["other"]
    assert index["sessions"][0]["copy"] == "matthew" and index["sessions"][0]["title"] == "Other"
    assert json.loads((repo / "web/sessions/other/replay.json").read_text())["copy"] == "matthew"
    assert not (repo / "web" / "queries.json").exists()


def test_add_refuses_a_session_with_no_records(tmp_path, capsys):
    repo = _tmp_repo(tmp_path)
    folder = repo / "demo" / "sessions" / "quiet"
    shutil.copytree(SESSION, folder)
    for f in (folder / "records").glob("*.jsonl"):
        f.write_text("", encoding="utf-8")
    before = _tree(repo)
    assert webreplay.main(["--root", str(repo), "add", "--session", str(folder), "--copy", "jonathan"]) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1 and "no records" in out
    assert _tree(repo) == before


# ---- writes between two receive calls -----------------------------------------------

def test_a_write_between_two_receive_calls_goes_on_the_step_just_received():
    """The slips read again after a kinds upgrade are written after that record's step is taken and before
    the next record arrives; they belong to the upgrade's step, not the next one."""
    committed: list = []
    book = webreplay._Book(committed)
    committed.append({"q": "made", "p": None})
    book.steps.append({"n": 0, "statements": book.drain()})
    for n, (own, late) in enumerate([("upgrade", "slip-write"), ("next", None), ("last", None)], start=1):
        book.settle()                      # what the wrapped receive does first
        committed.append({"q": own, "p": None})
        book.steps.append({"n": n, "statements": book.drain()})
        if late:                           # reload_slips after the step
            committed.append({"q": late, "p": None})
    committed.append({"q": "close", "p": None})   # the gatekeeper's close, after the last record
    book.settle()
    assert [[s["q"] for s in st["statements"]] for st in book.steps] == [
        ["made"], ["upgrade", "slip-write"], ["next"], ["last", "close"]]
    assert committed == []


def test_a_late_slip_write_in_a_real_play_lands_on_the_upgrade_step(monkeypatch):
    """No saved session has a kinds upgrade with a late slip, so both are made up: one record counts as
    the upgrade, and the play then makes a write where `_install_late_slips` writes."""
    def is_upgrade(item):
        return isinstance(item, dict) and item.get("copy") == "jonathan" and item.get("seq") == 3

    def install(late, dest, gk):
        gk._call(lambda: gk._store._conn.execute("CREATE (n:`LateWrite` {id: 'late'})"))
        late.clear()
    monkeypatch.setattr(session, "_late_slips", lambda s, d: [Path("late.toml")])
    monkeypatch.setattr(session, "_install_late_slips", install)
    monkeypatch.setattr(session, "is_upgrade", is_upgrade)
    steps = webreplay.record_session(SESSION, "jonathan")["steps"]
    upgrade = [s["n"] for s in steps if s["entry"] and is_upgrade(s["entry"]["record"])]
    wrote = [s["n"] for s in steps if any("LateWrite" in x["q"] for x in s["statements"])]
    assert len(upgrade) == 1 and wrote == upgrade
    assert "LateWrite" in steps[upgrade[0]]["statements"][-1]["q"]


@pytest.mark.parametrize("what", ["empty folder", "unknown copy", "not under demo/sessions", "unclean play"])
def test_add_refuses_with_one_line_and_writes_nothing(tmp_path, capsys, what):
    repo = _tmp_repo(tmp_path)
    sessions = repo / "demo" / "sessions"
    folder, copy = sessions / "example", "jonathan"
    if what == "empty folder":
        folder = sessions / "empty"
        folder.mkdir()
    elif what == "unknown copy":
        copy = "nobody"
    elif what == "not under demo/sessions":
        folder = tmp_path / "elsewhere"
        shutil.copytree(SESSION, folder)
    else:
        folder = sessions / "broken"
        shutil.copytree(SESSION, folder)
        with open(folder / "records" / "jonathan.jsonl", "a") as f:
            f.write("this is not a record\n")
    before = _tree(repo)
    assert webreplay.main(["--root", str(repo), "add", "--session", str(folder), "--copy", copy]) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert (what != "unclean play" or "did not play cleanly" in out) and (what != "unknown copy" or "nobody" in out)
    assert _tree(repo) == before
