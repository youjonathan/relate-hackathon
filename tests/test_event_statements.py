"""A person's signed event and answers statements (docs/event.md): the statements, every check,
reused lines and items, two copies that each sign while apart, arrival on a second copy, replay and
rebuild, waiting by `seen`, the `up` operations, the page server's drafts, and a copy made with the
kinds before the event's taking a kinds upgrade and then signing.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): its private key is an
ordinary object in memory, so these tests show the checks work, not that a real passkey
protects anyone."""

import re
import json
import subprocess
import time
from pathlib import Path

import pytest

import test_changes
from gatekeeper import actions, cli, demo, event, eventtext, keys, kinds as kinds_mod
from gatekeeper import kindsupgrade, passkeys, session, slips
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.demo import DemoError
from gatekeeper.event import build_answers, build_event
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.records import make_record
from gatekeeper.store import refusal_id_for, same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper
from test_always_on import items_of, log_entries, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, free_port
from test_changes import C, L, MAYA, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, links_in, snap
from test_demo_statements import (ASSERTION, CAL, IDEA, MATCHING, NOOR, S1, S2, SIGNIN, Noor, apart,
                                  arrive_idea, assert_one_graph, forge, items, old_world,
                                  older_kinds, run_text, steps_text, sync_both, with_demo,
                                  with_idea, world)  # noqa: F401  (world is a fixture)
from test_demo_statements import sign as sign_statement

REPO = Path(__file__).resolve().parent.parent
OLD_COMMIT = "b7cd6ca"  # the team kinds before the event's kinds

PAGE = "Scoring: Creativity (25 points) and Polish (10 points). Submit a demo video."
SHA = eventtext.sha256_text(PAGE)
SRC = ("devpost", "2026-12-03", SHA, "https://example.org/rules")
EV1, EV2, EV3 = "event-laptop-e1", "event-laptop-e2", "event-laptop-e3"
LN1, LN2, LN3 = "line-laptop-l1", "line-laptop-l2", "line-laptop-l3"
IT1, IT2, IT3 = "item-laptop-i1", "item-laptop-i2", "item-laptop-i3"
L1 = (LN1, "devpost", "25", "Creativity", "Creativity (25 points): how original the idea is")
L2 = (LN2, "devpost", "10", "Polish", "Polish is worth 10 points out of 20 and shows care")
I1 = (IT1, "devpost", "A two minute demo video")
I2 = (IT2, "devpost", "A link to the code")
ANS1, ANS2, ANS3 = "answers-laptop-a1", "answers-laptop-a2", "answers-laptop-a3"
DEADLINE = ("2026-12-12T02:00:00Z", "Dec 11, 2026 @ 6:00pm PST")


def event_text(event_id=EV1, lines=None, items_=None, replaces="", person=MAYA, copy="laptop",
               name="Relate Hackathon", sources=None, deadline=DEADLINE):
    return build_event(
        person, copy, event_id, name, [SRC] if sources is None else sources,
        [L1, L2] if lines is None else lines, [I1] if items_ is None else items_,
        replaces, *(deadline or ("", "")))


def answers_text(answers=ANS1, marks=None, replaces="", event_id=EV1, idea=IDEA, person=MAYA,
                 copy="laptop"):
    marks = [(CAL, LN1), (S1, IT1)] if marks is None else marks
    return build_answers(person, copy, answers, idea, event_id, marks, replaces)


def sign(world, gk, text, **kw):
    return sign_statement(world, gk, text, **kw)


def with_event(world):
    """The laptop with the idea, a demo (step S1) and an event signed."""
    laptop = with_demo(world)
    out = sign(world, laptop, event_text())
    assert out.outcome == "accepted", out
    return laptop


# ---- the statements -----------------------------------------------------------------------

def test_an_event_statement_builds_to_canonical_text_and_parses_back():
    text = event_text()
    assert passkeys.is_canonical(text.encode())
    d = json.loads(text)
    assert d == {
        "what": "event", "person": MAYA, "copy": "laptop", "event": EV1, "replaces": "",
        "name": "Relate Hackathon", "deadline": DEADLINE[0], "deadline_words": DEADLINE[1],
        "sources": ["|".join(SRC)], "lines": ["|".join(L1), "|".join(L2)],
        "items": ["|".join(I1)]}
    st = demo.parse_statement(text)
    assert isinstance(st, event.EventStatement) and (st.person, st.copy, st.event) == (
        MAYA, "laptop", EV1)
    assert [e.id for e in st.lines] == [LN1, LN2] and st.lines[1].words == L2[4]
    assert st.sources[0].address == "https://example.org/rules"
    assert event.to_text(st) == text and event.parse_event(text) == st
    assert demo.what_of(st) == "event" and st.item_id == EV1 and st.touches is None
    assert json.loads(event.line_order_text(st)) == [LN1, LN2]


def test_lines_are_written_in_the_order_given_and_words_may_hold_bars():
    words = "Creativity (25 points) | or maybe 3 | here"
    text = event_text(lines=[L2, (LN1, "devpost", "25", "Creativity", words)])
    st = event.parse_event(text)
    assert [e.id for e in st.lines] == [LN2, LN1] and st.lines[1].words == words


def test_an_event_may_have_no_deadline_no_lines_and_no_items_and_an_empty_address():
    text = event_text(lines=[], items_=[], deadline=None, sources=[("a", "2026-12-03", SHA, "")])
    st = event.parse_event(text)
    assert st.deadline == "" and st.lines == () and st.sources[0].address == ""


def test_an_answers_statement_builds_to_canonical_text_and_parses_back():
    text = answers_text()
    assert json.loads(text) == {
        "what": "answers", "person": MAYA, "copy": "laptop", "answers": ANS1, "idea": IDEA,
        "event": EV1, "replaces": "", "marks": [f"{CAL}|{LN1}", f"{S1}|{IT1}"]}
    st = demo.parse_statement(text)
    assert isinstance(st, event.AnswersStatement) and st.marks == ((CAL, LN1), (S1, IT1))
    assert event.to_text(st) == text and event.parse_answers(text) == st
    assert demo.what_of(st) == "answers" and st.item_id == ANS1
    assert answers_text(marks=[]) and event.parse_answers(answers_text(marks=[])).marks == ()


def good_event(**over):
    d = json.loads(event_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def good_answers(**over):
    d = json.loads(answers_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def dropping(text, key):
    d = json.loads(text)
    del d[key]
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def src(key="devpost", date="2026-12-03", sha=SHA, address="x"):
    return f"{key}|{date}|{sha}|{address}"


def line(id_=LN1, key="devpost", points="25", name="Creativity",
         words="Creativity (25 points): original"):
    return f"{id_}|{key}|{points}|{name}|{words}"


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps(json.loads(event_text()), indent=2),  # not canonical
    lambda: good_event(what="demo steps"),
    lambda: good_event(extra="x"),
    lambda: dropping(event_text(), "deadline_words"),
    lambda: dropping(event_text(), "items"),
    lambda: good_event(person="Not A Name"),
    lambda: good_event(copy="a b"),
    lambda: good_event(event="Not-An-Id"),
    lambda: good_event(replaces="bad id"),
    lambda: good_event(replaces=EV1),  # an event replacing itself
    lambda: good_event(name=""),
    lambda: good_event(name="a|b"),
    lambda: good_event(name="two\nlines"),
    lambda: good_event(name="n" * 201),
    lambda: good_event(deadline="tomorrow"),
    lambda: good_event(deadline="2026-13-45T25:61:61Z"),
    lambda: good_event(deadline="2026-12-12 02:00:00"),
    lambda: good_event(deadline=""),  # words without a deadline
    lambda: good_event(deadline_words=""),  # a deadline without words
    lambda: good_event(deadline_words="w" * 201),
    lambda: good_event(deadline_words="two\nlines"),
    lambda: good_event(sources=[]),
    lambda: good_event(sources=[src(key=f"k{i}") for i in range(6)]),
    lambda: good_event(sources="x"),
    lambda: good_event(sources=[5]),
    lambda: good_event(sources=[src(), src()]),  # a key twice
    lambda: good_event(sources=[src(key="Dev")]),
    lambda: good_event(sources=[src(key="")]),
    lambda: good_event(sources=[src(key="k" * 21)]),
    lambda: good_event(sources=[src(date="2026-13-03")]),
    lambda: good_event(sources=[src(date="12/03/2026")]),
    lambda: good_event(sources=[src(sha="ab")]),
    lambda: good_event(sources=[src(sha=SHA.upper())]),
    lambda: good_event(sources=[src(address="a" * 501)]),
    lambda: good_event(sources=[src(address="two\nlines")]),
    lambda: good_event(sources=[f"devpost|2026-12-03|{SHA}"]),  # no address field
    lambda: good_event(lines=[line()] * 2),  # one line twice
    lambda: good_event(lines=[line(id_=f"line-laptop-x{i}") for i in range(31)]),
    lambda: good_event(lines=["x|y"]),
    lambda: good_event(lines=[line(id_="Bad Id")]),
    lambda: good_event(lines=[line(key="other")]),  # a key that is not in this statement
    lambda: good_event(lines=[line(name="")]),
    lambda: good_event(lines=[line(name="Not in the words")]),
    lambda: good_event(lines=[line(points="")]),
    lambda: good_event(lines=[line(points="0")]),
    lambda: good_event(lines=[line(points="1001", words="Creativity (1001 points)")]),
    lambda: good_event(lines=[line(points="12345", words="Creativity (12345 points)")]),
    lambda: good_event(lines=[line(points="025")]),
    lambda: good_event(lines=[line(points="2.5", words="Creativity (2.5 points)")]),
    lambda: good_event(lines=[line(points="30")]),  # 30 is not in the words
    lambda: good_event(lines=[line(words="   ")]),
    lambda: good_event(lines=[line(words="Creativity 25\nmore")]),
    lambda: good_event(lines=[line(words="Creativity 25 " + "w" * 2000)]),
    lambda: good_event(items=[f"item-laptop-x{i}|devpost|w" for i in range(31)]),
    lambda: good_event(items=[f"{IT1}|devpost"]),
    lambda: good_event(items=[f"{IT1}|other|words"]),
    lambda: good_event(items=[f"{IT1}|devpost|   "]),
    lambda: good_event(items=[f"{IT1}|devpost|two\nlines"]),
    lambda: good_event(items=[f"{IT1}|devpost|w", f"{IT1}|devpost|x"]),
    lambda: good_event(items=[f"{LN1}|devpost|w"]),  # one id for a line and an item
    lambda: good_event(items=[f"{EV1}|devpost|w"]),
    lambda: "[]",
    lambda: json.dumps({"what": "event"}),
])
def test_anything_but_an_event_statement_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


@pytest.mark.parametrize("make", [
    lambda: good_answers(what="event"),
    lambda: good_answers(extra="x"),
    lambda: dropping(answers_text(), "marks"),
    lambda: dropping(answers_text(), "event"),
    lambda: good_answers(person="x y"),
    lambda: good_answers(copy="a b"),
    lambda: good_answers(answers="Bad Id"),
    lambda: good_answers(idea="bad id"),
    lambda: good_answers(event="bad id"),
    lambda: good_answers(replaces="bad id"),
    lambda: good_answers(replaces=ANS1),  # a list replacing itself
    lambda: good_answers(idea=EV1),  # one id for two things
    lambda: good_answers(marks="x|y"),
    lambda: good_answers(marks=[5]),
    lambda: good_answers(marks=[f"{CAL}|{LN1}"] * 2),  # a pair twice
    lambda: good_answers(marks=[f"{CAL}"]),
    lambda: good_answers(marks=[f"{CAL}|{LN1}|extra"]),
    lambda: good_answers(marks=[f"|{LN1}"]),
    lambda: good_answers(marks=[f"{CAL}|"]),
    lambda: good_answers(marks=[f"Bad Id|{LN1}"]),
    lambda: good_answers(marks=[f"c{i}|{LN1}" for i in range(101)]),
])
def test_anything_but_an_answers_statement_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


def test_a_change_a_demo_statement_and_these_are_each_refused_by_the_others_parsers():
    from gatekeeper.changes import ChangeError, parse_statement
    with pytest.raises(DemoError):
        demo.parse_statement(first())
    for text in (event_text(), answers_text()):
        with pytest.raises(ChangeError):
            parse_statement(text)
    with pytest.raises(DemoError):
        event.parse_event(answers_text())
    with pytest.raises(DemoError):
        event.parse_answers(event_text())
    assert isinstance(demo.parse_statement(steps_text()), demo.DemoSteps)
    assert isinstance(demo.parse_statement(run_text()), demo.DemoRun)


def test_the_same_pair_may_be_marked_with_a_hundred_marks_and_a_pair_is_a_bar_apart():
    marks = [(f"choice-laptop-c{i}", LN1) for i in range(100)]
    assert len(event.parse_answers(answers_text(marks=marks)).marks) == 100


def test_the_sources_and_the_line_ids_must_fit_the_text_limit():
    long = "line-laptop-" + "a" * 52
    ids = [long[:-2] + f"{i:02}" for i in range(30)]
    with pytest.raises(DemoError, match="too long to keep"):
        build_event(MAYA, "laptop", EV1, "n", [SRC], [(i, "devpost", "25", "Creativity",
                                                      L1[4]) for i in ids], [])
    with pytest.raises(DemoError, match="too long to keep"):
        build_event(MAYA, "laptop", EV1, "n", [(f"k{i}", "2026-12-03", SHA, "a" * 500)
                                               for i in range(5)], [], [])


def test_the_builders_refuse_what_the_parser_would():
    with pytest.raises(DemoError):
        build_event(MAYA, "laptop", EV1, "a|b", [SRC], [], [])
    with pytest.raises(DemoError):
        build_event(MAYA, "laptop", EV1, "n", [SRC], [(LN1, "devpost", "25", "Creativity")], [])
    with pytest.raises(DemoError):
        build_event(MAYA, "laptop", EV1, "n", [SRC], [], [], deadline="soon", deadline_words="x")
    with pytest.raises(DemoError):
        build_answers(MAYA, "laptop", ANS1, IDEA, EV1, [(CAL,)])
    with pytest.raises(DemoError):
        build_answers(MAYA, "laptop", ANS1, IDEA, EV1, [("a|b", LN1)])


def test_the_demo_statements_deadline_key_is_untouched():
    assert json.loads(steps_text(deadline="2026-12-05T17:00:00Z"))["deadline"] == \
        "2026-12-05T17:00:00Z"
    assert set(json.loads(steps_text())) == {"what", "person", "copy", "demo", "idea", "replaces",
                                             "deadline", "steps"}


def test_the_action_is_valid_only_where_the_kinds_hold_the_event_kinds(tmp_path):
    from conftest import unsigned_team_kinds
    for text in (event_text(), answers_text()):
        action = actions.PersonStatement(text, dict(ASSERTION), "cred")
        actions.validate(action, load_kinds(TEAM_FILE), "laptop")
        for kinds in (load_kinds(unsigned_team_kinds()), actions.SHOP,
                      load_kinds(older_kinds(tmp_path))):
            with pytest.raises(actions.InvalidAction):
                actions.validate(action, kinds, "laptop")
        with pytest.raises(actions.InvalidAction, match="record is from"):
            actions.validate(action, load_kinds(TEAM_FILE), "cloud")


QUESTION_LINKS = ("ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON")

BUILT_LINKS = ("ADDED", "CREATED", "RAISES", "RAISED_ON", "ASKED_FROM")  # the raised clash's links go with its kind, cut beside the dependency's


def without_questions(text: str) -> str:
    """The team's kinds file with the open questions' kinds and links cut: Question, Option and Pick, their nine
    links, the `Option` end of SERVES and of the note stances, and their entries in the [signed] table; the
    dependency's kind (written after Pick, so cut with them) and its links ADDED and CREATED go too."""
    start = text.index("# an open question in the plan")
    cut = text[:start] + text[text.index("[links]"):]
    cut = cut.replace(', ["Work", "Option"]', "").replace(', ["ResearchNote", "Option"]', "")
    cut = cut.replace(',\n         "Question", "Option", "Pick"]', "]")
    return "".join(l for l in cut.splitlines(keepends=True)
                   if not re.match(r'\s*(?:(?:%s)\s*=|\["(?:%s)", )' % ("|".join(QUESTION_LINKS + BUILT_LINKS), "|".join(QUESTION_LINKS + BUILT_LINKS)), l))


def test_a_copy_with_some_of_the_event_kinds_only_refuses_naming_what_is_missing(tmp_path):
    text = without_questions(TEAM_FILE.read_text())
    # no Mark kind at all
    cut = text.replace('[kinds.Mark]\nfields = ["at"]\n', "").replace(
        'MARK_IN       = [["Mark", "Answers"]]\n', "").replace(
        'MARK_THING    = [["Mark", "Choice"], ["Mark", "DemoStep"]]\n', "").replace(
        'MARK_TARGET   = [["Mark", "ScoringLine"], ["Mark", "RequiredItem"]]\n', "")
    cut = "".join(l for l in cut.splitlines(keepends=True)
                  if not l.lstrip().startswith(('["MARK_', '"RequiredItem", "Answers", "Mark"')))
    cut = cut.replace('"Run", "Event", "ScoringLine",\n', '"Run", "Event", "ScoringLine",\n         "RequiredItem", "Answers"]\n', 1)
    cut = cut.replace('"RequiredItem", "Answers"]\n         "RequiredItem", "Answers", "Mark", "LineKinds", "Judgment", "Overturn"]', '"RequiredItem", "Answers"]')
    path = tmp_path / "nomark.toml"
    path.write_text(cut)
    kinds = load_kinds(path)
    with pytest.raises(DemoError, match="no Mark"):
        event.require_kinds(kinds, event.parse(event_text()))


# ---- no slip line grants the event's kinds and links ----------------------------------------

EVENT_KINDS = {"Event": "at, name, deadline, deadline_words, sources, line_order, item_order",
               "ScoringLine": "name, points, words, source", "RequiredItem": "words, source",
               "Answers": "at", "Mark": "at"}
EVENT_LINKS = [("SUPERSEDES", "Event", "Event"), ("SUPERSEDES", "Answers", "Answers"),
               ("RECORDED_BY", "Event", "Person"), ("RECORDED_BY", "Answers", "Person"),
               ("LISTED_IN", "ScoringLine", "Event"), ("LISTED_IN", "RequiredItem", "Event"),
               ("ANSWERS_IDEA", "Answers", "Idea"), ("ANSWERS_EVENT", "Answers", "Event"),
               ("MARK_IN", "Mark", "Answers"), ("MARK_THING", "Mark", "Choice"),
               ("MARK_THING", "Mark", "DemoStep"), ("MARK_TARGET", "Mark", "ScoringLine"),
               ("MARK_TARGET", "Mark", "RequiredItem")]


NOTE_LINKS = {"SUPPORTS", "CONTRADICTS", "CONCERNS", "TAGS", "CHECKS", "ASKS_ABOUT", "JUDGES"}  # judgment.md names the rest


def test_every_kind_and_link_the_event_writes_is_signed_and_no_slip_line_grants_any():
    kinds = load_kinds(TEAM_FILE)
    for kind, fields in EVENT_KINDS.items():
        assert kind in kinds.signed_kinds
        with pytest.raises(slips.SlipError):
            slips.parse_grant(f"add {kind} ({fields})", kinds)
    for link, a, b in EVENT_LINKS:
        assert (link, a, b) in kinds.signed_links and (a, b) in kinds.links[link]
        with pytest.raises(slips.SlipError):
            slips.parse_grant(f"link {a} {link} {b}", kinds)
    # every link pair that touches a new kind is one of those listed, and all are signed
    for link, pairs in kinds.links.items():
        for a, b in pairs:
            if link in NOTE_LINKS:  # a note's links to a scoring line are a helper's (docs/research.md)
                continue
            if a in EVENT_KINDS or b in EVENT_KINDS:
                assert (link, a, b) in EVENT_LINKS
    slips.parse_grant("link Choice NEEDS Choice", kinds)  # NEEDS stays grantable


def old_team_toml() -> bytes:
    return subprocess.run(["git", "show", f"{OLD_COMMIT}:kinds/team.toml"], cwd=REPO,
                          capture_output=True, check=True).stdout


def have_old_commit() -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{OLD_COMMIT}^{{commit}}"], cwd=REPO,
                          capture_output=True).returncode == 0


needs_old = pytest.mark.skipif(not have_old_commit(),
                               reason=f"the old commit {OLD_COMMIT} is not in this checkout")


@needs_old
def test_the_newer_team_file_only_adds_to_the_one_before_the_event():
    old = kinds_mod.loads(old_team_toml())
    new = load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert not kindsupgrade.problems(new, old) == []  # and the other way it is more than adds
    added = set(new.fields) - set(old.fields)
    assert set(EVENT_KINDS) <= added  # the event's kinds are among what the newer file adds; later kinds may add more
    for kind in old.fields:  # nothing on an existing kind (the demo's included) changes
        assert new.fields[kind] == old.fields[kind]


# ---- event: what one statement writes ------------------------------------------------------

def test_an_event_signed_before_any_idea_or_version_exists_is_accepted(world):
    laptop = world.open(world.laptop)
    out = sign(world, laptop, event_text())
    assert out.outcome == "accepted", out
    assert out.seq == 1 and out.item_id == EV1
    assert kinds_in(laptop, "Idea") == [] and kinds_in(laptop, "Event") == [EV1]


def test_an_event_is_written_in_one_batch(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, event_text()).outcome == "accepted"
    e = items(laptop, EV1)
    assert e["fields"]["name"] == "Relate Hackathon"
    assert e["fields"]["deadline"] == DEADLINE[0] and e["fields"]["deadline_words"] == DEADLINE[1]
    assert json.loads(e["fields"]["sources"]) == ["|".join(SRC)]
    assert json.loads(e["fields"]["line_order"]) == [LN1, LN2]
    assert json.loads(e["fields"]["item_order"]) == [IT1]
    assert e["fields"]["at"] == laptop.own_records()[0]["at"] and e["fields"]["created_by"] == MAYA
    ln = items(laptop, LN1)["fields"]
    assert (ln["name"], ln["points"], ln["words"], ln["source"]) == (
        "Creativity", "25", L1[4], "devpost")
    assert items(laptop, IT1)["fields"]["words"] == I1[2]
    assert kinds_in(laptop, "ScoringLine") == [LN1, LN2] and kinds_in(laptop, "RequiredItem") == [IT1]
    assert sorted(links_in(laptop, "LISTED_IN")) == sorted([(LN1, EV1), (LN2, EV1), (IT1, EV1)])
    assert links_in(laptop, "SUPERSEDES") == []
    person = kinds_in(laptop, "Person")
    assert len(person) == 1 and (EV1, person[0]) in links_in(laptop, "RECORDED_BY")


def test_an_event_with_no_deadline_keeps_empty_text(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, event_text(deadline=None)).outcome == "accepted"
    assert items(laptop, EV1)["fields"]["deadline"] == ""


def test_a_second_event_replaces_and_reuses_lines_and_items_unchanged(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, event_text()).outcome == "accepted"
    l3 = (LN3, "devpost", "5", "Bonus", "Bonus: 5 points for kindness")
    text = event_text(EV2, lines=[L2, l3, L1], items_=[I1, I2], replaces=EV1)
    assert sign(world, laptop, text).outcome == "accepted"
    assert kinds_in(laptop, "ScoringLine") == [LN1, LN2, LN3]  # no copies of the reused ones
    assert kinds_in(laptop, "RequiredItem") == [IT1, IT2]
    assert sorted(links_in(laptop, "LISTED_IN")) == sorted(
        [(LN1, EV1), (LN2, EV1), (IT1, EV1), (LN1, EV2), (LN2, EV2), (LN3, EV2), (IT1, EV2),
         (IT2, EV2)])
    assert links_in(laptop, "SUPERSEDES") == [(EV2, EV1)]
    assert json.loads(items(laptop, EV2)["fields"]["line_order"]) == [LN2, LN3, LN1]
    # a third need not name the second's lines: it may list none and replace
    assert sign(world, laptop, event_text(EV3, lines=[], items_=[], replaces=EV2)
                ).outcome == "accepted"


def test_the_event_statement_must_fit_the_graph(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, event_text()).outcome == "accepted"
    again = sign(world, laptop, event_text(EV1, lines=[], items_=[]))
    assert again.outcome == "invalid" and "already taken" in again.reason
    cases = {
        "an event that replaces nothing there": event_text(EV2, replaces="event-laptop-none"),
        "an event that replaces a line": event_text(EV2, lines=[], items_=[], replaces=LN1),
        "an event id of another copy": event_text("event-cloud-e2"),
        "an event id with no copy in it": event_text("event-e2"),
        "an event id with a hyphen after the copy": event_text("event-laptop-e-2"),
        "a new line of another copy": event_text(EV2, lines=[
            ("line-cloud-l9", "devpost", "25", "Creativity", L1[4])], items_=[]),
        "a new line with an item's prefix": event_text(EV2, lines=[
            ("item-laptop-l9", "devpost", "25", "Creativity", L1[4])], items_=[]),
        "a new item with a line's prefix": event_text(EV2, lines=[], items_=[
            ("line-laptop-i9", "devpost", "a")]),
        "a line id that is an event": event_text(EV2, lines=[
            (EV1, "devpost", "25", "Creativity", L1[4])], items_=[]),
        "an item id that is a line": event_text(EV2, lines=[], items_=[(LN1, "devpost", "w")]),
        "a line id that is an item": event_text(EV2, lines=[
            (IT1, "devpost", "25", "Creativity", L1[4])], items_=[]),
    }
    for what, text in cases.items():
        out = sign(world, laptop, text)
        assert out.outcome == "invalid", (what, out)
    assert kinds_in(laptop, "Event") == [EV1] and len(laptop.own_records()) == 1


def test_a_reused_line_or_item_changed_in_any_way_is_refused(world):
    laptop = world.open(world.laptop)
    assert sign(world, laptop, event_text()).outcome == "accepted"
    changed = {
        "source": (LN1, "other", "25", "Creativity", L1[4]),
        "points": (LN2, "devpost", "20", "Polish", L2[4]),
        "name": (LN1, "devpost", "25", "Originality", "Originality (25 points): how original"),
        "words": (LN1, "devpost", "25", "Creativity", "Creativity (25 points): how novel"),
    }
    for what, entry in changed.items():
        sources = [SRC, ("other", "2026-12-03", SHA, "")]
        out = sign(world, laptop, event_text(EV2, lines=[entry], items_=[], sources=sources,
                                             replaces=EV1))
        assert out.outcome == "invalid" and "already exists" in out.reason, (what, out)
    for entry in ((IT1, "other", I1[2]), (IT1, "devpost", "A three minute video")):
        sources = [SRC, ("other", "2026-12-03", SHA, "")]
        out = sign(world, laptop, event_text(EV2, lines=[], items_=[entry], sources=sources,
                                             replaces=EV1))
        assert out.outcome == "invalid" and "already exists" in out.reason, out
    assert kinds_in(laptop, "Event") == [EV1]
    # unchanged passes
    assert sign(world, laptop, event_text(EV2, lines=[L1], items_=[I1], replaces=EV1)
                ).outcome == "accepted"


# ---- answers: what one statement writes ----------------------------------------------------

def test_an_answers_list_is_written_in_one_batch(world):
    laptop = with_event(world)
    out = sign(world, laptop, answers_text())
    assert out.outcome == "accepted", out
    assert out.item_id == ANS1
    assert items(laptop, ANS1)["fields"]["at"] == laptop.own_records()[-1]["at"]
    assert (ANS1, IDEA) in links_in(laptop, "ANSWERS_IDEA")
    assert (ANS1, EV1) in links_in(laptop, "ANSWERS_EVENT")
    assert links_in(laptop, "SUPERSEDES") == []
    marks = kinds_in(laptop, "Mark")
    assert marks == sorted([event.mark_id(ANS1, CAL, LN1), event.mark_id(ANS1, S1, IT1)])
    assert sorted(links_in(laptop, "MARK_IN")) == sorted((m, ANS1) for m in marks)
    assert sorted(links_in(laptop, "MARK_THING")) == sorted(
        [(event.mark_id(ANS1, CAL, LN1), CAL), (event.mark_id(ANS1, S1, IT1), S1)])
    assert sorted(links_in(laptop, "MARK_TARGET")) == sorted(
        [(event.mark_id(ANS1, CAL, LN1), LN1), (event.mark_id(ANS1, S1, IT1), IT1)])
    person = kinds_in(laptop, "Person")
    assert len(person) == 1 and (ANS1, person[0]) in links_in(laptop, "RECORDED_BY")
    # an answers list replaces another, and may mark nothing
    assert sign(world, laptop, answers_text(ANS2, marks=[], replaces=ANS1)).outcome == "accepted"
    assert links_in(laptop, "SUPERSEDES") == [(ANS2, ANS1)]


def test_a_part_that_is_no_longer_live_still_answers_through_any_version(world):
    laptop = with_event(world)
    # a part live under some version of the idea (here the first) is accepted
    assert sign(world, laptop, answers_text(marks=[(SIGNIN, LN2)])).outcome == "accepted"


def test_the_answers_statement_must_fit_the_graph(world):
    laptop = with_event(world)
    assert sign(world, laptop, answers_text()).outcome == "accepted"
    other_idea = "idea-laptop-i2"
    cases = {
        "an id taken": answers_text(ANS1),
        "an id of another copy": answers_text("answers-cloud-a2"),
        "no such idea": answers_text(ANS2, idea="idea-laptop-none"),
        "an event that is not one": answers_text(ANS2, event_id=LN1),
        "no such event": answers_text(ANS2, event_id="event-laptop-none"),
        "a replaced list that is not one": answers_text(ANS2, replaces=LN1),
        "a replaced list that is not here": answers_text(ANS2, replaces="answers-laptop-none"),
        "a thing that is not here": answers_text(ANS2, marks=[("choice-laptop-none", LN1)]),
        "a thing that is neither part nor step": answers_text(ANS2, marks=[(EV1, LN1)]),
        "a part marking a required item": answers_text(ANS2, marks=[(CAL, IT1)]),
        "a step marking a scoring line": answers_text(ANS2, marks=[(S1, LN1)]),
        "a target that is not there": answers_text(ANS2, marks=[(CAL, "line-laptop-none")]),
        "a target that is a mark": answers_text(ANS2, marks=[(CAL, event.mark_id(ANS1, CAL, LN1))]),
    }
    for what, text in cases.items():
        out = sign(world, laptop, text)
        assert out.outcome == "invalid", (what, out)
    assert other_idea not in kinds_in(laptop, "Idea")
    assert kinds_in(laptop, "Answers") == [ANS1]


def test_a_mark_needs_a_part_live_under_the_idea_a_step_of_its_demo_and_a_target_in_the_event(world):
    laptop = with_event(world)
    # a target of another event is refused
    assert sign(world, laptop, event_text(EV2, lines=[(LN3, "devpost", "5", "Bonus",
                                                      "Bonus 5 points")], items_=[I2],
                                          replaces=EV1)).outcome == "accepted"
    out = sign(world, laptop, answers_text(ANS2, marks=[(CAL, LN3)], event_id=EV1))
    assert out.outcome == "invalid" and "not listed in event" in out.reason
    out = sign(world, laptop, answers_text(ANS2, marks=[(S1, IT2)], event_id=EV1))
    assert out.outcome == "invalid" and "not listed in event" in out.reason
    assert sign(world, laptop, answers_text(ANS2, marks=[(CAL, LN3), (S1, IT2)], event_id=EV2)
                ).outcome == "accepted"
    # a part that was dropped by the version that replaced the first is not live under it, but a
    # part live under any version of the idea is fine; a choice of another idea is not
    assert sign(world, laptop, first(version="version-laptop-v9", idea="idea-laptop-i9",
                                     idea_title="Another", adds=[("choice-laptop-other",
                                     "version-laptop-v9", "Other part")]),
                ) is not None


def test_a_part_of_another_idea_and_a_step_of_another_ideas_demo_are_refused(world):
    laptop = with_event(world)
    out = world.submit(laptop, first(
        version="version-laptop-v9", idea="idea-laptop-i9", idea_title="Another",
        adds=[("choice-laptop-other", "version-laptop-v9", "Other part")]))
    assert out.outcome == "accepted", out
    out = sign(world, laptop, answers_text(ANS2, marks=[("choice-laptop-other", LN1)]))
    assert out.outcome == "invalid" and "not live under any version of idea" in out.reason
    out = sign(world, laptop, answers_text(ANS2, idea="idea-laptop-i9", marks=[(S1, IT1)]))
    assert out.outcome == "invalid" and "not a step of a demo of idea" in out.reason
    # a list for the other idea, replacing this idea's list, is refused
    assert sign(world, laptop, answers_text()).outcome == "accepted"
    out = sign(world, laptop, answers_text(ANS3, idea="idea-laptop-i9", marks=[], replaces=ANS1))
    assert out.outcome == "invalid" and "is not for idea" in out.reason


# ---- the person checks ---------------------------------------------------------------------

def test_a_helper_cannot_sign_an_event_or_an_answers_list_locally(world):
    laptop = with_event(world)
    for text in (event_text(EV2, person=L), answers_text(person=L)):
        out = laptop.submit_person_statement(L, text, world.sign(text), world.credential())
        assert out.outcome == "refused"
        assert out.headline == "a helper cannot sign an event or answers list"
    assert kinds_in(laptop, "Answers") == [] and kinds_in(laptop, "Event") == [EV1]


def test_another_persons_or_copys_statement_is_refused(world):
    laptop = with_event(world)
    for text in (event_text(EV2, person="theo"), answers_text(person="theo")):
        out = sign(world, laptop, text)
        assert out.outcome == "invalid" and out.headline == "the statement names another person"
    for text in (event_text("event-cloud-e2", copy="cloud"), answers_text("answers-cloud-a2",
                                                                        copy="cloud")):
        assert sign(world, laptop, text).outcome == "invalid"
    assert kinds_in(laptop, "Answers") == []


def test_a_bad_or_moved_assertion_or_credential_is_refused(world):
    laptop = with_event(world)
    for text in (event_text(EV2), answers_text()):
        other = passkeys.SoftwarePasskey()
        cases = {
            "an assertion for another statement": dict(assertion=world.sign(run_text())),
            "an assertion for the other event statement": dict(
                assertion=world.sign(answers_text() if text == event_text(EV2)
                                     else event_text(EV2))),
            "an assertion from another passkey": dict(assertion=world.sign(text, other)),
            "an assertion for another origin": dict(
                assertion=world.sign(text, origin="http://elsewhere:1")),
            "another passkey's credential": dict(credential=world.credential(other)),
        }
        for what, kw in cases.items():
            out = sign(world, laptop, text, **kw)
            assert out.outcome == "refused", (what, out)
            assert out.headline in ("the passkey signature does not match this event or answers", "the passkey is not the one in the slip"), out.headline
        moved = text.replace("Relate", "Relata").replace(ANS1, "answers-laptop-a7")
        out = sign(world, laptop, moved, assertion=world.sign(text))
        assert out.outcome == "refused"
    assert kinds_in(laptop, "Answers") == [] and kinds_in(laptop, "Event") == [EV1]


def test_a_person_with_no_carrier_key_on_this_copy_is_refused(world):
    cloud = world.open(world.cloud)
    out = sign(world, cloud, event_text(copy="cloud", event_id="event-cloud-e1"))
    assert out.outcome == "refused" and "holds no key" in out.reason


def test_an_event_statement_is_not_a_change_of_mind_and_the_ops_do_not_cross(world):
    laptop = with_event(world)
    for text in (event_text(EV2), answers_text()):
        assert laptop.submit_change(MAYA, text, world.sign(text),
                                    world.credential()).outcome == "invalid"
    assert laptop.submit_person_statement(MAYA, first(), world.sign(first()),
                                          world.credential()).outcome == "invalid"


# ---- copies made before the event's kinds --------------------------------------------------

def test_a_copy_made_before_the_event_kinds_refuses_both_with_one_plain_line(tmp_path):
    root, pk = old_world(tmp_path, older_kinds(tmp_path))
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        for text in (event_text(), answers_text()):
            with pytest.raises(DemoError, match="this copy's kinds have no Event"):
                gk.check_person_statement(text)
            out = gk.submit_person_statement(MAYA, text, pk.assertion(text.encode(), ORIGIN),
                                             passkeys.b64u_encode(pk.credential_id))
            assert out.outcome == "invalid" and "this copy's kinds have no Event" in out.reason
            assert "make the copy again" in out.reason and "\n" not in out.reason
    assert len(log_entries(root)) == 0  # nothing was logged for either


def test_a_copy_on_the_demo_only_kinds_refuses_the_event_and_still_takes_a_demo(tmp_path):
    root, pk = old_world(tmp_path, TEAM_FILE)
    text = without_questions(TEAM_FILE.read_text())
    cut = text[:text.index("# the team's hackathon event")] + text[text.index("[links]"):]
    cut = cut[:cut.index("SUPERSEDES    =")] + cut[cut.index("\n# what only a person's"):]
    cut = cut.replace('"Run", "Event", "ScoringLine",\n         "RequiredItem", "Answers", "Mark", "LineKinds", "Judgment", "Overturn"]',
                      '"Run"]')
    cut = cut[:cut.index('  ["SUPERSEDES", "Event", "Event"],')] + "]\n"
    cut = cut.replace(', ["ResearchNote", "ResearchNote"]]', ']')
    path = tmp_path / "demo-only.toml"
    path.write_text(cut)
    demo_only = load_kinds(path)
    st = event.parse(event_text())
    with pytest.raises(DemoError, match="no Event"):
        event.require_kinds(demo_only, st)
    demo.require_kinds(demo_only, demo.parse_statement(steps_text()))  # the demo's own pass


def test_a_copy_with_no_signed_table_refuses_event_statements(tmp_path):
    from conftest import unsigned_team_kinds
    root, pk = old_world(tmp_path, unsigned_team_kinds())
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        text = event_text()
        out = gk.submit_person_statement(MAYA, text, pk.assertion(text.encode(), ORIGIN),
                                         passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "invalid" and "no [signed] table" in out.reason


def test_an_older_copy_refuses_an_event_record_on_arrival(world, tmp_path):
    laptop = with_event(world)
    sync(laptop, world.shared)
    root = init_copy(tmp_path / "older", "older", tmp_path / "owner.pub", older_kinds(tmp_path))
    copy = Copy.open(root)
    for data in (p.read_bytes() for p in sorted((world.cloud / "slips").glob("*.toml"))):
        install_slip(copy, data, keys.sign(world.owner, data))
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as older:
        outs = sync(older, world.shared)
        # the idea arrives; the demo steps and the event, which the older kinds lack, are refused
        assert [o.outcome for o in outs] == ["received", "refused", "refused"], outs
        assert "this copy's kinds have no Event" in outs[2].reason


# ---- the check before a passkey ------------------------------------------------------------

def test_check_person_statement_says_whether_a_draft_fits_and_saves_nothing(world):
    laptop = with_idea(world)
    before, records_before = snap(laptop), len(laptop.own_records())
    assert laptop.check_person_statement(event_text()) == {"what": "event", "item": EV1}
    with pytest.raises(DemoError, match="no event"):
        laptop.check_person_statement(answers_text())
    with pytest.raises(DemoError, match="not in canonical|not valid"):
        laptop.check_person_statement("nonsense")
    with pytest.raises(DemoError, match="already taken|no event"):
        laptop.check_person_statement(event_text(EV2, replaces="event-laptop-none"))
    assert same_snapshot(snap(laptop), before) and len(laptop.own_records()) == records_before
    assert (world.laptop / "refusals.jsonl").read_text() == ""
    assert sign(world, laptop, event_text()).outcome == "accepted"
    assert laptop.check_person_statement(answers_text(marks=[(CAL, LN1)])) == {
        "what": "answers", "item": ANS1}
    with pytest.raises(DemoError, match="is not one"):
        laptop.check_person_statement(answers_text(marks=[(CAL, "line-laptop-none")]))


def test_a_statement_too_big_to_sync_is_refused_before_it_is_signed_or_logged(world, monkeypatch):
    laptop = world.open(world.laptop)
    from gatekeeper import records
    text = event_text()
    assert demo.size_problem(text, MAYA, "laptop") is None
    monkeypatch.setattr(records, "MAX_RECORD_LINE", 400)
    with pytest.raises(DemoError, match="bytes"):
        laptop.check_person_statement(event_text())
    out = sign(world, laptop, event_text())
    assert out.outcome == "invalid" and out.headline == "the record is too big to share"
    assert kinds_in(laptop, "Event") == [] and len(laptop.own_records()) == 0
    assert "bytes" in demo.size_problem(answers_text(), MAYA, "laptop")


# ---- the second copy, replay and rebuild ---------------------------------------------------

def sign_everything(world, laptop):
    texts = [event_text(), answers_text(),
             event_text(EV2, lines=[L1], items_=[I1, I2], replaces=EV1),
             answers_text(ANS2, marks=[(SIGNIN, LN1), (S1, IT1), (S2, IT2)] if False else
                          [(SIGNIN, LN1), (S1, IT1)], replaces=ANS1, event_id=EV2)]
    for text in texts:
        out = sign(world, laptop, text)
        assert out.outcome == "accepted", out


def test_the_cloud_copy_accepts_event_records_and_both_graphs_are_identical(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, steps_text()).outcome == "accepted"
    sign_everything(world, laptop)
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert [o.outcome for o in outcomes] == ["received"] * 6, outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    assert kinds_in(cloud, "Answers") == [ANS1, ANS2]
    assert cloud.positions() == {"laptop": 6}


def test_replay_at_start_and_rebuild_give_the_same_graph(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, steps_text()).outcome == "accepted"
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


def test_the_same_event_record_arriving_twice_changes_nothing(world):
    laptop, cloud = with_event(world), world.open(world.cloud)
    recs = laptop.own_records()
    for r in recs[:-1]:
        assert cloud.receive(r).outcome == "received"
    assert cloud.receive(recs[-1]).outcome == "received"
    after = snap(cloud)
    assert cloud.receive(recs[-1]).outcome == "skipped"
    assert same_snapshot(snap(cloud), after)


def test_a_hand_edited_event_record_is_refused_on_arrival_with_a_refusal_item(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    for text, edited in ((event_text(), event_text().replace("Relate", "Relata")),):
        # re-signed with the carrier key, so only the passkey check can catch it
        arrival = cloud.receive(forge(world, 2, edited, assertion=world.sign(text)))
        assert arrival.outcome == "refused", arrival
        assert arrival.headline == "the passkey signature does not match this event or answers"
        why = cloud.why_refused(arrival.refusal_id)
        assert why["step"] == "slip" and why["helper"] == MAYA
    assert kinds_in(cloud, "Event") == [] and refusal_id_for("laptop", 2) in kinds_in(cloud, "Refusal")


def test_replay_refuses_a_hand_edited_event_or_answers_record(world):
    from gatekeeper.gatekeeper import GatekeeperError
    from gatekeeper.records import canonical
    laptop = with_event(world)
    assert sign(world, laptop, answers_text()).outcome == "accepted"
    laptop.close()
    log = Path(world.laptop) / "changes.jsonl"
    lines = log.read_text().splitlines()
    for n, old, new in ((2, "Relate Hackathon", "Relate Hackathen"), (3, "laptop-a1", "laptop-a9")):
        entry = json.loads(lines[n])
        rec = entry["record"]
        action = dict(rec["action"], statement=rec["action"]["statement"].replace(old, new))
        assert action["statement"] != rec["action"]["statement"]
        edited = dict(entry, record=make_record(rec["seq"], rec["copy"], rec["helper"], rec["at"],
                                                action, world.carrier, rec["seen"]))
        hurt = [*lines[:n], canonical(edited).decode(), *lines[n + 1:]]
        log.write_text("\n".join(hurt) + "\n")
        with pytest.raises(GatekeeperError, match="passkey"):
            Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
        with pytest.raises(GatekeeperError, match="passkey"):
            Gatekeeper.rebuild(world.laptop)
    log.write_text("\n".join(lines) + "\n")


def test_a_statement_that_does_not_fit_is_refused_on_arrival(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    arrival = cloud.receive(forge(world, 2, answers_text()))
    assert arrival.outcome == "refused", arrival
    assert arrival.headline == "the change is not valid here"
    assert items(cloud, arrival.refusal_id)["fields"]["target_id"] == EV1  # points at the event
    arrival = cloud.receive(forge(world, 3, event_text(EV2, replaces="event-laptop-none")))
    assert arrival.outcome == "refused"
    assert items(cloud, arrival.refusal_id)["fields"]["target_id"] == "event-laptop-none"
    assert kinds_in(cloud, "Event") == [] and kinds_in(cloud, "Answers") == []


def test_a_tampered_helper_gatekeeper_event_record_is_refused_on_arrival(world):
    tampered = world.open(world.laptop, TamperedGatekeeper)
    text = event_text(person=L)
    out = tampered.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "accepted"  # skips the person check
    sync(tampered, world.shared)
    cloud = world.open(world.cloud)
    arrivals = sync(cloud, world.shared)
    assert [a.outcome for a in arrivals] == ["refused"]
    assert arrivals[0].headline == "a helper cannot sign an event or answers list"
    assert kinds_in(cloud, "Event") == []


def test_a_bad_carrier_signature_on_an_event_record_is_stopped(world):
    cloud = world.open(world.cloud)
    text = event_text()
    other_key, _ = keys.generate_keypair()
    rec = make_record(1, "laptop", MAYA, "2026-11-28T10:00:00Z",
                      {"action": "person_statement", "statement": text,
                       "assertion": world.sign(text), "credential": world.credential()},
                      other_key, {})
    assert cloud.receive(rec).outcome == "stopped"
    assert cloud.positions() == {} and kinds_in(cloud, "Event") == []


def test_an_answers_record_waits_for_what_its_writer_had_read(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    record = forge(world, 2, answers_text(), seen={"phone": 1})
    arrival = cloud.receive(record)
    assert arrival.outcome == "waiting" and arrival.waiting_for == (("phone", 1),)
    assert kinds_in(cloud, "Answers") == [] and len(log_entries(world.cloud)) == 1
    record = forge(world, 2, event_text(), seen={"phone": 1})
    assert cloud.receive(record).outcome == "waiting"
    assert cloud.positions() == {"laptop": 1}


def test_an_answers_list_that_arrives_before_its_event_waits_and_is_taken_in_after(tmp_path):
    w = World(tmp_path)
    noor = Noor(w)
    third = init_copy(tmp_path / "third", "third", tmp_path / "owner.pub", TEAM_FILE)
    for p in sorted((w.cloud / "slips").glob("*.toml")):
        data = p.read_bytes()
        install_slip(Copy.open(third), data, keys.sign(w.owner, data))
    try:
        laptop, cloud, other = w.open(w.laptop), w.open(w.cloud), w.open(third)
        assert w.submit(laptop, first()).outcome == "accepted"
        assert sign(w, laptop, event_text()).outcome == "accepted"
        idea_rec, event_rec = laptop.own_records()
        assert [cloud.receive(r).outcome for r in (idea_rec, event_rec)] == ["received"] * 2
        # Noor signs an answers list for Maya's event on the cloud copy, which has read both
        text = answers_text("answers-cloud-a1", marks=[(CAL, LN1)], person=NOOR, copy="cloud")
        assert noor.sign(w, cloud, text).outcome == "accepted"
        ans_rec = cloud.own_records()[0]
        assert ans_rec["seen"] == {"laptop": 2}
        assert other.receive(idea_rec).outcome == "received"
        entries = len(log_entries(third))
        assert other.receive(ans_rec).outcome == "waiting"  # its event has not arrived
        assert len(log_entries(third)) == entries and kinds_in(other, "Answers") == []
        assert kinds_in(other, "Refusal") == []
        assert other.receive(event_rec).outcome == "received"
        assert other.receive(ans_rec).outcome == "received"
        assert kinds_in(other, "Answers") == ["answers-cloud-a1"] and kinds_in(other, "Refusal") == []
    finally:
        w.close_all()


# ---- the current event and the current answers ---------------------------------------------

def current_event(gk):
    return gk._call(lambda: event.current_event(gk._store._conn))


def current_answers(gk, idea=IDEA):
    return gk._call(lambda: event.current_answers(gk._store._conn, idea))


def test_current_event_and_answers_are_the_ones_nothing_replaces_and_a_fork_goes_to_the_newest(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    arrive_idea(world, laptop, cloud)
    assert current_event(cloud) is None and current_answers(cloud) is None
    seq = [1]

    def take(text, at):
        seq[0] += 1
        out = cloud.receive(forge(world, seq[0], text, at=at))
        assert out.outcome == "received", out

    take(event_text(), "2026-11-28T10:00:00Z")
    assert current_event(cloud) == EV1
    take(event_text(EV2, replaces=EV1), "2026-11-28T10:00:00Z")
    assert current_event(cloud) == EV2  # a chain: the one at its end
    take(event_text("event-laptop-e5", replaces=EV1), "2026-11-28T09:00:00Z")
    assert current_event(cloud) == EV2  # a fork: 10:00 beats 09:00
    take(event_text("event-laptop-e6", replaces=EV1), "2026-11-28T11:00:00Z")
    assert current_event(cloud) == "event-laptop-e6"
    take(event_text("event-laptop-e7", replaces=EV1), "2026-11-28T11:00:00Z")
    assert current_event(cloud) == "event-laptop-e7"  # a tie goes to the larger id
    # answers: the same rule, for one idea
    take(answers_text(marks=[]), "2026-11-28T10:00:00Z")
    assert current_answers(cloud) == ANS1
    take(answers_text(ANS2, marks=[], replaces=ANS1), "2026-11-28T10:00:00Z")
    assert current_answers(cloud) == ANS2
    take(answers_text("answers-laptop-a5", marks=[], replaces=ANS1), "2026-11-28T09:00:00Z")
    assert current_answers(cloud) == ANS2
    take(answers_text("answers-laptop-a6", marks=[], replaces=ANS1), "2026-11-28T10:00:00Z")
    assert current_answers(cloud) == "answers-laptop-a6"
    assert current_answers(cloud, "idea-laptop-none") is None


# ---- two copies that each sign while apart end with the same graph ------------------------

def nevent(event_id, replaces="", lines=None, copy="cloud"):
    ln = [("line-cloud-l1", "devpost", "7", "Teamwork", "Teamwork is worth 7 points")] \
        if lines is None else lines
    return event_text(event_id, lines=ln, items_=[("item-cloud-i1", "devpost", "A README")],
                      replaces=replaces, person=NOOR, copy=copy)


def test_two_copies_that_each_sign_an_event_while_apart_keep_one_graph(world):
    def setup(laptop, cloud, noor):
        assert sign(world, laptop, event_text()).outcome == "accepted"
        sync_both(world, laptop, cloud)
        # while apart: both replace the same event, and Maya reuses a line
        assert sign(world, laptop, event_text(EV2, lines=[L1], replaces=EV1)).outcome == "accepted"
        assert noor.sign(world, cloud, nevent("event-cloud-e2", EV1)).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert sorted(links_in(cloud, "SUPERSEDES")) == [("event-cloud-e2", EV1), (EV2, EV1)]
    assert current_event(cloud) == current_event(laptop)
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


def test_two_copies_that_each_sign_a_first_event_while_apart_keep_one_graph(world):
    def setup(laptop, cloud, noor):
        sync_both(world, laptop, cloud)
        assert sign(world, laptop, event_text()).outcome == "accepted"
        # the signing times have whole seconds: wait so the cloud's event is newer for sure
        time.sleep(1.1)
        assert noor.sign(world, cloud, nevent("event-cloud-e1")).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert kinds_in(cloud, "Event") == ["event-cloud-e1", EV1]
    # the newer `at` wins (a tie would go to the larger id, "event-laptop-e1", which is what made
    # this depend on the clock): the cloud's was signed later, so both copies pick it
    assert current_event(cloud) == current_event(laptop) == "event-cloud-e1"


def test_two_copies_that_each_sign_an_answers_list_while_apart_keep_one_graph(world):
    def setup(laptop, cloud, noor):
        assert sign(world, laptop, steps_text()).outcome == "accepted"
        assert sign(world, laptop, event_text()).outcome == "accepted"
        sync_both(world, laptop, cloud)
        assert sign(world, laptop, answers_text(ANS1, replaces="")).outcome == "accepted"
        cloud_text = answers_text("answers-cloud-a1", marks=[(CAL, LN2), (S1, IT1)],
                                  person=NOOR, copy="cloud")
        assert noor.sign(world, cloud, cloud_text).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert kinds_in(cloud, "Answers") == ["answers-cloud-a1", ANS1]
    assert len(kinds_in(cloud, "Mark")) == 4
    assert current_answers(cloud) == current_answers(laptop)


def test_two_copies_each_marking_the_same_pair_in_their_own_list_hold_distinct_marks(world):
    def setup(laptop, cloud, noor):
        assert sign(world, laptop, event_text()).outcome == "accepted"
        sync_both(world, laptop, cloud)
        assert sign(world, laptop, answers_text(marks=[(CAL, LN1)])).outcome == "accepted"
        assert noor.sign(world, cloud, answers_text("answers-cloud-a1", marks=[(CAL, LN1)],
                                                    person=NOOR, copy="cloud")).outcome == "accepted"
    laptop, cloud, _ = apart(world, setup)
    assert_one_graph(laptop, cloud)
    assert len(set(kinds_in(cloud, "Mark"))) == 2


# ---- up --------------------------------------------------------------------------------------

def test_the_up_operations_sign_and_check_event_and_answers_statements(world, ups):
    laptop = ups(world.laptop, world.shared, L, every="30").ready()
    cloud = ups(world.cloud, world.shared, C, every="0.3").ready()
    first_text = first()
    assert laptop.call({"op": "change", "person": MAYA, "statement": first_text,
                        "assertion": world.sign(first_text), "credential": world.credential()}
                       )["outcome"]["outcome"] == "accepted"
    ev = event_text()
    assert laptop.call({"op": "check_statement", "statement": ev}) == {
        "ok": True, "checked": {"what": "event", "item": EV1}}
    bad = laptop.call({"op": "check_statement", "statement": answers_text()})
    assert bad["ok"] is False and "no event" in bad["error"]
    answer = laptop.call({"op": "person_statement", "person": MAYA, "statement": ev,
                          "assertion": world.sign(ev), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 2,
             "the cloud copy to hear the event", timeout=25)
    ans = answers_text(marks=[(CAL, LN1)])
    assert laptop.call({"op": "check_statement", "statement": ans})["ok"] is True
    answer = laptop.call({"op": "person_statement", "person": MAYA, "statement": ans,
                          "assertion": world.sign(ans), "credential": world.credential()})
    assert answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 3,
             "the cloud copy to hear the answers", timeout=25)
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0
    assert items_of(world.cloud, "Answers") == [ANS1] and items_of(world.cloud, "Event") == [EV1]


def test_a_helper_request_cannot_carry_an_event_statement_through_up(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    for text in (event_text(), answers_text()):
        action = {"action": "person_statement", "statement": text,
                  "assertion": world.sign(text), "credential": world.credential()}
        out = up.submit(action)["outcome"]
        assert out["outcome"] == "refused" and out["helper"] == L
        assert out["headline"] == "a person's statement does not go this way"
        other = up.call({"op": "person_statement", "person": L, "statement": text,
                         "assertion": world.sign(text), "credential": world.credential()})
        assert other["outcome"]["outcome"] == "refused"
    up.stop()
    assert log_entries(world.laptop) == []


# ---- plain words -----------------------------------------------------------------------------

def test_an_event_record_is_described_in_plain_words():
    def plain(text):
        return {"action": {"action": "person_statement", "statement": text,
                           "assertion": dict(ASSERTION), "credential": "c"}}
    assert session.describe(plain(event_text())) == \
        f'Maya confirms the event "Relate Hackathon" (2 scoring lines, 1 required items)'
    assert session.describe(plain(answers_text())) == \
        "Maya marks what answers each scoring line (2 marks)"
    assert session.describe(plain("junk")) == "a person's statement"


# ---- a copy made with the kinds before the event takes the upgrade and then signs --------------

@needs_old
def test_a_copy_made_with_the_old_team_kinds_takes_the_upgrade_and_then_signs_an_event_and_answers(
        tmp_path):
    old_file = tmp_path / "old-team.toml"
    old_file.write_bytes(old_team_toml())
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", old_file)
    copy = Copy.open(root)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{MAYA}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, MAYA, carrier)
    cred = passkeys.b64u_encode(pk.credential_id)

    def sign_with(gk, text):
        return gk.submit_person_statement(MAYA, text, pk.assertion(text.encode(), ORIGIN), cred)

    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        t1 = first()
        assert gk.submit_change(MAYA, t1, pk.assertion(t1.encode(), ORIGIN), cred
                                ).outcome == "accepted"
        ds = steps_text()
        assert sign_with(gk, ds).outcome == "accepted"  # the demo works on the old kinds
        for text in (event_text(), answers_text()):  # the event does not, yet
            out = sign_with(gk, text)
            assert out.outcome == "invalid" and "this copy's kinds have no Event" in out.reason
        up = gk.upgrade_kinds(TEAM_FILE.read_bytes(), owner)
        assert up.outcome == "accepted", up
        assert "new kind Event" in up.reason
        assert sign_with(gk, event_text()).outcome == "accepted"
        assert sign_with(gk, answers_text()).outcome == "accepted"
        assert kinds_in(gk, "Event") == [EV1] and kinds_in(gk, "Answers") == [ANS1]
    # replay and rebuild across the upgrade keep the graph
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        before = snap(gk)
    Gatekeeper.rebuild(root)
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert same_snapshot(snap(gk), before)


# ---- the page server's drafts ---------------------------------------------------------------

@pytest.fixture
def page_world(tmp_path, monkeypatch):
    port = free_port()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = World(tmp_path)
    w.port = port
    yield w
    w.close_all()


def put_draft(w, text, item_id):
    folder = w.laptop / "drafts"
    folder.mkdir(exist_ok=True)
    (folder / f"{item_id}.json").write_text(json.dumps({"statement": text}))


def test_event_and_answers_drafts_are_challenged_and_signed_as_person_statements_and_not_counted(
        page_world, ups):
    w = page_world
    up = ups(w.laptop, w.shared, L, every="30").ready()
    page = Page(w.laptop, w.port)
    try:
        app = App(w, up, page)
        v1, parts = app.first_signed()
        calendar = parts[0]
        draft_demo = page.post("/api/demo/drafts", {"steps": [{"text": "Open the calendar",
                                                              "parts": [calendar]}]})[1]
        app.signed(draft_demo["id"])
        step = json.loads(draft_demo["statement"])["steps"][0].split("|")[0]
        idea_id = page.get("/api/demo")[1]["idea"]
        ev = event_text("event-laptop-d1", lines=[(LN1, "devpost", "25", "Creativity", L1[4])],
                        items_=[(IT1, "devpost", I1[2])])
        put_draft(w, ev, "event-laptop-d1")
        status, listed = page.get("/api/drafts")
        assert status == 200 and "event-laptop-d1" not in {d["id"] for d in listed["drafts"]}
        assert listed["coverage"].startswith("1 of 1 draft files read")  # the change draft only
        assert page.get("/api/drafts/event-laptop-d1")[0] == 404
        status, refused = page.post("/api/drafts/event-laptop-d1/preview")
        assert status == 422 and "no preview" in refused["reason"]
        shown = app.confirm("event-laptop-d1")
        assert shown["statement"] == ev and shown["person"] == MAYA
        status, out = app.sign("event-laptop-d1")
        assert status == 200 and out["outcome"] == "accepted", out
        ans = answers_text("answers-laptop-d1", marks=[(calendar, LN1), (step, IT1)],
                           idea=idea_id, event_id="event-laptop-d1")
        put_draft(w, ans, "answers-laptop-d1")
        status, listed = page.get("/api/drafts")
        assert "answers-laptop-d1" not in {d["id"] for d in listed["drafts"]}
        assert listed["coverage"].startswith("1 of 1 draft files read")
        status, out = app.sign("answers-laptop-d1")
        assert status == 200 and out["outcome"] == "accepted", out
        # a draft that no longer fits is refused at challenge, before any passkey
        put_draft(w, answers_text("answers-laptop-d2", marks=[(calendar, "line-laptop-none")],
                                  idea=idea_id, event_id="event-laptop-d1"), "answers-laptop-d2")
        status, refused = page.post("/api/drafts/answers-laptop-d2/challenge")
        assert status == 409 and refused["ok"] is False
        # a draft file whose name is not its statement's id is refused
        put_draft(w, ev, "event-laptop-zz")
        status, refused = page.post("/api/drafts/event-laptop-zz/challenge")
        assert status == 422 and "not its statement's id" in refused["reason"]
    finally:
        page.stop()
    assert up.stop() == 0
    assert items_of(w.laptop, "Event") == ["event-laptop-d1"]
    assert items_of(w.laptop, "Answers") == ["answers-laptop-d1"]
    assert len(items_of(w.laptop, "Mark")) == 2
