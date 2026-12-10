"""The team's rights and a person's answer to an ask (docs/rights.md): the two statements, every check
(including the floor), what each writes, arrival on a second copy, replay and rebuild, the reads
(`in_force`, `answers_for`), the `rights` operation of `up` and the command that prints them.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work,
not that a real passkey protects anyone."""

import json
import subprocess
import sys

import pytest

from gatekeeper import cli, demo, hooks, keys, passkeys, rights
from gatekeeper import gatekeeper as gk_module
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.demo import DemoError
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN, TEAM_FILE, World, kinds_in, links_in, snap
from test_demo_statements import forge, items
from test_demo_statements import sign as sign_statement
from test_research_notes import helper_slip_text

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BEFORE = REPO / "tests" / "fixtures" / "team-before-rights.toml"
R1, R2, R3 = "rights-laptop-r1", "rights-laptop-r2", "rights-laptop-r3"
A1, A2, A3 = "askanswer-laptop-a1", "askanswer-laptop-a2", "askanswer-laptop-a3"
AGENT = "agent-laptop-0123456789abcdef"
ASK1 = "ask-laptop-3f9a1c0be7d24a55"
ASK2 = "ask-laptop-aaaa1c0be7d24a55"
ASK_LINES = ("add Agent (name, tool)", "add Ask (action, match, what, at)", "link Agent ASKED Ask")


def rights_text(rid=R1, replaces="", who=None, person=JONATHAN, copy="laptop", base=None):
    return rights.build_from(person, copy, rid, base, replaces, who)


def answer_text(aid=A1, ask=ASK1, answer="once", words="", replaces="", person=JONATHAN, copy="laptop"):
    return rights.build_ask_answer(person, copy, aid, ask, answer, words, replaces)


def sign(world, gk, text, **kw):
    return sign_statement(world, gk, text, **kw)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    for root in (w.laptop, w.cloud):  # every copy holds both helpers' newer slips
        for name, copy in ((L, "laptop"), (C, "cloud")):
            data = helper_slip_text(name, copy, w.helper_keys[name][1], ASK_LINES)
            install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def add_ask(gk, ask=ASK1, agent=AGENT, what="git push origin main"):
    if not any(i["id"] == agent for i in snap(gk)["items"]):
        out = gk.submit(L, {"action": "add_item", "kind": "Agent", "item_id": agent,
                            "fields": {"name": "laptop-helper", "tool": "claude"}})
        assert out.outcome == "accepted", out
    out = gk.submit(L, {"action": "add_item", "kind": "Ask", "item_id": ask,
                        "fields": {"action": "publish", "match": "git-push", "what": what}})
    assert out.outcome == "accepted", out
    out = gk.submit(L, {"action": "add_link", "link": "ASKED", "from_id": agent, "to_id": ask})
    assert out.outcome == "accepted", out


def with_ask(world):
    laptop = world.open(world.laptop)
    add_ask(laptop)
    return laptop


def read(gk, fn):
    return gk._call(lambda: fn(gk._store.connection))


# ---- the statements ---------------------------------------------------------------------------

def test_a_rights_statement_builds_to_canonical_text_with_the_documented_keys_and_parses_back():
    text = rights_text()
    assert passkeys.is_canonical(text.encode()) and text.startswith('{"bash":[')
    d = json.loads(text)
    assert set(d) == {"what", "person", "copy", "rights", "replaces", "lines", "classes", "bash", "tools"}
    assert d["what"] == "rights" and len(d["lines"]) == 14 and len(d["classes"]) == 4
    st = demo.parse_statement(text)
    assert isinstance(st, rights.RightsStatement) and rights.to_text(st) == text
    assert demo.what_of(st) == "rights" and st.item_id == R1 and st.touches == R1
    assert rights.parse_rights(text) == st
    assert rights_text(R2, replaces=R1).count(R1) == 1
    assert rights.parse_rights(rights_text(R2, replaces=R1)).touches == R1


def test_an_ask_answer_builds_to_the_documented_text_and_parses_back():
    text = answer_text()
    assert text == ('{"answer":"once","ask":"ask-laptop-3f9a1c0be7d24a55","askanswer":"askanswer-laptop-a1",'
                    '"copy":"laptop","person":"jonathan","replaces":"","what":"ask answer","words":""}')
    st = demo.parse_statement(text)
    assert isinstance(st, rights.AskAnswerStatement) and rights.to_text(st) == text
    assert demo.what_of(st) == "ask answer" and st.item_id == A1 and st.touches == ASK1
    assert rights.parse_ask_answer(answer_text(A3, replaces=A2)).touches == A2


def changed(text, **over):
    d = json.loads(text)
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def edit_list(text, key, fn):
    d = json.loads(text)
    d[key] = fn(list(d[key]))
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


BASE = rights_text()


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps(json.loads(BASE), indent=2),
    lambda: changed(BASE, what="answers"),
    lambda: changed(BASE, extra="x"),
    lambda: changed(BASE, person="Not A Name"),
    lambda: changed(BASE, rights="Bad Id"),
    lambda: changed(BASE, replaces=R1, rights=R1),
    lambda: edit_list(BASE, "lines", lambda x: x[:-1]),
    lambda: edit_list(BASE, "lines", lambda x: x + x[:1]),
    lambda: edit_list(BASE, "lines", lambda x: [x[1], x[0], *x[2:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].replace("|person|", "|robot|", 1), *x[1:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].split("|")[0] + "|person|Idea,Idea|words", *x[1:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].split("|")[0] + "|person||", *x[1:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].split("|")[0] + "|person||" + "w" * 201, *x[1:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].split("|")[0] + "|person||two\nlines", *x[1:]]),
    lambda: edit_list(BASE, "lines", lambda x: [x[0].split("|")[0] + "|person|not a kind|words", *x[1:]]),
    lambda: edit_list(BASE, "classes", lambda x: x[:-1]),
    lambda: edit_list(BASE, "classes", lambda x: [x[1], x[0], *x[2:]]),
    lambda: edit_list(BASE, "classes", lambda x: ["publish|person|nowhere", *x[1:]]),
    lambda: edit_list(BASE, "classes", lambda x: ["publish|robot|public", *x[1:]]),
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|git-push||x"]),  # the name twice in one class
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|new-one|sometimes|x"]),
    lambda: edit_list(BASE, "bash", lambda x: x + ["fly|new-one||x"]),
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|Bad Name||x"]),
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|new-one||("]),  # does not compile
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|new-one||x*"]),  # matches the empty text
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|new-one||" + "x" * 301]),
    lambda: edit_list(BASE, "bash", lambda x: x + ["publish|new-one|"]),
    lambda: edit_list(BASE, "bash", lambda x: [f"send|p{i}||x" for i in range(31)]),
    lambda: edit_list(BASE, "tools", lambda x: x + ["publish|mcp-publish|mcp__x"]),  # the name twice
    lambda: edit_list(BASE, "tools", lambda x: x + ["publish|new-tool"]),
    lambda: edit_list(BASE, "tools", lambda x: ["spend|big-" + str(i) + "|" + "y" * 300 for i in range(8)]),
])
def test_anything_but_a_rights_statement_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        rights.parse(make())


def test_a_regex_that_runs_long_in_one_class_is_refused_as_too_long_to_keep():
    pats = [f"spend|p{i}||" + "y" * 290 for i in range(8)]
    with pytest.raises(DemoError, match="too long to keep"):
        rights.parse(edit_list(BASE, "bash", lambda x: [p for p in x if not p.startswith("spend")] + pats))


def good_answer(**over):
    d = json.loads(answer_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: good_answer(answer="maybe"),
    lambda: good_answer(answer="Once"),
    lambda: good_answer(words="w" * 201),
    lambda: good_answer(words="two\nlines"),
    lambda: good_answer(extra="x"),
    lambda: good_answer(ask="Bad Id"),
    lambda: good_answer(askanswer="Bad Id"),
    lambda: good_answer(person="Not A Name"),
    lambda: good_answer(replaces=A1),
    lambda: good_answer(ask=A1),
    lambda: json.dumps({"what": "ask answer"}),
])
def test_anything_but_an_ask_answer_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        rights.parse(make())


def test_the_builders_refuse_what_the_parser_would():
    with pytest.raises(DemoError):
        rights.build_ask_answer(JONATHAN, "laptop", A1, ASK1, "sometimes")
    with pytest.raises(DemoError):
        rights.build_rights(JONATHAN, "laptop", R1, [("idea", "person", [], "x")], [], [], [])
    with pytest.raises(DemoError):
        rights.build_rights(JONATHAN, "laptop", R1, [("idea",)], [], [], [])


def test_an_ask_answer_may_hold_empty_words_and_the_words_may_hold_a_bar():
    assert rights.parse_ask_answer(answer_text(words="")).words == ""
    assert rights.parse_ask_answer(answer_text(words="ok | for now")).words == "ok | for now"


def test_a_line_s_words_may_hold_a_bar_and_a_regex_may_too():
    text = edit_list(BASE, "lines", lambda x: [x[0].rsplit("|", 1)[0] + "|a | b", *x[1:]])
    assert rights.parse_rights(text).lines[0].words == "a | b"
    text = edit_list(BASE, "bash", lambda x: x + ["publish|alt||a|b"])
    assert rights.parse_rights(text).bash[-1].regex == "a|b"


def test_the_actions_are_valid_only_where_the_kinds_hold_the_new_kinds(tmp_path):
    w = World(tmp_path)
    try:
        old = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", BEFORE)
        kinds = Copy.open(old).kinds
        with pytest.raises(DemoError) as e:
            demo.require_kinds(kinds, rights.parse(rights_text()))
        assert str(e.value) == ("this copy's kinds have no Rights, so it cannot take the team's rights; "
                                "take the newer kinds file")
        with pytest.raises(DemoError) as e:
            demo.require_kinds(kinds, rights.parse(answer_text()))
        assert str(e.value) == ("this copy's kinds have no AskAnswer, so it cannot take an answer to an ask; "
                                "take the newer kinds file")
    finally:
        w.close_all()


# ---- signing and what is written --------------------------------------------------------------

def test_a_first_rights_is_accepted_and_written_in_one_batch(world):
    laptop = world.open(world.laptop)
    out = sign(world, laptop, rights_text(who={"voice": "ai", "money": "draft", "send": "ai"}))
    assert out.outcome == "accepted", out
    assert kinds_in(laptop, "Rights") == [R1]
    assert len(kinds_in(laptop, "RightsLine")) == 14 and len(kinds_in(laptop, "RightsClass")) == 4
    lines = links_in(laptop, "LISTED_IN")
    assert len(lines) == 18 and all(b == R1 for _, b in lines)
    assert links_in(laptop, "RECORDED_BY") == [(R1, "person-" + links_in(laptop, "RECORDED_BY")[0][1][7:])]
    assert links_in(laptop, "SUPERSEDES") == []
    head = items(laptop, R1)
    assert head["fields"]["at"] and json.loads(head["fields"]["line_order"])[0] == rights.line_id(R1, "idea")
    assert json.loads(head["fields"]["class_order"]) == [rights.class_id(R1, k)
                                                          for k in ("publish", "send", "spend", "delete")]
    voice = items(laptop, rights.line_id(R1, "voice"))
    assert voice["fields"]["who"] == "ai" and voice["fields"]["kinds"] == "[]"
    send = items(laptop, rights.class_id(R1, "send"))
    assert send["fields"]["who"] == "ai" and send["fields"]["line"] == "public"
    assert json.loads(send["fields"]["bash"])[0][0] == "gh-comment"
    assert json.loads(send["fields"]["tools"])[0][0] == "mcp-send"
    assert json.loads(items(laptop, rights.line_id(R1, "idea"))["fields"]["kinds"])[0] == "Idea"


def test_a_second_rights_replaces_the_first(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, rights_text()).outcome == "accepted"
    out = sign(world, laptop, rights_text(R2, replaces=R1, who={"time": "draft"}))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "SUPERSEDES") == [(R2, R1)]
    assert len(kinds_in(laptop, "RightsLine")) == 28  # the old ones stay with the old Rights
    assert read(laptop, lambda c: rights.in_force(c))["id"] == R2


def test_an_ask_answer_is_accepted_and_written(world):
    laptop = with_ask(world)
    out = sign(world, laptop, answer_text(words="fine, once"))
    assert out.outcome == "accepted", out
    assert items(laptop, A1)["fields"]["answer"] == "once"
    assert items(laptop, A1)["fields"]["words"] == "fine, once" and items(laptop, A1)["fields"]["at"]
    assert links_in(laptop, "ANSWERS") == [(A1, ASK1)]
    assert [a for a, b in links_in(laptop, "RECORDED_BY") if a == A1] == [A1]
    out = sign(world, laptop, answer_text(A2, answer="no", replaces=A1))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "SUPERSEDES") == [(A2, A1)]


# ---- every check ------------------------------------------------------------------------------

def test_the_floor_refuses_a_line_naming_a_signed_kind_set_to_draft_or_ai(world):
    laptop = world.open(world.laptop)
    for line, kind in (("idea", "Idea"), ("judgment", "Judgment"), ("plan", "Version"),
                       ("demo", "Demo"), ("people", "Person")):
        for who in ("draft", "ai"):
            out = sign(world, laptop, rights_text(who={line: who}))
            assert out.outcome == "invalid", (line, who, out)
            assert out.reason.startswith(f"The line {line} covers ") or f"line {line} covers" in out.reason
            assert f"which only a person may write, so it cannot be set to {who}" in out.reason
    assert kinds_in(laptop, "Rights") == []


def test_a_line_that_names_no_signed_kind_and_the_classes_may_be_any_of_the_three(world):
    laptop = world.open(world.laptop)
    who = {k: "ai" for k in ("voice", "taste", "time", "money", "public", "signin", "smaller", "meant",
                             "confirm")}
    who.update({"publish": "draft", "send": "ai", "spend": "draft", "delete": "ai"})
    out = sign(world, laptop, rights_text(who=who))
    assert out.outcome == "accepted", out


def test_the_floor_reads_the_statements_own_kinds_a_kind_added_to_a_free_line_counts(world):
    laptop = world.open(world.laptop)
    base = rights.starter()
    base["lines"][3]["kinds"] = ["Version"]  # the voice line now covers a signed kind
    base["lines"][3]["who"] = "ai"
    out = sign(world, laptop, rights_text(base=base))
    assert out.outcome == "invalid" and "line voice covers Version" in out.reason


def test_a_line_that_leaves_out_a_kind_the_starter_gives_it_is_refused_where_it_is_signed(world):
    laptop = world.open(world.laptop)
    base = rights.starter()
    base["lines"][1]["kinds"] = []  # the judgment line covers only Judgment
    base["lines"][1]["who"] = "ai"  # the dodge: leave the kind off, then switch the line
    text = rights_text(base=base)
    out = sign(world, laptop, text)
    assert out.outcome == "invalid" and out.reason == "the line judgment must name Judgment, as the starter does"
    assert kinds_in(laptop, "Rights") == []
    with pytest.raises(DemoError, match="line judgment must name Judgment, as the starter does"):
        laptop.check_person_statement(text)
    # on arrival and at replay the floor from the statement's own kinds is the whole rule
    st = rights.parse_rights(text)
    out = laptop._call(lambda: gk_module._apply_person_statement(laptop._store, st, "2026-12-05T10:00:00Z",
                                                                 "laptop"))
    assert out.outcome == "applied", out


def test_the_floor_is_checked_at_arrival_and_replay_by_the_one_shared_step(world):
    laptop = world.open(world.laptop)
    bad = rights.parse_rights(rights_text(who={"judgment": "ai"}))
    out = laptop._call(lambda: gk_module._apply_person_statement(laptop._store, bad, "2026-12-05T10:00:00Z",
                                                                 "laptop"))
    assert out.outcome == "invalid" and "line judgment covers Judgment" in out.detail
    assert kinds_in(laptop, "Rights") == []


def test_a_forged_floor_violation_is_refused_on_arrival_and_writes_nothing(world):
    cloud = world.open(world.cloud)
    text = rights_text(who={"idea": "ai"})
    arrival = cloud.receive(forge(world, 1, text))
    assert arrival.outcome == "refused" and "which only a person may write" in arrival.reason
    assert kinds_in(cloud, "Rights") == [] and kinds_in(cloud, "RightsLine") == []


def test_a_helper_cannot_sign_the_rights_or_answer_an_ask(world):
    laptop = with_ask(world)
    for text, headline in ((rights_text(person=L), "a helper cannot sign the team's rights"),
                           (answer_text(person=L), "a helper cannot answer an ask")):
        out = laptop.submit_person_statement(L, text, world.sign(text), world.credential())
        assert out.outcome == "refused" and out.headline == headline, out
    out = laptop.submit(L, {"action": "person_statement", "statement": answer_text(),
                            "assertion": world.sign(answer_text()), "credential": world.credential()})
    assert out.outcome == "refused"
    for kind, fields in (("Rights", {"at": "x", "line_order": "[]", "class_order": "[]"}),
                         ("AskAnswer", {"at": "x", "answer": "always", "words": ""})):
        out = laptop.submit(L, {"action": "add_item", "kind": kind, "item_id": f"{kind.lower()}-laptop-h1",
                                "fields": fields})
        assert out.outcome in ("refused", "invalid"), out
    assert kinds_in(laptop, "Rights") == [] and kinds_in(laptop, "AskAnswer") == []


def test_another_persons_statement_a_wrong_copy_and_a_moved_signature_are_refused(world):
    laptop = with_ask(world)
    for text in (rights_text(person="matthew"), answer_text(person="matthew")):
        out = sign(world, laptop, text)
        assert out.outcome == "invalid" and out.headline == "the statement names another person"
    for text in (rights_text(copy="cloud"), answer_text(copy="cloud")):
        assert sign(world, laptop, text).outcome == "invalid"
    other = passkeys.SoftwarePasskey()
    text = answer_text()
    for kw in (dict(assertion=world.sign(rights_text())), dict(assertion=world.sign(text, other)),
               dict(credential=world.credential(other))):
        out = sign(world, laptop, text, **kw)
        assert out.outcome == "refused", (kw, out)
    out = sign(world, laptop, text.replace('"once"', '"always"'), assertion=world.sign(text))
    assert out.outcome == "refused"
    assert kinds_in(laptop, "AskAnswer") == []


def test_the_statement_must_fit_the_graph(world):
    laptop = with_ask(world)
    assert sign(world, laptop, rights_text()).outcome == "accepted"
    cases = [
        (rights_text(R1), "id rights-laptop-r1 is already taken"),
        (rights_text("rights-cloud-r9"), "must be rights-laptop-"),
        (rights_text(R2, replaces="rights-laptop-none"), "there is no rights"),
        (rights_text(R2, replaces=ASK1), "there is no rights"),
        (answer_text("askanswer-cloud-a1"), "must be askanswer-laptop-"),
        (answer_text(ask=ASK2), f"there is no ask {ASK2} here"),
        (answer_text(ask=R1), f"there is no ask {R1} here"),
        (answer_text(A2, replaces="askanswer-laptop-none"), "there is no ask answer"),
    ]
    for text, reason in cases:
        out = sign(world, laptop, text)
        assert out.outcome == "invalid" and reason in out.reason, (reason, out)
    assert sign(world, laptop, answer_text()).outcome == "accepted"
    out = sign(world, laptop, answer_text(A1))
    assert out.outcome == "invalid" and "already taken" in out.reason
    add_ask(laptop, ASK2)
    assert sign(world, laptop, answer_text(A2, ask=ASK2)).outcome == "accepted"
    out = sign(world, laptop, answer_text(A3, ask=ASK1, replaces=A2))
    assert out.outcome == "invalid" and "is not an answer to ask" in out.reason


def test_check_person_statement_says_whether_a_draft_fits_and_saves_nothing(world):
    laptop = with_ask(world)
    before = snap(laptop)
    assert laptop.check_person_statement(rights_text()) == {"what": "rights", "item": R1}
    assert laptop.check_person_statement(answer_text()) == {"what": "ask answer", "item": A1}
    with pytest.raises(DemoError):
        laptop.check_person_statement(answer_text(ask=ASK2))
    with pytest.raises(DemoError, match="which only a person may write"):
        laptop.check_person_statement(rights_text(who={"idea": "draft"}))
    assert same_snapshot(snap(laptop), before)


# ---- a second copy, replay, rebuild -----------------------------------------------------------

def sign_all(world, laptop):
    assert sign(world, laptop, rights_text(who={"voice": "ai"})).outcome == "accepted"
    assert sign(world, laptop, answer_text(answer="always")).outcome == "accepted"
    assert sign(world, laptop, rights_text(R2, replaces=R1, who={"time": "draft"})).outcome == "accepted"
    assert sign(world, laptop, answer_text(A2, answer="no", words="not this one", replaces=A1)).outcome \
        == "accepted"


def test_the_cloud_copy_rechecks_and_takes_both_and_the_graphs_are_identical(world):
    laptop, cloud = with_ask(world), world.open(world.cloud)
    sign_all(world, laptop)
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert [o.outcome for o in outcomes] == ["received"] * 7, outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    assert kinds_in(cloud, "Rights") == [R1, R2] and kinds_in(cloud, "AskAnswer") == [A1, A2]
    assert read(cloud, rights.in_force)["id"] == R2
    assert read(cloud, lambda c: rights.answers_for(c, AGENT))[0]["answer"] == "no"


def test_replay_at_start_and_rebuild_give_the_same_graph(world):
    laptop, cloud = with_ask(world), world.open(world.cloud)
    sign_all(world, laptop)
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    before = snap(cloud)
    laptop.close()
    cloud.close()
    cloud = world.open(world.cloud)  # replay at start checks every passkey signature again
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)
    laptop.close()
    cloud.close()
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


def test_the_same_record_arriving_twice_changes_nothing(world):
    laptop, cloud = with_ask(world), world.open(world.cloud)
    assert sign(world, laptop, rights_text()).outcome == "accepted"
    records = laptop.own_records()
    for r in records[:-1]:
        got = cloud.receive(r)
        assert got.outcome == "received", got
    assert cloud.receive(records[-1]).outcome == "received"
    after = snap(cloud)
    assert cloud.receive(records[-1]).outcome == "skipped"
    assert same_snapshot(snap(cloud), after)


def test_an_ask_answer_for_an_ask_this_copy_does_not_hold_is_refused_on_arrival(world):
    cloud = world.open(world.cloud)
    arrival = cloud.receive(forge(world, 1, answer_text()))
    assert arrival.outcome == "refused" and f"there is no ask {ASK1} here" in arrival.reason
    assert kinds_in(cloud, "AskAnswer") == []


def test_a_hand_edited_record_is_refused_on_arrival(world):
    cloud = world.open(world.cloud)
    text = rights_text()
    edited = text.replace("The idea and what", "The idea or what")
    assert edited != text
    arrival = cloud.receive(forge(world, 1, edited, assertion=world.sign(text)))
    assert arrival.outcome == "refused" and kinds_in(cloud, "Rights") == []


def test_a_tampered_helper_gatekeeper_record_is_refused_on_arrival(world):
    tampered = world.open(world.laptop, TamperedGatekeeper)
    add_ask(tampered)
    text = rights_text(person=L)
    out = tampered.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "accepted"  # skips the person check
    text = answer_text(person=L)
    out = tampered.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "accepted"
    sync(tampered, world.shared)
    cloud = world.open(world.cloud)
    arrivals = sync(cloud, world.shared)
    heads = [a.headline for a in arrivals if a.outcome == "refused"]
    assert heads == ["a helper cannot sign the team's rights", "a helper cannot answer an ask"]
    assert kinds_in(cloud, "Rights") == [] and kinds_in(cloud, "AskAnswer") == []


def test_the_tampered_path_still_takes_a_person_statement_the_event_way(world):
    tampered = world.open(world.laptop, TamperedGatekeeper)
    add_ask(tampered)
    for text in (rights_text(), answer_text()):
        assert sign(world, tampered, text).outcome == "accepted"


# ---- the reads --------------------------------------------------------------------------------

def test_in_force_is_the_starter_copy_until_a_rights_is_signed(world):
    laptop = world.open(world.laptop)
    got = read(laptop, rights.in_force)
    assert got["source"] == "starter" and got["id"] == "" and got["at"] == ""
    starter = rights.starter()
    assert list(got["lines"]) == [ln["key"] for ln in starter["lines"]]
    assert list(got["classes"]) == ["publish", "send", "spend", "delete"]
    assert got["lines"]["idea"] == {"who": "person", "words": starter["lines"][0]["words"],
                                    "kinds": starter["lines"][0]["kinds"]}
    pub = got["classes"]["publish"]
    assert pub["who"] == "person" and pub["line"] == "public"
    assert pub["bash"][0] == ["git-push", "remote-public", starter["classes"][0]["bash"][0]["regex"]]
    assert pub["tools"][0][0] == "mcp-publish"
    assert got == rights.starter_in_force()


def test_in_force_is_the_newest_signed_rights_with_its_lines_in_order(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, rights_text(who={"voice": "ai", "spend": "draft"})).outcome == "accepted"
    got = read(laptop, rights.in_force)
    assert got["source"] == "signed" and got["id"] == R1 and got["at"]
    assert list(got["lines"]) == rights.line_keys()
    assert got["lines"]["voice"]["who"] == "ai" and got["lines"]["idea"]["who"] == "person"
    assert got["classes"]["spend"]["who"] == "draft" and got["classes"]["send"]["who"] == "person"
    assert got["classes"]["publish"]["bash"] == rights.starter_in_force()["classes"]["publish"]["bash"]
    # the in-force shape is itself a base for the next signing
    assert sign(world, laptop, rights.build_from(JONATHAN, "laptop", R2, got, R1, {"time": "ai"})).outcome \
        == "accepted"
    again = read(laptop, rights.in_force)
    assert again["id"] == R2 and again["lines"]["voice"]["who"] == "ai" and again["lines"]["time"]["who"] == "ai"


def test_two_rights_that_replace_the_same_one_leave_the_newest_in_force(world):
    # signed apart, they meet on arrival: the fork `pick_current` settles is not refused there
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert sign(world, laptop, rights_text()).outcome == "accepted"
    assert sign(world, laptop, rights_text(R2, replaces=R1, who={"time": "ai"})).outcome == "accepted"
    for r in laptop.own_records():
        assert cloud.receive(r).outcome == "received"
    fork = forge(world, laptop.own_records()[-1]["seq"] + 1,
                 rights_text(R3, replaces=R1, who={"time": "draft"}), at="2099-01-01T00:00:00Z")
    assert cloud.receive(fork).outcome == "received"
    got = read(cloud, rights.in_force)
    assert got["id"] == R3 and got["lines"]["time"]["who"] == "draft"


def test_a_flip_that_does_not_replace_the_rights_in_force_is_refused_where_it_is_signed(world):
    laptop = world.open(world.laptop)
    first = rights_text(who={"taste": "ai"})
    two_a, two_b = rights_text(R2, replaces=R1, who={"time": "ai"}), rights_text(R3, replaces=R1, who={"time": "draft"})
    assert laptop.check_person_statement(first)["item"] == R1
    assert sign(world, laptop, first).outcome == "accepted"
    assert laptop.check_person_statement(two_a)["item"] == R2  # both drafts were made from R1
    assert laptop.check_person_statement(two_b)["item"] == R3
    assert sign(world, laptop, two_a).outcome == "accepted"
    out = sign(world, laptop, two_b)  # the page server's own check is not in this path
    assert out.outcome == "invalid" and "does not replace the rights in force" in out.reason, out
    with pytest.raises(DemoError, match="does not replace the rights in force"):
        laptop.check_person_statement(two_b)
    assert read(laptop, rights.in_force)["id"] == R2
    assert sorted(kinds_in(laptop, "Rights")) == [R1, R2]
    # a copy with no Rights signed refuses one that names a Rights to replace
    other = world.open(world.cloud)
    assert "does not replace" in (rights.stale_problem(rights.parse_rights(two_a), other._store.connection) or "")


def test_a_flip_that_replaces_nothing_is_refused_where_it_is_signed_when_a_rights_is_already_signed(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, rights_text(who={"taste": "ai"})).outcome == "accepted"
    again = rights_text(R2, replaces="", who={"time": "ai"})  # drafted before R1 was signed: it replaces nothing
    with pytest.raises(DemoError, match="does not replace the rights in force"):
        laptop.check_person_statement(again)
    out = sign(world, laptop, again)
    assert out.outcome == "invalid" and "does not replace the rights in force" in out.reason, out
    assert read(laptop, rights.in_force)["id"] == R1
    assert sorted(kinds_in(laptop, "Rights")) == [R1]


def test_answers_for_gives_the_latest_answer_to_each_of_an_agents_asks(world):
    laptop = with_ask(world)
    add_ask(laptop, ASK2, what="git push origin dev")
    assert read(laptop, lambda c: rights.answers_for(c, AGENT)) == []  # asked, not answered
    assert sign(world, laptop, answer_text()).outcome == "accepted"
    got = read(laptop, lambda c: rights.answers_for(c, AGENT))
    assert [(a["ask"], a["answer"], a["words"]) for a in got] == [(ASK1, "once", "")] and got[0]["at"]
    assert sign(world, laptop, answer_text(A2, ask=ASK2, answer="always", words="ok")).outcome == "accepted"
    assert sign(world, laptop, answer_text(A3, answer="no", words="changed my mind", replaces=A1)).outcome \
        == "accepted"
    got = read(laptop, lambda c: rights.answers_for(c, AGENT))
    assert [(a["ask"], a["answer"], a["words"]) for a in got] == [
        (ASK1, "no", "changed my mind"), (ASK2, "always", "ok")]
    assert set(got[0]) == {"ask", "id", "action", "match", "answer", "words", "at", "team"}
    assert [a["team"] for a in got] == [False, True]
    assert [(a["action"], a["match"]) for a in got] == [("publish", "git-push")] * 2
    # another session gets the team's always, and neither the once nor the no
    other = read(laptop, lambda c: rights.answers_for(c, "agent-laptop-ffffffffffffffff"))
    assert [(a["ask"], a["answer"], a["team"], a["action"], a["match"]) for a in other] == [
        (ASK2, "always", True, "publish", "git-push")]


def test_the_reads_on_a_copy_whose_kinds_lack_them_give_the_starter_and_nothing(tmp_path):
    w = World(tmp_path)
    try:
        old = init_copy(tmp_path / "old", "oldcopy", tmp_path / "owner.pub", BEFORE)
        gk = w.open(old)
        assert read(gk, rights.in_force)["source"] == "starter"
        assert read(gk, lambda c: rights.answers_for(c, AGENT)) == []
    finally:
        w.close_all()


# ---- the up operation and the command ---------------------------------------------------------

def start(world, ups):
    return ups(world.laptop, world.shared, L).ready()


def test_the_rights_op_gives_the_starter_and_no_answers_for_an_unknown_agent(world, ups):
    laptop = world.open(world.laptop)
    laptop.close()
    up = start(world, ups)
    got = up.call({"op": "rights", "agent": AGENT})
    assert set(got) == {"ok", "rights", "answers"} and got["ok"] is True and got["answers"] == []
    assert got["rights"]["source"] == "starter" and got["rights"]["id"] is None
    assert set(got["rights"]) == {"source", "id", "at", "lines", "classes"}
    assert up.call({"op": "rights"})["ok"] is False
    assert up.call({"op": "rights", "agent": ""})["ok"] is False
    assert up.call({"op": "rights", "agent": 5})["ok"] is False


def test_the_rights_op_gives_the_signed_rights_and_the_agents_answers(world, ups):
    laptop = with_ask(world)
    assert sign(world, laptop, rights_text(who={"voice": "ai"})).outcome == "accepted"
    assert sign(world, laptop, answer_text(answer="always", words="go on")).outcome == "accepted"
    laptop.close()
    up = start(world, ups)
    got = up.call({"op": "rights", "agent": AGENT})
    assert got["ok"] is True and got["rights"]["source"] == "signed" and got["rights"]["id"] == R1
    assert got["rights"]["lines"]["voice"]["who"] == "ai"
    assert [(a["ask"], a["answer"], a["words"]) for a in got["answers"]] == [(ASK1, "always", "go on")]
    other = up.call({"op": "rights", "agent": "agent-laptop-ffffffffffffffff"})["answers"]
    assert [(a["ask"], a["team"]) for a in other] == [(ASK1, True)]  # the team's always reaches another session
    assert up.stop() == 0


def test_the_rights_op_never_writes(world, ups):
    laptop = with_ask(world)
    laptop.close()
    log = Path(world.laptop) / "changes.jsonl"
    before = log.read_bytes()
    up = start(world, ups)
    up.call({"op": "rights", "agent": AGENT})
    up.stop()
    assert log.read_bytes() == before


def run_command(*args):
    return subprocess.run([sys.executable, "-m", "gatekeeper.rights", *map(str, args)], env=ENV,
                          capture_output=True, text=True, timeout=120)


def test_the_command_prints_the_rights_and_the_answers_without_the_lock(world, ups):
    laptop = with_ask(world)
    assert sign(world, laptop, rights_text()).outcome == "accepted"
    assert sign(world, laptop, answer_text(words="ok")).outcome == "accepted"
    laptop.close()
    up = start(world, ups)  # `up` holds the copy; the command must still read
    done = run_command(world.laptop, "--agent", AGENT, "--json", "--show-query")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["rights"]["source"] == "signed" and out["rights"]["id"] == R1
    assert out["answers"][0]["answer"] == "once" and out["agent"] == AGENT
    assert set(out["queries"]) == set(rights.QUERIES)
    done = run_command(world.laptop, "--agent", AGENT, "--show-query")
    assert done.returncode == 0 and "signed" in done.stdout and "MATCH" in done.stdout
    assert f"{ASK1}: once" in done.stdout
    done = run_command(world.laptop / "nope")
    assert done.returncode == 1 and done.stderr.startswith("error:")
    up.stop()


def test_a_saved_session_describes_both_statements_instead_of_raising():
    from gatekeeper import session

    def plain(text):
        return {"action": {"action": "person_statement", "statement": text,
                           "assertion": {"authenticator_data": "a", "client_data_json": "b", "signature": "c"},
                           "credential": "c"}}
    assert session.describe(plain(rights_text())) == f"{JONATHAN} signs the team's rights"
    assert session.describe(plain(answer_text(answer="no"))) == f"{JONATHAN} answers ask {ASK1} (no)"


def test_once_and_no_stay_with_the_asking_agent_and_an_ended_always_does_not_reach_others(world):
    laptop = with_ask(world)
    add_ask(laptop, ASK2, what="git push origin dev")
    other = "agent-laptop-ffffffffffffffff"
    assert sign(world, laptop, answer_text(A1, ask=ASK1, answer="once")).outcome == "accepted"
    assert sign(world, laptop, answer_text(A2, ask=ASK2, answer="no")).outcome == "accepted"
    assert read(laptop, lambda c: rights.answers_for(c, other)) == []
    assert [a["answer"] for a in read(laptop, lambda c: rights.answers_for(c, AGENT))] == ["once", "no"]
    assert sign(world, laptop, answer_text(A3, ask=ASK1, answer="always", replaces=A1)).outcome == "accepted"
    assert [(a["ask"], a["team"]) for a in read(laptop, lambda c: rights.answers_for(c, other))] == [(ASK1, True)]
    ended = answer_text("askanswer-laptop-a4", ask=ASK1, answer="no", replaces=A3)
    assert sign(world, laptop, ended).outcome == "accepted"  # a later no ends the always
    assert read(laptop, lambda c: rights.answers_for(c, other)) == []
    mine = read(laptop, lambda c: rights.answers_for(c, AGENT))
    assert [(a["ask"], a["answer"], a["team"]) for a in mine] == [(ASK1, "no", False), (ASK2, "no", False)]
