"""Which opening lines a helper that has heard may still be shown (docs/page-data.md, "the change answer's `opening`"):
the log rule `pagedata._same_as_heard` on entries made here, and the same rule in the judges' page's JavaScript on
the same entries, which must agree."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gatekeeper.changes import build_statement
from gatekeeper.pagedata import _LogFacts, _same_as_heard

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
V1, V2, AGENT = "version-jonathan-1", "version-jonathan-2", "agent-matthew-codex2"
SHIFT, GS, TEXTS = "choice-jonathan-clipboarding", "choice-jonathan-accountsignin", "choice-jonathan-keyboardrow"


def rec(copy, seq, action, seen=None, at="2026-11-28T11:00:00Z"):
    return {"kind": "received", "record": {"copy": copy, "seq": seq, "at": at, "seen": seen or {}, "action": action}}


def change(copy, seq, version, replaces, needs=(), goes=(), stays=()):
    text = build_statement("jonathan", copy, version, "idea-jonathan", "a sentence", "a reason", replaces, stays, goes,
                           [] if replaces else [(SHIFT, version, "History"), (GS, version, "Account sign-in")],
                           None if replaces else "Clipboard app", needs=needs)
    return rec(copy, seq, {"action": "change_of_mind", "statement": text, "assertion": {}, "credential": "x"})


ITEM = lambda kind, i, **f: {"action": "add_item", "kind": kind, "item_id": i, "fields": f}
LINK = lambda n, a, b: {"action": "add_link", "link": n, "from_id": a, "to_id": b}


def base(v1_needs=()):
    """Jonathan's version 1 (with the given needs written in its statement) and version 2, which drops Account sign-in;
    matthew's helper took a task under History, then heard version 2 having seen jonathan's records."""
    return [change("jonathan", 1, V1, "", needs=v1_needs),
            change("jonathan", 2, V2, V1, goes=(GS,), stays=(SHIFT,)),
            rec("matthew", 1, ITEM("Agent", AGENT, name="a", tool="codex")),
            rec("matthew", 2, ITEM("Work", "work-matthew-s", title="History")),
            rec("matthew", 3, LINK("SERVES", "work-matthew-s", SHIFT)),
            rec("matthew", 4, LINK("TOOK", AGENT, "work-matthew-s")),
            rec("matthew", 5, ITEM("Heard", "heard-matthew-2"), {"jonathan": 2}),
            rec("matthew", 6, LINK("OF", "heard-matthew-2", V2), {"jonathan": 2}),
            rec("matthew", 7, LINK("HEARD", AGENT, "heard-matthew-2"), {"jonathan": 2})]


def python_says(entries, answer, why):
    return _same_as_heard(_LogFacts(entries), AGENT, V2, answer, why)


def js_says(entries, answer, why):
    script = ("const A = require('./web/answers/pagedata.js'); const [e, a, w] = JSON.parse(process.argv[1]);"
              "const f = A.openingLogic.logFacts(e); console.log(JSON.stringify(A.openingLogic.sameAsHeard(f, %r, %r, a, w)));"
              % (AGENT, V2))
    out = subprocess.run([NODE, "-e", "require('./web/answers/labels.js'); require('./web/answers/sorting.js');" + script,
                          json.dumps([entries, answer, why])], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


NEEDS_WHY = [{"way": "needs", "choice": SHIFT, "needed": GS, "choice_title": "History", "needed_title": "Account sign-in"}]
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")


def both(entries, answer, why):
    py, js = python_says(entries, answer, why), js_says(entries, answer, why)
    assert py == js, (py, js)
    return py


def test_a_need_written_inside_a_confirmed_change_counts_and_the_line_is_shown():
    entries = base(v1_needs=[(SHIFT, GS)])   # "History needs Account sign-in", the way New change writes needs
    assert both(entries, "warning", NEEDS_WHY) is True


def test_the_same_need_with_no_record_of_it_before_the_hearing_is_not_shown():
    assert both(base(), "warning", NEEDS_WHY) is False
    later = base() + [rec("emma", 1, LINK("NEEDS", SHIFT, GS))]   # a separate need, not seen by matthew's laptop
    assert both(later, "warning", NEEDS_WHY) is False


def test_a_need_added_by_a_change_after_the_hearing_is_not_shown():
    after = base() + [change("emma", 1, "version-emma-3", V2, needs=[(SHIFT, GS)], stays=(SHIFT,))]
    assert both(after, "warning", NEEDS_WHY) is False   # a signed change after the hearing rewrites everything


def test_a_helper_whose_work_serves_no_part_keeps_its_words():
    entries = base()
    entries[3:6] = [rec("matthew", 3, ITEM("Work", "work-matthew-s", title="History")), rec("matthew", 4, LINK("TOOK", AGENT, "work-matthew-s"))]
    entries += []
    assert both(entries, None, []) is True
    # and work that came to serve a part later is a record the answer was not told of: it now has an answer
    assert both(entries + [rec("emma", 1, LINK("SERVES", "work-matthew-s", TEXTS))], "carry on", []) is False
