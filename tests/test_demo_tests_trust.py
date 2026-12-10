"""The reads of test results trust nothing a record says about itself (docs/demo-check.md, "Test results"):
a TestRun's fields are read defensively (a number, true or false or a made-up result word never breaks a read),
its laptop is the copy that wrote the record that added it (never the id), and a link that puts it OF a step
counts only when the same copy wrote it. Python and the judges' page (`web/answers/event.js`) are held equal on
the same made-up rows and log entries. The copies are the ones `test_demo_test_state.py` builds; the names here
are made up (ann, bob, cy)."""

import copy
import json
import os
import subprocess

import pytest

from gatekeeper import cli, demostate, demotests, eventstate, labels, pagedata, sorting, talk
from test_changes import C, L
from test_demo_state import S1, S2, S3, S4, clock, put, scene, step, world  # noqa: F401
from test_demo_statements import sync_both
from test_demo_test_state import at, git, repo, commit_change, result_of, tread, tworld  # noqa: F401
from test_event_demo_tests import read as event_read
from test_web_event import CHECK_JS, NODE, REPLAY, ROOT, SESSION, _make_store, require_fresh


# ---- one TestRun row, read defensively ---------------------------------------------------------

def row(**kw):
    return {"id": "testrun-ann-1", "at": "2026-12-01T10:00:00Z", "result": "passed", "commit": "3f2a9c1e5d",
            "dirty": "no", "seconds": "1.5", "exit_code": "0", "output": "ok", **kw}


@pytest.mark.parametrize("bad", [1234567, 1.5, True, False, None, ["passed"], {"a": 1}, "Passed", "exploded", "",
                                 "\x1b]0;PWNED\x07failed", "failed\n", "timed  out"])
def test_a_row_whose_result_is_not_text_and_one_of_the_three_words_is_not_a_result(bad):
    assert demostate._test_fields(row(result=bad)) is None


@pytest.mark.parametrize("bad", [1234567, True, None, ["x"]])
def test_a_row_whose_time_is_not_text_is_not_a_result(bad):
    assert demostate._test_fields(row(at=bad)) is None


@pytest.mark.parametrize("word", demotests.RESULTS)
def test_each_of_the_three_result_words_is_a_result(word):
    assert demostate._test_fields(row(result=word))["result"] == word


@pytest.mark.parametrize("field, good, bad", [
    ("commit", ["abcd", "3f2a9c1e5d7b0a4c8e6f1a2b3c4d5e6f7a8b9c0d", "a" * 64], [1234567, True, ["abcd"], "abc", "a" * 65, "ABCDEF12",
                                                                                "abcg", "--output=/x", "abcd\n", "HEAD~1"]),
    ("exit_code", ["0", "1", "-9", "-1234", "1234"], [1, True, 1.5, "12345", "--1", "1.5", "", "1e3", "٣", "1\n"]),
    ("seconds", ["2", "1.5", "60.0", ".5", "5.", "123456789.", "1234567890"],
     [1.5, 7, True, "1.2.3", ".", "", "12345678901", "1e5", "-1", "1,5", "5\n"]),
])
def test_a_field_that_is_not_well_formed_reads_as_empty(field, good, bad):
    for v in good:
        assert demostate._test_fields(row(**{field: v}))[field] == v
    for v in bad:
        assert demostate._test_fields(row(**{field: v}))[field] == "", (field, v)


def test_dirty_is_true_only_for_the_text_yes():
    for v, want in (("yes", True), ("no", False), ("Yes", False), (True, False), (1, False), (None, False), ("", False)):
        assert demostate._test_fields(row(dirty=v))["dirty"] is want


def test_output_is_text_and_loses_control_characters_and_colour_codes_but_keeps_newlines_and_tabs():
    dirty = "\x1b[31mred\x1b[0m\x00\x07bell\x1b]0;title\x07 \x7f\x08end\r\nnext\tcell\n"
    assert demostate._test_fields(row(output=dirty))["output"] == "redbell]0;title end\nnext\tcell\n"
    for v in (1234567, True, None, ["x"]):
        assert demostate._test_fields(row(output=v))["output"] == ""


# ---- every read survives what a record holds ---------------------------------------------------

BAD_FIELDS = [("commit", 1234567), ("commit", True), ("commit", 1.5), ("dirty", True), ("dirty", 1), ("seconds", 12),
              ("seconds", False), ("exit_code", 1), ("exit_code", True), ("output", 5), ("output", True),
              ("output", "\x1b[2J\x1b]0;PWNED\x07\x00x"), ("commit", "--output=/tmp/x"), ("exit_code", "1\x1b[2J"),
              ("seconds", "1\x1b[2J")]


def reads(gk, tworld, capsys=None):
    """Every read of the answer that carries test results, on the laptop's own connection."""
    a = tread(gk)
    e = event_read(gk, tests=True)
    both = gk._call(lambda: demostate.demo_and_cut(demostate.Reader(gk._store._conn), gk.copy.changes_path,
                                                   tests=True))["state"]
    facts = talk.demo_test_facts(e)
    return a, e, both, facts


def plain_text(x):
    return json.dumps(x)


@pytest.mark.parametrize("field, bad", BAD_FIELDS)
def test_a_non_text_or_malformed_field_never_breaks_a_read_and_shows_as_empty(tworld, clock, field, bad):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "b1", S1, **{field: bad})
    a, e, both, facts = reads(laptop, tworld)
    t = step(a, S1)["test"]
    assert t["result"] == "passed" and isinstance(t["line"], str) and isinstance(t["output"], str)
    for key in ("commit", "short", "seconds", "exit_code"):
        assert isinstance(t[key], str)
    assert isinstance(t["dirty"], bool)
    assert "\x1b" not in plain_text(t) and "\\u001b" not in plain_text(t) and "\\u0000" not in plain_text(t)
    assert t["output"] == ("ok" if field != "output" else t["output"])
    assert next(s for s in e["steps"] if s["id"] == S1)["test"] == t
    assert next(s for s in both["steps"] if s["id"] == S1)["test"] == t
    assert any(t["line"] in line for _, line in facts)
    if field == "commit":
        assert t["commit"] == "" and t["short"] == "" and "outside git" in t["line"]


@pytest.mark.parametrize("result", [5, True, 1.5, "exploded", "\x1b]0;PWNED\x07failed", "PASSED", ""])
def test_a_row_with_no_valid_result_is_no_result_at_all(tworld, clock, result):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "r1", S2, result)
    a, e, both, facts = reads(laptop, tworld)
    s = step(a, S2)
    assert s["test"] is None and s["test_again"] is None and s["state"] != demostate.TEST_FAILED
    assert a["tests"]["line"].startswith("0 of 4 steps have a test result")
    assert all(x["test"] is None for x in e["steps"])
    assert any("No test result yet." in line for _, line in facts)


def test_a_row_that_is_no_result_does_not_hide_an_older_good_one(tworld, clock):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:40:00Z")
    result_of(laptop, "g1", S1, "passed")
    at(clock, "2026-11-28T11:50:00Z")
    result_of(laptop, "g2", S1, 7)
    assert step(tread(laptop), S1)["test"]["id"] == "testrun-laptop-g1"


def test_the_command_and_the_page_reads_survive_and_print_no_terminal_code(tworld, clock, capsys, monkeypatch):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "c1", S1, commit=1234567, dirty=True, seconds=9, exit_code=True, output="\x1b[31mred\x1b[0m")
    result_of(laptop, "c2", S2, "\x1b]0;PWNED\x07failed")
    result_of(laptop, "c3", S3, "failed", exit_code="1\x1b[2J", seconds="3\x1b]0;x\x07")
    tworld.close_all()
    monkeypatch.setenv("RELATE_SWITCHES_ON", "demo_tests")
    assert cli.main(["demo", str(tworld.laptop)]) == 0
    out = capsys.readouterr()
    assert out.err == "" and "\x1b" not in out.out and "\x07" not in out.out
    assert "   Test passed at 11:45 outside git on laptop's laptop." in out.out.splitlines()
    assert "   Test failed at 11:45 outside git on laptop's laptop." in out.out.splitlines()
    assert "   No test result yet." in out.out.splitlines()
    assert cli.main(["event", str(tworld.laptop)]) in (0, 1)       # the event command: no crash (1 = no event signed)
    err = capsys.readouterr().err
    assert "Traceback" not in err and "TypeError" not in err and "AttributeError" not in err
    with pagedata.PageData(tworld.laptop) as pd:                    # what GET /api/event answers
        try:
            ev = pd.event(None)
        except eventstate.EventStateError:
            ev = None
    if ev is not None:
        json.dumps(ev)


# ---- the laptop is the copy of the record that added the TestRun -------------------------------

def rename_copy(monkeypatch, old, new):
    """The change log as this copy reads it, with the records `old` wrote carrying the copy name `new` (the
    gatekeeper only lets a copy pick ids that carry its own name, so a record whose copy and id disagree, or a
    copy named `<other>-x`, is made by renaming what the log says)."""
    real = labels.read_log

    def read(path):
        out = copy.deepcopy(real(path))
        for e in out:
            if e["record"]["copy"] == old:
                e["record"]["copy"] = new
        return out
    monkeypatch.setattr(labels, "read_log", read)


def test_the_laptop_is_the_copy_that_wrote_the_record_and_never_the_id(tworld, clock, monkeypatch):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "z1", S1)                               # the id says laptop
    assert step(tread(laptop), S1)["test"]["laptop"] == "laptop"
    rename_copy(monkeypatch, "laptop", "ann")                 # the log says ann wrote it
    t = step(tread(laptop), S1)["test"]
    assert (t["id"], t["laptop"]) == ("testrun-laptop-z1", "ann")
    assert t["line"].endswith("on ann's laptop.")
    assert event_read(laptop, tests=True)["steps"][0]["test"] == t


def test_a_result_whose_record_is_not_in_this_copys_log_shows_with_no_laptop_and_says_so(tworld, clock, tmp_path):
    laptop = scene(tworld, clock)
    result_of(laptop, "n1", S1)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    a = laptop._call(lambda: demostate.demo_state(laptop._store._conn, empty, tests=True))
    t = step(a, S1)["test"]
    assert t["laptop"] is None and t["line"].endswith("on a laptop this copy cannot name.")
    assert [r["kind"] for r in step(a, S1)["test_again"]] == ["no record"]


# ---- a link counts only when the same copy wrote it --------------------------------------------

def test_another_copys_link_of_your_result_to_a_step_is_ignored_in_display_and_in_runner_view(tworld, clock, repo):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    at(clock, "2026-11-28T11:45:00Z")
    own = result_of(laptop, "a1", S1, commit=git(repo, "rev-parse", "HEAD"))
    sync_both(tworld, laptop, cloud)
    for s in (S2, S3, S4):                                   # the cloud's helper links the laptop's result to other steps
        put(cloud, C, action="add_link", link="OF", from_id=own, to_id=s)
    sync_both(tworld, laptop, cloud)
    for gk, name in ((laptop, "laptop"), (cloud, "cloud")):
        a = tread(gk)
        assert step(a, S1)["test"]["id"] == own
        assert [step(a, s)["test"] for s in (S2, S3, S4)] == [None, None, None]
        assert a["tests"]["line"] == "1 of 4 steps have a test result: 1 passed, 0 failed, 0 timed out."
        view = gk._call(lambda gk=gk, name=name: demostate.runner_view(gk._store._conn, gk.copy.changes_path, repo, name))
        assert [v["test"] is not None for v in view] == [name == "laptop", False, False, False]
    assert not any(s["state"] == demostate.TEST_FAILED for s in tread(laptop)["steps"])


def test_a_result_linked_by_its_own_copy_to_two_steps_counts_for_both_and_your_own_result_is_still_yours(tworld, clock, repo):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    at(clock, "2026-11-28T11:45:00Z")
    own = result_of(laptop, "a1", S1)
    put(laptop, L, action="add_link", link="OF", from_id=own, to_id=S2)
    foreign = result_of(cloud, "c1", S2, "failed", who=C, copy="cloud")
    sync_both(tworld, laptop, cloud)
    a = tread(laptop)
    assert step(a, S1)["test"]["id"] == own and step(a, S2)["test"]["id"] in (own, foreign)
    view = laptop._call(lambda: demostate.runner_view(laptop._store._conn, laptop.copy.changes_path, repo, "laptop"))
    assert [v["test"] and v["test"]["id"] for v in view] == [own, own, None, None]
    cview = cloud._call(lambda: demostate.runner_view(cloud._store._conn, cloud.copy.changes_path, repo, "cloud"))
    assert [v["test"] and v["test"]["id"] for v in cview] == [None, foreign, None, None]


def test_runner_view_does_not_call_a_result_its_own_by_its_id(tworld, clock, repo, monkeypatch):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "f1", S1)                                # id testrun-laptop-f1
    rename_copy(monkeypatch, "laptop", "laptop-x")             # a copy named laptop-x wrote it
    def view(name):
        return laptop._call(lambda: demostate.runner_view(laptop._store._conn, laptop.copy.changes_path, repo, name))
    assert all(v["test"] is None for v in view("laptop"))
    assert view("laptop-x")[0]["test"]["id"] == "testrun-laptop-f1"


def test_a_link_with_a_record_missing_does_not_count_for_runner_view_and_counts_for_display(tworld, clock, repo, tmp_path):
    laptop = scene(tworld, clock)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "m1", S1)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    view = laptop._call(lambda: demostate.runner_view(laptop._store._conn, empty, repo, "laptop"))
    assert all(v["test"] is None for v in view)
    a = laptop._call(lambda: demostate.demo_state(laptop._store._conn, empty, tests=True))
    assert step(a, S1)["test"]["id"] == "testrun-laptop-m1"


def test_the_id_is_not_read_for_a_laptop_or_ownership_anywhere():
    src = open(demostate.__file__, encoding="utf-8").read()
    assert "_TESTRUN_ID" not in src and 'startswith(prefix' not in src and 'f"testrun-' not in src
    js = open(ROOT / "web" / "answers" / "event.js", encoding="utf-8").read()
    assert "TESTRUN_ID" not in js


# ---- the shared agent's facts ------------------------------------------------------------------

def test_the_facts_use_the_new_line_and_never_the_output(tworld, clock):
    laptop = scene(tworld, clock)
    cloud = tworld.open(tworld.cloud)
    sync_both(tworld, laptop, cloud)
    at(clock, "2026-11-28T11:45:00Z")
    result_of(cloud, "q1", S1, who=C, copy="cloud", output="SECRET-OUTPUT\x1b[31m")
    sync_both(tworld, laptop, cloud)
    facts = talk.demo_test_facts(event_read(laptop, tests=True))
    text = " ".join(line for _, line in facts)
    assert "Test passed at 11:45 outside git on cloud's laptop." in text
    assert "SECRET-OUTPUT" not in text and "\x1b" not in text


# ---- the judges' page reads the same -----------------------------------------------------------

def entry(copy, seq, **act):
    return {"kind": "received", "record": {"seq": seq, "copy": copy, "helper": "h", "at": "2026-12-01T10:00:00Z",
                                           "action": act, "seen": {}}}


def added(copy, seq, item_id):
    return entry(copy, seq, action="add_item", kind="TestRun", item_id=item_id, fields={})


def linked(copy, seq, item_id, step_id):
    return entry(copy, seq, action="add_link", link="OF", from_id=item_id, to_id=step_id)


def crafted(steps):
    """Rows and log entries on the saved example's steps: bad fields, an id that lies, a foreign link, a missing
    record, and a result nobody can read."""
    s1, s2, s3, s4 = steps[:4]
    rows = [
        row(id="testrun-ann-1", step=s1, commit=1234567, dirty=True, seconds=9, exit_code=True,
            output="\x1b[31mred\x1b[0m\x00bell\x07 ok\nnext\tcell"),
        row(id="testrun-ann-2", step=s2, result=5),
        row(id="testrun-ann-3", step=s2, result="failed\x1b]0;x\x07", at="2026-12-01T10:05:00Z"),
        row(id="testrun-jonathan-zz", step=s3, result="failed", at="2026-12-01T10:06:00Z", exit_code="1", commit="9b8d7e6aa"),
        row(id="testrun-ann-4", step=s3, result="timed out", at="2026-12-01T10:01:00Z", seconds="60.0", commit="ABCDEF1"),
        row(id="testrun-cy-5", step=s4, result="failed", at="2026-12-01T10:07:00Z", exit_code="12345"),
        row(id="testrun-ann-6", step=s4, result="passed", at="2026-12-01T10:02:00Z"),
        row(id="testrun-ann-1", step=s4, result="failed", at="2026-12-01T10:09:00Z"),
        row(id="testrun-ann-7", step=s1, result="passed", at="2026-12-01T10:03:00Z", commit="abcdef0123", dirty="yes"),
    ]
    entries = [
        added("ann", 1, "testrun-ann-1"), linked("ann", 2, "testrun-ann-1", s1),
        linked("bob", 3, "testrun-ann-1", s4),                                  # bob's link of ann's result: ignored
        added("mallory", 4, "testrun-jonathan-zz"), linked("mallory", 5, "testrun-jonathan-zz", s3),
        added("ann", 6, "testrun-ann-4"), linked("ann", 7, "testrun-ann-4", s3),
        added("ann", 8, "testrun-ann-6"), linked("bob", 9, "testrun-ann-6", s4),  # only bob linked it: ignored
        added("cy", 10, "testrun-cy-5"),                                         # no link record in the log: shown
        added("ann", 11, "testrun-ann-7"), linked("ann", 12, "testrun-ann-7", s1),
    ]
    return rows, entries


@pytest.mark.skipif(NODE is None, reason="node is not on the PATH")
def test_the_judges_page_reads_the_same_made_up_rows_and_entries_as_python(tmp_path_factory, monkeypatch):
    replay = require_fresh(REPLAY, SESSION)
    last = replay["last_at"]
    make = _make_store()
    graph = make.play_session(SESSION, "jonathan", tmp_path_factory.mktemp("played"))
    with pytest.MonkeyPatch.context() as mp, pagedata.PageData(graph.parent) as pd:
        mp.setenv("RELATE_SWITCHES_ON", "demo_tests")
        real = eventstate.event_state(demostate.Reader(pd.conn), pd.root / "changes.jsonl", None, now=last, tests=True)
        steps = [s["id"] for s in real["steps"]]
        rows, entries = crafted(steps)
        real_read, real_run = labels.read_log, sorting.run
        mp.setattr(labels, "read_log", lambda path: [*real_read(path), *entries])
        mp.setattr(sorting, "run", lambda conn, st, params=None:
                   [dict(r) for r in rows] if st == demostate.TEST_RUNS else real_run(conn, st, params))
        py = eventstate.event_state(demostate.Reader(pd.conn), pd.root / "changes.jsonl", None, now=last, tests=True)
    spec = tmp_path_factory.mktemp("trust") / "cases.json"
    spec.write_text(json.dumps({"cases": [], "trust_cases": [{"at": last, "idea": None, "test_rows": rows,
                                                              "entries": entries}]}), encoding="utf-8")
    env = dict(os.environ, HOME=str(tmp_path_factory.mktemp("home")), DO_NOT_TRACK="1")
    proc = subprocess.run([NODE, str(CHECK_JS), str(REPLAY), str(spec)], capture_output=True, text=True,
                          timeout=300, cwd=ROOT, env=env)
    assert proc.returncode == 0, proc.stderr
    js = json.loads(proc.stdout.strip().splitlines()[-1])["trust_answers"][0]["answer"]
    assert js["steps"] == py["steps"] and js["tests"] == py["tests"]
    by = {s["id"]: s for s in py["steps"]}
    # step 1: the newest row is ann-7 (bad fields in ann-1 read as empty); both are ann's
    assert by[steps[0]]["test"]["id"] == "testrun-ann-7" and by[steps[0]]["test"]["laptop"] == "ann"
    # step 2: no row there is a result
    assert by[steps[1]]["test"] is None
    # step 3: the id says jonathan, the record says mallory
    assert by[steps[2]]["test"]["id"] == "testrun-jonathan-zz" and by[steps[2]]["test"]["laptop"] == "mallory"
    # step 4: bob's links are ignored; cy's result has no link record in the log: shown
    t4 = by[steps[3]]["test"]
    assert t4["id"] == "testrun-cy-5" and t4["laptop"] == "cy" and t4["exit_code"] == ""
    assert not any(s["test"] and s["test"]["id"] == "testrun-ann-6" for s in py["steps"])
    for s in py["steps"]:
        assert "\x1b" not in json.dumps(s["test"]) and "\\u001b" not in json.dumps(s["test"])
