"""The second review's core fixes (docs/judgment.md, docs/research.md, docs/app-writes.md): a person's judgment is
never held hostage by a helper's refused note or Card; a new event draft keeps the line tags of the lines it reuses;
the scorecard trusts no helper's number; an answered line is not reopened by a newer Card alone; the scorecard lines
use display names."""

import json

import pytest

from gatekeeper import hooks, keys, research, researchstate
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.store import same_snapshot
from gatekeeper.sync import export_records, pull
from test_changes import C, L, World, first, kinds_in, links_in, snap
from test_event_statements import LN1, event_text
from test_judgment_statements import J1, N1, add_card, judgment_text, sign
from test_research_notes import add_note, helper_slip_text
from test_scorecard_reads import (CRE, FN, TAGS, USE, check, by_line, card, judge, note, scorecard, start, tick,
                                  world as score_world, AGENT_MATTHEW, N, J1 as SJ1)  # noqa: F401  (a fixture)

CARD1 = "card-laptop-c1"
N_CLOUD = "researchnote-cloud-n2"
LINES_ALL = list(dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES))


@pytest.fixture
def world(tmp_path):
    """Only the laptop's helper holds the newer slip (notes and cards); the cloud's helper holds it too, so the cloud
    can make a note of its own, but the cloud copy still refuses the laptop helper's records."""
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], LINES_ALL, 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def send(world, laptop, cloud):
    export_records(laptop, world.shared)
    return {a.origin_seq: a for a in pull(cloud, world.shared)}


def arrive(world, laptop, cloud, refused_kinds):
    by_seq = send(world, laptop, cloud)
    for seq, a in by_seq.items():
        if a.outcome == "refused":
            refused_kinds.append(a.headline)
    return by_seq


def test_a_judgment_citing_a_refused_note_is_taken_and_replay_and_rebuild_agree(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    add_note(laptop, L)
    assert sign(world, laptop, judgment_text(evidence=(N1,))).outcome == "accepted"
    by_seq = send(world, laptop, cloud)
    assert [a.outcome for a in by_seq.values()] == ["received", "received", "refused", "received"], by_seq
    assert kinds_in(cloud, "ResearchNote") == [] and kinds_in(cloud, "Judgment") == [J1]
    assert links_in(cloud, "WEIGHED") == [] and links_in(laptop, "WEIGHED") == [(J1, N1)]
    before = snap(cloud)
    cloud.close()
    cloud = world.open(world.cloud)   # replay at start
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before) and links_in(cloud, "WEIGHED") == []


def test_a_judgment_citing_a_refused_note_and_a_present_one_is_linked_only_to_the_present_one(world):
    data = helper_slip_text(C, "cloud", world.helper_keys[C][1], LINES_ALL, 2)
    for root in (world.laptop, world.cloud):
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    add_note(laptop, L)   # refused on the cloud
    add_note(cloud, C, N_CLOUD)   # present on both
    export_records(cloud, world.shared)
    pull(laptop, world.shared)
    assert sign(world, laptop, judgment_text(evidence=sorted((N1, N_CLOUD)))).outcome == "accepted"
    send(world, laptop, cloud)
    assert kinds_in(cloud, "Judgment") == [J1] and links_in(cloud, "WEIGHED") == [(J1, N_CLOUD)]


def test_a_judgment_answering_a_refused_card_is_taken_with_no_answers_link(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    add_card(laptop)
    assert sign(world, laptop, judgment_text(evidence=(), card=CARD1)).outcome == "accepted"
    by_seq = send(world, laptop, cloud)
    assert "refused" in {a.outcome for a in by_seq.values()}
    assert kinds_in(cloud, "Card") == [] and kinds_in(cloud, "Judgment") == [J1]
    assert links_in(cloud, "ANSWERS") == [] and links_in(laptop, "ANSWERS") == [(J1, CARD1)]
    before = snap(cloud)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)


def test_a_judgment_naming_an_id_neither_present_nor_refused_is_still_refused(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    out = sign(world, laptop, judgment_text(evidence=("researchnote-laptop-never",)))
    assert out.outcome == "invalid" and "there is no research note" in out.reason, out
    out = sign(world, laptop, judgment_text(evidence=(), card="card-laptop-never"))
    assert out.outcome == "invalid" and "there is no card" in out.reason, out


# ---- no helper's number is trusted -----------------------------------------------------------

@pytest.mark.parametrize("given", ["99", "abc", "-1", "3.5", " 4", "", "١٢"])
def test_a_check_that_cannot_be_read_is_a_flag_never_a_score_and_never_in_the_total(score_world, given):  # noqa: F811
    gk = start(score_world, tags={FN: "checkable"}, lines=[l for l in __import__("test_scorecard_reads").LINES if l[0] == FN])
    check(gk, "check-laptop-c1", FN, given)
    card_, _ = scorecard(score_world)
    c = by_line(card_)[FN]["check"]
    assert c["given"] is None and c["unreadable"] is True
    assert card_["total"] is None
    text = "\n".join(researchstate.scorecard_lines(card_))
    assert "a check that could not be read" in text and " of 30" not in text and "Total" not in text


def test_a_readable_check_is_a_score_and_counts_in_the_total(score_world):  # noqa: F811
    gk = start(score_world, tags={FN: "checkable"}, lines=[l for l in __import__("test_scorecard_reads").LINES if l[0] == FN])
    check(gk, "check-laptop-c1", FN, 0)
    card_, _ = scorecard(score_world)
    c = by_line(card_)[FN]["check"]
    assert (c["given"], c["unreadable"]) == (0, False) and card_["total"] == {"given": 0, "points": 30}
    tick()
    check(gk, "check-laptop-c2", FN, 30)
    assert scorecard(score_world)[0]["total"] == {"given": 30, "points": 30}


# ---- an answered line is not asked again by a new crew run -----------------------------------

def test_an_answered_line_stays_answered_after_a_new_card_and_waits_again_after_a_new_note(score_world):  # noqa: F811
    gk = start(score_world)
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    tick()
    judge(score_world, gk, SJ1, USE, evidence=[N["for"]])
    assert by_line(scorecard(score_world)[0])[USE]["waiting"] is False
    tick()
    card(gk, "card-laptop-q1", USE, "Would people still use this?")   # a new crew run asks again
    l = by_line(scorecard(score_world)[0])[USE]
    assert l["waiting"] is False and l["card"]["id"] == "card-laptop-q1"
    tick()
    note(gk, "late", AGENT_MATTHEW, "A late voice", concerns=[USE])
    assert by_line(scorecard(score_world)[0])[USE]["waiting"] is True


# ---- names -----------------------------------------------------------------------------------

def test_the_scorecard_lines_use_display_names(score_world):  # noqa: F811
    gk = start(score_world)
    judge(score_world, gk, SJ1, CRE, answer="yes", words="It is fresh.")
    lines = researchstate.scorecard_lines(scorecard(score_world)[0])
    assert "  Jonathan answered yes: It is fresh." in lines
    assert not any("jonathan answered" in l for l in lines)
