"""The event statement's optional `line_kinds` (docs/event.md, docs/judgment.md): how a person tagged each scoring
line `checkable`, `judgment` or `mixed`. The statement without the key is byte for byte as before; with it, a
LineKinds item (linked TAGS to the Event) holds the tags as JSON text. Software passkeys only."""

import json

import pytest

from gatekeeper import demo, event
from gatekeeper.demo import DemoError
from gatekeeper.event import build_event
from gatekeeper.store import same_snapshot
from test_changes import JONATHAN, first, kinds_in, links_in, snap
from test_demo_statements import items, sync_both
from test_demo_statements import sign as sign_statement
from test_demo_statements import world  # noqa: F401  (world is a fixture)
from test_event_statements import DEADLINE, EV1, EV2, I1, L1, L2, LN1, LN2, SRC, event_text

TAGS = {LN1: "judgment", LN2: "checkable"}


def tagged(event_id=EV1, tags=TAGS, replaces="", lines=None):
    return build_event(JONATHAN, "laptop", event_id, "Relate Hackathon", [SRC], [L1, L2] if lines is None else lines,
                       [I1], replaces, *DEADLINE, line_kinds=tags)


def sign(world, gk, text):
    return sign_statement(world, gk, text)


def test_a_statement_without_tags_is_byte_for_byte_as_before():
    plain = event_text()
    assert "line_kinds" not in json.loads(plain)
    assert tagged(tags=None) == plain and tagged(tags={}) == plain
    assert plain == ('{"copy":"laptop","deadline":"2026-12-12T02:00:00Z","deadline_words":"Dec 11, 2026 @ 6:00pm PST",'
                     '"event":"event-laptop-e1","items":["item-laptop-i1|devpost|A two minute demo video"],'
                     '"lines":["' + "|".join(L1) + '","' + "|".join(L2) + '"],"name":"Relate Hackathon",'
                     '"person":"jonathan","replaces":"","sources":["' + "|".join(SRC) + '"],"what":"event"}')


def test_tags_build_sorted_and_parse_back():
    text = tagged(tags={LN2: "mixed", LN1: "judgment"})
    assert json.loads(text)["line_kinds"] == [f"{LN1}|judgment", f"{LN2}|mixed"]
    st = demo.parse_statement(text)
    assert st.line_kinds == ((LN1, "judgment"), (LN2, "mixed"))
    assert event.to_text(st) == text and event.parse_event(text) == st
    assert json.loads(event.line_kinds_text(st)) == [[LN1, "judgment"], [LN2, "mixed"]]
    assert event.line_kinds_id(EV1) == event.line_kinds_id(EV1) != event.line_kinds_id(EV2)


def good(**over):
    d = json.loads(tagged())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: good(line_kinds=[]),  # none is the key left out
    lambda: good(line_kinds="x"),
    lambda: good(line_kinds=[5]),
    lambda: good(line_kinds=[f"{LN2}|checkable", f"{LN1}|judgment"]),  # not sorted
    lambda: good(line_kinds=[f"{LN1}|judgment", f"{LN1}|mixed"]),  # one line twice
    lambda: good(line_kinds=[f"{LN1}|judgment", f"{LN1}|judgment"]),
    lambda: good(line_kinds=["line-laptop-other|judgment"]),  # not one of this statement's lines
    lambda: good(line_kinds=[f"{LN1}|great"]),
    lambda: good(line_kinds=[f"{LN1}|Judgment"]),
    lambda: good(line_kinds=[f"{LN1}|"]),
    lambda: good(line_kinds=[LN1]),
    lambda: good(line_kinds=[f"{LN1}|judgment|x"]),
    lambda: good(line_kinds=[f"{LN1}|judgment"] * 31),
])
def test_bad_tags_are_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


def test_the_builder_refuses_bad_tags():
    for bad in ({LN1: "great"}, {"line-laptop-other": "mixed"}, [5], 5):
        with pytest.raises(DemoError):
            tagged(tags=bad)


def test_tags_are_written_with_the_event_in_one_batch(world):
    laptop = world.open(world.laptop)
    out = sign(world, laptop, tagged())
    assert out.outcome == "accepted", out
    tag = event.line_kinds_id(EV1)
    assert kinds_in(laptop, "LineKinds") == [tag] and links_in(laptop, "TAGS") == [(tag, EV1)]
    fields = items(laptop, tag)["fields"]
    assert json.loads(fields["line_kinds"]) == [[LN1, "judgment"], [LN2, "checkable"]]
    assert fields["at"] == laptop.own_records()[0]["at"]
    # an event with no tags writes no LineKinds
    out = sign(world, laptop, event_text(EV2, replaces=EV1, lines=[L1, L2]))
    assert out.outcome == "accepted"
    assert kinds_in(laptop, "LineKinds") == [tag]


def test_a_second_event_carries_its_own_tags_and_replay_and_two_copies_agree(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert sign(world, laptop, tagged()).outcome == "accepted"
    assert sign(world, laptop, tagged(EV2, {LN1: "mixed"}, replaces=EV1)).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert len(kinds_in(cloud, "LineKinds")) == 2 and kinds_in(cloud, "Refusal") == []
    assert same_snapshot(snap(laptop), snap(cloud))
    before = snap(laptop)
    world.close_all()
    from gatekeeper.gatekeeper import Gatekeeper
    Gatekeeper.rebuild(world.laptop)
    assert same_snapshot(snap(world.open(world.laptop)), before)
