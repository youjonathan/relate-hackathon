"""The overturn's data on the page (`PageData._overturned`: id, words, by, at and, when the helper recorded one, its
one line about the overturn as `said_back`) equals what the judges' page computes in JavaScript
(`web/answers/pagedata.js`) from the same rows, so the two cannot drift again (docs/hooks.md, "An overturn")."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import pagedata
from gatekeeper.pagedata import PageData

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")

OVERTURN_ROWS = [
    {"id": "overturn-jonathan-1", "words": "use the history", "at": "2026-12-05T11:00:00Z", "target": "said-a", "by": "jonathan"},
    {"id": "overturn-jonathan-2", "words": "no, the other way", "at": "2026-12-05T11:05:00Z", "target": "decided-b", "by": "jonathan"},
    {"id": "overturn-matthew-3", "words": "keep it", "at": "2026-12-05T11:09:00Z", "target": "decided-c", "by": "matthew"},
    {"id": "overturn-matthew-4", "words": "newer words", "at": "2026-12-05T11:20:00Z", "target": "decided-c", "by": "matthew"}]
SAID_ROWS = [  # oldest first: the newest line of an overturn wins
    {"id": "overturn-jonathan-1", "line": "first line"},
    {"id": "overturn-jonathan-1", "line": "  I will use\tthe history\n table, as   asked \u0007 " + "x" * 300},
    {"id": "overturn-matthew-3", "line": ""},                 # nothing once cleaned: no key
    {"id": "overturn-matthew-4", "line": 7}]                    # not text: no key


def python_says(kinds, over, said) -> list:
    pd = PageData.__new__(PageData)
    pd.kinds = kinds
    pd._rows = lambda statement, params=None: {pagedata.OVERTURNS: over, pagedata.SAID_ABOUT_OVERTURN: said}[statement]
    return [[k, v] for k, v in pd._overturned().items()]


def js_says(kinds, over, said) -> list:
    script = ("const A = require('./web/answers/pagedata.js'); const [k, o, s] = JSON.parse(process.argv[1]);"
              "const rows = {OVERTURNS: o, SAID_ABOUT_OVERTURN: s};"
              "const ctx = {kinds: k, queries: {pagedata: {OVERTURNS: 'OVERTURNS', SAID_ABOUT_OVERTURN: 'SAID_ABOUT_OVERTURN'}},"
              " rows: (q) => rows[q]}; console.log(JSON.stringify(A.overturned(ctx)));")
    out = subprocess.run([NODE, "-e", "require('./web/answers/labels.js'); require('./web/answers/sorting.js');" + script,
                          json.dumps([kinds_json(kinds), over, said])], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def kinds_json(kinds) -> dict:
    return {"fields": {k: list(v) for k, v in kinds.fields.items()},
            "links": {k: [list(p) for p in v] for k, v in kinds.links.items()}}


def kinds(pair: bool = True, overturn: bool = True) -> SimpleNamespace:
    of = [("Heard", "Version")] + ([("SaidBack", "Overturn")] if pair else [])
    return SimpleNamespace(fields={"Overturn": ("words", "at")} if overturn else {"Decided": ("chose",)},
                           links={"OVERTURNS": [("Overturn", "SaidBack")], "OF": of})


def test_the_overturn_with_a_saved_line_reads_the_same_in_python_and_javascript():
    py = python_says(kinds(), OVERTURN_ROWS, SAID_ROWS)
    assert json.dumps(js_says(kinds(), OVERTURN_ROWS, SAID_ROWS)) == json.dumps(py)
    said = {k: v for k, v in py}
    assert said["said-a"]["said_back"].startswith("I will use the history table, as asked")  # the newest line, cleaned and cut
    assert len(said["said-a"]["said_back"]) == 200 and said["said-a"]["said_back"].endswith("…")
    assert "said_back" not in said["decided-b"] and "said_back" not in said["decided-c"]  # no line, an empty one, not text
    assert said["decided-c"]["id"] == "overturn-matthew-4"  # the newest overturn of a target wins


def test_without_the_say_back_pair_there_is_no_line_in_either():
    py = python_says(kinds(pair=False), OVERTURN_ROWS, SAID_ROWS)
    assert json.dumps(js_says(kinds(pair=False), OVERTURN_ROWS, SAID_ROWS)) == json.dumps(py)
    assert all("said_back" not in v for _, v in py)


def test_without_overturn_kinds_both_are_empty():
    assert python_says(kinds(overturn=False), OVERTURN_ROWS, SAID_ROWS) == [] == js_says(kinds(overturn=False), OVERTURN_ROWS, SAID_ROWS)
