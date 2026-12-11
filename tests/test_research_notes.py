"""Research notes (docs/research.md): the kind and its links, a signed change that cites notes
(`based_on`), two and three copies, and a copy made with the kinds before the notes.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks
work, not that a real passkey protects anyone. The command is tested in `test_research_command.py`."""

import json
from pathlib import Path

import pytest

import test_three_copies
from gatekeeper import cli, hooks, keys, passkeys, research, slips
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.changes import ChangeError, build_statement, parse_statement, require_fields, to_text
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.records import parse_entry
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync
from test_changes import C, HELPER_ALLOW, L, JONATHAN, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, links_in, second, snap
from test_event_statements import LN1, event_text
from test_demo_statements import sign as sign_statement
from test_three_copies import Trio

REPO = Path(__file__).resolve().parent.parent
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-research-notes.toml"  # the team kinds before research notes
V1, V2, IDEA = "version-laptop-v1", "version-laptop-v2", "idea-laptop-i1"
NOTE1, NOTE2 = "researchnote-laptop-n1", "researchnote-cloud-n2"
FIRST_TEXT = ('{"adds":["choice-laptop-backgroundsaver|version-laptop-v1|Background saver","choice-laptop-accountsignin|'
              'version-laptop-v1|Account sign-in","choice-laptop-copyalerts|choice-laptop-backgroundsaver|Copy alerts",'
              '"choice-laptop-history|version-laptop-v1|History"],"copy":"laptop","goes":[],"idea":'
              '"idea-laptop-i1","idea_title":"Clipboard","person":"jonathan","reason":"the first plan",'
              '"replaces":"","sentence":"an app saves everything you copy","stays":[],"version":"version-laptop-v1",'
              '"what":"change of mind"}')


def old_team_toml() -> bytes:
    return OLD_FILE.read_bytes()


def helper_slip_text(name, copy, public, lines, version=2) -> bytes:
    body = "".join(f'  "{a}",\n' for a in lines)
    return (f'helper = "{name}"\nversion = {version}\nkey = "{b64(public)}"\ncopy = "{copy}"\n'
            f"allow = [\n{body}]\n").encode()


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record hooks' lines and research notes."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES + research.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def add_note(gk, helper, note_id=NOTE1, **over):
    fields = {"title": "One thing working perfectly", "summary": "a thread: one feature done well beats many",
              "address": "https://example.org/thread", "sha256": "", "read": "2026-12-05"} | over
    out = gk.submit(helper, {"action": "add_item", "kind": "ResearchNote", "item_id": note_id, "fields": fields})
    assert out.outcome == "accepted", out
    return out


def with_idea(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    return laptop


def citing(*notes, **kw):
    return build_statement(JONATHAN, "laptop", V2, IDEA, "You paste earlier copies from the keyboard, not from an app.",
                           "iOS does not let an app read the clipboard in the background", V1, ("choice-laptop-history",),
                           ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin"),
                           [("choice-laptop-keyboardrow", V2, "Keyboard row")], based_on=notes, **kw)


def log_entries(root):
    return [parse_entry(line) for line in (Path(root) / "changes.jsonl").read_text().splitlines(keepends=True)]


# ---- the kinds file --------------------------------------------------------------------------

def test_the_newer_team_file_only_adds_to_the_one_before_research_notes():
    old = kinds_mod.loads(old_team_toml())
    new = load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert kindsupgrade.problems(new, old) != []
    later = {"LineKinds", "Check", "Card", "Judgment", "Overturn", "Session", "Ended", "Decided",
             "Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer", "Dependency", "Question", "Option", "Pick", "Raised",
             "TalkTurn", "Handout", "Message", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}  # the work list; room readings; the rights' kinds, the judgment's kinds (docs/judgment.md) and the sessions', decided and talk box's ones come after
    assert set(new.fields) - set(old.fields) - later == {"ResearchNote", "ResearchRun", "ResearchReport"}
    assert new.fields["ResearchNote"] == {"title", "summary", "address", "sha256", "read", "at"}
    for kind in old.fields:  # nothing on an existing kind changes
        assert new.fields[kind] == old.fields[kind]
    assert set(new.links) - set(old.links) - {"TAGS", "CHECKS", "CHECKED_IN", "ASKS_ABOUT", "CARD_IN", "JUDGES",
                                              "WEIGHED", "ANSWERS", "OVERTURNS", "REGISTERED", "ENDED", "DECIDED", "ABOUT", "ASKED", "ADDED", "CREATED", "ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS",
                                              "PICK_OF", "PICKED", "BECAME", "RESTED_ON", "RAISES", "RAISED_ON", "ASKED_FROM", "LISTED_BY", "ENDED_BY",
                                              "RESTS_ON", "HANDS", "SENT_TO", "ASKED_IN", "FOR", "MENTIONS", "DECIDED_IN", "ASKED_TEAM", "LED_TO", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"} == {"NOTED", "SUPPORTS", "CONTRADICTS", "CONCERNS", "BASED_ON", "RUN_OF",
                                               "STARTED_BY", "FOUND_IN", "REPORTS_ON"}
    assert new.links["REPLACES"] - old.links["REPLACES"] == {("ResearchNote", "ResearchNote"), ("Handout", "Handout")}
    assert new.links["NOTED"] == {("Agent", "ResearchNote"), ("Person", "ResearchNote")}
    for stance in research.STANCES:
        assert new.links[stance] == {("ResearchNote", t) for t in research.TARGETS} | {("ResearchNote", "Option")}
    assert new.links["BASED_ON"] == {("Version", "ResearchNote")}
    assert {l for l in new.signed_links - old.signed_links if not {"Judgment", "LineKinds", "Overturn", "Rights", "RightsLine", "RightsClass", "AskAnswer", "Question", "Option", "Pick"} & set(l)
            and l[0] not in {"PICKS", "BECAME", "ASKED_FROM", "LISTED_BY", "ENDED_BY"}} == {
        ("BASED_ON", "Version", "ResearchNote")}
    assert new.signed_kinds - old.signed_kinds == {"LineKinds", "Judgment", "Overturn", "Rights", "RightsLine", "RightsClass", "AskAnswer",
                                                      "Question", "Option", "Pick"}


def test_only_a_signed_change_writes_based_on_and_every_slip_line_for_notes_is_grantable():
    kinds = load_kinds(TEAM_FILE)
    assert ("BASED_ON", "Version", "ResearchNote") in kinds.signed_links
    assert "ResearchNote" not in kinds.signed_kinds
    with pytest.raises(slips.SlipError):
        slips.parse_grant("link Version BASED_ON ResearchNote", kinds)
    for line in research.SLIP_LINES:
        slips.parse_grant(line, kinds)  # each is a line a slip may hold
    assert not any("BASED_ON" in line for line in research.SLIP_LINES)
    assert len(research.SLIP_LINES) == 1 + 2 + 15 + 1 + len(research.CREW_SLIP_LINES) + len(research.SHELF_SLIP_LINES)
    assert research.SLIP_LINES[:3] == ("add ResearchNote (title, summary, address, sha256, read, at)",
                                       "link Agent NOTED ResearchNote", "link Person NOTED ResearchNote")
    assert research.SLIP_LINES[3:7] == tuple(f"link ResearchNote SUPPORTS {t}" for t in
                                             ("ScoringLine", "Choice", "Version", "Idea"))
    tail = len(research.CREW_SLIP_LINES) + len(research.SHELF_SLIP_LINES)   # the crew's lines, then the shelf's, end the list
    assert research.SLIP_LINES[-1 - tail] == "link ResearchNote REPLACES ResearchNote"
    assert research.SLIP_LINES[-tail:] == research.CREW_SLIP_LINES + research.SHELF_SLIP_LINES


def test_a_slip_granting_based_on_is_refused_when_signed_and_when_read(tmp_path):
    owner, _ = keys.generate_keypair()
    kinds = load_kinds(TEAM_FILE)
    _, pub = keys.generate_keypair()
    for lines in (["link Version BASED_ON ResearchNote"], ["add ResearchNote (title)", "link Version BASED_ON ResearchNote"]):
        path = tmp_path / "bad.toml"
        path.write_bytes(helper_slip_text("laptop-helper", "laptop", pub, lines, 1))
        with pytest.raises(slips.SlipError, match="BASED_ON"):
            slips.sign_slip(path, owner, kinds)  # signed: the owner's command refuses it
        path.with_name(path.name + ".sig").write_text(keys.sign(owner, path.read_bytes()) + "\n")
        with pytest.raises(slips.SlipError, match="BASED_ON"):
            slips.parse_slip(path.read_bytes(), kinds=kinds)  # read: a copy refuses it too


def test_the_may_note_checks_follow_the_kinds_and_the_slip(world):
    kinds = load_kinds(TEAM_FILE)
    with_lines = slips.parse_slip(helper_slip_text("h", "laptop", keys.generate_keypair()[1],
                                                   hooks.SLIP_LINES + research.SLIP_LINES), kinds=kinds)
    without = slips.parse_slip(helper_slip_text("h", "laptop", keys.generate_keypair()[1], hooks._HOOK_SLIP_LINES),
                               kinds=kinds)
    assert research.kinds_allow_notes(kinds) and research.slip_allows_notes(with_lines)
    assert research.may_note(kinds, with_lines)
    assert not research.slip_allows_notes(without) and not research.slip_allows_notes(None)
    assert not research.may_note(kinds, without)
    old = kinds_mod.loads(old_team_toml())
    assert not research.kinds_allow_notes(old) and not research.may_note(old, with_lines)


# ---- based_on in the statement ---------------------------------------------------------------

def test_a_statement_without_based_on_is_byte_for_byte_what_it_was():
    assert first() == FIRST_TEXT
    assert "based_on" not in json.loads(second())
    assert to_text(parse_statement(first())) == first()
    assert build_statement(JONATHAN, "laptop", V1, IDEA, "an app saves everything you copy", "the first plan", "", (), (), [
        ("choice-laptop-backgroundsaver", V1, "Background saver"), ("choice-laptop-accountsignin", V1, "Account sign-in"),
        ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver", "Copy alerts"),
        ("choice-laptop-history", V1, "History")], "Clipboard", based_on=()) == FIRST_TEXT


def test_based_on_builds_sorted_and_parses_back():
    text = citing("researchnote-laptop-b", "researchnote-cloud-a")
    assert json.loads(text)["based_on"] == ["researchnote-cloud-a", "researchnote-laptop-b"]
    st = parse_statement(text)
    assert st.based_on == ("researchnote-cloud-a", "researchnote-laptop-b")
    assert to_text(st) == text
    assert set(json.loads(text)) - set(json.loads(second())) == {"based_on"}


def with_based_on(value):
    d = json.loads(second())
    d["based_on"] = value
    return json.dumps(d, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("value", [
    ["researchnote-laptop-b", "researchnote-laptop-a"],       # unsorted
    [],                                                       # present and empty
    ["researchnote-laptop-a", "researchnote-laptop-a"],       # twice
    [f"researchnote-laptop-n{i:02}" for i in range(21)],      # more than 20
    ["not a valid id"], [""], ["a|b"], [5], "researchnote-laptop-a", None,
])
def test_a_bad_based_on_is_refused_by_the_parser(value):
    with pytest.raises(ChangeError):
        parse_statement(with_based_on(value))


def test_twenty_notes_are_the_most_and_the_builder_refuses_what_the_parser_would():
    ok = [f"researchnote-laptop-n{i:02}" for i in range(20)]
    assert parse_statement(citing(*ok)).based_on == tuple(ok)
    with pytest.raises(ChangeError):
        citing(*ok, "researchnote-laptop-n20")
    with pytest.raises(ChangeError):
        citing("researchnote-laptop-a", "researchnote-laptop-a")
    with pytest.raises(ChangeError):
        citing("not an id")


# ---- a change that cites notes ---------------------------------------------------------------

def test_a_change_citing_something_that_is_not_a_research_note_is_refused(world):
    laptop = with_idea(world)
    out = world.submit(laptop, citing("choice-laptop-backgroundsaver"))
    assert out.outcome == "invalid" and "choice-laptop-backgroundsaver is not a research note" in out.reason, out
    out = world.submit(laptop, citing("researchnote-laptop-nothing"))
    assert out.outcome == "invalid" and "researchnote-laptop-nothing is not a research note" in out.reason
    assert kinds_in(laptop, "Version") == [V1]


def test_a_change_citing_notes_is_accepted_and_writes_one_based_on_link_each(world):
    laptop = with_idea(world)
    add_note(laptop, L)
    add_note(laptop, L, NOTE2.replace("cloud", "laptop"), title="A second thread")
    n2 = NOTE2.replace("cloud", "laptop")
    out = world.submit(laptop, citing(n2, NOTE1))
    assert out.outcome == "accepted", out
    assert sorted(links_in(laptop, "BASED_ON")) == sorted([(V2, NOTE1), (V2, n2)])
    # a note nobody cites changes nothing about the plan, and a later change may cite it again
    add_note(laptop, L, "researchnote-laptop-n3", title="A third thread")
    third = build_statement(JONATHAN, "laptop", "version-laptop-v3", IDEA, "Keyboard row and a printed sheet.", "the sheet helps",
                            V2, ("choice-laptop-history", "choice-laptop-keyboardrow"), (), (),
                            based_on=(NOTE1,))
    assert world.submit(laptop, third).outcome == "accepted"
    assert len(links_in(laptop, "BASED_ON")) == 3


def test_replay_at_start_and_rebuild_keep_the_based_on_links(world):
    laptop = with_idea(world)
    add_note(laptop, L)
    assert world.submit(laptop, citing(NOTE1)).outcome == "accepted"
    before = snap(laptop)
    laptop.close()
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before) and links_in(laptop, "BASED_ON") == [(V2, NOTE1)]
    laptop.close()
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before) and links_in(laptop, "BASED_ON") == [(V2, NOTE1)]


def test_a_note_on_one_copy_cited_on_the_other_leaves_the_same_graph_on_both(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(cloud, C, "researchnote-cloud-n2")
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    sync(laptop, world.shared)  # the cloud's note reaches the laptop
    assert NOTE2 in kinds_in(laptop, "ResearchNote")
    assert world.submit(laptop, citing(NOTE2)).outcome == "accepted"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    assert links_in(cloud, "BASED_ON") == [(V2, NOTE2)]
    assert same_snapshot(snap(laptop), snap(cloud))
    laptop.close()
    cloud.close()
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


# ---- three copies: a note that has not arrived yet --------------------------------------------

@pytest.fixture
def trio(tmp_path, monkeypatch):
    def helper_slip(name, copy, public):
        return helper_slip_text(name, copy, public, list(dict.fromkeys([*HELPER_ALLOW, *hooks.SLIP_LINES, *research.SLIP_LINES])), 1)
    monkeypatch.setattr(test_three_copies, "helper_slip", helper_slip)
    (tmp_path / "t").mkdir()
    t = Trio(tmp_path / "t")
    yield t
    t.close()


def test_a_change_citing_a_note_this_copy_has_not_received_waits_and_is_taken_after_it_arrives(trio):
    first_text = build_statement("jonathan", "laptop", test_three_copies.V1, test_three_copies.IDEA, "copies are saved in an app",
                                 "the first plan", "", (), (), [("choice-laptop-backgroundsaver", test_three_copies.V1, "Background saver")],
                                 "Clipboard")
    trio.change("laptop", first_text)
    trio.export_all()
    test_three_copies.pull(trio.gk["phone"], trio.shared)
    note = "researchnote-phone-n1"
    trio.item("phone", "ResearchNote", note, title="A rival's demo", summary="they show one feature",
              address="https://example.org/x", sha256="", read="2026-12-05")
    trio.export_all()
    test_three_copies.pull(trio.gk["laptop"], trio.shared)  # the laptop reads the phone's note
    assert note in [i["id"] for i in trio.gk["laptop"].snapshot()["items"]]
    cites = build_statement("jonathan", "laptop", "version-laptop-v2", test_three_copies.IDEA, "One saver only.", "focus",
                            test_three_copies.V1, ("choice-laptop-backgroundsaver",), (), (), based_on=(note,))
    trio.change("laptop", cites)
    trio.export_all()
    laptop_records = trio.gk["laptop"].own_records()
    phone_records = trio.gk["phone"].own_records()
    viewer = trio.make("viewer")
    try:
        for rec in laptop_records[:-1]:
            assert viewer.receive(rec).outcome == "received"
        out = viewer.receive(laptop_records[-1])  # its writer had read the phone's note; this copy has not
        assert out.outcome == "waiting" and out.waiting_for and out.waiting_for[0][0] == "phone"
        assert "version-laptop-v2" not in [i["id"] for i in viewer.snapshot()["items"]]
        for rec in phone_records:
            assert viewer.receive(rec).outcome == "received"
        assert viewer.receive(laptop_records[-1]).outcome == "received"
        assert [(a, b) for a, t, b, *_ in viewer.snapshot()["links"] if t == "BASED_ON"] == [("version-laptop-v2", note)]
    finally:
        viewer.close()


def test_agents_and_stances_never_change_the_plan(world):
    laptop = with_idea(world)
    add_note(laptop, L)
    before = {i["id"] for i in snap(laptop)["items"] if "Version" in i["labels"]}
    for stance in research.STANCES:
        out = laptop.submit(L, {"action": "add_link", "link": stance, "from_id": NOTE1, "to_id": "choice-laptop-backgroundsaver"})
        assert out.outcome == "accepted", out
    assert {i["id"] for i in snap(laptop)["items"] if "Version" in i["labels"]} == before
    out = laptop.submit(L, {"action": "add_link", "link": "BASED_ON", "from_id": V1, "to_id": NOTE1})
    assert out.outcome != "accepted"  # no slip line grants it


# ---- a copy made with the kinds before the notes ----------------------------------------------

def test_an_older_copy_refuses_based_on_in_one_plain_line_and_takes_it_after_the_upgrade(tmp_path):
    old_file = tmp_path / "old-team.toml"
    old_file.write_bytes(old_team_toml())
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", old_file)
    copy = Copy.open(root)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, JONATHAN, carrier)
    cred = passkeys.b64u_encode(pk.credential_id)

    def sign_with(gk, text):
        return gk.submit_change(JONATHAN, text, pk.assertion(text.encode(), ORIGIN), cred)

    line = ("this copy's kinds have no ResearchNote, so it takes no change based on research notes; "
            "take the newer kinds file")
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert sign_with(gk, first()).outcome == "accepted"
        text = citing(NOTE1)
        with pytest.raises(ChangeError) as e:  # the page's draft and preview stop here, before any passkey is asked
            require_fields(parse_statement(text), gk.copy.kinds)
        assert str(e.value) == line
        with pytest.raises(ChangeError) as e:
            gk.preview_change(text)
        assert str(e.value) == line
        out = sign_with(gk, text)
        assert out.outcome == "invalid" and line in out.reason, out
        assert len(log_entries(root)) == 1
        up = gk.upgrade_kinds(TEAM_FILE.read_bytes(), owner)
        assert up.outcome == "accepted" and "ResearchNote" in gk.copy.kinds.fields and up.reason.startswith("The newer kinds are in force"), up
    # the helper's slip with the note lines can be installed once the upgrade is in force
    helper, helper_pub = keys.generate_keypair()
    hs = helper_slip_text(L, "laptop", helper_pub, hooks.SLIP_LINES + research.SLIP_LINES, 1)
    install_slip(Copy.open(root), hs, keys.sign(owner, hs))
    store_helper_key(Copy.open(root), L, helper)
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        add_note(gk, L)
        assert sign_with(gk, citing(NOTE1)).outcome == "accepted"
        assert links_in(gk, "BASED_ON") == [(V2, NOTE1)]
    Gatekeeper.rebuild(root)
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert links_in(gk, "BASED_ON") == [(V2, NOTE1)]


def test_a_copy_that_lacks_only_the_based_on_link_refuses_with_the_same_line(tmp_path):
    kinds = load_kinds(TEAM_FILE)
    text = TEAM_FILE.read_text().replace('BASED_ON      = [["Version", "ResearchNote"]]\n', "")
    text = text.replace('  ["BASED_ON", "Version", "ResearchNote"],\n', "")
    path = tmp_path / "no-based-on.toml"
    path.write_text(text)
    trimmed = load_kinds(path)
    assert kinds.links["BASED_ON"] and "BASED_ON" not in trimmed.links
    with pytest.raises(ChangeError, match="have no ResearchNote"):
        require_fields(parse_statement(citing(NOTE1)), trimmed)


def test_the_newer_team_file_only_adds_to_the_one_before_the_research_shelf():
    """The shelf's kinds and links (docs/research-shelf.md) only add; its slip lines are in `hooks.SLIP_LINES` and apart from the crew's."""
    old = kinds_mod.loads((Path(__file__).resolve().parent / "fixtures" / "team-before-research-shelf.toml").read_bytes())
    new = load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"ReportWriting", "ReportSection", "Quote", "Reading", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick"}   # NotesEdit is the Notes page's and the last five the pins' and the product drawing's, merged from main
    assert set(new.links) - set(old.links) == {"WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "NOTES_FROM", "WROTE_NOTES", "REPLIED", "PINNED_ON", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN"}   # the last two are the Notes page's
    assert new.links["ASKED_IN"] - old.links["ASKED_IN"] == {("ResearchReport", "TalkTurn"), ("ResearchRun", "TalkTurn")}
    assert new.links["RESTS_ON"] - old.links["RESTS_ON"] == {("TalkTurn", "ResearchReport")}
    assert new.links["PART_OF"] - old.links["PART_OF"] == {("ReportSection", "ReportWriting")}
    assert new.signed_kinds == old.signed_kinds and new.signed_links == old.signed_links
    for line in research.SHELF_SLIP_LINES:
        slips.parse_grant(line, new)
        assert line in hooks.SLIP_LINES and line not in research.CREW_SLIP_LINES
