"""With the `questions` switch off nothing a person can see changes (docs/questions.md, "The switch"). One copy holds a
question that is picked (with a note on its option and a helper on each option) and a question that is still open; a page
server runs over it with the switch as committed and again with `RELATE_SWITCHES_ON=questions`, and every route that is not
a question route answers the same both times. The question routes, the drafting command and the screens, run in node
through tests/js/app_harness.cjs, answer or draw nothing of questions while the switch is off.

Hook texts are tested in tests/test_question_hooks.py. Every passkey here is a software passkey: the tests show the
checks work, not that a real passkey protects anyone. Ports 8860 to 8899 (as tests/test_question_reads.py); every server is stopped by its process id."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import test_always_on
import test_demo_state as dstate
from gatekeeper import hooks, keys, questions, research, switches
from gatekeeper import gatekeeper as gkmod
from gatekeeper.copy import Copy, install_slip
from test_app_writes import Page
from test_changes import C, L, World
from test_pageserver import ROOT, run_app
from test_question_reads import NEW_LINES, NOTE2, T, note, other_idea, picked
from test_question_statements import IDEA, O1, O3, Q1, Q2, TEXTS, V3
from test_research_notes import helper_slip_text
from test_screen_question import QID, SCREEN as QUESTION_SCREEN
from test_screen_questions_graph import graph
from test_screen_questions_plan import ANSWERS, OFF_WORDS, change, product
from test_screen_change import V2 as CHANGE_V2
from test_screen_queue import ROW, go as queue_go, queue

OFF_LINE = "questions are switched off on this laptop: switches.json"
EMPTY = {"switched_on": False, "questions": [], "open": 0, "settled": 0}
# the routes that are not question routes: each answers the same with the switch off or on (the copy holds two ideas, so
# the demo and the event name one)
PLAIN_ROUTES = ["/api/copies", "/api/changes", "/api/helpers", "/api/graph", f"/api/demo?idea={IDEA}", f"/api/event?idea={IDEA}",
                "/api/research", "/api/decided"]


def port_from_8860() -> int:
    for port in range(8860, 8900):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port from 8860 to 8899")


def settled(answer):
    """An answer without the time the server says it was made (`served_at` of /api/copies)."""
    status, body = answer
    return status, ({k: v for k, v in body.items() if k != "served_at"} if isinstance(body, dict) else body)


def read_routes(page, ids):
    """Each plain route (and the page of each change) as (status, answer)."""
    out = {path: page.get(path) for path in PLAIN_ROUTES}
    for vid in ids:
        out[f"/api/changes/{vid}"] = page.get(f"/api/changes/{vid}")
        out[f"/api/graph?version={vid}"] = page.get(f"/api/graph?version={vid}")
    return out


@pytest.fixture(scope="module")
def shown(tmp_path_factory):
    """The answers of two page servers over one copy that holds questions: the switch as committed, then on."""
    mp = pytest.MonkeyPatch()
    home = tmp_path_factory.mktemp("home")
    for name in ("RELATE_SWITCHES_ON", "RELATE_HOOKS_SESSION", "CODEX_COMPANION_SESSION_ID"):
        mp.delitem(test_always_on.ENV, name, raising=False)
        mp.delenv(name, raising=False)
    mp.setitem(test_always_on.ENV, "HOME", str(home))
    mp.setitem(test_always_on.ENV, "RELATE_NO_BROWSER", "1")
    clock = dstate.Clock()
    clock.t = T["first"]
    mp.setattr(gkmod, "_now", clock)
    world = World(tmp_path_factory.mktemp("world"))
    lines = tuple(dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES + NEW_LINES))
    for root, name, copy_name in ((world.laptop, L, "laptop"), (world.cloud, C, "cloud")):
        data = helper_slip_text(name, copy_name, world.helper_keys[name][1], lines)
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    try:
        gk = picked(world, clock)                       # the first question: asked, noted, built on, picked, heard
        other_idea(world, gk, clock, "2026-12-06T10:45:00Z")   # a second question, still open, on its own idea
        clock.t = "2026-12-06T10:50:00Z"
        note(gk, NOTE2, O3, "SUPPORTS", title="Blue is calm", summary="a volunteer said so")
        world.close_all()
        out = {"copy": world.laptop}
        for key, on in (("off", False), ("on", True)):
            if on:
                mp.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
            page = Page(world.laptop, port_from_8860())
            try:
                versions = [c["id"] for c in page.get("/api/changes")[1]["changes"]]
                out[key] = {
                    "routes": read_routes(page, versions),
                    "questions": page.get("/api/questions"),
                    "queue": page.get("/api/queue"),
                    "switches": page.get("/api/switches"),
                }
                if not on:
                    out["drafts"] = {name: page.post("/api/questions/drafts", body) for name, body in {
                        "ask": {"ask": {"title": "Which colour?", "options": ["Blue", "Green"]}, "reason": "r"},
                        "offer": {"offer": {"question": Q2, "options": ["Red"]}, "reason": "r"},
                        "pick": {"pick": {"question": Q2, "option": O3, "best_call": True}, "reason": "r"}}.items()}
            finally:
                page.stop()
        mp.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON", raising=False)   # the commands below run with the switch as committed
        yield out
    finally:
        world.close_all()
        mp.undo()


# ---- the routes that are not question routes ----------------------------------------------------

def test_the_copy_holds_what_the_checks_below_need(shown):
    on = shown["on"]
    assert on["questions"][0] == 200 and on["questions"][1]["switched_on"] is True
    assert {q["id"] for q in on["questions"][1]["questions"]} == {Q1, Q2}
    assert [(q["state"]) for q in on["questions"][1]["questions"]] == ["open", "picked"]
    picked_q = next(q for q in on["questions"][1]["questions"] if q["id"] == Q1)
    assert picked_q["pick"]["option"] == O1 and picked_q["options"][0]["evidence"] and picked_q["options"][1]["state"] == "set aside"
    assert all(status == 200 for status, _ in shown["off"]["routes"].values()), shown["off"]["routes"].keys()


def without_option_openings(off, on):
    """Both answers of a change's page minus the `opening` lines that differ: the line of a helper whose task is on an
    option is the option sentence with the switch on, and with it off exactly the usual opening (`hooks.opening_text`)."""
    off_body, on_body = settled(off)[1], settled(on)[1]
    if isinstance(off_body, dict) and isinstance(on_body, dict) and "paths" in off_body:
        # the graph's paths: a helper that heard and whose task is on an option has no answer with the switch off,
        # `carry on` or `stop` with it on (the AI helpers screen counts it as heard)
        differ = [p["helper"] for p, q in zip(off_body["paths"], on_body["paths"]) if p["answer"] != q["answer"]]
        for p, q in zip(off_body["paths"], on_body["paths"]):
            if p["helper"] in differ:
                assert p["answer"] is None and q["answer"] in ("carry on", "stop") and p["lit"] and q["lit"], (p, q)
        strip = lambda body: {**body, "paths": [{**p, "answer": None} if p["helper"] in differ else p for p in body["paths"]]}
        return (200, strip(off_body)), (200, strip(on_body)), len(differ)
    if not (isinstance(off_body, dict) and isinstance(on_body, dict) and "opening" in off_body):
        return off, on, 0
    differ = [h for h in off_body["opening"] if off_body["opening"][h] != on_body["opening"][h]]
    usual = hooks.opening_text(hooks.version_entry(off_body["version"], False))
    for helper in differ:
        assert on_body["opening"][helper].startswith("Your option "), on_body["opening"][helper]
        assert off_body["opening"][helper] == usual, off_body["opening"][helper]
    strip = lambda body: {**body, "opening": {h: l for h, l in body["opening"].items() if h not in differ}}
    return (200, strip(off_body)), (200, strip(on_body)), len(differ)


def test_every_route_that_is_not_a_question_route_answers_the_same_with_the_switch_off_and_on(shown):
    off, on = shown["off"]["routes"], shown["on"]["routes"]
    assert list(off) == list(on)
    option_openings = 0
    for path in off:
        a, b, n = without_option_openings(off[path], on[path])
        option_openings += n
        assert settled(a) == settled(b), f"{path} differs between the switch off and on"
    assert option_openings >= 1   # the control: a helper whose task is on an option does hear the option sentence with the switch on
    assert len(off) >= 10   # the plain routes, each change's page and each change's graph


def test_the_graph_route_holds_no_question_item_or_link_whatever_the_switch_says(shown):
    gone = {"Question", "Option", "Pick"}
    links = {"ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON"}
    for key in ("off", "on"):
        graphs = {p: a for p, (s, a) in shown[key]["routes"].items() if p.startswith("/api/graph")}
        assert len(graphs) >= 4   # the whole graph and one for each change
        for path, answer in graphs.items():
            assert gone.isdisjoint(i["kind"] for i in answer["items"]), (key, path)
            assert links.isdisjoint(l["link"] for l in answer["links"]), (key, path)
            ids = {i["id"] for i in answer["items"]}
            assert not [i for i in ids if i.startswith(("question-", "option-", "pick-"))], (key, path)
            # no Work SERVES Option and no note SUPPORTS, CONTRADICTS or CONCERNS an Option: no end is an item left out
            assert all(l["from"] in ids and l["to"] in ids for l in answer["links"]), (key, path)
        # the new part a pick made is still a part of the version
        answer = graphs[f"/api/graph?version={V3}"]
        assert answer["parts"].get(TEXTS) == "new" and any(i["id"] == TEXTS for i in answer["items"]), key


def test_the_queue_has_no_question_item_with_the_switch_off_and_is_the_same_minus_questions_with_it_on(shown):
    status, off = shown["off"]["queue"]
    assert status == 200 and [i for i in off["items"] if i["kind"] == "question"] == []
    assert "question" not in json.dumps(off["items"])
    status, on = shown["on"]["queue"]
    mine = [i for i in on["items"] if i["kind"] == "question"]
    assert [i["opens"] for i in mine] == [f"#/question/{Q2}"]   # the control: the open question is in the queue when on
    rest = [i for i in on["items"] if i["kind"] != "question"]
    assert rest == off["items"]


def test_the_switches_route_is_the_one_difference_and_says_so(shown):
    assert shown["off"]["switches"] == (200, {"research": False, "queue": False, "decided": False, "questions": False}) or \
        shown["off"]["switches"][1]["questions"] is False
    assert shown["on"]["switches"][1]["questions"] is True


# ---- the question routes ------------------------------------------------------------------------

def test_the_read_says_switched_on_false_and_still_answers_as_data(shown):
    status, answer = shown["off"]["questions"]
    assert status == 200 and answer["switched_on"] is False
    on = shown["on"]["questions"][1]
    assert "raised" not in answer and all("raised_from" not in q for q in answer["questions"])   # the raise reads are switch-on only

    def bare(a):
        return {k: ([{n: m for n, m in q.items() if n != "raised_from"} for q in v] if k == "questions" else
                    {n: m for n, m in v.items() if n != "raised"} if k == "queries" else v)
                for k, v in a.items() if k not in ("switched_on", "raised")}

    assert bare(answer) == bare(on)


def test_drafting_a_question_an_offer_and_a_pick_answers_409_with_one_line_and_writes_nothing(shown):
    for name, (status, answer) in shown["drafts"].items():
        assert (status, answer) == (409, {"ok": False, "reason": OFF_LINE}), name
    assert not (Path(shown["copy"]) / "drafts").exists() or not list((Path(shown["copy"]) / "drafts").iterdir())


def test_the_ask_command_refuses_with_one_line_and_writes_nothing(shown):
    folder = Path(shown["copy"])
    run = subprocess.run([sys.executable, "-m", "gatekeeper.questions", "ask", str(folder), "--person", "maya",
                          "--title", "Which colour?", "--option", "Blue", "--option", "Green", "--reason", "r"],
                         capture_output=True, text=True, env=test_always_on.ENV, cwd=ROOT, timeout=120)
    assert run.returncode == 1 and run.stdout == ""
    assert run.stderr == f"error: {OFF_LINE}\n"
    assert not (folder / "drafts").exists() or not list((folder / "drafts").iterdir())


def test_the_command_function_refuses_the_same_way_for_offer_and_pick(shown, capsys, monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    folder = str(shown["copy"])
    for argv in (["offer", folder, "--person", "maya", "--question", Q2, "--option", "Red", "--reason", "r"],
                 ["pick", folder, "--person", "maya", "--question", Q2, "--option", O3, "--best-call", "--reason", "r"]):
        assert questions.main(argv) == 1
        assert capsys.readouterr().err == f"error: {OFF_LINE}\n"


# ---- the screens, in node ---------------------------------------------------------------------

def test_product_draws_the_same_with_questions_in_the_answers_as_with_none_and_asks_for_none():
    off, none, nothing = product(on=False), product(on=False, questions=EMPTY), product(switches=False, questions=EMPTY)
    assert off["screen"] == none["screen"] == nothing["screen"]
    assert off["fetched"] == none["fetched"] == nothing["fetched"]
    assert not any(p.startswith("/api/questions") for p in off["fetched"])
    for word in OFF_WORDS:
        assert word not in off["screen"]


def test_a_change_page_draws_the_same_with_questions_in_the_answers_as_with_none():
    nobody = lambda a: a.update(questions=[], open=0, settled=0)   # noqa: E731
    off, none = change(CHANGE_V2, on=False), change(CHANGE_V2, on=False, mutate=nobody)
    assert off["screen"] == none["screen"] and off["fetched"] == none["fetched"]
    assert "/api/questions" not in off["fetched"]
    for word in ("ch-qs", "Asked:", "Picked", "Set aside, kept", "/question/"):
        assert word not in off["screen"]


def test_the_graph_screen_hands_bloom_no_questions_and_asks_for_none():
    off, none = graph(on=False), graph(on=False, questions=EMPTY)
    assert off["renders"] == none["renders"] and off["fetched"] == none["fetched"]
    assert "/api/questions" not in off["fetched"]
    assert all("questions" not in (r or {}) for r in off["renders"])
    assert off["els"]["props"] == none["els"]["props"]


def test_the_queue_draws_the_same_from_the_switched_off_answer_as_from_the_switched_on_answer_minus_questions(shown):
    off, on = shown["off"]["queue"][1], shown["on"]["queue"][1]
    on_less = dict(on, items=[i for i in on["items"] if i["kind"] != "question"], count=off["count"], counts=off["counts"])
    assert on_less["items"] == off["items"]
    a, b = queue_go(off, steps=[ROW]), queue_go(on_less, steps=[ROW])
    assert a["sb"] == b["sb"] and a["steps"][0]["els"]["qp"] == b["steps"][0]["els"]["qp"]
    for word in ("waits for a pick", "/question/", "Pick<"):
        assert word not in a["sb"] and word not in a["steps"][0]["els"]["qp"]


def test_a_question_address_opens_what_an_unknown_address_opens_and_asks_for_nothing():
    for hash_ in (f"#/question/{QID}", f"#/question/{Q1}", "#/question/new"):
        out = run_app({"hash": hash_, "answers": {"/api/switches": {"questions": False}, "/api/questions": ANSWERS},
                       "steps": [{"interval": True}, {"fire": 5000}]}, QUESTION_SCREEN)
        unknown = run_app({"hash": "#/nothing-here", "answers": {"/api/switches": {"questions": False}},
                           "steps": [{"interval": True}]}, QUESTION_SCREEN)
        assert out["screen"] == unknown["screen"], hash_
        assert "This screen is not built yet." not in out["screen"] and "qu-wrap" not in out["screen"], hash_
        assert not [p for p in out["fetched"] if p.startswith("/api/questions")] and out["posted"] == [], hash_
