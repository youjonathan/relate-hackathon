"""A person's signed overturn of a helper's line (docs/decided.md, "Overturn"): the statement, every check, what
it writes, replay and rebuild, two copies, the waiting rule, a copy without the Decided kind and a copy whose
kinds lack Overturn. Also the kinds themselves: no slip grants an Overturn.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work,
not that a real passkey protects anyone."""

import json

import pytest

import test_changes
from gatekeeper import demo, event, hooks, keys, passkeys, session, slips
from gatekeeper.copy import Copy, install_slip
from gatekeeper.demo import DemoError
from gatekeeper.event import build_overturn
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.store import same_snapshot
from gatekeeper.sync import export_records, pull
from test_changes import C, L, MAYA, TEAM_FILE, World, first, kinds_in, links_in, snap
from test_demo_statements import ASSERTION, NOOR, Noor, forge, items, sync_both
from test_demo_statements import sign as sign_statement
from test_judgment_statements import BEFORE, old_copy
from test_research_notes import helper_slip_text

O1, O2 = "overturn-laptop-o1", "overturn-laptop-o2"
S1, S2 = "saidback-laptop-s1", "saidback-laptop-s2"
D1 = "decided-laptop-0123456789abcdef"
WORDS = "Use the calendar link as well."
DECIDED_LINES = ("add Decided (chose, why, over, type, at)",)


def overturn_text(overturn=O1, target=S1, words=WORDS, person=MAYA, copy="laptop"):
    return build_overturn(person, copy, overturn, target, words)


def sign(world, gk, text, **kw):
    return sign_statement(world, gk, text, **kw)


def add_said(gk, helper=L, said=S1):
    out = gk.submit(helper, {"action": "add_item", "kind": "SaidBack", "item_id": said,
                             "fields": {"line": "Reminders go out by text only."}})
    assert out.outcome == "accepted", out


@pytest.fixture
def world(tmp_path):
    """Laptop and cloud; the helpers may record said-back lines."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def with_said(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_said(laptop)
    return laptop


def decided_kinds_file(tmp_path):
    """The team's kinds with the listeners build's Decided kind, as it will be once `build/decided` merges
    (docs/decided.md): the kind, its two links, and the Overturn pair for it."""
    text = TEAM_FILE.read_text()
    text = text.replace("[kinds.Overturn]", '[kinds.Decided]\nfields = ["chose", "why", "over", "type", "at"]\n\n'
                                           "[kinds.Overturn]", 1)
    text = text.replace('OVERTURNS     = [["Overturn", "SaidBack"]]',
                        'OVERTURNS     = [["Overturn", "Decided"], ["Overturn", "SaidBack"]]\n'
                        'DECIDED       = [["Agent", "Decided"]]\nABOUT         = [["Decided", "Work"]]')
    text = text.replace('  ["OVERTURNS", "Overturn", "SaidBack"],', '  ["OVERTURNS", "Overturn", "Decided"],\n'
                                                                  '  ["OVERTURNS", "Overturn", "SaidBack"],')
    path = tmp_path / "team-with-decided.toml"
    path.write_text(text)
    load_kinds(path)  # the file is a good kinds file
    return path


@pytest.fixture
def decided_world(tmp_path, monkeypatch):
    monkeypatch.setattr(test_changes, "TEAM_FILE", decided_kinds_file(tmp_path))
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES + DECIDED_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def add_decided(gk, helper=L, decided=D1):
    out = gk.submit(helper, {"action": "add_item", "kind": "Decided", "item_id": decided,
                             "fields": {"chose": "text only", "why": "simpler", "over": "", "type": "left out"}})
    assert out.outcome == "accepted", out


# ---- the statement ---------------------------------------------------------------------------

def test_an_overturn_builds_to_canonical_text_and_parses_back():
    text = overturn_text()
    assert passkeys.is_canonical(text.encode())
    assert json.loads(text) == {"what": "overturn", "person": MAYA, "copy": "laptop", "overturn": O1,
                                "target": S1, "words": WORDS}
    st = demo.parse_statement(text)
    assert isinstance(st, event.OverturnStatement)
    assert event.to_text(st) == text and event.parse_overturn(text) == st
    assert demo.what_of(st) == "overturn" and st.item_id == O1 and st.target_kind == "SaidBack"
    assert event.parse_overturn(overturn_text(target=D1)).target_kind == "Decided"
    assert st.touches is None  # a refused overturn is never pointed at the line it meant


def good(**over):
    d = json.loads(overturn_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def dropping(key):
    d = json.loads(overturn_text())
    del d[key]
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps(json.loads(overturn_text()), indent=2),
    lambda: good(what="judgment"),
    lambda: good(extra="x"),
    lambda: dropping("words"),
    lambda: dropping("target"),
    lambda: good(person="Not A Name"),
    lambda: good(overturn="Bad Id"),
    lambda: good(target="line-laptop-l1"),  # not a Decided or SaidBack id
    lambda: good(target="heard-laptop-h1"),
    lambda: good(target=""),
    lambda: good(words=""),
    lambda: good(words="   "),
    lambda: good(words="w" * 301),
    lambda: good(words="two\nlines"),
    lambda: good(words="tab\there"),
    lambda: good(words=5),
])
def test_anything_but_an_overturn_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


def test_the_builder_takes_three_hundred_characters_and_refuses_three_hundred_and_one():
    assert len(event.parse_overturn(overturn_text(words="w" * 300)).words) == 300
    with pytest.raises(DemoError):
        overturn_text(words="w" * 301)
    with pytest.raises(DemoError):
        overturn_text(target="version-laptop-v1")


def test_the_other_parsers_refuse_an_overturn():
    text = overturn_text()
    for parse in (event.parse_event, event.parse_answers, event.parse_judgment):
        with pytest.raises(DemoError):
            parse(text)
    with pytest.raises(DemoError):
        event.parse_overturn(good(what="event"))


# ---- kinds -----------------------------------------------------------------------------------

def test_no_slip_line_grants_an_overturn():
    kinds = load_kinds(TEAM_FILE)
    for line in ("add Overturn (at, words)", "link Overturn OVERTURNS SaidBack",
                 "link Overturn RECORDED_BY Person"):
        with pytest.raises(slips.SlipError):
            slips.parse_grant(line, kinds)
    assert not [l for l in hooks.SLIP_LINES if "Overturn" in l]


def test_the_kinds_of_the_decided_file_are_a_good_kinds_file_and_still_sign_overturns(tmp_path):
    kinds = load_kinds(decided_kinds_file(tmp_path))
    assert ("Overturn", "Decided") in kinds.links["OVERTURNS"] and "Overturn" in kinds.signed_kinds
    assert ("OVERTURNS", "Overturn", "Decided") in kinds.signed_links
    with pytest.raises(slips.SlipError):
        slips.parse_grant("link Overturn OVERTURNS Decided", kinds)
    event.require_kinds(kinds, event.parse(overturn_text(target=D1)))


# ---- every check -----------------------------------------------------------------------------

def test_an_overturn_is_written_in_one_batch(world):
    laptop = with_said(world)
    out = sign(world, laptop, overturn_text())
    assert out.outcome == "accepted", out
    o = items(laptop, O1)
    assert o["fields"]["words"] == WORDS and o["fields"]["at"] == laptop.own_records()[-1]["at"]
    assert o["fields"]["created_by"] == MAYA
    assert links_in(laptop, "OVERTURNS") == [(O1, S1)]
    person = kinds_in(laptop, "Person")
    assert len(person) == 1 and (O1, person[0]) in links_in(laptop, "RECORDED_BY")


def test_a_second_overturn_of_the_same_line_is_a_second_record(world):
    laptop = with_said(world)
    assert sign(world, laptop, overturn_text()).outcome == "accepted"
    assert sign(world, laptop, overturn_text(O2, words="Actually keep text only.")).outcome == "accepted"
    assert sorted(links_in(laptop, "OVERTURNS")) == [(O1, S1), (O2, S1)]


def test_the_overturn_must_fit_the_graph(world):
    laptop = with_said(world)
    out = sign(world, laptop, overturn_text(target=S2))
    assert out.outcome == "invalid" and "there is no SaidBack item" in out.reason, out
    out = sign(world, laptop, overturn_text(O1, target=S1, words="x"))
    assert out.outcome == "accepted"
    out = sign(world, laptop, overturn_text(O1, target=S1, words="again"))  # the id is taken
    assert out.outcome == "invalid" and "already taken" in out.reason, out
    out = sign(world, laptop, overturn_text("overturn-cloud-o9"))  # another copy's id
    assert out.outcome == "invalid" and "must be overturn-laptop-" in out.reason, out
    assert kinds_in(laptop, "Overturn") == [O1]


def test_a_helper_cannot_sign_an_overturn(world):
    laptop = with_said(world)
    out = sign(world, laptop, overturn_text(person=L), person=L)
    assert out.outcome in ("refused", "invalid"), out
    assert "a helper cannot sign an overturn" in (getattr(out, "headline", "") + out.reason)
    assert kinds_in(laptop, "Overturn") == []


def test_another_persons_or_copys_statement_is_refused(world):
    laptop = with_said(world)
    out = sign(world, laptop, overturn_text(person=NOOR))
    assert out.outcome in ("refused", "invalid") and "names another person" in out.headline
    out = sign(world, laptop, overturn_text(copy="cloud"))
    assert out.outcome in ("refused", "invalid")
    assert kinds_in(laptop, "Overturn") == []


def test_a_bad_or_moved_assertion_is_refused(world):
    laptop = with_said(world)
    text = overturn_text()
    out = sign(world, laptop, text, assertion=world.sign(overturn_text(words="Another thing.")))
    assert out.outcome == "refused" and "passkey signature does not match" in out.headline
    assert sign(world, laptop, text, assertion=dict(world.sign(text), signature="AAAA")).outcome == "refused"
    assert sign(world, laptop, text, credential="Zm9v").outcome == "refused"
    assert kinds_in(laptop, "Overturn") == []


def test_check_person_statement_checks_a_draft_and_saves_nothing(world):
    laptop = with_said(world)
    assert laptop.check_person_statement(overturn_text())["what"] == "overturn"
    with pytest.raises(DemoError, match="there is no SaidBack item"):
        laptop.check_person_statement(overturn_text(target=S2))
    assert kinds_in(laptop, "Overturn") == []


def test_an_overturn_record_is_described_in_plain_words():
    plain = {"action": {"action": "person_statement", "statement": overturn_text(),
                        "assertion": dict(ASSERTION), "credential": "c"}}
    assert session.describe(plain) == f'Maya overturns an earlier decision: "{WORDS}"'


# ---- a copy without the Decided kind, a copy without Overturn --------------------------------

def test_a_copy_without_the_decided_kind_takes_an_overturn_of_a_said_back_line_and_refuses_one_of_a_decided(world):
    laptop = with_said(world)
    assert "Decided" not in laptop.copy.kinds.fields
    text = overturn_text(target=D1)
    with pytest.raises(DemoError, match="no Decided kind"):
        laptop.check_person_statement(text)
    out = sign(world, laptop, text)
    assert out.outcome == "invalid" and "no Decided kind" in out.reason and "\n" not in out.reason, out
    assert sign(world, laptop, overturn_text()).outcome == "accepted"
    assert kinds_in(laptop, "Overturn") == [O1]


def test_a_copy_without_the_overturn_kinds_refuses_in_one_line_and_takes_the_upgrade(tmp_path):
    root, owner, pk = old_copy(tmp_path)
    cred = passkeys.b64u_encode(pk.credential_id)

    def sign_with(gk, text):
        return gk.submit_person_statement(MAYA, text, pk.assertion(text.encode(), test_changes.ORIGIN), cred)

    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        t1 = first()
        assert gk.submit_change(MAYA, t1, pk.assertion(t1.encode(), test_changes.ORIGIN), cred).outcome == "accepted"
        text = overturn_text()
        with pytest.raises(DemoError, match="this copy's kinds have no Overturn"):
            gk.check_person_statement(text)
        out = sign_with(gk, text)
        assert out.outcome == "invalid" and "this copy's kinds have no Overturn" in out.reason
        assert "make the copy again" in out.reason and "\n" not in out.reason
        up = gk.upgrade_kinds(TEAM_FILE.read_bytes(), owner)
        assert up.outcome == "accepted", up
        # the outcome's reason is cut at 300 characters (gatekeeper.REASON_MAX) and the list of new kinds is
        # longer than that, so "new kind Overturn" is read from the kinds now in force, not from the cut text
        assert up.reason.startswith("The newer kinds are in force: new kind ")
        assert "Overturn" in gk.copy.kinds.fields
        with pytest.raises(DemoError, match="there is no SaidBack item"):  # the kinds pass, the graph has no line
            gk.check_person_statement(text)


def test_a_copy_that_does_not_list_overturn_as_signed_refuses(tmp_path):
    text = TEAM_FILE.read_text().replace('"Judgment", "Overturn",\n', '"Judgment",\n')
    text = "".join(l for l in text.splitlines(keepends=True)
                   if not ('"Overturn"' in l and l.lstrip().startswith('["')))
    path = tmp_path / "unsigned-overturn.toml"
    path.write_text(text)
    with pytest.raises(DemoError, match="Overturn as signed"):
        event.require_kinds(load_kinds(path), event.parse(overturn_text()))


# ---- a Decided line --------------------------------------------------------------------------

def test_an_overturn_of_a_decided_line_is_written_where_the_kind_exists(decided_world):
    laptop = decided_world.open(decided_world.laptop)
    add_decided(laptop)
    out = sign(decided_world, laptop, overturn_text(target=D1))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "OVERTURNS") == [(O1, D1)]
    out = sign(decided_world, laptop, overturn_text(O2, target="decided-laptop-ffffffffffffffff"))
    assert out.outcome == "invalid" and "there is no Decided item" in out.reason, out


def test_a_decided_id_that_names_a_said_back_item_is_refused(decided_world):
    laptop = decided_world.open(decided_world.laptop)
    add_said(laptop, said="saidback-laptop-s1")
    out = sign(decided_world, laptop, overturn_text(target="decided-laptop-s1"))
    assert out.outcome == "invalid" and "there is no Decided item" in out.reason, out


# ---- two copies, replay, waiting, a refused target -------------------------------------------

def test_the_cloud_copy_takes_an_overturn_the_same_record_twice_changes_nothing_and_both_graphs_are_identical(tmp_path):
    w = World(tmp_path)
    try:
        data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES, 2)  # on both copies, so the cloud takes the line
        for root in (w.laptop, w.cloud):
            install_slip(Copy.open(root), data, keys.sign(w.owner, data))
        laptop, cloud = w.open(w.laptop), w.open(w.cloud)
        assert w.submit(laptop, first()).outcome == "accepted"
        add_said(laptop)
        assert sign(w, laptop, overturn_text()).outcome == "accepted"
        sync_both(w, laptop, cloud)
        assert kinds_in(cloud, "Overturn") == [O1] and kinds_in(cloud, "Refusal") == []
        assert same_snapshot(snap(laptop), snap(cloud))
        before = snap(cloud)
        assert cloud.receive(laptop.own_records()[-1]).outcome == "skipped"
        assert same_snapshot(snap(cloud), before)
    finally:
        w.close_all()


def test_replay_at_start_and_rebuild_give_the_same_graph(world):
    laptop = with_said(world)
    assert sign(world, laptop, overturn_text()).outcome == "accepted"
    assert sign(world, laptop, overturn_text(O2, words="Second thoughts.")).outcome == "accepted"
    before = snap(laptop)
    world.close_all()
    again = world.open(world.laptop)  # replays at start
    assert same_snapshot(snap(again), before)
    world.close_all()
    Gatekeeper.rebuild(world.laptop)
    rebuilt = world.open(world.laptop)
    assert same_snapshot(snap(rebuilt), before)


def test_an_overturn_that_arrives_before_what_its_writer_had_read_waits(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert cloud.receive(laptop.own_records()[0]).outcome == "received"
    record = forge(world, 2, overturn_text(), seen={"phone": 1})
    arrival = cloud.receive(record)
    assert arrival.outcome == "waiting" and arrival.waiting_for == (("phone", 1),)
    assert kinds_in(cloud, "Overturn") == []


def test_a_hand_edited_overturn_record_is_refused_on_arrival(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    sync_both(world, laptop, cloud)
    text = overturn_text()
    edited = text.replace("calendar", "calendax")
    arrival = cloud.receive(forge(world, len(laptop.own_records()) + 1, edited, assertion=world.sign(text)))
    assert arrival.outcome == "refused", arrival
    assert "passkey signature does not match" in arrival.headline
    assert kinds_in(cloud, "Overturn") == []


def test_an_overturn_of_a_line_this_copy_refused_is_taken_with_no_link_and_replay_and_rebuild_agree(tmp_path):
    """Only the laptop's helper holds the said-back slip, so the cloud refuses its line; the overturn is a
    person's and is taken there, with no OVERTURNS link (decision B, docs/decided.md)."""
    w = World(tmp_path)
    try:
        data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES, 2)
        install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
        laptop, cloud = w.open(w.laptop), w.open(w.cloud)
        assert w.submit(laptop, first()).outcome == "accepted"
        add_said(laptop)
        assert sign(w, laptop, overturn_text()).outcome == "accepted"
        export_records(laptop, w.shared)
        by_seq = {a.origin_seq: a for a in pull(cloud, w.shared)}
        assert [a.outcome for a in by_seq.values()] == ["received", "refused", "received"], by_seq
        assert kinds_in(cloud, "SaidBack") == [] and kinds_in(cloud, "Overturn") == [O1]
        assert links_in(cloud, "OVERTURNS") == [] and links_in(laptop, "OVERTURNS") == [(O1, S1)]
        before = snap(cloud)
        cloud.close()
        cloud = w.open(w.cloud)  # replay at start
        assert same_snapshot(snap(cloud), before)
        cloud.close()
        Gatekeeper.rebuild(w.cloud)
        cloud = w.open(w.cloud)
        assert same_snapshot(snap(cloud), before) and links_in(cloud, "OVERTURNS") == []
    finally:
        w.close_all()


def test_an_overturn_of_an_id_neither_present_nor_refused_is_still_refused(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = sign(world, laptop, overturn_text(target="saidback-laptop-never"))
    assert out.outcome == "invalid" and "there is no SaidBack item" in out.reason, out
