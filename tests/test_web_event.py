"""The event answer of the judges' no-install page (`web/answers/event.js`) gives what the page server
gives (`PageData.event`, GET /api/event for a visitor with no person and no project folder): the same
JSON on the played `jonathan` copy of `demo/sessions/example` at the end of the session and at earlier times,
played from a copy of the session cut to the records at or before that time (so "no event yet", "an event
and no answers list yet" and "no demo yet" are compared too), and the same status and reason for an idea
that is not there. The one field from the wall clock is `clock` (everything in it but `at`, `source` and
`words`): the page server reads the real time, the JS answer reads the step's time, so the test compares
the rest to the page server and the whole answer to the same read made with that step's time."""

import importlib.util
import json
import os
import shutil
import subprocess
from urllib.parse import parse_qs
from pathlib import Path

import pytest

from gatekeeper import demo, demostate, event, eventstate, pagedata, researchstate, session, switches
from test_webreplay import require_fresh

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "demo" / "sessions" / "example"
REPLAY = ROOT / "web" / "sessions" / "example" / "replay.json"
CHECK_JS = ROOT / "tests" / "js" / "web_event_check.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")

# The cut times are worked out from the replay (`_moments`), never written down: before the demo steps are
# signed; after the last run; before the event is signed; the event signed and no answers list yet; the
# last step. A session that lacks one of these leaves it out, and the test about it skips.
CLOCK_FIELDS = ("hours_left", "minutes_left", "seconds_left", "passed", "span", "line")


def _make_store():
    spec = importlib.util.spec_from_file_location("make_store", ROOT / "demo" / "store" / "make_store.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _creates(step: dict, kind: str) -> list[dict]:
    return [x for x in step["statements"] if x["q"].startswith(f"CREATE (n:`{kind}`")]


def _moments(replay: dict) -> dict[str, str]:
    """The cut times the replay offers, by name. A "before" time is the newest step time strictly before the
    signing, so a cut at it holds none of that signing's records."""
    steps = replay["steps"][1:]

    def first(kind):
        return next((s for s in steps if _creates(s, kind)), None)

    def before(step):
        return max((s["at"] for s in steps if s["at"] < step["at"]), default=None)

    out = {}
    demo_step, event_step, answers_step = first("Demo"), first("Event"), first("Answers")
    if demo_step and before(demo_step):
        out["before_demo"] = before(demo_step)
    runs = [s for s in steps if _creates(s, "Run")]
    if runs:
        out["after_runs"] = runs[-1]["at"]
    if event_step and before(event_step):
        out["before_event"] = before(event_step)
    if event_step and answers_step and before(answers_step) and event_step["at"] <= before(answers_step):
        out["event_only"] = before(answers_step)   # the event is signed and no answers list yet
    out["last"] = replay["last_at"]
    return out


def _idea_of(replay: dict) -> str:
    return next(x["p"]["id"] for s in replay["steps"] for x in _creates(s, "Idea"))


def _cut_session(to: Path, at: str) -> Path:
    """A copy of the example whose records files hold only the records signed at or before `at`."""
    shutil.copytree(SESSION, to)
    for f in (to / "records").glob("*.jsonl"):
        keep = [line for line in f.read_text(encoding="utf-8").splitlines() if json.loads(line)["at"] <= at]
        f.write_text("".join(line + "\n" for line in keep), encoding="utf-8")
    return to


def _page_answers(copy_dir: Path, now: str, ideas: list, tests: bool = False) -> list[dict]:
    """For each idea: the page server's answer (real clock), the same read with `now`, or the error. With
    `tests` the switch `demo_tests` is on for the page server (its environment name), so `pd.event` itself passes it."""
    out = []
    with pytest.MonkeyPatch.context() as mp, pagedata.PageData(copy_dir) as pd:
        if tests:
            mp.setenv("RELATE_SWITCHES_ON", "demo_tests")
        for idea in ideas:
            try:
                real = pd.event(idea)
            except eventstate.EventStateError as e:
                out.append({"status": e.status, "reason": str(e)})
                continue
            state = eventstate.event_state(demostate.Reader(pd.conn), pd.root / "changes.jsonl", idea, now=now,
                                           tests=tests)
            if state["event"]:
                for src in state["event"]["sources"]:
                    src["saved"] = pd._source_saved(src["sha256"])
            tags = (researchstate.read_line_kinds(demostate.Reader(pd.conn), pd.kinds, state["event"]["id"])
                    if state["event"] else {})
            same_time = {"ok": True, "idea": state["idea"], "person": None,
                         **{k: v for k, v in state.items() if k != "idea"}, **({"line_kinds": tags} if tags else {})}
            out.append({"answer": real, "same_time": same_time})
    return out


@pytest.fixture(scope="module")
def replay() -> dict:
    return require_fresh(REPLAY, SESSION)


@pytest.fixture(scope="module")
def results(replay, tmp_path_factory):
    """Python and JS answers for every case, from one node run."""
    make = _make_store()
    moments = _moments(replay)
    last = moments["last"]
    times = sorted(set(moments.values()))
    for t in times:   # each time is a step's own time
        assert any(s["at"] == t for s in replay["steps"]), t
    idea = _idea_of(replay)
    # `/api/event?idea=` reaches the page server as no idea: its route reads the address with parse_qs, which
    # drops a blank value; the page's shim does the same and calls the answer with null
    blank = parse_qs("idea=").get("idea")
    assert blank is None
    cases = [{"at": t, "idea": None} for t in times] + [{"at": t, "idea": idea} for t in times] + [
        {"at": last, "idea": "idea-nobody-has"}, {"at": last, "idea": blank}]
    clock = [[d, w, s] for d, w in (("2026-12-12T02:00:00Z", "Dec 11, 2026 @ 6:00pm PST"),
                                    ("2026-12-12T02:00:00Z", ""))
             for s in (3 * 86400 + 5, 566011, 90000, 3600, 3599, 5400, 900, 2700, 150, 90, 30, 29, 1, 0, -1,
                       -45, -90, -3600, -9000, -450, -54000, 10, 8 * 60 + 30, 3 * 3600 + 1500)]
    spec = tmp_path_factory.mktemp("spec") / "cases.json"
    on_cases = [{"at": t, "idea": None} for t in times] + [{"at": t, "idea": idea} for t in times] + [
        {"at": last, "idea": "idea-nobody-has"}]
    spec.write_text(json.dumps({"cases": cases, "on_cases": on_cases, "clock": clock,
                                "sha": ["", "abc", "Dashboard é \U0001f600 x" * 20, "a" * 55, "a" * 56, "a" * 64]}),
                    encoding="utf-8")
    env = dict(os.environ, HOME=str(tmp_path_factory.mktemp("home")), DO_NOT_TRACK="1")
    proc = subprocess.run([NODE, str(CHECK_JS), str(REPLAY), str(spec)], capture_output=True, text=True,
                          timeout=300, cwd=ROOT, env=env)
    assert proc.returncode == 0, proc.stderr
    js = json.loads(proc.stdout.strip().splitlines()[-1])
    py = {}
    # HOME is a temporary folder while this module's tests run, and is put back when they finish, so tests that
    # run later in the same process see the HOME they started with
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(tmp_path_factory.mktemp("pyhome")))
        # the answers with no switch: the page server reads a switch file with `demo_tests` off, as the judges' page's context has no switch
        off_file = tmp_path_factory.mktemp("switch-off") / "switches.json"
        off_file.write_text(json.dumps({**json.loads(switches.FILE.read_text(encoding="utf-8")), "demo_tests": False}), encoding="utf-8")
        mp.setattr(switches, "FILE", off_file)
        for t in times:
            cut = _cut_session(tmp_path_factory.mktemp("cut") / "example", t) if t != last else SESSION
            root = tmp_path_factory.mktemp("played")
            graph = make.play_session(cut, "jonathan", root)
            py[t] = _page_answers(graph.parent, t, [None, idea, "idea-nobody-has"])
            py[(t, "on")] = _page_answers(graph.parent, t, [None, idea, "idea-nobody-has"], tests=True)
        js["on_cases"] = on_cases
        yield cases, js, py, times, idea, moments


def _expected(py, case, idea):
    """The page server's answer for a case: the three ideas it was asked, in order (a blank one is None)."""
    return py[case["at"]][[None, idea, "idea-nobody-has"].index(case["idea"])]


def _no_clock(answer: dict) -> dict:
    out = dict(answer)
    out["clock"] = {k: v for k, v in answer["clock"].items() if k not in CLOCK_FIELDS}
    return out


def test_the_js_answer_equals_the_page_servers_at_every_time(results):
    cases, js, py, times, idea, moments = results
    assert len(js["answers"]) == len(cases)
    for case, got in zip(cases, js["answers"]):
        want = _expected(py, case, idea)
        assert got["now"] == case["at"]
        if "answer" in want:
            assert got["answer"] == want["same_time"], case
            # against the page server's own read (the real clock): everything but the clock's time fields
            assert _no_clock(got["answer"]) == _no_clock(want["answer"]), case
            assert {k for k in got["answer"]["clock"]} == {k for k in want["answer"]["clock"]}
        else:
            assert (got["status"], got["reason"]) == (want["status"], want["reason"]), case


def _by(results):
    cases, js, py, times, idea, moments = results
    return {(c["at"], c["idea"]): a for c, a in zip(cases, js["answers"])}, idea, moments


def test_the_cases_cover_what_the_answer_has(results):
    """The comparison above is not between two empty answers."""
    by, idea, moments = _by(results)
    full = by[(moments["last"], idea)]["answer"]
    assert full["event"]["name"] and full["lines"] and full["items"]
    assert any(ln["answered_by"] for ln in full["lines"]) and any(ln["not_counting"] for ln in full["lines"])
    assert any(it["shown_by"] for it in full["items"])
    assert full["answers"]["marks"] and full["parts"] and full["steps"]
    assert {s["state"] for it in full["items"] for s in it["shown_by"]} <= set(demostate.STATES)


def test_the_items_show_the_states_the_runs_give(results):
    """The items show steps in two of the demo's four states (the other two, "run it again" and "broken by
    a cut", show only in the reads the answer lists, which are compared too)."""
    cases, js, *_ = results
    shown = {x["state"] for ans in js["answers"] if "answer" in ans for it in ans["answer"]["items"]
             for x in it["shown_by"]}
    if not shown:
        pytest.skip("the session shows no demo step against an item")
    assert shown <= set(demostate.STATES)
    if "after_runs" in results[5]:
        assert "worked" in shown


def test_no_event_yet(results):
    by, idea, moments = _by(results)
    if "before_event" not in moments:
        pytest.skip("the session has no moment before the event is signed")
    answer = by[(moments["before_event"], idea)]["answer"]
    assert answer["event"] is None and answer["lines"] == []


def test_no_demo_yet(results):
    by, idea, moments = _by(results)
    if "before_demo" not in moments:
        pytest.skip("the session has no moment before the demo steps are signed")
    answer = by[(moments["before_demo"], idea)]["answer"]
    assert answer["steps"] == [] and answer["clock"]["source"] == ("event" if answer["event"] else None)


def test_an_event_and_no_answers_list_yet(results):
    by, idea, moments = _by(results)
    if "event_only" not in moments:
        pytest.skip("the session has no moment with the event signed and no answers list")
    only = by[(moments["event_only"], idea)]["answer"]
    assert only["event"] and only["answers"] is None and only["lines"] and not any(ln["answered_by"] for ln in only["lines"])


def test_an_idea_that_is_not_there_and_a_blank_one(results):
    """An idea nobody has is a 404. A blank `?idea=` is no idea at all (the page server's route drops it, and
    so does the page's shim, which calls the answer with null): the visitor gets what no idea gives."""
    cases, js, py, times, idea, moments = results
    last = moments["last"]
    by, *_ = _by(results)
    assert by[(last, "idea-nobody-has")]["status"] == 404
    blank = parse_qs("idea=").get("idea")
    assert blank is None
    # the blank case (the last one listed) is the page server's answer for the route's reading of `?idea=`
    # (compared above) and is the same JS answer as the call with no idea
    assert cases[-1] == {"at": last, "idea": blank}
    plain = [a for c, a in zip(cases, js["answers"]) if c == {"at": last, "idea": None}]
    assert len(plain) == 2 and plain[0] == plain[1] and "answer" in plain[0]
    assert _expected(py, cases[-1], idea) == py[last][0]


def test_the_clock_is_the_page_servers_for_any_time(results):
    cases, js, py, times, idea, moments = results
    for now, got in js["clock"]:
        deadline = got["at"]
        words = got["words"]
        want = demostate.deadline_line(None, now, {"deadline": deadline, "words": words or ""})
        assert got == want, now


def test_the_copied_cypher_texts_are_the_python_constants(results):
    texts = results[1]["texts"]
    from gatekeeper import sorting
    python = {
        "CURRENT_EVENTS": event.CURRENT_EVENTS, "CURRENT_ANSWERS": event.CURRENT_ANSWERS,
        "CURRENT_DEMOS": demo.CURRENT_DEMOS, "IDEAS": demostate.IDEAS, "IDEA_VERSIONS": demostate.IDEA_VERSIONS,
        "DEMO_FACTS": demostate.DEMO_FACTS, "DEMO_STEPS": demostate.DEMO_STEPS, "RUNS": demostate.RUNS,
        "NEEDS_OUT": demostate.NEEDS_OUT, "UP_STEP": demostate.UP_STEP, "DROPPED_BY": demostate.DROPPED_BY,
        "EVENT_DEADLINE": demostate.EVENT_DEADLINE, "PART_TITLES": demostate.PART_TITLES,
        "FILE_PATHS": demostate.FILE_PATHS, "WORK_TITLES": demostate.WORK_TITLES,
        "AGENT_NAMES": demostate.AGENT_NAMES, "TEST_RUNS": demostate.TEST_RUNS, "LINE_TAGS": researchstate._LINE_TAGS,
    }
    assert texts == python
    queries = json.loads((ROOT / "web" / "queries.json").read_text(encoding="utf-8"))
    for name in ("EVENT_FACTS", "EVENT_LINES", "EVENT_ITEMS", "ANSWERS_FACTS", "LINE_WALK", "ITEM_WALK",
                 "LIVE_PARTS", "CUT_OF"):
        assert queries["eventstate"][name] == getattr(eventstate, name)
    assert queries["sorting"]["LIVE_STEP"] == sorting.LIVE_STEP
    assert queries["sorting"]["DROPPED_STEP"] == sorting.DROPPED_STEP


def test_the_sha256_in_js_is_sha256(results):
    for text, mine, theirs in results[1]["sha"]:
        assert mine == theirs, text


def test_the_walk_texts_the_answer_names_are_the_python_ones(results):
    """`queries[].what` and `cypher` of the last answer are the page server's (equal above); here, that
    every read the answer shows was named, never the fallback."""
    cases, js, py, times, idea, moments = results
    for got in js["answers"]:
        for q in got.get("answer", {}).get("queries", []):
            assert q["what"] != "query"


def test_the_js_answer_with_the_switch_on_equals_the_page_servers(results):
    """With `switches.demo_tests` on in the context, the JS answer is `event_state(..., tests=True)` for the
    same graph and log, with no project folder (so never a `work landed` reason)."""
    cases, js, py, times, idea, moments = results
    on_cases = js["on_cases"]
    assert len(js["on_answers"]) == len(on_cases)
    ideas = [None, idea, "idea-nobody-has"]
    for case, got in zip(on_cases, js["on_answers"]):
        want = py[(case["at"], "on")][ideas.index(case["idea"])]
        if "answer" in want:
            assert got["answer"] == want["same_time"], case
            assert _no_clock(got["answer"]) == _no_clock(want["answer"]), case
        else:
            assert (got["status"], got["reason"]) == (want["status"], want["reason"]), case


def test_the_saved_example_has_five_results_and_the_switch_on_shows_the_newest_of_each_step(results):
    cases, js, py, times, idea, moments = results
    ids = {json.loads(line)["action"].get("item_id") for f in (SESSION / "records").glob("*.jsonl")
           for line in f.read_text(encoding="utf-8").splitlines()
           if json.loads(line)["action"].get("kind") == "TestRun"}
    assert len(ids) == 5
    last = next(a for c, a in zip(js["on_cases"], js["on_answers"]) if c == {"at": moments["last"], "idea": idea})
    answer = last["answer"]
    shown = [s["test"] for s in answer["steps"] if s["test"] is not None]
    assert shown and {t["id"] for t in shown} < ids   # the newest of each step: fewer than the five
    assert answer["tests"]["on"] and answer["tests"]["line"].startswith(f"{len(shown)} of {len(answer['steps'])} steps")
    assert all(set(s) == {"id", "title", "state", "test", "test_again"} for s in answer["steps"])
    assert all(s["test"]["line"] and s["state"] for s in answer["steps"] if s["test"])


def test_with_no_switch_in_the_context_the_js_answer_has_no_new_key(results):
    """The judges' page carries no switches (it answers no `/api/switches`): the answer is the old one."""
    cases, js, *_ = results
    for got in js["answers"]:
        if "answer" in got:
            assert "tests" not in got["answer"]
            assert all(set(s) == {"id", "title"} for s in got["answer"]["steps"])


def test_the_test_runs_text_is_the_python_constant(results):
    assert results[1]["texts"]["TEST_RUNS"] == demostate.TEST_RUNS
