"""A person's signed judgment on one scoring line (docs/judgment.md): the statement, every check, what
it writes, replay and rebuild, two copies, the waiting rule, and a copy whose kinds lack it taking the
kinds upgrade. Also the kinds themselves: the new file only adds, and no slip grants Judgment.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work,
not that a real passkey protects anyone."""

import json
from pathlib import Path

import pytest

from gatekeeper import actions, demo, event, hooks, keys, kinds as kinds_mod, kindsupgrade, passkeys
from gatekeeper import research, session, slips
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.demo import DemoError
from gatekeeper.event import build_judgment
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync
from test_changes import C, L, JONATHAN, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, links_in, snap
from test_demo_statements import ASSERTION, NOOR, Noor, forge, items, older_kinds, sync_both
from test_demo_statements import sign as sign_statement
from test_event_statements import DEADLINE, SRC, EV1, EV2, LN1, LN2, L1, L2, I1, event_text
from test_research_notes import add_note, helper_slip_text, old_team_toml  # noqa: F401

REPO = Path(__file__).resolve().parent.parent
BEFORE = REPO / "tests" / "fixtures" / "team-before-judgment.toml"  # the team kinds before the judgment
J1, J2, J3 = "judgment-laptop-j1", "judgment-laptop-j2", "judgment-laptop-j3"
N1, N2 = "researchnote-laptop-n1", "researchnote-laptop-n2"
CARD1, CARD2 = "card-laptop-c1", "card-laptop-c2"


def judgment_text(judgment=J1, line=LN1, answer="yes", words="It is original: nobody else pastes from the keyboard.",
                  evidence=(N1,), replaces="", card=None, person=JONATHAN, copy="laptop"):
    return build_judgment(person, copy, judgment, line, answer, words, evidence, replaces, card)


def sign(world, gk, text, **kw):
    return sign_statement(world, gk, text, **kw)


@pytest.fixture
def world(tmp_path):
    """Laptop and cloud; the helpers may record notes, cards and checks."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def add_card(gk, card=CARD1, line=LN1, question="Is this actually creative?"):
    out = gk.submit(L, {"action": "add_item", "kind": "Card", "item_id": card,
                        "fields": {"question": question}})
    assert out.outcome == "accepted", out
    out = gk.submit(L, {"action": "add_link", "link": "ASKS_ABOUT", "from_id": card, "to_id": line})
    assert out.outcome == "accepted", out


def with_notes(world):
    """The laptop with the idea, an event (lines LN1, LN2), two notes and a card on LN1."""
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    add_note(laptop, L, N1)
    add_note(laptop, L, N2, title="Another thing")
    add_card(laptop)
    return laptop


# ---- the statement ---------------------------------------------------------------------------

def test_a_judgment_builds_to_canonical_text_and_parses_back():
    text = judgment_text(evidence=[N2, N1])
    assert passkeys.is_canonical(text.encode())
    assert json.loads(text) == {
        "what": "judgment", "person": JONATHAN, "copy": "laptop", "judgment": J1, "line": LN1,
        "answer": "yes", "words": "It is original: nobody else pastes from the keyboard.",
        "evidence": [N1, N2], "replaces": ""}
    st = demo.parse_statement(text)
    assert isinstance(st, event.JudgmentStatement) and st.card is None
    assert event.to_text(st) == text and event.parse_judgment(text) == st
    assert demo.what_of(st) == "judgment" and st.item_id == J1 and st.touches == LN1
    withcard = judgment_text(card=CARD1, replaces=J2)
    assert json.loads(withcard)["card"] == CARD1
    st = event.parse_judgment(withcard)
    assert st.card == CARD1 and st.touches == J2


def good(**over):
    d = json.loads(judgment_text())
    d.update(over)
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


def dropping(key):
    d = json.loads(judgment_text())
    del d[key]
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps(json.loads(judgment_text()), indent=2),
    lambda: good(what="answers"),
    lambda: good(extra="x"),
    lambda: dropping("words"),
    lambda: dropping("replaces"),
    lambda: good(person="Not A Name"),
    lambda: good(judgment="Bad Id"),
    lambda: good(line=""),
    lambda: good(answer="maybe"),
    lambda: good(answer="Yes"),
    lambda: good(words=""),
    lambda: good(words="   "),
    lambda: good(words="w" * 2001),
    lambda: good(words="two\nlines"),
    lambda: good(words="tab\there"),
    lambda: good(evidence=[N2, N1]),  # not sorted
    lambda: good(evidence=[N1, N1]),  # twice
    lambda: good(evidence=[f"researchnote-laptop-n{i:02d}" for i in range(21)]),
    lambda: good(evidence="x"),
    lambda: good(evidence=[5]),
    lambda: good(replaces="bad id"),
    lambda: good(replaces=J1),  # replaces itself
    lambda: good(card=""),
    lambda: good(card=LN1),  # one id for two things
    lambda: good(evidence=[LN1]),
])
def test_anything_but_a_judgment_is_refused_by_the_parser(make):
    with pytest.raises(DemoError):
        demo.parse_statement(make())


def test_the_builder_refuses_what_the_parser_would_and_takes_twenty_notes_and_two_thousand_characters():
    with pytest.raises(DemoError):
        judgment_text(answer="maybe")
    with pytest.raises(DemoError):
        judgment_text(evidence=5)
    ok = judgment_text(words="w" * 2000, evidence=[f"researchnote-laptop-n{i:02d}" for i in range(20)])
    assert len(event.parse_judgment(ok).evidence) == 20


def test_the_other_parsers_refuse_a_judgment():
    text = judgment_text()
    with pytest.raises(DemoError):
        event.parse_event(text)
    with pytest.raises(DemoError):
        event.parse_answers(text)
    with pytest.raises(DemoError):
        event.parse_judgment(event_text())


# ---- kinds ------------------------------------------------------------------------------------

def test_the_newer_team_file_only_adds_to_the_one_before_the_judgment():
    old = kinds_mod.loads(BEFORE.read_bytes())
    new = load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"LineKinds", "Check", "Card", "Judgment", "Overturn", "Session", "Ended",
                                                       "Decided", "Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer", "Dependency", "Question", "Option", "Pick", "Raised",
                                                       "TalkTurn", "Handout", "Message", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}   # room readings, the work list, and the sessions', decided, rights' and talk box's ones, added beside
    assert new.fields["Check"] == {"at", "found", "proof", "given"}
    assert new.fields["Card"] == {"at", "question"}
    assert new.fields["Judgment"] == {"at", "answer", "words"}
    for kind in old.fields:  # nothing on an existing kind changes
        assert new.fields[kind] == old.fields[kind]
    assert set(new.links) - set(old.links) == {"TAGS", "CHECKS", "CHECKED_IN", "ASKS_ABOUT", "CARD_IN",
                                               "JUDGES", "WEIGHED", "ANSWERS", "OVERTURNS", "REGISTERED", "ENDED", "DECIDED", "ABOUT", "ASKED", "ADDED", "CREATED", "ASKS", "ASKED_UNDER", "OPTION_OF",
                                                   "OFFERS_OPTION", "PICKS", "PICK_OF", "PICKED", "BECAME", "RESTED_ON",
                                                   "RAISES", "RAISED_ON", "ASKED_FROM", "LISTED_BY", "ENDED_BY",
                                                   "RESTS_ON", "HANDS", "SENT_TO", "ASKED_IN", "FOR", "MENTIONS", "DECIDED_IN", "ASKED_TEAM", "LED_TO", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.links["SUPERSEDES"] - old.links["SUPERSEDES"] == {("Judgment", "Judgment"), ("Rights", "Rights"), ("AskAnswer", "AskAnswer")}
    assert new.links["RECORDED_BY"] - old.links["RECORDED_BY"] == {("Judgment", "Person"), ("Overturn", "Person"), ("Rights", "Person"), ("AskAnswer", "Person")}
    assert new.signed_kinds - old.signed_kinds == {"LineKinds", "Judgment", "Overturn", "Rights", "RightsLine", "RightsClass", "AskAnswer",
                                                      "Question", "Option", "Pick"}
    assert new.signed_links - old.signed_links == {
        ("SUPERSEDES", "Judgment", "Judgment"), ("RECORDED_BY", "Judgment", "Person"),
        ("TAGS", "LineKinds", "Event"), ("JUDGES", "Judgment", "ScoringLine"),
        ("WEIGHED", "Judgment", "ResearchNote"), ("ANSWERS", "Judgment", "Card"),
        ("RECORDED_BY", "Overturn", "Person"), ("OVERTURNS", "Overturn", "Decided"), ("OVERTURNS", "Overturn", "SaidBack"),
        ("SUPERSEDES", "Rights", "Rights"), ("RECORDED_BY", "Rights", "Person"), ("LISTED_IN", "RightsLine", "Rights"),
        ("LISTED_IN", "RightsClass", "Rights"), ("SUPERSEDES", "AskAnswer", "AskAnswer"),
        ("RECORDED_BY", "AskAnswer", "Person"), ("ANSWERS", "AskAnswer", "Ask"),
        ("ASKS", "Version", "Question"), ("ASKED_UNDER", "Question", "Choice"), ("OPTION_OF", "Option", "Question"),
        ("OFFERS_OPTION", "Version", "Option"), ("PICKS", "Version", "Pick"), ("PICK_OF", "Pick", "Question"),
        ("PICKED", "Pick", "Option"), ("BECAME", "Pick", "Choice"), ("RESTED_ON", "Pick", "ResearchNote"),
        ("ASKED_FROM", "Question", "Raised"),
        ("LISTED_BY", "Agent", "Person"), ("ENDED_BY", "Agent", "Person")}   # and the rights' ones, added beside
    assert not {"Check", "Card"} & new.signed_kinds  # a helper's records


def test_no_slip_line_grants_a_judgment_but_the_check_and_card_lines_are_grantable():
    kinds = load_kinds(TEAM_FILE)
    for line in ("add Judgment (at, answer, words)", "add LineKinds (at, line_kinds)",
                 "link Judgment JUDGES ScoringLine", "link Judgment WEIGHED ResearchNote",
                 "link Judgment ANSWERS Card", "link Judgment SUPERSEDES Judgment",
                 "link Judgment RECORDED_BY Person", "link LineKinds TAGS Event"):
        with pytest.raises(slips.SlipError):
            slips.parse_grant(line, kinds)
    for line in ("add Check (at, found, proof, given)", "link Check CHECKS ScoringLine",
                 "link Check CHECKED_IN ResearchRun", "add Card (at, question)",
                 "link Card ASKS_ABOUT ScoringLine", "link Card CARD_IN ResearchRun"):
        slips.parse_grant(line, kinds)
        assert line in research.CREW_SLIP_LINES and line in hooks.SLIP_LINES


# ---- every check --------------------------------------------------------------------------------

def test_a_judgment_is_written_in_one_batch(world):
    laptop = with_notes(world)
    out = sign(world, laptop, judgment_text(evidence=[N1, N2], card=CARD1))
    assert out.outcome == "accepted", out
    j = items(laptop, J1)
    assert j["fields"]["answer"] == "yes" and j["fields"]["words"].startswith("It is original")
    assert j["fields"]["at"] == laptop.own_records()[-1]["at"] and j["fields"]["created_by"] == JONATHAN
    assert links_in(laptop, "JUDGES") == [(J1, LN1)]
    assert sorted(links_in(laptop, "WEIGHED")) == [(J1, N1), (J1, N2)]
    assert links_in(laptop, "ANSWERS") == [(J1, CARD1)]
    assert links_in(laptop, "SUPERSEDES") == []
    person = kinds_in(laptop, "Person")
    assert len(person) == 1 and (J1, person[0]) in links_in(laptop, "RECORDED_BY")


def test_a_judgment_with_no_evidence_and_no_card_writes_only_the_judgment(world):
    laptop = with_notes(world)
    assert sign(world, laptop, judgment_text(evidence=[], answer="unsure")).outcome == "accepted"
    assert links_in(laptop, "WEIGHED") == [] and links_in(laptop, "ANSWERS") == []


def test_a_second_judgment_of_the_line_replaces_the_first(world):
    laptop = with_notes(world)
    assert sign(world, laptop, judgment_text()).outcome == "accepted"
    out = sign(world, laptop, judgment_text(J2, answer="no", words="On second thought no.",
                                            replaces=J1))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "SUPERSEDES") == [(J2, J1)]
    assert kinds_in(laptop, "Judgment") == [J1, J2]


def test_the_judgment_must_fit_the_graph(world):
    laptop = with_notes(world)
    assert sign(world, laptop, judgment_text()).outcome == "accepted"
    cases = [
        (judgment_text(J1), "already taken"),
        (judgment_text("judgment-cloud-j9"), "judgment-laptop-"),  # the copy's name in the id
        (judgment_text(J2, line="line-laptop-none"), "no scoring line"),
        (judgment_text(J2, line=N1, evidence=[]), "no scoring line"),
        (judgment_text(J2, evidence=["researchnote-laptop-none"]), "no research note"),
        (judgment_text(J2, line=LN2, evidence=[LN1]), "no research note"),
        (judgment_text(J2, replaces="judgment-laptop-none"), "no judgment"),
        (judgment_text(J2, replaces=N2, evidence=[N1]), "no judgment"),
        (judgment_text(J2, line=LN2, replaces=J1), "not about scoring line"),
        (judgment_text(J2, card="card-laptop-none"), "no card"),
        (judgment_text(J2, card=N2, evidence=[N1]), "no card"),
    ]
    for text, why in cases:
        out = sign(world, laptop, text)
        assert out.outcome == "invalid" and why in out.reason, (why, out)
    add_card(laptop, CARD2, LN2, "Is this polished?")
    out = sign(world, laptop, judgment_text(J2, card=CARD2))  # a card of another line
    assert out.outcome == "invalid" and "not about scoring line" in out.reason
    assert sign(world, laptop, judgment_text(J2, line=LN2, card=CARD2)).outcome == "accepted"


def test_a_line_listed_in_any_event_version_is_taken_and_one_in_no_event_is_refused(world):
    laptop = with_notes(world)
    assert sign(world, laptop, event_text(EV2, lines=[L2], items_=[I1], replaces=EV1)).outcome == "accepted"
    assert sign(world, laptop, judgment_text(line=LN1)).outcome == "accepted"  # LN1 left the current event
    assert sign(world, laptop, judgment_text(J2, line=LN2)).outcome == "accepted"
    out = sign(world, laptop, judgment_text(J3, line="line-laptop-none"))
    assert out.outcome == "invalid" and "no scoring line" in out.reason


def test_no_event_means_no_judgment(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = sign(world, laptop, judgment_text(evidence=[]))
    assert out.outcome == "invalid" and "no scoring line" in out.reason


def test_a_helper_cannot_sign_a_judgment(world):
    laptop = with_notes(world)
    out = sign(world, laptop, judgment_text(person=L), person=L)
    assert out.outcome in ("refused", "invalid"), out
    assert "a helper cannot sign a judgment" in (getattr(out, "headline", "") + out.reason)
    assert kinds_in(laptop, "Judgment") == []


def test_another_persons_or_copys_statement_is_refused(world):
    laptop = with_notes(world)
    out = sign(world, laptop, judgment_text(person=NOOR))
    assert out.outcome in ("refused", "invalid") and "names another person" in out.headline
    out = sign(world, laptop, judgment_text(copy="cloud"))
    assert out.outcome in ("refused", "invalid")
    assert kinds_in(laptop, "Judgment") == []


def test_a_bad_or_moved_assertion_is_refused(world):
    laptop = with_notes(world)
    text = judgment_text()
    out = sign(world, laptop, text, assertion=world.sign(judgment_text(words="Another thing.")))
    assert out.outcome == "refused" and "passkey signature does not match" in out.headline
    bad = dict(world.sign(text), signature="AAAA")
    assert sign(world, laptop, text, assertion=bad).outcome == "refused"
    assert sign(world, laptop, text, credential="Zm9v").outcome == "refused"
    assert kinds_in(laptop, "Judgment") == []


def test_check_person_statement_checks_a_draft_and_saves_nothing(world):
    laptop = with_notes(world)
    before = len(laptop.own_records())
    assert laptop.check_person_statement(judgment_text()) == {"what": "judgment", "item": J1}
    with pytest.raises(DemoError, match="no scoring line"):
        laptop.check_person_statement(judgment_text(line="line-laptop-none"))
    assert len(laptop.own_records()) == before and kinds_in(laptop, "Judgment") == []


# ---- kinds a copy lacks -------------------------------------------------------------------------

def old_copy(tmp_path):
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", BEFORE)
    copy = Copy.open(root)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, JONATHAN, carrier)
    return root, owner, pk


def test_a_copy_without_the_judgment_kinds_refuses_in_one_line_and_takes_the_upgrade(tmp_path):
    root, owner, pk = old_copy(tmp_path)
    cred = passkeys.b64u_encode(pk.credential_id)

    def sign_with(gk, text):
        return gk.submit_person_statement(JONATHAN, text, pk.assertion(text.encode(), ORIGIN), cred)

    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        t1 = first()
        assert gk.submit_change(JONATHAN, t1, pk.assertion(t1.encode(), ORIGIN), cred).outcome == "accepted"
        assert sign_with(gk, event_text()).outcome == "accepted"  # the event itself works on the old kinds
        tagged = event.build_event(JONATHAN, "laptop", EV2, "Relate Hackathon", [SRC], [L1, L2], [I1], EV1,
                                   *DEADLINE, line_kinds={LN1: "judgment"})
        for text, word in ((judgment_text(), "Judgment"), (tagged, "LineKinds")):
            with pytest.raises(DemoError, match=f"this copy's kinds have no {word}"):
                gk.check_person_statement(text)
            out = sign_with(gk, text)
            assert out.outcome == "invalid" and f"this copy's kinds have no {word}" in out.reason
            assert "make the copy again" in out.reason and "\n" not in out.reason
        entries = len(gk.own_records())
        up = gk.upgrade_kinds(TEAM_FILE.read_bytes(), owner)
        assert up.outcome == "accepted", up
        assert "The newer kinds are in force: new kind" in up.reason  # the reason is cut short, so later kinds are not all shown
        assert sign_with(gk, tagged).outcome == "accepted"
        # no notes exist on this copy: the evidence is empty
        assert sign_with(gk, judgment_text(evidence=[])).outcome == "accepted"
        assert kinds_in(gk, "Judgment") == [J1] and kinds_in(gk, "LineKinds") != []
        assert len(gk.own_records()) == entries + 3
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        before = snap(gk)
    Gatekeeper.rebuild(root)
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert same_snapshot(snap(gk), before)


def test_a_copy_with_the_kinds_but_no_card_refuses_only_a_judgment_that_answers_one(tmp_path):
    text = TEAM_FILE.read_text()
    cut = text.replace('[kinds.Card]\nfields = ["at", "question"]\n', "").replace(
        'ASKS_ABOUT    = [["Card", "ScoringLine"]]\n', "").replace(
        'CARD_IN       = [["Card", "ResearchRun"]]\n', "").replace(
        'ANSWERS       = [["Judgment", "Card"], ["AskAnswer", "Ask"]]\n', 'ANSWERS       = [["AskAnswer", "Ask"]]\n').replace(
        '  ["ANSWERS", "Judgment", "Card"],\n', "").replace('Card = "Judgment"', "")
    path = tmp_path / "nocard.toml"
    path.write_text(cut)
    kinds = load_kinds(path)
    event.require_kinds(kinds, event.parse(judgment_text()))
    with pytest.raises(DemoError, match="no Card"):
        event.require_kinds(kinds, event.parse(judgment_text(card=CARD1)))


def test_a_copy_that_does_not_list_judgment_as_signed_refuses(tmp_path):
    text = TEAM_FILE.read_text().replace(', "LineKinds", "Judgment"]', ', "LineKinds"]')
    text = "".join(l for l in text.splitlines(keepends=True)
                   if not ('"Judgment"' in l and l.lstrip().startswith('["')))
    path = tmp_path / "unsigned-judgment.toml"
    path.write_text(text)
    with pytest.raises(DemoError, match="Judgment as signed"):
        event.require_kinds(load_kinds(path), event.parse(judgment_text()))


# ---- two copies, replay, waiting ---------------------------------------------------------------

def arrive(world, laptop, cloud, upto=None):
    sync_both(world, laptop, cloud)


def test_the_cloud_copy_takes_a_judgment_and_both_graphs_are_identical(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    with_notes_on(world, laptop)
    assert sign(world, laptop, judgment_text(card=CARD1)).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert kinds_in(cloud, "Judgment") == [J1] and kinds_in(cloud, "Refusal") == []
    assert same_snapshot(snap(laptop), snap(cloud))


def with_notes_on(world, laptop):
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    add_note(laptop, L, N1)
    add_note(laptop, L, N2, title="Another thing")
    add_card(laptop)


def test_the_same_record_arriving_twice_changes_nothing(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    with_notes_on(world, laptop)
    assert sign(world, laptop, judgment_text()).outcome == "accepted"
    sync_both(world, laptop, cloud)
    before = snap(cloud)
    assert cloud.receive(laptop.own_records()[-1]).outcome == "skipped"
    assert same_snapshot(snap(cloud), before)


def test_replay_at_start_and_rebuild_give_the_same_graph(world):
    laptop = with_notes(world)
    assert sign(world, laptop, judgment_text(card=CARD1)).outcome == "accepted"
    assert sign(world, laptop, judgment_text(J2, answer="no", words="No.", replaces=J1)).outcome == "accepted"
    before = snap(laptop)
    world.close_all()
    again = world.open(world.laptop)  # replays at start
    assert same_snapshot(snap(again), before)
    world.close_all()
    Gatekeeper.rebuild(world.laptop)
    rebuilt = world.open(world.laptop)
    assert same_snapshot(snap(rebuilt), before)


def test_a_judgment_that_arrives_before_what_its_writer_had_read_waits(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert cloud.receive(laptop.own_records()[0]).outcome == "received"
    record = forge(world, 2, judgment_text(evidence=[]), seen={"phone": 1})
    arrival = cloud.receive(record)
    assert arrival.outcome == "waiting" and arrival.waiting_for == (("phone", 1),)
    assert kinds_in(cloud, "Judgment") == []


def test_a_judgment_that_arrives_before_its_event_waits_and_is_taken_after(world, tmp_path):
    noor = Noor(world)
    third = init_copy(tmp_path / "third", "third", tmp_path / "owner.pub", TEAM_FILE)
    for p in sorted((world.cloud / "slips").glob("*.toml")):
        data = p.read_bytes()
        install_slip(Copy.open(third), data, keys.sign(world.owner, data))
    laptop, cloud, other = world.open(world.laptop), world.open(world.cloud), world.open(third)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert sign(world, laptop, event_text()).outcome == "accepted"
    idea_rec, event_rec = laptop.own_records()
    assert [cloud.receive(r).outcome for r in (idea_rec, event_rec)] == ["received"] * 2
    text = judgment_text("judgment-cloud-j1", evidence=[], person=NOOR, copy="cloud")
    assert noor.sign(world, cloud, text).outcome == "accepted"
    rec = cloud.own_records()[0]
    assert rec["seen"] == {"laptop": 2}
    assert other.receive(idea_rec).outcome == "received"
    assert other.receive(rec).outcome == "waiting"
    assert kinds_in(other, "Judgment") == [] and kinds_in(other, "Refusal") == []
    assert other.receive(event_rec).outcome == "received"
    assert other.receive(rec).outcome == "received"
    assert kinds_in(other, "Judgment") == ["judgment-cloud-j1"] and kinds_in(other, "Refusal") == []


def test_two_copies_that_each_judge_the_line_while_apart_keep_one_graph(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    noor = Noor(world)
    with_notes_on(world, laptop)
    sync_both(world, laptop, cloud)
    assert sign(world, laptop, judgment_text(evidence=[N1])).outcome == "accepted"
    assert noor.sign(world, cloud, judgment_text("judgment-cloud-j1", answer="no", words="No.",
                                                 evidence=[N2], person=NOOR, copy="cloud")).outcome == "accepted"
    sync_both(world, laptop, cloud)
    assert sorted(kinds_in(laptop, "Judgment")) == sorted(kinds_in(cloud, "Judgment")) == sorted([J1, "judgment-cloud-j1"])
    assert same_snapshot(snap(laptop), snap(cloud))
    assert kinds_in(laptop, "Refusal") == [] and kinds_in(cloud, "Refusal") == []


def test_a_hand_edited_judgment_record_is_refused_on_arrival(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    with_notes_on(world, laptop)
    sync_both(world, laptop, cloud)
    text = judgment_text()
    edited = text.replace("original", "originax")
    arrival = cloud.receive(forge(world, len(laptop.own_records()) + 1, edited, assertion=world.sign(text)))
    assert arrival.outcome == "refused", arrival
    assert "passkey signature does not match" in arrival.headline
    assert kinds_in(cloud, "Judgment") == []


def test_a_judgment_record_is_described_in_plain_words():
    plain = {"action": {"action": "person_statement", "statement": judgment_text(),
                        "assertion": dict(ASSERTION), "credential": "c"}}
    session._LINE_NAMES.pop(LN1, None)
    assert session.describe(plain) == "Jonathan answers a scoring line (yes)"
    session.describe({"action": {"action": "person_statement", "statement": event_text(),
                                 "assertion": dict(ASSERTION), "credential": "c"}})
    assert session.describe(plain) == f"Jonathan answers a scoring line: {session._LINE_NAMES[LN1]} (yes)"
    assert LN1 not in session.describe(plain)


def test_the_up_operation_signs_and_checks_a_judgment(world):
    laptop = with_notes(world)
    text = judgment_text()
    out = laptop.check_person_statement(text)
    assert out["what"] == "judgment"
    o = sign(world, laptop, text)
    assert o.outcome == "accepted" and o.item_id == J1
