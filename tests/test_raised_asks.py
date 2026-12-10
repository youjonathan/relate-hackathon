"""Asking a question from a raise (docs/app-writes.md `POST /api/questions/drafts` with `ask.from_raised`, docs/kinds.md
`ASKED_FROM`): the statement's `asked_from` key and its checks, what the change writes, the drafting refusals (422 no
such raise, 409 asked already), a confirmed draft read back, the copy whose kinds lack the raise, and the order-free
arrival of a question whose raise has not reached a copy yet.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json

import pytest

import test_changes
import test_three_copies
from gatekeeper import changes, hooks, keys, questions, research
from gatekeeper.changes import ChangeError, build_statement, parse_statement, require_fields
from gatekeeper.copy import Copy, install_slip
from gatekeeper.store import same_snapshot
from test_always_on import ups, wait_for  # noqa: F401  (ups is a fixture)
from test_changes import C, L, JONATHAN, first, links_in, snap
from test_question_drafts import app, ask_one, first_version, home, post, questions_of, world  # noqa: F401
from test_question_reads import asked, clock, put, world as reads_world  # noqa: F401
from test_question_statements import IDEA, O1, O2, O3, O4, Q1, Q2, TOP, V1, V2, V3, asking, settle, trio  # noqa: F401
from test_raised_reads import A1, LINE1, WAYS, raise_
from test_three_copies import Trio  # noqa: F401

SAID = "2026-12-06T10:35:00Z"


def raise_through_up(app, version, line=LINE1, options=WAYS):
    """What a helper's say-back with `--clash` records, sent to the running `up` as the helper."""
    agent = "agent-laptop-a1"
    sid, rid = hooks.said_item_id("laptop", agent, version), questions.raised_item_id("laptop", agent, version)
    for request in ({"action": "add_item", "kind": "Agent", "item_id": agent, "fields": {"name": "Emma", "tool": "claude-code"}},
                    {"action": "add_item", "kind": "SaidBack", "item_id": sid, "fields": {"line": line}},
                    {"action": "add_link", "link": "SAID", "from_id": agent, "to_id": sid},
                    {"action": "add_link", "link": "OF", "from_id": sid, "to_id": version},
                    {"action": "add_item", "kind": "Raised", "item_id": rid, "fields": {"options": json.dumps(options)}},
                    {"action": "add_link", "link": "RAISES", "from_id": rid, "to_id": sid}):
        out = app.up.submit(request)
        assert out["ok"] and out["outcome"]["outcome"] == "accepted", out
    wait_for(lambda: [r["id"] for r in app.page.get("/api/questions")[1].get("raised", [])] == [rid], "the raise to show")
    return rid


def from_raise(version, raised, question=Q2, copy="laptop", person=JONATHAN, replaces=V2, **kw):
    return asking(version=version, replaces=replaces, asks=[(question, "", "Who signs up by email?")],
                  options=[(f"option-{copy}-{question[-2:]}a", question, "Organisers only"),
                           (f"option-{copy}-{question[-2:]}b", question, "Everyone")],
                  asked_from=[(question, raised)], person=person, copy=copy, **kw)


# ---- the statement -------------------------------------------------------------------------------

def test_the_key_is_written_sorted_and_read_back_and_a_statement_without_it_is_what_it_was():
    plain = asking()
    text = from_raise(V3, "raised-laptop-0123456789abcdef")
    d = json.loads(text)
    assert d["asked_from"] == [f"{Q2}|raised-laptop-0123456789abcdef"]
    assert parse_statement(text).asked_from == (questions.From(Q2, "raised-laptop-0123456789abcdef"),)
    assert "asked_from" not in json.loads(plain) and parse_statement(plain).asked_from == ()


@pytest.mark.parametrize("entry, line", [
    ("question-laptop-q2", "each asked_from is <question id>|<raised id>"),
    ("question-laptop-q2|raised-laptop-a|x", "each asked_from is <question id>|<raised id>"),
    ("not an id|raised-laptop-a", "asked_from holds 'not an id', which is not a valid id"),
])
def test_every_malformed_entry_is_refused_in_plain_words(entry, line):
    d = json.loads(from_raise(V3, "raised-laptop-0123456789abcdef"))
    d["asked_from"] = [entry]
    from gatekeeper import passkeys
    with pytest.raises(ChangeError, match=line.replace("(", r"\(")):
        parse_statement(passkeys.canonical_statement(d).decode())


def test_a_raise_may_be_named_only_for_a_question_the_same_change_asks_and_once():
    with pytest.raises(ChangeError, match="which this change does not ask"):
        parse_statement(asking(asked_from=[("question-laptop-q9", "raised-laptop-a")]))
    with pytest.raises(ChangeError, match="asked from two raises"):
        build_statement(JONATHAN, "laptop", V3, IDEA, "s", "r", V2, TOP, (), (), asks=[(Q2, "", "t")],
                        options=[(O3, Q2, "a"), (O4, Q2, "b")], asked_from=[(Q2, "raised-laptop-a"), (Q2, "raised-laptop-b")])


def preview_check(gk, text):
    """The check the page's preview makes: the statement against the copy's kinds and graph."""
    st = parse_statement(text)
    require_fields(st, gk.copy.kinds)
    gk._call(lambda: changes.check_facts(st, gk._store.change_facts(st), "laptop"))


# ---- what the change writes and checks -----------------------------------------------------------

def test_the_change_writes_the_question_and_the_asked_from_link_and_replay_keeps_them(reads_world, clock):
    world = reads_world
    gk = asked(world, clock)
    rid = raise_(gk, A1, V2, LINE1, WAYS, clock.t)
    out = world.submit(gk, from_raise(V3, rid))
    assert out.outcome == "accepted", out
    assert links_in(gk, "ASKED_FROM") == [(Q2, rid)]
    before = snap(gk)
    gk.close()
    from gatekeeper.gatekeeper import Gatekeeper
    Gatekeeper.rebuild(world.laptop)
    gk = world.open(world.laptop)
    assert same_snapshot(snap(gk), before)


def test_the_graph_checks_a_raise_must_be_here_and_be_a_raise(reads_world, clock):
    world = reads_world
    gk = asked(world, clock)
    rid = raise_(gk, A1, V2, LINE1, WAYS, clock.t)
    for named, line in (("raised-laptop-nothere", "is not a raise here, so a question cannot be asked from it"),
                        (O1, "is not a raise here, so a question cannot be asked from it"),
                        (A1, "is not a raise here, so a question cannot be asked from it")):
        text = from_raise(V3, named)
        with pytest.raises(ChangeError, match=line):
            preview_check(gk, text)
        out = world.submit(gk, text)
        assert out.outcome == "invalid" and line in out.reason, out
    assert links_in(gk, "ASKED_FROM") == []
    preview_check(gk, from_raise(V3, rid))   # the one that is here passes the same check


def test_a_copy_whose_kinds_have_no_raise_refuses_in_one_plain_line(tmp_path, monkeypatch, clock):
    from pathlib import Path
    monkeypatch.setattr(test_changes, "TEAM_FILE", Path(__file__).parent / "fixtures" / "team-before-raised.toml")
    w = test_changes.World(tmp_path)
    try:
        lines = tuple(l for l in dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES) if "Raised" not in l)
        from test_raised_seam import lines_for_old_kinds
        lines = lines_for_old_kinds(lines)
        from test_research_notes import helper_slip_text
        for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
            data = helper_slip_text(name, copy, w.helper_keys[name][1], lines)
            install_slip(Copy.open(root), data, keys.sign(w.owner, data))
        gk = asked(w, clock)
        text = from_raise(V3, "raised-laptop-0123456789abcdef")
        with pytest.raises(ChangeError) as e:
            require_fields(parse_statement(text), gk.copy.kinds)
        assert str(e.value) == ("this copy's kinds have no Raised, so it takes no change that asks from a helper's raise; "
                                "take the newer kinds file")
        out = w.submit(gk, text)
        assert out.outcome == "invalid" and str(e.value) in out.reason
    finally:
        w.close_all()


# ---- drafting through the page ------------------------------------------------------------------

def test_a_question_is_drafted_from_a_raise_confirmed_and_read_back(app):
    version, parts = first_version(app)
    rid = raise_through_up(app, version)
    answer = ask_one(app, ask={"from_raised": rid})
    d = json.loads(answer["statement"])
    qid = d["asks"][0].split("|")[0]
    assert d["asked_from"] == [f"{qid}|{rid}"]
    app.signed(answer["id"])
    # the page server's read-only connection lags `up` by a few seconds, and the question's item is written before
    # its ASKED_FROM link: wait until the read shows the link, then assert what it shows
    wait_for(lambda: [x.get("raised_from") for x in questions_of(app)] != [] and all(x.get("raised_from") for x in questions_of(app)),
             "the question's asked-from link")
    q, = questions_of(app)
    assert q["id"] == qid and q["raised_from"] == {"id": rid, "line": LINE1, "agent": "Emma"}
    wait_for(lambda: app.page.get("/api/questions")[1]["raised"][0]["question"] == qid, "the raise to show its question")
    status, got = app.page.get("/api/questions")
    assert status == 200 and got["raised"][0]["id"] == rid and got["raised"][0]["question"] == qid
    assert got["raised"][0]["options"] == WAYS
    # a second question from the same raise: 409, and nothing is saved
    saved = sorted((app.world.laptop / "drafts").glob("*.json"))
    status, refused = post(app, {"ask": {"title": "Again?", "options": ["a", "b"], "from_raised": rid}, "reason": "r"})
    assert status == 409 and refused["ok"] is False and "was asked from that raise already" in refused["reason"]
    assert sorted((app.world.laptop / "drafts").glob("*.json")) == saved


def test_no_such_raise_and_a_bad_value_are_422_and_save_nothing(app):
    version, _ = first_version(app)
    raise_through_up(app, version)
    for value, line in (("raised-laptop-nothere", "there is no raise raised-laptop-nothere here to ask a question from"),
                        (Q1, f"there is no raise {Q1} here to ask a question from"),
                        ("", "from_raised must name a raise"), (7, "from_raised must be text")):
        status, refused = post(app, {"ask": {"title": "t", "options": ["a", "b"], "from_raised": value}, "reason": "r"})
        assert (status, refused) == (422, {"ok": False, "reason": line}), value
    assert not list((app.world.laptop / "drafts").glob("*.json")) or all(
        "asked_from" not in p.read_text() for p in (app.world.laptop / "drafts").glob("*.json"))


def test_an_offer_and_a_pick_take_no_from_raised(app):
    version, _ = first_version(app)
    status, refused = post(app, {"offer": {"question": Q1, "options": ["x"], "from_raised": "r"}, "reason": "r"})
    assert status == 422 and "unknown field 'from_raised' in offer" in refused["reason"]


def test_a_question_asked_without_from_raised_is_as_it_was(app):
    first_version(app)
    answer = ask_one(app)
    assert "asked_from" not in json.loads(answer["statement"])


def test_the_command_drafts_from_a_raise(reads_world, clock, monkeypatch, capsys):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    world = reads_world
    gk = asked(world, clock)
    rid = raise_(gk, A1, V2, LINE1, WAYS, clock.t)
    world.close_all()
    assert questions.main(["ask", str(world.laptop), "--person", "jonathan", "--title", "Who signs up by email?", "--option", "a",
                           "--option", "b", "--reason", "r", "--from-raised", rid]) == 0
    (path,) = sorted((world.laptop / "drafts").glob("*.json"))
    assert parse_statement(json.loads(path.read_text())["statement"]).asked_from[0].raised == rid
    capsys.readouterr()
    assert questions.main(["ask", str(world.laptop), "--person", "jonathan", "--title", "t", "--option", "a", "--option", "b",
                           "--reason", "r", "--from-raised", "raised-laptop-nothere"]) == 1
    assert "no raise raised-laptop-nothere here" in capsys.readouterr().err


# ---- three copies: waiting, and the order-free rule ----------------------------------------------

def helper_raise(trio):
    """Jonathan's laptop has the first version and a helper's raise on it; every copy has both."""
    trio.change("laptop", first())
    trio.item("laptop", "Agent", "agent-laptop-a1", name="Emma", tool="claude-code")
    sid, rid = hooks.said_item_id("laptop", "agent-laptop-a1", V1), questions.raised_item_id("laptop", "agent-laptop-a1", V1)
    trio.item("laptop", "SaidBack", sid, line=LINE1)
    trio.link("laptop", "SAID", "agent-laptop-a1", sid)
    trio.link("laptop", "OF", sid, V1)
    trio.item("laptop", "Raised", rid, options=json.dumps(WAYS))
    trio.link("laptop", "RAISES", rid, sid)
    return rid


def matthew_asks(rid):
    return from_raise("version-cloud-v2", rid, question="question-cloud-q1", copy="cloud", person="matthew", replaces=V1)


def test_a_question_whose_raise_has_not_arrived_waits_and_is_taken_once_it_has(trio):
    rid = helper_raise(trio)
    trio.export_all()
    trio.pull("cloud")
    trio.change("cloud", matthew_asks(rid))  # Matthew has seen the helper's raise
    trio.export_all()
    laptop_records, cloud_records = trio.gk["laptop"].own_records(), trio.gk["cloud"].own_records()
    viewer = trio.make("viewer")
    try:
        out = viewer.receive(cloud_records[-1])
        assert out.outcome == "waiting" and out.waiting_for and out.waiting_for[0][0] == "laptop"
        assert "question-cloud-q1" not in [i["id"] for i in viewer.snapshot()["items"]]
        for rec in laptop_records:
            assert viewer.receive(rec).outcome == "received"
        assert viewer.receive(cloud_records[-1]).outcome == "received"
        assert [(a, b) for a, t, b, *_ in viewer.snapshot()["links"] if t == "ASKED_FROM"] == [("question-cloud-q1", rid)]
    finally:
        viewer.close()


def test_the_copies_end_equal_whichever_order_the_records_arrive_in(trio):
    rid = helper_raise(trio)
    trio.export_all()
    trio.pull("cloud")
    trio.change("cloud", matthew_asks(rid))
    settle(trio)
    for c in test_three_copies.COPIES:
        assert [(a, b) for a, t, b, *_ in trio.gk[c].snapshot()["links"] if t == "ASKED_FROM"] == [("question-cloud-q1", rid)], c
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["cloud"].snapshot())
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["phone"].snapshot())


def test_two_copies_that_ask_from_one_raise_while_apart_hold_both_questions_and_agree(trio):
    rid = helper_raise(trio)
    trio.export_all()
    trio.pull("cloud")
    trio.pull("phone")
    trio.change("cloud", matthew_asks(rid))
    trio.change("laptop", from_raise(V2, rid, replaces=V1))
    settle(trio)
    for c in test_three_copies.COPIES:
        assert sorted(b for a, t, b, *_ in trio.gk[c].snapshot()["links"] if t == "ASKED_FROM") == [rid, rid], c
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["cloud"].snapshot())
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["phone"].snapshot())
