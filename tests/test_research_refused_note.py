"""A person's signed change is never held by a helper's note this copy refused (docs/research.md, docs/sync.md):
a change citing a note this copy refused on arrival is taken, BASED_ON is written only to the notes present, and
replay and rebuild give the same graph."""

import pytest

from gatekeeper import hooks, keys, research
from gatekeeper.changes import ChangeError, build_statement
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.store import same_snapshot
from gatekeeper.sync import export_records, pull
from test_changes import C, L, JONATHAN, World, first, kinds_in, links_in, snap
from test_research_notes import IDEA, NOTE1, V1, V2, add_note, citing, helper_slip_text

V3 = "version-laptop-v3"


def third(*notes):
    """Version 3 replaces version 2, which kept the matching table and the texts."""
    return build_statement(JONATHAN, "laptop", V3, IDEA, "Keyboard row only, one table.", "keep it small", V2,
                           ("choice-laptop-history", "choice-laptop-keyboardrow"), (), [], based_on=notes)


@pytest.fixture
def world(tmp_path):
    """The laptop's helper slip allows notes (version 2); the cloud still holds the slip before it (version 1)."""
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], list(dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES)), 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def send(world, laptop, cloud):
    export_records(laptop, world.shared)
    return pull(cloud, world.shared)


def test_a_change_citing_a_note_this_copy_refused_is_taken_and_replay_and_rebuild_agree(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(laptop, L)
    assert world.submit(laptop, citing(NOTE1)).outcome == "accepted"
    assert world.submit(laptop, third(NOTE1)).outcome == "accepted"
    assert links_in(laptop, "BASED_ON") == [(V2, NOTE1), (V3, NOTE1)]
    arrivals = send(world, laptop, cloud)
    by_seq = {a.origin_seq: a for a in arrivals}
    assert by_seq[1].outcome == "received"  # Jonathan's first version
    note = by_seq[2]  # the helper's note, before the newer slip reached the cloud
    assert note.outcome == "refused", note
    assert [by_seq[s].outcome for s in (3, 4)] == ["received", "received"]  # the two changes that cite it
    assert kinds_in(cloud, "ResearchNote") == [] and {V2, V3} <= set(kinds_in(cloud, "Version"))
    assert links_in(cloud, "BASED_ON") == []  # written only to the notes present
    # replay at start and rebuild give the same graph as arrival
    before = snap(cloud)
    cloud.close()
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before) and links_in(cloud, "BASED_ON") == []
    # the copies differ in what the refusing copy never held: the note and the links to it
    assert kinds_in(laptop, "ResearchNote") == [NOTE1] and {V2, V3} <= set(kinds_in(laptop, "Version"))


def test_a_cited_id_that_is_neither_present_nor_refused_still_waits_or_is_refused(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = world.submit(laptop, citing("researchnote-laptop-never"))
    assert out.outcome == "invalid" and "is not a research note here" in out.reason, out
    with pytest.raises(ChangeError):
        laptop.preview_change(citing("researchnote-laptop-never"))


def test_a_present_note_beside_a_refused_one_is_linked_only_where_present(world):
    data = helper_slip_text(C, "cloud", world.helper_keys[C][1], list(dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES)), 2)
    for root in (world.laptop, world.cloud):  # the cloud's helper may note on both copies
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(laptop, L)  # refused on the cloud
    add_note(cloud, C, "researchnote-cloud-n2")  # present on the cloud
    export_records(cloud, world.shared)
    pull(laptop, world.shared)
    assert "researchnote-cloud-n2" in kinds_in(laptop, "ResearchNote")
    cites = citing(NOTE1, "researchnote-cloud-n2")
    assert world.submit(laptop, cites).outcome == "accepted"
    assert sorted(links_in(laptop, "BASED_ON")) == [(V2, "researchnote-cloud-n2"), (V2, NOTE1)]
    send(world, laptop, cloud)
    assert links_in(cloud, "BASED_ON") == [(V2, "researchnote-cloud-n2")]
