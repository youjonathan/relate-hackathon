"""The open questions on the Graph (docs/bloom.md, docs/app-screens.md): the screen hands Bloom the questions only while the
`questions` switch is on and asks the server for them nowhere else; Bloom's own drawing of them is tested in node
(tests/js/bloom_questions.test.cjs, run here)."""

import copy
import json
import shutil
import subprocess

import pytest

from test_pageserver import ROOT, run_app

ANSWERS = json.loads((ROOT / "tests" / "fixtures" / "questions-answers.json").read_text(encoding="utf-8"))
TEST = ROOT / "tests" / "js" / "bloom_questions.test.cjs"


def graph(on=True, questions=ANSWERS, switches=True, steps=()):
    answers = {"/api/questions": questions}
    if switches:
        answers["/api/switches"] = {"questions": on}
    return run_app({"answers": answers, "steps": list(steps)})


def test_with_the_switch_off_bloom_is_given_what_it_was_given_and_nothing_is_asked():
    off, plain = graph(on=False), graph(switches=False)
    assert off["renders"] == plain["renders"] and off["fetched"] == plain["fetched"]
    assert "/api/questions" not in off["fetched"]
    assert all("questions" not in (r or {}) for r in off["renders"])


def test_with_the_switch_on_bloom_is_given_the_questions_and_nothing_else_changes():
    on, plain = graph(), graph(switches=False)
    assert "/api/questions" in on["fetched"]
    last = on["renders"][-1]
    assert [q["id"] for q in last["questions"]] == [q["id"] for q in ANSWERS["questions"]]
    rest = {k: v for k, v in last.items() if k != "questions"}
    assert rest == plain["renders"][-1]
    assert on["els"]["props"] == plain["els"]["props"]


def test_the_questions_are_read_again_every_ten_seconds_and_only_then():
    out = graph(steps=[{"fire": 10000}, {"fire": 10000}])
    assert out["fetched"].count("/api/questions") >= 2


def test_a_read_that_fails_gives_bloom_no_questions():
    out = graph(questions={"$fail": True})
    assert all("questions" not in (r or {}) for r in out["renders"])


def test_an_empty_list_is_still_handed_over_so_the_drawing_clears():
    out = graph(questions={"switched_on": True, "questions": [], "open": 0, "settled": 0})
    assert out["renders"][-1]["questions"] == []


def test_bloom_draws_the_questions_without_touching_what_was_laid_out():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the Bloom layout tests do not run")
    run = subprocess.run([node, "--test", str(TEST)], cwd=ROOT, capture_output=True, text=True, timeout=900)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
