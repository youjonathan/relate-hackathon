"""The three labels of a piece of work against a signed version (docs/labels.md), worked out from
the change log's records alone. The records here are written by hand (no signatures are needed:
a label never checks one), so each case shows exactly why a label is the one it is."""

import random

import pytest

from gatekeeper import labels
from gatekeeper.changes import build_statement
from gatekeeper.labels import AFTER_HEARD, BEFORE_CHANGE, BEFORE_HEARD, LabelError

V1, V2 = "version-laptop-v1", "version-cloud-v2"
IDEA = "idea-laptop-i1"


def rec(copy, seq, action, seen=None, helper=None):
    return {"n": seq, "kind": "own", "record": {
        "seq": seq, "copy": copy, "helper": helper or f"{copy}-helper", "at": "2026-11-28T11:00:00Z",
        "action": action, "seen": dict(seen or {}), "sig": "x"}}


def item(kind, item_id, **fields):
    return {"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields}


def link(name, a, b):
    return {"action": "add_link", "link": name, "from_id": a, "to_id": b}


def change(version, replaces, copy, idea_title=None):
    text = build_statement("theo", copy, version, IDEA, "by text message", "no app", replaces,
                           ("choice-laptop-matching",) if replaces else (), (),
                           [] if replaces else [("choice-laptop-matching", version, "shift matching")],
                           idea_title)
    return {"action": "change_of_mind", "statement": text, "assertion": {}, "credential": "x"}


def base(extra_laptop=()):
    """Laptop: its first version (laptop 1), an agent, a piece of work serving the choice."""
    return [rec("laptop", 1, change(V1, "", "laptop", "volunteer shift app"), helper="maya"),
            *extra_laptop]


def work_records(first_seq, seen=None, copy="laptop"):
    """The records that add a piece of work, its link to a choice and the agent that took it."""
    return [rec(copy, first_seq, item("Work", f"work-{copy}-w{first_seq}", title="w"), seen),
            rec(copy, first_seq + 1, link("SERVES", f"work-{copy}-w{first_seq}",
                                          "choice-laptop-matching"), seen),
            rec(copy, first_seq + 2, link("TOOK", "agent-laptop-a1", f"work-{copy}-w{first_seq}"),
                seen)]


AGENT = [rec("laptop", 2, item("Agent", "agent-laptop-a1", name="a", tool="codex"))]


def v2(seen):
    return rec("cloud", 1, change(V2, V1, "cloud"), seen, helper="theo")


def test_built_before_the_change_the_change_had_already_seen_the_work():
    """The cloud's change names laptop 5 in its signed `seen`: it had read the work's record."""
    log = base(AGENT) + work_records(3) + [v2({"laptop": 5})]
    assert labels.label_of(log, "work-laptop-w3", V2) == BEFORE_CHANGE


def test_the_change_that_saw_only_part_of_the_work_does_not_count():
    """It had read laptop 2, not the work's record (laptop 3): not before the change."""
    log = base(AGENT) + work_records(3) + [v2({"laptop": 2})]
    assert labels.label_of(log, "work-laptop-w3", V2) == BEFORE_HEARD


def test_built_before_it_heard_no_heard_record_for_the_agent_and_the_version():
    log = base(AGENT) + work_records(3) + [v2({"laptop": 2})]
    assert labels.label_of(log, "work-laptop-w3", V2) == BEFORE_HEARD


def hearing(seen_by_cloud=None):
    """Laptop 3, 4, 5: a Heard item, its OF link to version 2 and the agent's HEARD link."""
    return [rec("laptop", 3, item("Heard", "heard-laptop-h1")),
            rec("laptop", 4, link("OF", "heard-laptop-h1", V2)),
            rec("laptop", 5, link("HEARD", "agent-laptop-a1", "heard-laptop-h1"))]


def test_built_after_it_heard_the_work_was_written_after_all_three_heard_records():
    log = base(AGENT) + hearing() + work_records(6) + [v2({"laptop": 2})]
    assert labels.label_of(log, "work-laptop-w6", V2) == AFTER_HEARD


def test_a_heard_record_the_work_had_not_read_does_not_count():
    """The hearing is on the cloud; the phone's work had read its first two records but not the
    third (the agent's HEARD link), so at that moment the phone had no Heard record for them."""
    heard = [rec("cloud", 2, item("Heard", "heard-cloud-h1")),
             rec("cloud", 3, link("OF", "heard-cloud-h1", V2)),
             rec("cloud", 4, link("HEARD", "agent-laptop-a1", "heard-cloud-h1"))]
    partial = work_records(1, {"cloud": 3, "laptop": 2}, copy="phone")
    full = work_records(4, {"cloud": 4, "laptop": 2}, copy="phone")
    log = base(AGENT) + [v2({"laptop": 2})] + heard + partial + full
    assert labels.label_of(log, "work-phone-w1", V2) == BEFORE_HEARD
    assert labels.label_of(log, "work-phone-w4", V2) == AFTER_HEARD


def test_a_work_written_before_the_hearing_on_the_same_copy_is_before_it_heard():
    log = base(AGENT) + work_records(3) + [
        rec("laptop", 6, item("Heard", "heard-laptop-h1")),
        rec("laptop", 7, link("OF", "heard-laptop-h1", V2)),
        rec("laptop", 8, link("HEARD", "agent-laptop-a1", "heard-laptop-h1")), v2({"laptop": 2})]
    assert labels.label_of(log, "work-laptop-w3", V2) == BEFORE_HEARD


def test_the_labels_do_not_depend_on_the_order_the_log_lists_the_records():
    log = (base(AGENT) + hearing() + work_records(6) + work_records(9, {"cloud": 1}, copy="phone")
           + [v2({"laptop": 2})])
    want = labels.labels_of(log, V2)
    assert [w.label for w in want.labels] == [AFTER_HEARD, BEFORE_HEARD]
    for seed in range(20):
        shuffled = list(log)
        random.Random(seed).shuffle(shuffled)
        assert labels.labels_of(shuffled, V2) == want


def test_each_work_is_listed_with_its_agent_and_the_coverage_is_said():
    log = base(AGENT) + work_records(3) + [v2({"laptop": 5})]
    found = labels.labels_of(log, V2)
    assert [(w.work, w.agent, w.label) for w in found.labels] == [
        ("work-laptop-w3", "agent-laptop-a1", BEFORE_CHANGE)]
    assert found.coverage() == "all 1 piece of work"


def test_a_work_with_no_record_of_its_own_is_counted_but_not_labelled():
    log = base(AGENT) + [rec("laptop", 3, link("SERVES", "work-laptop-lost", "choice-laptop-matching")),
                         v2({})]
    # the work item itself is not in the log: it cannot be labelled, and the coverage says so
    found = labels.labels_of(log, V2)
    assert found.labels == () and found.total == 1
    assert found.coverage() == "0 of 1 pieces of work"


def test_one_work_with_a_record_and_one_without_show_a_gap_in_the_coverage():
    log = base(AGENT) + work_records(3) + [
        rec("laptop", 5, link("SERVES", "work-laptop-lost", "choice-laptop-matching")),
        v2({"laptop": 5})]
    found = labels.labels_of(log, V2)
    assert [w.work for w in found.labels] == ["work-laptop-w3"] and found.total == 2
    assert found.coverage() == "1 of 2 pieces of work"


def test_a_version_no_signed_change_made_cannot_be_labelled():
    with pytest.raises(LabelError, match="not a version signed"):
        labels.labels_of(base(AGENT), "version-nobody-v9")


def test_a_work_that_is_not_in_the_log_cannot_be_labelled():
    with pytest.raises(LabelError, match="not a piece of work"):
        labels.label_of(base(AGENT) + [v2({})], "work-laptop-none", V2)


def test_a_refused_entry_does_not_count():
    log = base(AGENT) + work_records(3)
    log[-3]["kind"] = "refused"  # the work item was refused on this copy
    log += [v2({"laptop": 5})]
    with pytest.raises(LabelError):
        labels.label_of(log, "work-laptop-w3", V2)
