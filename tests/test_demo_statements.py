"""A person's signed demo statements, `demo steps` and `demo run`, and the `needs` key of a change
of mind (docs/demo.md, docs/changes.md): the statements, every check, arrival on a second copy,
replay at start and rebuild, waiting by `seen`, and the `up` operations.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): its private key is an
ordinary object in memory, so these tests show the checks work, not that a real passkey
protects anyone."""

import re
import json
from pathlib import Path

import pytest

from gatekeeper import actions, changes, cli, demo, keys, passkeys, records, slips
from gatekeeper.actions import InvalidAction
from gatekeeper.changes import ChangeError, build_statement, parse_statement
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.demo import DemoError, build_run, build_steps
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.kinds import load as load_kinds
from gatekeeper.records import canonical, make_record
from gatekeeper.store import refusal_id_for, same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper
from test_always_on import items_of, log_entries, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_changes import (C, L, JONATHAN, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, links_in,
                          memory_only, second, snap)

IDEA = "idea-laptop-i1"
DEMO1, DEMO2, DEMO3 = "demo-laptop-d1", "demo-laptop-d2", "demo-laptop-d3"
S1, S2, S3, S4 = ("demostep-laptop-s1", "demostep-laptop-s2", "demostep-laptop-s3",
                  "demostep-laptop-s4")
CAL, SIGNIN, MATCHING, TEXTS = ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin",
                                "choice-laptop-history", "choice-laptop-keyboardrow")
RUN1, RUN2 = "run-laptop-r1", "run-laptop-r2"
ASSERTION = {"authenticator_data": "a", "client_data_json": "b", "signature": "c"}


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def steps_text(demo_id=DEMO1, steps=None, replaces="", deadline="", person=JONATHAN, copy="laptop",
               idea=IDEA):
    steps = steps if steps is not None else [
        (S1, [CAL], "Copy a link and paste it from the row above the keyboard"),
        (S2, [MATCHING, SIGNIN], "Sign in with an account | and see the history"),
    ]
    return build_steps(person, copy, demo_id, idea, steps, replaces, deadline)


def run_text(run=RUN1, step=S1, person=JONATHAN, copy="laptop"):
    return build_run(person, copy, run, step)


def sign(world, gk, text, **kw):
    """Jonathan signs the text on the laptop's gatekeeper."""
    return gk.submit_person_statement(kw.get("person", JONATHAN), text,
                                      kw.get("assertion", world.sign(text)),
                                      kw.get("credential", world.credential()))


def with_idea(world):
    """The laptop with Jonathan's first version of the idea (four parts) signed."""
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    return laptop


def with_demo(world):
    laptop = with_idea(world)
    out = sign(world, laptop, steps_text())
    assert out.outcome == "accepted", out
    return laptop


def forge(world, seq, text, what="person_statement", seen=None, assertion=None, credential=None,
          at="2026-11-28T10:00:00Z", helper=JONATHAN, copy="laptop"):
    """A record as Jonathan's laptop could have sent it (signed with his carrier key)."""
    action = {"action": what, "statement": text, "assertion": assertion or world.sign(text),
              "credential": credential or world.credential()}
    return make_record(seq, copy, helper, at, action, world.carrier, seen or {})


def items(gk, item_id):
    return next(i for i in snap(gk)["items"] if i["id"] == item_id)


# ---- the statements -----------------------------------------------------------------------

def test_a_steps_statement_builds_to_canonical_text_and_parses_back():
    text = steps_text(replaces="", deadline="2026-12-05T17:00:00Z")
    assert passkeys.is_canonical(text.encode())
    d = json.loads(text)
    assert d == {"what": "demo steps", "person": JONATHAN, "copy": "laptop", "demo": DEMO1,
                 "idea": IDEA, "replaces": "", "deadline": "2026-12-05T17:00:00Z",
                 "steps": [f"{S1}|{CAL}|Copy a link and paste it from the row above the keyboard",
                           f"{S2}|{MATCHING},{SIGNIN}|Sign in with an account | and see the history"]}
    st = demo.parse_statement(text)
    assert isinstance(st, demo.DemoSteps) and (st.person, st.copy, st.demo, st.idea) == (
        JONATHAN, "laptop", DEMO1, IDEA)
    assert [(e.id, e.parts) for e in st.steps] == [(S1, (CAL,)), (S2, (MATCHING, SIGNIN))]
    assert st.steps[1].text == "Sign in with an account | and see the history"  # the words may hold |
    assert demo.to_text(st) == text
    assert demo.order_text(st) == json.dumps([S1, S2], separators=(",", ":"))


def test_the_steps_are_written_in_the_order_given_not_sorted():
    text = steps_text(steps=[(S3, [CAL], "c"), (S1, [CAL], "a"), (S2, [CAL], "b")])
    assert [e.id for e in demo.parse_statement(text).steps] == [S3, S1, S2]


def test_a_run_statement_builds_to_canonical_text_and_parses_back():
    text = run_text()
    assert json.loads(text) == {"what": "demo run", "person": JONATHAN, "copy": "laptop",
                                "run": RUN1, "step": S1, "result": "worked"}
    st = demo.parse_statement(text)
    assert isinstance(st, demo.DemoRun) and (st.run, st.step, st.result) == (RUN1, S1, "worked")
    assert demo.to_text(st) == text


def good_steps(**over):
    d = json.loads(steps_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def good_run(**over):
    d = json.loads(run_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def dropping(text, key):
    d = json.loads(text)
    del d[key]
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps(json.loads(steps_text()), indent=2),  # not canonical
    lambda: good_steps(what="change of mind"),
    lambda: good_steps(extra="x"),
    lambda: dropping(steps_text(), "deadline"),
    lambda: good_steps(person="Not A Name"),
    lambda: good_steps(copy="a b"),
    lambda: good_steps(demo="Not-An-Id"),
    lambda: good_steps(idea="bad id"),
    lambda: good_steps(replaces="bad id"),
    lambda: good_steps(deadline="tomorrow"),
    lambda: good_steps(deadline="2026-13-45T25:61:61Z"),
    lambda: good_steps(deadline="2026-12-05 17:00:00"),
    lambda: good_steps(steps=[]),
    lambda: good_steps(steps="x|y|z"),
    lambda: good_steps(steps=[f"{S1}|{CAL}|w"] * 2),  # one step listed twice
    lambda: good_steps(steps=[f"s{i:02}|{CAL}|w" for i in range(31)]),  # 31 steps
    lambda: good_steps(steps=[f"{S1}|{CAL}"]),  # no words field
    lambda: good_steps(steps=[f"{S1}||words"]),  # no parts
    lambda: good_steps(steps=[f"{S1}|{CAL},{CAL}|words"]),  # a part twice
    lambda: good_steps(steps=[f"{S1}|{CAL},|words"]),
    lambda: good_steps(steps=[f"{S1}|{','.join(f'p{i}' for i in range(11))}|words"]),  # 11 parts
    lambda: good_steps(steps=[f"{S1}|Bad Id|words"]),
    lambda: good_steps(steps=[f"Bad Id|{CAL}|words"]),
    lambda: good_steps(steps=[f"{S1}|{CAL}|   "]),  # blank words
    lambda: good_steps(steps=[f"{S1}|{CAL}|two\nlines"]),
    lambda: good_steps(steps=[f"{S1}|{CAL}|tab\there"]),
    lambda: good_steps(steps=[f"{S1}|{CAL}|{'w' * 2001}"]),
    lambda: good_steps(steps=[5]),
    lambda: good_steps(demo=IDEA),  # one id for two things
    lambda: good_steps(demo=S1),
    lambda: good_steps(replaces=DEMO1),  # a demo replacing itself
    lambda: "[]",
    lambda: json.dumps({"what": "demo steps"}),
    lambda: good_run(what="demo steps"),
    lambda: good_run(result="failed"),
    lambda: good_run(result=""),
    lambda: good_run(extra="x"),
    lambda: dropping(run_text(), "step"),
    lambda: good_run(run="Bad Id"),
    lambda: good_run(step="bad id"),
    lambda: good_run(run=S1),  # one id for two things
    lambda: good_run(person="x y"),
])
def test_anything_but_a_demo_statement_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


def test_a_change_of_mind_is_not_a_demo_statement_and_the_other_way():
    with pytest.raises(DemoError):
        demo.parse_statement(first())
    with pytest.raises(ChangeError):
        parse_statement(steps_text())
    with pytest.raises(ChangeError):
        parse_statement(run_text())


def test_the_step_ids_together_must_fit_the_text_limit():
    long = "demostep-laptop-" + "a" * 48
    with pytest.raises(DemoError, match="too long to keep"):
        build_steps(JONATHAN, "laptop", DEMO1, IDEA,
                    [(long[:-2] + f"{i:02}", [CAL], "w") for i in range(30)])


def test_the_builder_refuses_what_the_parser_would():
    with pytest.raises(DemoError):
        build_steps(JONATHAN, "laptop", DEMO1, IDEA, [(S1, ["a|b"], "w")])  # a bar moves the text
    with pytest.raises(DemoError):
        build_steps(JONATHAN, "laptop", DEMO1, IDEA, [(S1, ["a,b"], "w")])
    with pytest.raises(DemoError):
        build_steps(JONATHAN, "laptop", DEMO1, IDEA, [(S1, [CAL], "w")], deadline="soon")
    with pytest.raises(DemoError):
        build_run(JONATHAN, "laptop", RUN1, S1, "failed")
    with pytest.raises(DemoError):
        build_steps(JONATHAN, "laptop", DEMO1, IDEA, [(5, [CAL], "w")])


def test_the_action_round_trips_through_its_dict_form():
    d = {"action": "person_statement", "statement": steps_text(), "assertion": dict(ASSERTION),
         "credential": "cred"}
    assert actions.to_dict(actions.from_dict(d)) == d
    assert isinstance(actions.from_dict(d), actions.PersonStatement)
    for bad in ({**d, "assertion": {"signature": "c"}}, {**d, "credential": 5},
                {**d, "extra": 1}, {k: v for k, v in d.items() if k != "statement"}):
        with pytest.raises(InvalidAction):
            actions.from_dict(bad)
    # `parse_record` reads the action's shape, so a record can carry it
    rec = make_record(1, "laptop", JONATHAN, "2026-11-28T10:00:00Z", d, keys.generate_keypair()[0], {})
    assert records.parse_record(rec)["action"] == d


def test_the_action_is_valid_only_where_the_kinds_hold_the_demo_kinds(tmp_path):
    from conftest import unsigned_team_kinds
    for text in (steps_text(), run_text()):
        action = actions.PersonStatement(text, dict(ASSERTION), "cred")
        actions.validate(action, load_kinds(TEAM_FILE), "laptop")
        for kinds in (load_kinds(unsigned_team_kinds()), actions.SHOP, load_kinds(older_kinds(tmp_path))):
            with pytest.raises(InvalidAction):
                actions.validate(action, kinds, "laptop")
        with pytest.raises(InvalidAction, match="record is from"):
            actions.validate(action, load_kinds(TEAM_FILE), "cloud")


def kinds_without(tmp_path, dropped, filename="older-team.toml") -> Path:
    """The team's kinds file with the `dropped` kinds taken out, and every link, `[signed]` entry and
    `[drafts]` entry that names one: an older copy that never had them. Read from kinds/team.toml
    (not its text), so a kind added to the file later does not change what the test means."""
    import tomllib
    data = tomllib.loads(TEAM_FILE.read_text())
    dropped = set(dropped)
    out = [f'name = "{data["name"]}"', f'add_only = {str(data["add_only"]).lower()}', ""]
    for kind, table in data["kinds"].items():
        if kind in dropped:
            continue
        out.append(f"[kinds.{kind}]")
        out.append("fields = " + json.dumps(table["fields"]))
        if "named_by" in table:
            out.append(f'named_by = "{table["named_by"]}"')
        out.append("")
    out.append("[links]")
    for link, pairs in data["links"].items():
        kept = [p for p in pairs if not dropped & set(p)]
        if kept:
            out.append(f"{link} = " + json.dumps(kept))
    if "signed" in data:
        out += ["", "[signed]",
                "kinds = " + json.dumps([k for k in data["signed"]["kinds"] if k not in dropped]),
                "links = " + json.dumps([t for t in data["signed"]["links"] if not dropped & set(t[1:])])]
    drafts = {k: v for k, v in data.get("drafts", {}).items() if not dropped & {k, v}}
    if drafts:
        out += ["", "[drafts]"] + [f'{k} = "{v}"' for k, v in drafts.items()]
    path = tmp_path / filename
    path.write_text("\n".join(out) + "\n")
    load_kinds(path)  # it is a valid kinds file
    return path


# the kinds the demo's, the event's and everything after them add to the team's file
NEWER_THAN_THE_DEMO = ("Demo", "DemoStep", "Run", "Event", "ScoringLine", "RequiredItem", "Answers", "Mark",
                       "LineKinds", "Judgment", "Overturn", "Rights", "RightsLine", "RightsClass", "Ask",
                       "AskAnswer", "Question", "Option", "Pick", "Raised", "TalkTurn", "Handout", "Message")


def older_kinds(tmp_path) -> Path:
    """The team's kinds file as it was before the demo's kinds (still with its [signed] table)."""
    return kinds_without(tmp_path, NEWER_THAN_THE_DEMO)


def test_no_slip_line_grants_a_demo_kind_or_link():
    kinds = load_kinds(TEAM_FILE)
    for line in ("add Demo (at, deadline, order)", "add DemoStep (title)", "add Run (at)",
                 "link Demo OF Idea", "link Run OF DemoStep", "link Demo REPLACES Demo",
                 "link DemoStep STEP_OF Demo", "link DemoStep SHOWS Choice",
                 "link Demo SIGNED_BY Person", "link Run SIGNED_BY Person"):
        with pytest.raises(slips.SlipError):
            slips.parse_grant(line, kinds)
    slips.parse_grant("link Choice NEEDS Choice", kinds)  # NEEDS stays grantable


# ---- demo steps: what one statement writes ------------------------------------------------

def test_a_first_demo_is_accepted_and_written_in_one_batch(world):
    laptop = with_idea(world)
    text = steps_text(deadline="2026-12-05T17:00:00Z")
    out = sign(world, laptop, text)
    assert out.outcome == "accepted", out
    assert out.seq == 2 and out.item_id == DEMO1
    assert kinds_in(laptop, "Demo") == [DEMO1]
    assert kinds_in(laptop, "DemoStep") == [S1, S2]
    d = items(laptop, DEMO1)
    assert d["fields"]["order"] == json.dumps([S1, S2], separators=(",", ":"))
    assert d["fields"]["deadline"] == "2026-12-05T17:00:00Z"
    assert d["fields"]["at"] == laptop.own_records()[1]["at"]  # the record's own time
    assert d["fields"]["created_by"] == JONATHAN
    assert items(laptop, S1)["fields"]["title"] == "Copy a link and paste it from the row above the keyboard"
    assert links_in(laptop, "OF").count((DEMO1, IDEA)) == 1
    assert sorted(links_in(laptop, "STEP_OF")) == [(S1, DEMO1), (S2, DEMO1)]
    assert sorted(links_in(laptop, "SHOWS")) == sorted([(S1, CAL), (S2, SIGNIN), (S2, MATCHING)])
    assert links_in(laptop, "REPLACES") == []
    assert len(kinds_in(laptop, "Person")) == 1  # Jonathan is there once
    signed = dict(links_in(laptop, "SIGNED_BY"))
    assert signed[DEMO1] == signed["version-laptop-v1"]  # the same Person item


def test_an_empty_deadline_is_kept_as_empty_text(world):
    laptop = with_demo(world)
    assert items(laptop, DEMO1)["fields"]["deadline"] == ""


def test_a_second_demo_replaces_and_reuses_a_step_unchanged(world):
    laptop = with_demo(world)
    text = steps_text(DEMO2, replaces=DEMO1, steps=[
        (S2, [MATCHING, SIGNIN], "Sign in with an account | and see the history"),  # reused
        (S3, [MATCHING], "A new step"),
        (S1, [CAL], "Copy a link and paste it from the row above the keyboard")])
    out = sign(world, laptop, text)
    assert out.outcome == "accepted", out
    assert links_in(laptop, "REPLACES") == [(DEMO2, DEMO1)]
    assert kinds_in(laptop, "DemoStep") == [S1, S2, S3]  # no copy of a reused step
    steps_of = sorted(links_in(laptop, "STEP_OF"))
    assert steps_of == sorted([(S1, DEMO1), (S2, DEMO1), (S1, DEMO2), (S2, DEMO2), (S3, DEMO2)])
    assert len([1 for a, b in links_in(laptop, "SHOWS") if a == S2]) == 2  # unchanged
    assert items(laptop, DEMO2)["fields"]["order"] == json.dumps([S2, S3, S1], separators=(",", ":"))


def test_a_reused_step_may_show_a_part_that_is_no_longer_live(world):
    laptop = with_demo(world)  # S1 shows the background saver
    assert world.submit(laptop, second()).outcome == "accepted"  # version 2 drops the background saver
    text = steps_text(DEMO2, replaces=DEMO1, steps=[
        (S1, [CAL], "Copy a link and paste it from the row above the keyboard"),
        (S3, [TEXTS], "Check the keyboard row")])
    out = sign(world, laptop, text)
    assert out.outcome == "accepted", out
    # a new step may still show it: it is live under an earlier version of the idea, and whether a
    # version is current depends on what has arrived (an order-independent rule)
    again = steps_text(DEMO3, replaces=DEMO2, steps=[(S4, [CAL], "x")])
    assert sign(world, laptop, again).outcome == "accepted"


def test_a_demo_may_be_replaced_more_than_once_and_an_idea_may_start_again(world):
    laptop = with_demo(world)
    assert sign(world, laptop, steps_text(DEMO2, replaces=DEMO1)).outcome == "accepted"
    # a second demo replacing the same one is a fork, and a first list ("") on an idea that
    # already has demos is accepted too: neither depends on what has arrived
    assert sign(world, laptop, steps_text(DEMO3, replaces=DEMO1)).outcome == "accepted"
    assert sign(world, laptop, steps_text("demo-laptop-d4")).outcome == "accepted"
    assert sorted(links_in(laptop, "REPLACES")) == [(DEMO2, DEMO1), (DEMO3, DEMO1)]
    assert kinds_in(laptop, "Demo") == [DEMO1, DEMO2, DEMO3, "demo-laptop-d4"]


def other_idea(world, laptop):
    text = first(version="version-laptop-w1", idea="idea-laptop-i2", sentence="x",
                 adds=[("choice-laptop-other", "version-laptop-w1", "Other")])
    assert world.submit(laptop, text).outcome == "accepted"


def test_the_statement_must_fit_the_graph(world):
    laptop = with_demo(world)
    other_idea(world, laptop)
    ok = [(S3, [MATCHING], "fine")]
    cases = {
        "a replaced demo that is not there": steps_text(DEMO2, ok, replaces="demo-laptop-nope"),
        "a replaced item that is not a demo": steps_text(DEMO2, ok, replaces=S1),
        "a demo of another idea": steps_text(DEMO2, ok, replaces=DEMO1, idea="idea-laptop-i2"),
        "an idea that is not there": steps_text(DEMO2, ok, replaces=DEMO1, idea="idea-laptop-no"),
        "an idea that is a version": steps_text(DEMO2, ok, replaces=DEMO1, idea="version-laptop-v1"),
        "a demo id that is taken": steps_text(DEMO1, ok, replaces="demo-laptop-zz"),
        "a demo id of another copy": steps_text("demo-cloud-d9", ok, replaces=DEMO1),
        "a demo id with letters and a hyphen": steps_text("demo-laptop-d-2", ok, replaces=DEMO1),
        "a demo id of another kind": steps_text("version-laptop-d2", ok, replaces=DEMO1),
        "a new step id of another copy": steps_text(DEMO2, [("demostep-cloud-s9", [MATCHING], "w")],
                                                   replaces=DEMO1),
        "a new step id of another kind": steps_text(DEMO2, [("step-laptop-s9", [MATCHING], "w")],
                                                   replaces=DEMO1),
        "a new step id with a hyphen": steps_text(DEMO2, [("demostep-laptop-s-9", [MATCHING], "w")],
                                                 replaces=DEMO1),
        "a step id that is another kind of item": steps_text(
            DEMO2, [("version-laptop-v1", [MATCHING], "w")], replaces=DEMO1),
        "a part that is not there": steps_text(DEMO2, [(S3, ["choice-laptop-none"], "w")],
                                              replaces=DEMO1),
        "a part that is not a choice": steps_text(DEMO2, [(S3, [IDEA], "w")], replaces=DEMO1),
        "a part of another idea": steps_text(DEMO2, [(S3, ["choice-laptop-other"], "w")],
                                            replaces=DEMO1),
    }
    before = snap(laptop)
    for what, text in cases.items():
        out = sign(world, laptop, text)
        assert out.outcome == "invalid", (what, out)
        assert same_snapshot(snap(laptop), before), what
    assert len(laptop.own_records()) == 3  # the idea, other idea and the demo only


def test_a_reused_step_changed_in_words_or_parts_is_refused(world):
    laptop = with_demo(world)
    for step in ((S1, [CAL], "Copy a link and paste it from the row above the keyboard!"),
                 (S1, [CAL, MATCHING], "Copy a link and paste it from the row above the keyboard"),
                 (S1, [MATCHING], "Copy a link and paste it from the row above the keyboard"),
                 (S2, [MATCHING], "Sign in with an account | and see the history"),
                 (S2, [MATCHING, SIGNIN, CAL], "Sign in with an account | and see the history")):
        out = sign(world, laptop, steps_text(DEMO2, [step], replaces=DEMO1))
        assert out.outcome == "invalid" and "already exists" in out.reason, (step, out)
    # the same step with its parts in another order is the same parts
    same = (S2, [SIGNIN, MATCHING], "Sign in with an account | and see the history")
    assert sign(world, laptop, steps_text(DEMO2, [same], replaces=DEMO1)).outcome == "accepted"


def test_a_step_of_another_ideas_demo_cannot_be_reused(world):
    laptop = with_demo(world)
    other_idea(world, laptop)
    text = steps_text("demo-laptop-e1", idea="idea-laptop-i2", steps=[
        (S1, [CAL], "Copy a link and paste it from the row above the keyboard")])
    out = sign(world, laptop, text)
    assert out.outcome == "invalid" and "another idea" in out.reason, out


# ---- demo run -----------------------------------------------------------------------------

def test_a_run_is_accepted_and_written(world):
    laptop = with_demo(world)
    out = sign(world, laptop, run_text())
    assert out.outcome == "accepted", out
    assert out.item_id == RUN1 and out.seq == 3
    assert kinds_in(laptop, "Run") == [RUN1]
    run = items(laptop, RUN1)
    assert run["fields"]["at"] == laptop.own_records()[2]["at"] and run["fields"]["created_by"] == JONATHAN
    assert links_in(laptop, "OF").count((RUN1, S1)) == 1
    assert [b for a, b in links_in(laptop, "SIGNED_BY") if a == RUN1] == [
        b for a, b in links_in(laptop, "SIGNED_BY") if a == DEMO1]  # Jonathan, one Person item
    assert len(kinds_in(laptop, "Person")) == 1
    assert sign(world, laptop, run_text(RUN2, S1)).outcome == "accepted"  # runs again
    assert kinds_in(laptop, "Run") == [RUN1, RUN2]


def test_a_run_may_name_any_demo_step_that_exists_and_nothing_else(world):
    laptop = with_demo(world)
    new = steps_text(DEMO2, replaces=DEMO1, steps=[(S3, [MATCHING], "only this one")])
    assert sign(world, laptop, new).outcome == "accepted"  # S1 and S2 leave the current list
    before = snap(laptop)
    for step in ("demostep-laptop-none", DEMO1, CAL):
        out = sign(world, laptop, run_text(RUN1, step))
        assert out.outcome == "invalid" and "no demo step" in out.reason, (step, out)
    assert same_snapshot(snap(laptop), before)
    # whether a run counts for the current list is a read, not a check
    assert sign(world, laptop, run_text(RUN1, S1)).outcome == "accepted"
    assert sign(world, laptop, run_text(RUN2, S3)).outcome == "accepted"


def test_a_run_id_that_is_taken_or_not_this_copys_is_refused(world):
    laptop = with_demo(world)
    assert sign(world, laptop, run_text()).outcome == "accepted"
    for run in (RUN1, "run-cloud-r1", "run-laptop-r-1", "step-laptop-r1", S2):
        assert sign(world, laptop, run_text(run, S1)).outcome == "invalid", run


# ---- who may sign -------------------------------------------------------------------------

def test_a_helper_cannot_sign_a_demo_step_or_run_locally(world):
    laptop = with_idea(world)
    for text in (steps_text(person=L), run_text(person=L)):
        out = laptop.submit_person_statement(L, text, world.sign(text), world.credential())
        assert out.outcome == "refused"
        assert out.headline == "a helper cannot sign a demo step or run"
    assert laptop.submit(L, {"action": "person_statement", "statement": steps_text(),
                             "assertion": world.sign(steps_text()),
                             "credential": world.credential()}).outcome == "refused"
    assert kinds_in(laptop, "Demo") == [] and len(laptop.own_records()) == 1


def test_another_persons_statement_is_refused(world):
    laptop = with_idea(world)
    text = steps_text(person="matthew")
    out = sign(world, laptop, text)  # Jonathan signs a statement that names Matthew
    assert out.outcome == "invalid" and out.headline == "the statement names another person"
    out = sign(world, laptop, run_text(person="matthew"))
    assert out.outcome == "invalid" and out.headline == "the statement names another person"
    text = steps_text(copy="cloud")
    out = sign(world, laptop, text)
    assert out.outcome == "invalid"
    assert kinds_in(laptop, "Demo") == []


def test_a_bad_or_moved_assertion_or_credential_is_refused(world):
    laptop = with_idea(world)
    text = steps_text()
    other = passkeys.SoftwarePasskey()
    cases = {
        "an assertion for another statement": dict(assertion=world.sign(run_text())),
        "an assertion from another passkey": dict(assertion=world.sign(text, other)),
        "an assertion for another origin": dict(assertion=world.sign(text, origin="http://elsewhere:1")),
        "another passkey's credential": dict(credential=world.credential(other)),
    }
    for what, kw in cases.items():
        out = sign(world, laptop, text, **kw)
        assert out.outcome == "refused", (what, out)
        assert out.headline in ("the passkey signature does not match this demo step or run",
                                "the passkey is not the one in the slip"), (what, out.headline)
    one_letter = text.replace("keyboard", "keyboars")
    out = sign(world, laptop, one_letter, assertion=world.sign(text))
    assert out.outcome == "refused"
    assert kinds_in(laptop, "Demo") == [] and len(laptop.own_records()) == 1
    # the same checks for a run
    out = sign(world, laptop, run_text(), assertion=world.sign(text))
    assert out.outcome == "refused"


def test_a_person_with_no_carrier_key_on_this_copy_is_refused(world):
    cloud = world.open(world.cloud)
    out = sign(world, cloud, steps_text())
    assert out.outcome == "refused" and "holds no key" in out.reason


def test_a_demo_statement_is_not_a_change_of_mind_and_the_ops_do_not_cross(world):
    laptop = with_idea(world)
    text = steps_text()
    out = laptop.submit_change(JONATHAN, text, world.sign(text), world.credential())
    assert out.outcome == "invalid"
    out = laptop.submit_person_statement(JONATHAN, second(), world.sign(second()), world.credential())
    assert out.outcome == "invalid"


# ---- copies made before the demo's kinds --------------------------------------------------

def old_world(tmp_path, kinds_path):
    """A copy on the given kinds file, with Jonathan as a person on it."""
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", kinds_path)
    copy = Copy.open(root)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, JONATHAN, carrier)
    return root, pk


def test_a_copy_made_before_the_demo_kinds_refuses_with_one_plain_line(tmp_path):
    root, pk = old_world(tmp_path, older_kinds(tmp_path))
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        first_text = first()
        assert gk.submit_change(JONATHAN, first_text, pk.assertion(first_text.encode(), ORIGIN),
                                passkeys.b64u_encode(pk.credential_id)).outcome == "accepted"
        for text in (steps_text(), run_text()):
            with pytest.raises(DemoError, match="this copy's kinds have no Demo"):
                gk.check_person_statement(text)
            out = gk.submit_person_statement(JONATHAN, text, pk.assertion(text.encode(), ORIGIN),
                                             passkeys.b64u_encode(pk.credential_id))
            assert out.outcome == "invalid" and "this copy's kinds have no Demo" in out.reason, out
            assert "make the copy again" in out.reason
    assert len(log_entries(root)) == 1  # nothing was logged for either


def test_a_copy_with_no_signed_table_refuses_demo_statements(tmp_path):
    from conftest import unsigned_team_kinds
    root, pk = old_world(tmp_path, unsigned_team_kinds())
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        text = steps_text()
        out = gk.submit_person_statement(JONATHAN, text, pk.assertion(text.encode(), ORIGIN),
                                         passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "invalid" and "no [signed] table" in out.reason


def test_an_older_copy_refuses_a_demo_record_on_arrival(world, tmp_path):
    laptop = with_demo(world)
    sync(laptop, world.shared)
    root = init_copy(tmp_path / "older", "older", tmp_path / "owner.pub", older_kinds(tmp_path))
    copy = Copy.open(root)
    for data in (p.read_bytes() for p in sorted((world.cloud / "slips").glob("*.toml"))):
        install_slip(copy, data, keys.sign(world.owner, data))
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as older:
        outs = sync(older, world.shared)
        assert [o.outcome for o in outs] == ["received", "refused"], outs
        assert "this copy's kinds have no Demo" in outs[1].reason


# ---- the check before a passkey ------------------------------------------------------------

def test_check_person_statement_says_whether_a_draft_fits_and_saves_nothing(world):
    laptop = with_idea(world)
    before, records_before = snap(laptop), len(laptop.own_records())
    assert laptop.check_person_statement(steps_text()) == {"what": "demo steps", "item": DEMO1}
    assert laptop.check_person_statement(steps_text(DEMO2)) == {"what": "demo steps", "item": DEMO2}
    with pytest.raises(DemoError, match="no demo step"):
        laptop.check_person_statement(run_text())
    with pytest.raises(DemoError, match="no part"):
        laptop.check_person_statement(steps_text(steps=[(S1, ["choice-laptop-none"], "w")]))
    with pytest.raises(DemoError, match="not valid|not in canonical"):
        laptop.check_person_statement("nonsense")
    with pytest.raises(DemoError):
        laptop.check_person_statement(first())
    assert same_snapshot(snap(laptop), before) and len(laptop.own_records()) == records_before
    assert (world.laptop / "refusals.jsonl").read_text() == ""
    assert sign(world, laptop, steps_text()).outcome == "accepted"
    assert laptop.check_person_statement(run_text()) == {"what": "demo run", "item": RUN1}
    assert laptop.check_person_statement(steps_text(DEMO2)) == {"what": "demo steps",
                                                                "item": DEMO2}


def test_a_statement_too_big_to_sync_is_refused_before_it_is_signed_or_logged(world, monkeypatch):
    laptop = with_idea(world)
    text = steps_text()
    assert demo.size_problem(text, JONATHAN, "laptop") is None
    monkeypatch.setattr(records, "MAX_RECORD_LINE", 400)
    assert "bytes" in demo.size_problem(text, JONATHAN, "laptop")
    with pytest.raises(DemoError, match="bytes"):
        laptop.check_person_statement(text)
    out = sign(world, laptop, text)
    assert out.outcome == "invalid" and out.headline == "the record is too big to share"
    assert kinds_in(laptop, "Demo") == []
    assert len(laptop.own_records()) == 1


# ---- the second copy, replay and rebuild -----------------------------------------------------

def sign_everything(world, laptop):
    texts = [steps_text(deadline="2026-12-05T17:00:00Z"), run_text(RUN1, S1),
             steps_text(DEMO2, replaces=DEMO1, steps=[
                 (S1, [CAL], "Copy a link and paste it from the row above the keyboard"),
                 (S3, [MATCHING], "Check the history")]),
             run_text(RUN2, S3)]
    for text in texts:
        assert sign(world, laptop, text).outcome == "accepted"


def test_the_cloud_copy_accepts_demo_records_and_both_graphs_are_identical(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    sign_everything(world, laptop)
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert [o.outcome for o in outcomes] == ["received"] * 5, outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    assert kinds_in(cloud, "Run") == [RUN1, RUN2]
    assert cloud.positions() == {"laptop": 5}


def test_replay_at_start_and_rebuild_give_the_same_graph(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    sign_everything(world, laptop)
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


def test_the_same_demo_record_arriving_twice_changes_nothing(world):
    laptop, cloud = with_demo(world), world.open(world.cloud)
    record = laptop.own_records()[1]
    assert cloud.receive(laptop.own_records()[0]).outcome == "received"
    assert cloud.receive(record).outcome == "received"
    after = snap(cloud)
    assert cloud.receive(record).outcome == "skipped"
    assert same_snapshot(snap(cloud), after)


def test_a_newer_slip_that_changes_only_the_origin_leaves_earlier_demo_records_replaying(world):
    laptop = with_demo(world)
    assert sign(world, laptop, run_text()).outcome == "accepted"
    before = memory_only(snap(laptop))
    laptop.close()
    newer = (f'helper = "{JONATHAN}"\nversion = 2\nkey = "{keys.public_key_b64(world.carrier.public_key())}"\n'
             f'copy = "laptop"\npasskey = "{passkeys.b64u_encode(world.passkey.public_key_spki_der)}"\n'
             f'credential = "{passkeys.b64u_encode(world.passkey.credential_id)}"\n'
             'origin = "http://localhost:9000"\nallow = ["add Choice (text, title)"]\n').encode()
    install_slip(Copy.open(world.laptop), newer, keys.sign(world.owner, newer))
    laptop = world.open(world.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)
    laptop.close()
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)


def test_replay_refuses_a_hand_edited_demo_record(world):
    laptop = with_demo(world)
    laptop.close()
    log = Path(world.laptop) / "changes.jsonl"
    lines = log.read_text().splitlines()
    entry = json.loads(lines[1])
    rec = entry["record"]
    action = dict(rec["action"], statement=rec["action"]["statement"].replace("paste it", "paste iq"))
    entry["record"] = make_record(rec["seq"], rec["copy"], rec["helper"], rec["at"], action,
                                  world.carrier, rec["seen"])
    log.write_text(lines[0] + "\n" + canonical(entry).decode() + "\n")
    with pytest.raises(GatekeeperError, match="passkey"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    with pytest.raises(GatekeeperError, match="passkey"):
        Gatekeeper.rebuild(world.laptop)


def arrive_idea(world, laptop, cloud):
    assert world.submit(laptop, first()).outcome == "accepted"
    assert cloud.receive(laptop.own_records()[0]).outcome == "received"


def test_a_hand_edited_demo_record_is_refused_on_arrival_with_a_refusal_item(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    text = steps_text()
    edited = text.replace("paste it", "paste iq")
    # re-signed with the carrier key, so only the passkey check can catch it
    arrival = cloud.receive(forge(world, 2, edited, assertion=world.sign(text)))
    assert arrival.outcome == "refused", arrival
    assert arrival.headline == "the passkey signature does not match this demo step or run"
    why = cloud.why_refused(arrival.refusal_id)
    assert why["step"] == "slip" and why["helper"] == JONATHAN
    assert kinds_in(cloud, "Demo") == [] and refusal_id_for("laptop", 2) in kinds_in(cloud, "Refusal")
    # a record whose own text is changed breaks its carrier signature, so it is stopped
    rec = forge(world, 3, text)
    rec = {**rec, "action": {**rec["action"], "statement": edited}}
    assert cloud.receive(rec).outcome == "stopped"


def test_a_statement_that_does_not_fit_is_refused_on_arrival(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    text = steps_text(steps=[(S1, ["choice-laptop-none"], "w")])
    arrival = cloud.receive(forge(world, 2, text))
    assert arrival.outcome == "refused" and arrival.headline == "the change is not valid here"
    why = cloud.why_refused(arrival.refusal_id)
    assert why["step"] == "invalid" and "no part" in why["reason"]
    run = cloud.receive(forge(world, 3, run_text()))  # a step that is not there
    assert run.outcome == "refused"
    assert cloud.why_refused(run.refusal_id)["step"] == "invalid"


def test_a_tampered_helper_gatekeeper_demo_record_is_refused_on_arrival(world):
    tampered = world.open(world.laptop, TamperedGatekeeper)
    assert world.submit(tampered, first(person=L)).outcome == "accepted"  # skips the person check
    text = steps_text(person=L)
    out = tampered.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "accepted"
    sync(tampered, world.shared)
    cloud = world.open(world.cloud)
    arrivals = sync(cloud, world.shared)
    assert [a.outcome for a in arrivals] == ["refused", "refused"]
    assert arrivals[1].headline == "a helper cannot sign a demo step or run"
    assert kinds_in(cloud, "Demo") == []


def test_a_bad_carrier_signature_on_a_demo_record_is_stopped(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    text = steps_text()
    other_key, _ = keys.generate_keypair()
    rec = make_record(2, "laptop", JONATHAN, "2026-11-28T10:00:00Z",
                      {"action": "person_statement", "statement": text,
                       "assertion": world.sign(text), "credential": world.credential()},
                      other_key, {})
    assert cloud.receive(rec).outcome == "stopped"
    assert cloud.positions() == {"laptop": 1} and kinds_in(cloud, "Demo") == []


def test_a_demo_record_waits_for_what_its_writer_had_read(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    text = steps_text()
    # its writer had read a record of a third copy that this copy has not read
    record = forge(world, 2, text, seen={"phone": 1})
    arrival = cloud.receive(record)
    assert arrival.outcome == "waiting" and arrival.waiting_for == (("phone", 1),)
    assert cloud.positions() == {"laptop": 1} and kinds_in(cloud, "Demo") == []
    assert len(log_entries(world.cloud)) == 1  # not logged, nothing refused
    # a record that follows one of the same copy's records this copy lacks is stopped: a gap
    run = forge(world, 3, run_text(), seen={"phone": 1})
    assert cloud.receive(run).outcome == "stopped"  # record 2 from laptop is not here
    # a record that names more of this copy's own records than it ever wrote is stopped
    bad = forge(world, 2, text, seen={"cloud": 5})
    assert cloud.receive(bad).outcome == "stopped"


# ---- needs on a change of mind ---------------------------------------------------------------

def needs_first(needs, adds=None):
    adds = adds if adds is not None else [
        ("choice-laptop-backgroundsaver", "version-laptop-v1", "Background saver"),
        ("choice-laptop-accountsignin", "version-laptop-v1", "Account sign-in"),
        ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver", "Copy alerts"),
        ("choice-laptop-history", "version-laptop-v1", "History")]
    return build_statement(JONATHAN, "laptop", "version-laptop-v1", IDEA, "an app saves everything you copy",
                           "the first plan", "", (), (), adds, "Clipboard", needs=needs)


def test_a_statement_without_needs_is_byte_for_byte_what_it_was():
    text = first()
    assert "needs" not in json.loads(text)
    assert changes.to_text(parse_statement(text)) == text
    assert build_statement(JONATHAN, "laptop", "version-laptop-v1", IDEA, "an app saves everything you copy",
                           "the first plan", "", (), (), [
                               ("choice-laptop-backgroundsaver", "version-laptop-v1", "Background saver"),
                               ("choice-laptop-accountsignin", "version-laptop-v1", "Account sign-in"),
                               ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver", "Copy alerts"),
                               ("choice-laptop-history", "version-laptop-v1", "History")],
                           "Clipboard", needs=()) == text
    assert set(json.loads(second())) == {"what", "person", "copy", "version", "idea", "sentence",
                                         "reason", "replaces", "stays", "goes", "adds"}


def test_needs_builds_sorted_and_parses_back():
    text = needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver"),
                        ("choice-laptop-copyalerts", "choice-laptop-accountsignin")])
    d = json.loads(text)
    assert d["needs"] == ["choice-laptop-accountsignin|choice-laptop-backgroundsaver",
                          "choice-laptop-copyalerts|choice-laptop-accountsignin"]
    st = parse_statement(text)
    assert [(n.part, n.needs) for n in st.needs] == [("choice-laptop-accountsignin", "choice-laptop-backgroundsaver"),
                                                     ("choice-laptop-copyalerts", "choice-laptop-accountsignin")]
    assert changes.to_text(st) == text


def with_needs(**over):
    d = json.loads(needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")]))
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: with_needs(needs=[]),  # present and empty
    lambda: with_needs(needs="a|b"),
    lambda: with_needs(needs=["no-bar"]),
    lambda: with_needs(needs=["a|"]),
    lambda: with_needs(needs=["|b"]),
    lambda: with_needs(needs=["Bad Id|b"]),
    lambda: with_needs(needs=["a|b|c"]),
    lambda: with_needs(needs=["choice-laptop-accountsignin|choice-laptop-accountsignin"]),  # itself
    lambda: with_needs(needs=["choice-laptop-accountsignin|choice-laptop-backgroundsaver"] * 2),  # twice
    lambda: with_needs(needs=["choice-laptop-copyalerts|choice-laptop-backgroundsaver",
                              "choice-laptop-accountsignin|choice-laptop-backgroundsaver"]),  # not sorted
    lambda: with_needs(needs=[f"p{i:03}|q{i:03}" for i in range(201)]),
    lambda: with_needs(needs=[5]),
])
def test_a_bad_needs_list_is_refused_by_the_parser(make):
    with pytest.raises(ChangeError):
        parse_statement(make())


def test_the_builder_refuses_a_bar_in_a_need():
    with pytest.raises(ChangeError):
        needs_first([("a|b", "choice-laptop-backgroundsaver")])
    with pytest.raises(ChangeError):
        needs_first([("choice-laptop-accountsignin", "choice-laptop-accountsignin")])


def test_a_first_version_may_state_needs_and_each_is_written_as_a_link(world):
    laptop = world.open(world.laptop)
    text = needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver"),
                        ("choice-laptop-copyalerts", "choice-laptop-accountsignin")])
    out = world.submit(laptop, text)
    assert out.outcome == "accepted", out
    assert sorted(links_in(laptop, "NEEDS")) == sorted([("choice-laptop-copyalerts", "choice-laptop-accountsignin"),
                                                 ("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")])


def test_needs_in_a_later_version_may_name_kept_nested_and_added_parts(world):
    laptop = with_idea(world)
    st = build_statement(JONATHAN, "laptop", "version-laptop-v2", IDEA, "s", "r", "version-laptop-v1",
                         ("choice-laptop-backgroundsaver", MATCHING), ("choice-laptop-accountsignin",),
                         [(TEXTS, "version-laptop-v2", "Keyboard row")],
                         needs=[("choice-laptop-copyalerts", MATCHING),  # a nested part needs a kept one
                                (TEXTS, "choice-laptop-backgroundsaver")])  # an added part needs a kept one
    out = world.submit(laptop, st)
    assert out.outcome == "accepted", out
    assert sorted(links_in(laptop, "NEEDS")) == sorted([("choice-laptop-copyalerts", MATCHING),
                                                 (TEXTS, "choice-laptop-backgroundsaver")])


def v2(needs, **kw):
    return build_statement(JONATHAN, "laptop", "version-laptop-v2", IDEA, "s", "r", "version-laptop-v1",
                           kw.get("stays", ("choice-laptop-backgroundsaver", MATCHING)),
                           kw.get("goes", ("choice-laptop-accountsignin",)),
                           kw.get("adds", [(TEXTS, "version-laptop-v2", "Keyboard row")]), needs=needs)


def test_every_check_on_needs(world):
    laptop = with_idea(world)
    cases = {
        "a part that is dropped": [(MATCHING, SIGNIN)],
        "a part that needs a dropped one": [(SIGNIN, MATCHING)],
        "a part that is not there": [(MATCHING, "choice-laptop-none")],
        "an id that is not a part": [(MATCHING, "version-laptop-v1")],
        "the new version": [(MATCHING, "version-laptop-v2")],
        "a part of another idea or none": [(MATCHING, "idea-laptop-i1")],
    }
    before = snap(laptop)
    for what, needs in cases.items():
        out = world.submit(laptop, v2(needs))
        assert out.outcome == "invalid", (what, out)
        assert same_snapshot(snap(laptop), before), what
    assert len(laptop.own_records()) == 1
    # a part that is nested under a dropped part is dropped with it
    out = world.submit(laptop, v2([("choice-laptop-copyalerts", MATCHING)],
                                  stays=(MATCHING,), goes=("choice-laptop-backgroundsaver",
                                                           "choice-laptop-accountsignin")))
    assert out.outcome == "invalid" and "not in this version" in out.reason, out


def test_a_pair_that_is_already_a_needs_link_is_accepted_and_adds_nothing(world):
    laptop = with_idea(world)
    assert laptop.submit(L, {"action": "add_link", "link": "NEEDS", "from_id": MATCHING,
                             "to_id": "choice-laptop-backgroundsaver"}).outcome == "accepted"
    out = world.submit(laptop, v2([(MATCHING, "choice-laptop-backgroundsaver"),
                                   ("choice-laptop-backgroundsaver", MATCHING)]))
    assert out.outcome == "accepted", out
    assert sorted(links_in(laptop, "NEEDS")) == sorted([("choice-laptop-backgroundsaver", MATCHING),
                                                 (MATCHING, "choice-laptop-backgroundsaver")])
    # a pair listed twice in one statement is still no statement
    with pytest.raises(ChangeError, match="twice"):
        v2([(MATCHING, "choice-laptop-backgroundsaver"), (MATCHING, "choice-laptop-backgroundsaver")])


def test_needs_on_the_other_copy_and_after_replay_and_rebuild(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")])
                        ).outcome == "accepted"
    assert world.submit(laptop, v2([(MATCHING, "choice-laptop-backgroundsaver")])).outcome == "accepted"
    sync(laptop, world.shared)
    assert [o.outcome for o in sync(cloud, world.shared)] == ["received", "received"]
    assert same_snapshot(snap(laptop), snap(cloud))
    before = snap(cloud)
    cloud.close()
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    assert same_snapshot(snap(world.open(world.cloud)), before)


def test_a_copy_whose_kinds_allow_no_needs_refuses_a_change_that_carries_one(tmp_path):
    kinds = load_kinds(TEAM_FILE)
    st = parse_statement(needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")]))
    changes.require_fields(st, kinds)
    from dataclasses import replace
    bare = replace(kinds, links={k: v for k, v in kinds.links.items() if k != "NEEDS"})
    with pytest.raises(ChangeError, match="no NEEDS from Choice to Choice"):
        changes.require_fields(st, bare)
    changes.require_fields(parse_statement(first()), bare)  # one with no needs is fine


# ---- two copies that each sign while apart end with the same graph ---------------------------

NOOR = "noor"


class Noor:
    """A second person, on the cloud copy, with her own software passkey and carrier key; her slip
    is installed on both copies. Make one before any gatekeeper is opened."""

    def __init__(self, world):
        self.passkey = passkeys.SoftwarePasskey()
        carrier, pub = keys.generate_keypair()
        data = (f'helper = "{NOOR}"\nversion = 1\nkey = "{b64(pub)}"\ncopy = "cloud"\n'
                f'passkey = "{passkeys.b64u_encode(self.passkey.public_key_spki_der)}"\n'
                f'credential = "{passkeys.b64u_encode(self.passkey.credential_id)}"\n'
                f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
        for root in (world.laptop, world.cloud):
            install_slip(Copy.open(root), data, keys.sign(world.owner, data))
        store_helper_key(Copy.open(world.cloud), NOOR, carrier)

    def sign(self, world, gk, text):
        return gk.submit_person_statement(NOOR, text, world.sign(text, self.passkey),
                                          world.credential(self.passkey))

    def change(self, world, gk, text):
        return world.submit(gk, text, person=NOOR, assertion=world.sign(text, self.passkey),
                            credential=world.credential(self.passkey))


def apart(world, setup):
    """Laptop (Jonathan) and cloud (Noor) share the idea, and `setup(laptop, cloud, noor)` adds
    whatever else both hold; returns the two open gatekeepers and Noor."""
    noor = Noor(world)
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    setup(laptop, cloud, noor)
    sync_both(world, laptop, cloud)
    return laptop, cloud, noor


def sync_both(world, laptop, cloud):
    for _ in range(2):
        for gk in (laptop, cloud):
            sync(gk, world.shared)


def assert_one_graph(laptop, cloud):
    assert same_snapshot(snap(laptop), snap(cloud))
    for gk in (laptop, cloud):
        assert kinds_in(gk, "Refusal") == []


def current(gk, idea=IDEA):
    """`demo.current_demo` for the idea, run on the gatekeeper's writer thread."""
    return gk._call(lambda: demo.current_demo(gk._store._conn, idea))


def nsteps(demo_id, step_id, replaces="", copy="cloud"):
    return steps_text(demo_id, [(step_id, [MATCHING], "Check the history")],
                      replaces=replaces, person=NOOR, copy=copy)


def test_two_copies_that_each_sign_a_new_step_list_while_apart_keep_one_graph(world):
    def setup(laptop, cloud, noor):
        assert sign(world, laptop, steps_text()).outcome == "accepted"
        sync_both(world, laptop, cloud)
        # while apart: both replace the same demo
        assert sign(world, laptop, steps_text(DEMO2, replaces=DEMO1)).outcome == "accepted"
        assert noor.sign(world, cloud, nsteps("demo-cloud-d2", "demostep-cloud-s2", DEMO1)
                         ).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert sorted(links_in(cloud, "REPLACES")) == [("demo-cloud-d2", DEMO1), (DEMO2, DEMO1)]
    assert current(cloud) == current(laptop)


def test_two_copies_that_each_sign_an_ideas_first_list_while_apart_keep_one_graph(world):
    def setup(laptop, cloud, noor):
        sync_both(world, laptop, cloud)
        assert sign(world, laptop, steps_text()).outcome == "accepted"
        assert noor.sign(world, cloud, nsteps("demo-cloud-d1", "demostep-cloud-s1")
                         ).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert kinds_in(cloud, "Demo") == ["demo-cloud-d1", DEMO1]


def test_a_run_signed_against_a_list_another_copy_replaced_keeps_one_graph(world):
    def setup(laptop, cloud, noor):
        assert sign(world, laptop, steps_text()).outcome == "accepted"
        sync_both(world, laptop, cloud)
        # while apart: Noor replaces the list without S1, and Jonathan runs S1
        assert noor.sign(world, cloud, nsteps("demo-cloud-d2", "demostep-cloud-s2", DEMO1)
                         ).outcome == "accepted"
        assert sign(world, laptop, run_text()).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert kinds_in(cloud, "Run") == [RUN1]


def test_two_copies_that_each_state_the_same_need_while_apart_keep_one_graph(world):
    pair = [(MATCHING, "choice-laptop-backgroundsaver")]

    def setup(laptop, cloud, noor):
        sync_both(world, laptop, cloud)
        assert world.submit(laptop, v2(pair)).outcome == "accepted"
        text = build_statement(NOOR, "cloud", "version-cloud-v2", IDEA, "s", "r",
                               "version-laptop-v1", ("choice-laptop-backgroundsaver", MATCHING),
                               ("choice-laptop-accountsignin",), [], needs=pair)
        assert noor.change(world, cloud, text).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert links_in(cloud, "NEEDS") == [(MATCHING, "choice-laptop-backgroundsaver")]


# ---- the current demo of an idea -----------------------------------------------------------------

def test_current_demo_is_the_one_no_demo_replaces_and_a_fork_goes_to_the_newest(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    assert current(cloud) is None
    assert sign(world, laptop, steps_text()).outcome == "accepted"
    assert cloud.receive(laptop.own_records()[1]).outcome == "received"
    assert current(cloud) == DEMO1
    # a chain: the one at its end is current
    chain = forge(world, 3, steps_text(DEMO2, replaces=DEMO1), at="2026-11-28T10:00:00Z")
    assert cloud.receive(chain).outcome == "received"
    assert current(cloud) == DEMO2
    # a fork of DEMO1: two demos nothing replaces; the newest `at` wins
    older = forge(world, 4, steps_text("demo-laptop-d5", replaces=DEMO1),
                  at="2026-11-28T09:00:00Z")
    assert cloud.receive(older).outcome == "received"
    assert current(cloud) == DEMO2  # at 10:00 beats 09:00
    newer = forge(world, 5, steps_text("demo-laptop-d6", replaces=DEMO1),
                  at="2026-11-28T11:00:00Z")
    assert cloud.receive(newer).outcome == "received"
    assert current(cloud) == "demo-laptop-d6"
    # a tie in `at` goes to the larger id
    tie = forge(world, 6, steps_text("demo-laptop-d7", replaces=DEMO1), at="2026-11-28T11:00:00Z")
    assert cloud.receive(tie).outcome == "received"
    assert current(cloud) == "demo-laptop-d7"
    assert current(cloud, "idea-laptop-none") is None


# ---- up -------------------------------------------------------------------------------------

def test_the_up_operations_sign_and_check_demo_statements(world, ups):
    laptop = ups(world.laptop, world.shared, L, every="30").ready()
    cloud = ups(world.cloud, world.shared, C, every="0.3").ready()
    text = first()
    assert laptop.call({"op": "change", "person": JONATHAN, "statement": text,
                        "assertion": world.sign(text), "credential": world.credential()}
                       )["outcome"]["outcome"] == "accepted"
    steps = steps_text()
    checked = laptop.call({"op": "check_statement", "statement": steps})
    assert checked == {"ok": True, "checked": {"what": "demo steps", "item": DEMO1}}
    bad = laptop.call({"op": "check_statement", "statement": run_text()})
    assert bad["ok"] is False and "no demo step" in bad["error"]
    assert laptop.call({"op": "check_statement"})["ok"] is False
    answer = laptop.call({"op": "person_statement", "person": JONATHAN, "statement": steps,
                          "assertion": world.sign(steps), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    # the laptop's timer is 30 s, so only "sync straight after" explains the cloud copy hearing it
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 2,
             "the cloud copy to hear the demo steps", timeout=25)
    run = run_text()
    answer = laptop.call({"op": "person_statement", "person": JONATHAN, "statement": run,
                          "assertion": world.sign(run), "credential": world.credential()})
    assert answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 3,
             "the cloud copy to hear the run", timeout=25)
    assert laptop.call({"op": "person_statement", "person": 1})["ok"] is False
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0
    assert items_of(world.cloud, "Run") == [RUN1]


def test_a_helper_request_cannot_carry_a_demo_statement_through_up(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    text = steps_text()
    action = {"action": "person_statement", "statement": text, "assertion": world.sign(text),
              "credential": world.credential()}
    out = up.submit(action)["outcome"]
    assert out["outcome"] == "refused" and out["helper"] == L
    assert out["headline"] == "a person's statement does not go this way"
    other = up.call({"op": "person_statement", "person": L, "statement": text,
                     "assertion": world.sign(text), "credential": world.credential()})
    assert other["outcome"]["outcome"] == "refused"
    cross = up.call({"op": "change", "person": JONATHAN, "statement": text,
                     "assertion": world.sign(text), "credential": world.credential()})
    assert cross["outcome"]["outcome"] == "invalid"
    up.stop()
    assert log_entries(world.laptop) == []
    assert len((world.laptop / "refusals.jsonl").read_text().splitlines()) == 3


# ---- what the other records' readers make of a demo record -------------------------------------

def test_a_demo_record_is_described_in_plain_words():
    from gatekeeper import session
    rec = forge_plain(steps_text())
    assert session.describe(rec) == "Jonathan confirms the demo steps (2 steps)"
    assert session.describe(forge_plain(run_text())) == "Jonathan ran a demo step: it worked"
    assert session.describe(forge_plain("junk")) == "a person's statement"


def forge_plain(text):
    return {"action": {"action": "person_statement", "statement": text,
                       "assertion": dict(ASSERTION), "credential": "c"}}


def test_a_refusal_of_a_demo_statement_points_at_the_item_it_meant(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    assert sign(world, laptop, steps_text()).outcome == "accepted"
    new = steps_text(DEMO2, replaces=DEMO1, steps=[(S3, [MATCHING], "only this one")])
    assert sign(world, laptop, new).outcome == "accepted"
    for rec in laptop.own_records()[1:]:
        assert cloud.receive(rec).outcome == "received"
    # a run whose id is taken: refused, and the refusal touches the step it named
    run = cloud.receive(forge(world, 4, run_text("demo-laptop-d1", S1)))
    assert run.outcome == "refused"
    refusal = run.refusal_id
    assert items(cloud, refusal)["fields"]["target_id"] == S1
    assert (refusal, "TOUCHED", S1) in [tuple(x[:3]) for x in snap(cloud)["links"]]
    # steps that do not fit: the refusal touches the demo it meant to replace
    again = cloud.receive(forge(world, 5, steps_text("demo-laptop-d9", [(S3, ["choice-laptop-none"],
                                                                          "w")], replaces=DEMO1)))
    assert again.outcome == "refused"
    assert items(cloud, again.refusal_id)["fields"]["target_id"] == DEMO1


# ---- a run that arrives before its step waits, then is taken in ------------------------------

def test_a_run_that_arrives_before_its_step_waits_and_is_taken_in_when_the_step_arrives(tmp_path):
    w = World(tmp_path)
    noor = Noor(w)
    third = init_copy(tmp_path / "third", "third", tmp_path / "owner.pub", TEAM_FILE)
    for p in sorted((w.cloud / "slips").glob("*.toml")):
        data = p.read_bytes()
        install_slip(Copy.open(third), data, keys.sign(w.owner, data))
    try:
        laptop, cloud, other = w.open(w.laptop), w.open(w.cloud), w.open(third)
        assert w.submit(laptop, first()).outcome == "accepted"
        assert sign(w, laptop, steps_text()).outcome == "accepted"
        idea_rec, steps_rec = laptop.own_records()
        assert [cloud.receive(r).outcome for r in (idea_rec, steps_rec)] == ["received"] * 2
        # Noor signs a run of the step on the cloud copy, which has read both laptop records
        assert noor.sign(w, cloud, run_text(run="run-cloud-r1", step=S1, person=NOOR,
                                            copy="cloud")).outcome == "accepted"
        run_rec = cloud.own_records()[0]
        assert run_rec["seen"] == {"laptop": 2}
        assert other.receive(idea_rec).outcome == "received"
        before = other.positions()
        # the run reaches the third copy first: it waits, nothing is logged, nothing refused
        entries = len(log_entries(third))
        assert other.receive(run_rec).outcome == "waiting"
        assert other.positions() == before and len(log_entries(third)) == entries
        assert kinds_in(other, "Run") == [] and kinds_in(other, "Refusal") == []
        # the step arrives, and the run is taken in when it is offered again
        assert other.receive(steps_rec).outcome == "received"
        assert other.receive(run_rec).outcome == "received"
        assert kinds_in(other, "Run") == ["run-cloud-r1"] and kinds_in(other, "Refusal") == []
        assert other.positions() == {"laptop": 2, "cloud": 1}
    finally:
        w.close_all()


# ---- a person's needs and a helper's link of the same pair, made while apart -----------------

def test_known_limit_a_persons_needs_and_a_helpers_link_of_the_same_pair_leave_different_graphs(
        world):
    """docs/limits.md: the copy that took the person's change first refuses the helper's link as
    already there, so only that copy holds a Refusal. The same split exists when two helpers add
    one link while apart. This records what happens, so a later change to it is noticed."""
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert world.submit(laptop, v2([(MATCHING, CAL)])).outcome == "accepted"
    assert cloud.submit(C, {"action": "add_link", "link": "NEEDS", "from_id": MATCHING,
                            "to_id": CAL}).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert not same_snapshot(snap(laptop), snap(cloud))
    assert len(kinds_in(laptop, "Refusal")) == 1 and kinds_in(cloud, "Refusal") == []
    assert links_in(laptop, "NEEDS") == links_in(cloud, "NEEDS") == [(MATCHING, CAL)]


def test_known_limit_two_helpers_adding_the_same_link_while_apart_each_copy_holds_a_refusal(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    sync_both(world, laptop, cloud)
    for gk, helper in ((laptop, L), (cloud, C)):
        assert gk.submit(helper, {"action": "add_link", "link": "NEEDS", "from_id": MATCHING,
                                  "to_id": CAL}).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert not same_snapshot(snap(laptop), snap(cloud))
    assert len(kinds_in(laptop, "Refusal")) == 1 and len(kinds_in(cloud, "Refusal")) == 1


# ---- the kinds check for needs holds at signing, arrival and replay --------------------------

def test_a_copy_whose_kinds_allow_needs_only_between_other_kinds_refuses_at_signing(tmp_path):
    text = TEAM_FILE.read_text()
    old = 'NEEDS     = [["Choice", "Choice"]]'
    assert old in text
    kinds_path = tmp_path / "needs-other-pair.toml"
    kinds_path.write_text(text.replace(old, 'NEEDS     = [["Work", "Choice"]]'))
    root, pk = old_world(tmp_path, kinds_path)
    st = needs_first([("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")])
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        out = gk.submit_change(JONATHAN, st, pk.assertion(st.encode(), ORIGIN),
                               passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "invalid" and "no NEEDS from Choice to Choice" in out.reason, out
        assert links_in(gk, "NEEDS") == [] and kinds_in(gk, "Version") == []
    # the check is in the statements themselves, so arrival and replay refuse it too
    from gatekeeper import cypher
    with pytest.raises(InvalidAction, match="no NEEDS from Choice to Choice"):
        cypher.statements_for_change(parse_statement(st), JONATHAN, "person-jonathan",
                                     "2026-11-28T10:00:00Z", load_kinds(kinds_path))
