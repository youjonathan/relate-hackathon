"""The Notes answer of the judges' no-install page (`web/answers/notes.js`, `GET /api/notes` in `web/shim.js`) gives what the
page server gives (`NotesWrites.get`, docs/notes.md) for a visitor with no person, no seen mark, no key and no pending change:
the same JSON on the played `jonathan` copy of `demo/sessions/example` at the end of the session and at earlier times (played
from a copy of the session cut to the records at or before that time), and on made-up edits for the rules the example does not
reach (a line that goes and comes back, a line removed, more edits than the log keeps, a turn link). `POST /api/notes/seen`
answers 200 and keeps nothing. The example holds two Notes edits; at its end the second one's new lines show as added."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gatekeeper import assistant, notesrecords, noteswrites, pagedata
from gatekeeper.kinds import load as load_kinds
from test_web_answers import _cut_session, _make_store, home  # noqa: F401  (the fixture sets a temporary HOME)
from test_webreplay import require_fresh

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "demo" / "sessions" / "example"
REPLAY = ROOT / "web" / "sessions" / "example" / "replay.json"
CHECK_JS = ROOT / "tests" / "js" / "web_notes_check.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")

# before the first edit, after it, after the second (11:03), and at the end
TIMES = ["2026-11-28T10:58:10Z", "2026-11-28T10:59:00Z", "2026-11-28T11:03:30Z", "2026-11-28T11:30:00Z"]
KINDS = load_kinds(ROOT / "kinds" / "team.toml")


def _node(*args) -> dict:
    env = dict(os.environ, DO_NOT_TRACK="1")
    proc = subprocess.run([NODE, str(CHECK_JS), *map(str, args)], capture_output=True, text=True, timeout=300, cwd=ROOT, env=env)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _python_answer(copy_dir: Path) -> dict:
    """What the page server answers for a person-less server with no key and nothing pending."""
    with pytest.MonkeyPatch.context() as mp, pagedata.PageData(copy_dir) as pd:
        mp.delenv("ANTHROPIC_API_KEY", raising=False)
        mp.setattr(assistant, "source", lambda *a, **k: None)
        status, body = noteswrites.NotesWrites(copy_dir, None, pd).get()
    assert status == 200
    return body


@pytest.fixture(scope="module")
def replay() -> dict:
    return require_fresh(REPLAY, SESSION)


def test_the_cypher_text_is_the_python_text():
    js = _node("replay", REPLAY, json.dumps([]))
    assert js["text"] == notesrecords._EDITS


def test_the_answers_equal_the_page_servers_before_between_and_after_the_edits(home, replay, tmp_path):
    js = _node("replay", REPLAY, json.dumps(TIMES))
    assert js["now"][0] == "2026-11-28T10:58:00Z" and js["now"][-1] == replay["last_at"]
    played = {}
    for i, at in enumerate(TIMES):
        cut = SESSION if at >= replay["last_at"] else _cut_session(tmp_path / f"cut{i}", at)
        copy = _make_store().play_session(cut, "jonathan", tmp_path / f"root{i}").parent
        played[at] = _python_answer(copy)
        assert js["answers"][i] == played[at], at
    # the example's story: no edit, one edit, two edits
    assert [len(played[t]["log"]) for t in TIMES] == [0, 1, 2, 2]
    first, end = played[TIMES[1]], played[TIMES[-1]]
    assert [l["text"] for l in first["sections"]["who"]] == ["People who copy several things on an iPhone and paste them later, in another app."]
    assert all(l["added"] for l in first["sections"]["who"] + first["sections"]["undecided"])   # the only edit: everything is new
    assert [(l["src"], l["added"]) for l in end["sections"]["who"]] == [(1, False), (2, True)]
    assert [(l["src"], l["added"]) for l in end["sections"]["undecided"]] == [(2, True), (1, False), (2, True)]
    assert end["removed"] == {"who": [], "undecided": []}
    assert [s["n"] for s in end["sources"]] == [1, 2] and [s["by"] for s in end["sources"]] == ["jonathan", "jonathan"]
    assert [l["from"] for l in end["log"]] == ["a pasted chat, 6 lines", "a pasted chat, 9 lines"]
    assert (end["off"], end["no_kinds"], end["source"], end["writing"], end["error"], end["seen"], end["pending"]) == (
        False, False, None, False, "", None, [])


def _edit(i, who, undecided, turn=""):
    return {"id": f"notesedit-jonathan-{i:016x}", "at": f"2026-11-28T11:{i % 60:02d}:00Z", "by": "jonathan" if i % 2 else "",
            "who": who, "undecided": undecided, "said": f"Edit {i}.", "from": f"from {i}", "seq": i, "turn": turn}


def _rows(edits):
    rows = []
    for e in edits:
        rows.append({"id": e["id"], "at": e["at"], "by": e["by"], "who": json.dumps(e["who"]), "undecided": json.dumps(e["undecided"]),
                     "said": e["said"], "from": e["from"], "seq": e["seq"], "turn": e["turn"] or None})
    return rows


def _same_second():
    """Edits 2 and 3 share `at` with edit 1, and the ids sort the other way round from `seq`: only `seq` puts them in order."""
    edits = [_edit(1, ["a"], ["b"]), _edit(2, ["a", "b"], ["b"]), _edit(3, ["a", "b", "c"], ["b"])]
    for e, tail in zip(edits, ("ccc", "bbb", "aaa")):
        e["at"] = "2026-11-28T11:00:00Z"
        e["id"] = f"notesedit-jonathan-{tail:0>16}"
    return edits


RULES = [
    ("none", []),
    ("one", [_edit(1, ["a", "b"], ["c"])]),
    ("a line goes and comes back", [_edit(1, ["a", "b"], ["c"]), _edit(2, ["a"], ["c"]), _edit(3, ["a", "b"], ["c", "d"])]),
    ("a line removed", [_edit(1, ["a", "b", "c"], ["x"]), _edit(2, ["a", "c"], [])]),
    ("everything replaced", [_edit(1, ["a"], ["b"]), _edit(2, ["c"], ["d"])]),
    ("no change in a section", [_edit(1, ["a"], ["b"]), _edit(2, ["a"], ["b", "e"])]),
    ("a turn link", [_edit(1, ["a"], [], "talkturn-jonathan-aaaa"), _edit(2, ["a", "z"], ["q"], "talkturn-jonathan-bbbb")]),
    ("two edits in one second, the later one's id first", _same_second()),
    ("more edits than the log keeps", [_edit(i, ["a", f"w{i}"], [f"u{i}"]) for i in range(1, 26)]),
]


@pytest.mark.parametrize("name,edits", RULES, ids=[n for n, _ in RULES])
def test_made_up_edits_compose_as_the_page_server_composes(tmp_path, name, edits):
    # the page server reads the edits ordered by `seq`, then `at`, then id, and composes them with no seen mark
    py = noteswrites.compose(sorted(edits, key=notesrecords.order_key), None)
    kinds = {"fields": {k: list(v) for k, v in KINDS.fields.items()}, "links": {k: [list(p) for p in v] for k, v in KINDS.links.items()}}
    shuffled = _rows(edits)[::-1]   # the answer sorts them itself
    js = _node("rows", _write(tmp_path, shuffled, kinds))["answer"]
    assert {k: js[k] for k in ("sections", "removed", "sources", "log", "newest")} == py
    assert js["seen"] is None and js["pending"] == []
    assert len(js["log"]) == min(len(edits), noteswrites.LOG_MAX)
    assert js["newest"] == (max(edits, key=lambda e: e["seq"])["id"] if edits else "")   # `seq` alone picks the newest here


def test_two_edits_in_one_second_the_one_with_the_higher_seq_wins_in_both(tmp_path):
    edits = _same_second()
    assert len({e["at"] for e in edits}) == 1 and sorted(e["id"] for e in edits)[0] == edits[-1]["id"]   # `at`, id: the oldest wins
    kinds = {"fields": {k: list(v) for k, v in KINDS.fields.items()}, "links": {k: [list(p) for p in v] for k, v in KINDS.links.items()}}
    js = _node("rows", _write(tmp_path, _rows(edits), kinds))["answer"]
    assert js["newest"] == edits[-1]["id"] == noteswrites.compose(sorted(edits, key=notesrecords.order_key), None)["newest"]
    assert [l["text"] for l in js["sections"]["who"]] == ["a", "b", "c"]
    assert [e["edit"] for e in js["log"]] == [e["id"] for e in edits]
    assert [l["text"] for l in js["sections"]["who"]] == [
        l["text"] for l in noteswrites.compose(sorted(edits, key=notesrecords.order_key), None)["sections"]["who"]]


def _write(tmp_path, rows, kinds):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps({"rows": rows, "kinds": kinds}), encoding="utf-8")
    return path


def test_a_copy_whose_kinds_lack_notes_edits_gives_no_edits(tmp_path):
    rows = _rows([_edit(1, ["a"], ["b"])])
    kinds = {"fields": {"Agent": ["name", "tool"]}, "links": {}}
    js = _node("rows", _write(tmp_path, rows, kinds))["answer"]
    assert js["sections"] == {"who": [], "undecided": []} and js["log"] == [] and js["newest"] == ""


def test_the_shim_answers_notes_and_the_seen_mark_without_saving(replay):
    out = _node("shim", REPLAY)
    assert out["get"]["status"] == 200
    assert out["get"]["body"]["newest"].startswith("notesedit-jonathan-") and len(out["get"]["body"]["log"]) == 2
    assert out["seen"]["status"] == 200
    mark = out["seen"]["body"]["seen"]
    assert (mark["edit"], mark["version"], mark["at"]) == ("notesedit-jonathan-0123456789abcdef", "", replay["last_at"])
    assert out["after"] == out["get"]   # nothing was saved: the mark does not show
