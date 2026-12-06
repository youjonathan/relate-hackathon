"""The raised clash's reads (docs/page-data.md `GET /api/questions`, `raised` and each question's `raised_from`) on real
copies built through the gatekeeper: the helper's records as the say-back makes them, the answer's exact shape against
`tests/fixtures/raised-answers.json`, one query, a copy whose kinds have no `Raised`, the route with the switch on and off,
and `/api/graph` leaving the raise out.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json
from pathlib import Path

import pytest

import test_always_on
import test_changes
import test_demo_state as dstate
from gatekeeper import hooks, questions, questionstate, research
from gatekeeper import kinds as kinds_mod
from test_app_writes import Page
from test_question_reads import A1, A2, T, asked, clock, kinds_at, page_env, port_from_8860, put, read  # noqa: F401
from test_question_reads import world as reads_world  # noqa: F401
from test_question_statements import IDEA, O3, O4, Q1, Q2, SIGNIN, TOP, V2, V3, asking

REPO = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((REPO / "tests/fixtures/raised-answers.json").read_text(encoding="utf-8"))
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-raised.toml"
LINE1 = "Organisers on email means a second sign-up flow; mine assumes one"
LINE2 = "Reminders by text need a phone number we do not collect yet"
WAYS = ["Text message for everyone", "Email for organisers, text for volunteers"]
LAPTOPS = {A1: "laptop", A2: "laptop"}
R1, R2 = (questions.raised_item_id("laptop", A1, V2), questions.raised_item_id("laptop", A2, V2))


def raise_(gk, agent, version, line, options, at, work=None):
    """What a helper's say-back with `--clash` records: the line, the raise and its links."""
    sid, rid = hooks.said_item_id("laptop", agent, version), questions.raised_item_id("laptop", agent, version)
    put(gk, action="add_item", kind="SaidBack", item_id=sid, fields={"line": line})
    put(gk, action="add_link", link="SAID", from_id=agent, to_id=sid)
    put(gk, action="add_link", link="OF", from_id=sid, to_id=version)
    put(gk, action="add_item", kind="Raised", item_id=rid, fields={"options": json.dumps(options)})
    put(gk, action="add_link", link="RAISES", from_id=rid, to_id=sid)
    if work:
        put(gk, action="add_link", link="RAISED_ON", from_id=rid, to_id=work)
    return rid


def ask_from(world, gk, raised):
    out = world.submit(gk, asking(version=V3, replaces=V2, asks=[(Q2, "", "Who signs up by email?")],
                                  options=[(O3, Q2, "Organisers only"), (O4, Q2, "Everyone")], asked_from=[(Q2, raised)]))
    assert out.outcome == "accepted", out


@pytest.fixture
def example(reads_world, clock):
    """The design's running example: Priya's helper raises with two ways on work that serves a part, Theo's helper
    raises with none and no work; a question is asked from Priya's raise."""
    world = reads_world
    gk = asked(world, clock)
    work = dstate.take(gk, 1, SIGNIN, agent=A1)
    clock.t = "2026-12-06T10:35:00Z"
    raise_(gk, A1, V2, LINE1, WAYS, clock.t, work)
    clock.t = "2026-12-06T11:20:00Z"
    raise_(gk, A2, V2, LINE2, [], clock.t)
    clock.t = "2026-12-06T11:30:00Z"
    ask_from(world, gk, R1)
    return world, gk


def raised_of(gk, **kw):
    return gk._call(lambda: questionstate.raised(gk._store._conn, **kw))


def test_the_read_answers_each_raise_newest_first_with_the_helper_the_part_the_work_and_the_question(example):
    _, gk = example
    got = raised_of(gk, laptops=LAPTOPS)
    assert got == [
        {"id": R2, "line": LINE2, "options": [], "at": "2026-12-06T11:20:00Z",
         "agent": {"id": A2, "name": "Theo", "tool": "codex", "laptop": "laptop"}, "version": V2, "idea": IDEA,
         "part": None, "work": None, "question": None},
        {"id": R1, "line": LINE1, "options": WAYS, "at": "2026-12-06T10:35:00Z",
         "agent": {"id": A1, "name": "Priya", "tool": "claude-code", "laptop": "laptop"}, "version": V2, "idea": IDEA,
         "part": {"id": SIGNIN, "title": "Google sign-in"}, "work": "work-laptop-w1", "question": Q2}]
    assert raised_of(gk)[0]["agent"]["laptop"] is None   # a helper not in `laptops` has no laptop


def test_the_answer_has_exactly_the_fixtures_names_types_and_nulls(example):
    _, gk = example
    real = {"raised": raised_of(gk, laptops=LAPTOPS), "questions": read(gk, laptops=LAPTOPS)["questions"]}
    want = {"raised": FIXTURE["raised"], "questions": FIXTURE["questions"]}
    have, used = kinds_at(real), kinds_at(want)
    for path in sorted(p for p in used if p.startswith("raised") or ".raised_from" in p):
        assert have.get(path) == used[path], f"{path}: the fixture holds {sorted(used[path])}, the real read {sorted(have.get(path, ()))}"
    assert {p for p in have if p.startswith("raised") or ".raised_from" in p} == \
        {p for p in used if p.startswith("raised") or ".raised_from" in p}
    q1, q2 = (next(q for q in real["questions"] if q["id"] == i) for i in (Q1, Q2))
    assert q1["raised_from"] is None
    assert q2["raised_from"] == {"id": R1, "line": LINE1, "agent": "Priya"}


def test_a_question_has_every_key_of_the_fixtures_question(example):
    _, gk = example
    q = read(gk)["questions"][0]
    assert set(q) == set(FIXTURE["questions"][0])


def test_the_raise_query_is_named_apart_from_the_ten_the_questions_use():
    assert questionstate.RAISED.startswith("MATCH ")
    assert questionstate.RAISED_QUERIES == {"raised": questionstate.RAISED} and "raised" not in questionstate.QUERIES


def test_the_raise_read_is_one_query(example):
    _, gk = example
    calls = []

    def run(statement, params):
        calls.append(statement)
        return [r.data() for r in gk._store._conn.execute(statement, params).fetchall()]

    assert len(gk._call(lambda: questionstate.raised(run))) == 2
    assert calls == [questionstate.RAISED]


def test_a_raise_with_no_work_a_work_on_no_part_or_two_questions_still_reads_once(example):
    world, gk = example
    ids = [r["id"] for r in raised_of(gk)]
    assert ids == [R2, R1]
    # a second question asked from the same raise while another copy was apart: the earliest is the one shown
    out = world.submit(gk, asking(version="version-laptop-v4", replaces=V3, asks=[("question-laptop-q3", "", "Again?")],
                                  options=[("option-laptop-o5", "question-laptop-q3", "A"), ("option-laptop-o6", "question-laptop-q3", "B")],
                                  asked_from=[("question-laptop-q3", R1)], stays=TOP))
    assert out.outcome == "accepted", out
    assert [r["id"] for r in raised_of(gk)] == [R2, R1]
    assert next(r for r in raised_of(gk) if r["id"] == R1)["question"] == Q2


def test_a_copy_whose_kinds_have_no_raised_reads_none_without_an_error(tmp_path, monkeypatch, clock):
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    old = kinds_mod.loads(OLD_FILE.read_bytes())
    assert "Raised" not in old.fields
    lines = tuple(l for l in dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES) if "Raised" not in l)
    from test_raised_seam import lines_for_old_kinds
    lines = lines_for_old_kinds(lines)
    from gatekeeper import keys
    from gatekeeper.copy import Copy, install_slip
    from test_research_notes import helper_slip_text
    w = test_changes.World(tmp_path)
    try:
        for root, name, copy in ((w.laptop, test_changes.L, "laptop"), (w.cloud, test_changes.C, "cloud")):
            data = helper_slip_text(name, copy, w.helper_keys[name][1], lines)
            install_slip(Copy.open(root), data, keys.sign(w.owner, data))
        gk = asked(w, clock)
        assert raised_of(gk) == []
        q = read(gk)["questions"][0]
        assert q["raised_from"] is None
    finally:
        w.close_all()


def test_the_idea_filter_leaves_raised_from_in_place(example):
    _, gk = example
    q, = [q for q in read(gk, idea=IDEA)["questions"] if q["id"] == Q2]
    assert q["raised_from"]["id"] == R1


# ---- the route over a real page server ----------------------------------------------------------

def test_get_questions_carries_raised_with_the_switch_on_and_leaves_it_out_with_the_switch_off(example, page_env, monkeypatch):
    world, gk = example
    want = raised_of(gk, laptops=LAPTOPS)
    world.close_all()
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
    page = Page(world.laptop, port_from_8860())
    try:
        status, on = page.get("/api/questions")
        assert status == 200 and on["switched_on"] is True
        assert [(r["id"], r["line"], r["options"], r["question"], r["part"], r["work"]) for r in on["raised"]] == \
            [(r["id"], r["line"], r["options"], r["question"], r["part"], r["work"]) for r in want]
        assert [r["agent"]["name"] for r in on["raised"]] == ["Theo", "Priya"]
        assert all(r["agent"]["laptop"] in (None, "laptop") for r in on["raised"])
        assert next(q for q in on["questions"] if q["id"] == Q2)["raised_from"]["agent"] == "Priya"
        assert "raised" in on["queries"]
        graph = page.get("/api/graph")[1]
        assert not {i["kind"] for i in graph["items"]} & {"Raised"}
        assert not {l["link"] for l in graph["links"]} & {"RAISES", "RAISED_ON", "ASKED_FROM"}
    finally:
        page.stop()
    monkeypatch.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON")
    page = Page(world.laptop, port_from_8860())
    try:
        status, off = page.get("/api/questions")
        assert status == 200 and off["switched_on"] is False
        assert "raised" not in off and "raised" not in off["queries"]
        assert all("raised_from" not in q for q in off["questions"])
        assert set(off["queries"]) == set(questionstate.QUERIES)
    finally:
        page.stop()
