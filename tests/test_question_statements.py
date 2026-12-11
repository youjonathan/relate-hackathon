"""Open questions in a signed change (docs/changes.md, "Questions"): the four keys `asks`, `options`,
`picks` and `rested_on`, every check, what one change writes, replay and rebuild, two and three
copies, the order-free rule, a copy whose kinds are the ones before the questions, and the slips.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks
work, not that a real passkey protects anyone."""

import json
from pathlib import Path

import pytest

import test_three_copies
from gatekeeper import cli, hooks, keys, passkeys, questions, research, slips
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.changes import ChangeError, build_statement, parse_statement, require_fields, to_text
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper
from test_changes import C, HELPER_ALLOW, L, JONATHAN, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, links_in, second, snap
from test_research_notes import FIRST_TEXT, NOTE1, add_note, helper_slip_text
from test_three_copies import IDEA, V1, Trio

REPO = Path(__file__).resolve().parent.parent
OLD_FILE = REPO / "tests" / "fixtures" / "team-before-questions.toml"  # the team kinds on main before questions
V2, V3 = "version-laptop-v2", "version-laptop-v3"
Q1, Q2 = "question-laptop-q1", "question-laptop-q2"
O1, O2, O3, O4 = ("option-laptop-o1", "option-laptop-o2", "option-laptop-o3", "option-laptop-o4")
SIGNIN, CAL, SHIFT = "choice-laptop-accountsignin", "choice-laptop-backgroundsaver", "choice-laptop-history"
TEXTS = "choice-laptop-keyboardrow"
TOP = (CAL, SIGNIN, SHIFT)  # the top-level parts of the first version
ASKS = [(Q1, SIGNIN, "Which paste flow?")]
OPTIONS = [(O1, Q1, "Keyboard row paste"), (O2, Q1, "Menu bar paste")]


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record hooks' lines and research notes."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES + research.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def asking(version=V2, replaces=V1, asks=ASKS, options=OPTIONS, stays=TOP, adds=(), goes=(), person=JONATHAN,
           copy="laptop", **kw):
    return build_statement(person, copy, version, IDEA, "Open question: which paste flow?", "we cannot decide",
                           replaces, stays, goes, adds, asks=asks, options=options, **kw)


def picking(version=V3, replaces=V2, picks=((Q1, O1, TEXTS, "evidence"),), rested_on=((Q1, NOTE1),),
            person=JONATHAN, copy="laptop", stays=TOP, adds=None, **kw):
    adds = [(TEXTS, version, "Keyboard row paste")] if adds is None else adds
    return build_statement(person, copy, version, IDEA, "Keyboard row paste: picked for Which paste flow?",
                           "people never read email on a phone", replaces, stays, (), adds, picks=picks,
                           rested_on=rested_on, **kw)


def asked(world):
    """A laptop with the first version, a research note and the change that asks the question."""
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(laptop, L)
    out = world.submit(laptop, asking())
    assert out.outcome == "accepted", out
    return laptop


def fields_of(gk, item_id):
    return next(i["fields"] for i in snap(gk)["items"] if i["id"] == item_id)


def with_key(text, key, value, drop=()):
    d = json.loads(text)
    d[key] = value
    for k in drop:
        del d[k]
    return passkeys.canonical_statement(d).decode()


# ---- an old statement is what it was ----------------------------------------------------------

def test_a_statement_without_the_keys_is_byte_for_byte_what_it_was():
    assert first() == FIRST_TEXT
    assert build_statement(JONATHAN, "laptop", V1, "idea-laptop-i1", "an app saves everything you copy", "the first plan", "", (), (), [
        (CAL, V1, "Background saver"), (SIGNIN, V1, "Account sign-in"), ("choice-laptop-copyalerts", CAL, "Copy alerts"),
        (SHIFT, V1, "History")], "Clipboard", asks=(), options=(), picks=(), rested_on=()) == FIRST_TEXT
    d = json.loads(second())
    assert not {"asks", "options", "picks", "rested_on"} & set(d)
    st = parse_statement(second())
    assert (st.asks, st.options, st.picks, st.rested_on) == ((), (), (), ())
    assert to_text(st) == second()


# ---- the statement: building and parsing -------------------------------------------------------

def test_the_four_keys_build_sorted_and_parse_back_equal():
    # asking, with a question about the whole product and one under a part, options given unsorted
    text = asking(asks=[(Q2, "", "Which colour?"), (Q1, SIGNIN, "Which paste flow?")],
                  options=[(O4, Q2, "Blue"), (O2, Q1, "Menu bar paste"), (O3, Q2, "Green"), (O1, Q1, "Keyboard row paste")])
    d = json.loads(text)
    assert d["asks"] == sorted(d["asks"]) and d["options"] == sorted(d["options"])
    assert d["asks"][0] == f"{Q1}|{SIGNIN}|Which paste flow?" and d["asks"][1] == f"{Q2}||Which colour?"
    assert "picks" not in d and "rested_on" not in d
    st = parse_statement(text)
    assert st.asks == (questions.Ask(Q1, SIGNIN, "Which paste flow?"), questions.Ask(Q2, "", "Which colour?"))
    assert questions.Offer(O3, Q2, "Green") in st.options
    assert to_text(st) == text
    # a pick and its notes
    notes = ("researchnote-laptop-b", NOTE1)
    text = picking(rested_on=[(Q1, n) for n in notes])
    d = json.loads(text)
    assert d["picks"] == [f"{Q1}|{O1}|{TEXTS}|evidence"] and d["rested_on"] == sorted(f"{Q1}|{n}" for n in notes)
    st = parse_statement(text)
    assert st.picks == (questions.Pick(Q1, O1, TEXTS, "evidence"),)
    assert st.rested_on == tuple(questions.Rest(Q1, n) for n in sorted(notes))
    assert to_text(st) == text
    best = parse_statement(picking(picks=((Q1, O1, TEXTS, "best call"),), rested_on=()))
    assert best.picks[0].rested == "best call" and best.rested_on == ()
    assert set(d) - set(json.loads(asking())) == {"picks", "rested_on"}


def test_a_title_may_hold_a_bar_and_a_pick_id_is_worked_out():
    st = parse_statement(asking(asks=[(Q1, "", "A | B?")], options=[(O1, Q1, "x | y"), (O2, Q1, "z")]))
    assert st.asks[0].title == "A | B?" and st.options[0].title == "x | y"
    assert questions.pick_item_id("laptop", V3, Q1) == questions.pick_item_id("laptop", V3, Q1)
    assert questions.pick_item_id("laptop", V3, Q1) != questions.pick_item_id("laptop", V3, Q2)
    assert questions.pick_item_id("laptop", V3, Q1) != questions.pick_item_id("laptop", V2, Q1)
    pid = questions.pick_item_id("laptop", V3, Q1)
    import hashlib
    assert pid == "pick-laptop-" + hashlib.sha256(f"{V3}|{Q1}".encode()).hexdigest()[:16]


def many(n):
    return [(f"option-laptop-m{i:02d}", Q1, f"Option {i}") for i in range(n)]


BAD = [
    ("an empty title", lambda: asking(asks=[(Q1, SIGNIN, "")]), "empty"),
    ("a blank title", lambda: asking(asks=[(Q1, SIGNIN, "  ")]), "empty"),
    ("a title over 200 characters", lambda: asking(asks=[(Q1, SIGNIN, "x" * 201)]), "too long"),
    ("a title with a control character", lambda: asking(asks=[(Q1, SIGNIN, "a\nb")]), "control character"),
    ("an option title with a control character", lambda: asking(options=[(O1, Q1, "a\tb"), (O2, Q1, "c")]), "control"),
    ("an option title over 200 characters", lambda: asking(options=[(O1, Q1, "x" * 201), (O2, Q1, "c")]), "too long"),
    ("a question id without the copy's name", lambda: asking(asks=[("question-cloud-q1", "", "T")],
                                                            options=[(O1, "question-cloud-q1", "a"), (O2, "question-cloud-q1", "b")]),
     "must be question-laptop-"),
    ("an option id without the copy's name", lambda: asking(options=[("option-cloud-o1", Q1, "a"), (O2, Q1, "b")]),
     "must be option-laptop-"),
    ("a question id that is no valid id", lambda: asking(asks=[("Question X", "", "T")]), "not a valid id"),
    ("a duplicate entry", lambda: parse_statement(with_key(asking(), "asks", [f"{Q1}||T", f"{Q1}||T"])), "twice"),
    ("one id for a question and an option", lambda: asking(asks=[(O1, "", "T")], options=[(O1, O1, "a"), (O2, O1, "b")]),
     "must be question-laptop-"),
    ("an option id used for a part", lambda: asking(options=[(O1, Q1, "a"), (O2, Q1, "b")], adds=[(O1, V2, "Clash")]),
     "one id for two things"),
    ("a question asked with one option", lambda: asking(options=[(O1, Q1, "a")]), "fewer than 2 options"),
    ("a question asked with no option", lambda: asking(options=[]), "fewer than 2 options"),
    ("13 options for one question", lambda: asking(options=many(13)), "at most 12"),
    ("a pick of a question asked in the same statement",
     lambda: asking(picks=[(Q1, O1, TEXTS, "best call")], adds=[(TEXTS, V2, "T")]), "asked in this change"),
    ("a pick of an option offered in the same statement",
     lambda: asking(asks=[], options=[(O1, "question-laptop-old", "a")], picks=[("question-laptop-old", O1, TEXTS, "best call")],
                    adds=[(TEXTS, V2, "T")]), "offered in this change"),
    ("a pick whose part is not added here", lambda: picking(picks=((Q1, O1, SIGNIN, "evidence"),)), "not a new part"),
    ("two picks for one question",
     lambda: picking(picks=((Q1, O1, TEXTS, "best call"), (Q1, O2, "choice-laptop-more", "best call")), rested_on=(),
                     adds=[(TEXTS, V3, "a"), ("choice-laptop-more", V3, "b")]), "picked twice"),
    ("a made part for two picks",
     lambda: picking(picks=((Q1, O1, TEXTS, "best call"), (Q2, O3, TEXTS, "best call")), rested_on=()), "two picks"),
    ("a pick rested on something else", lambda: picking(picks=((Q1, O1, TEXTS, "hunch"),)), "'evidence' or on 'best call'"),
    ("an evidence pick with no note", lambda: picking(rested_on=()), "at least one research note"),
    ("a best call pick with a note", lambda: picking(picks=((Q1, O1, TEXTS, "best call"),)), "best call"),
    ("notes for a question that is not picked", lambda: picking(rested_on=((Q1, NOTE1), (Q2, NOTE1))), "does not pick"),
    ("more than 20 notes", lambda: picking(rested_on=[(Q1, f"researchnote-laptop-n{i:02d}") for i in range(21)]), "at most 20"),
    ("a note listed twice", lambda: parse_statement(with_key(picking(), "rested_on", [f"{Q1}|{NOTE1}", f"{Q1}|{NOTE1}"])),
     "twice"),
    ("an entry that is not a pick", lambda: parse_statement(with_key(picking(), "picks", ["a|b"])), "each pick is"),
    ("an entry that is not a rest", lambda: parse_statement(with_key(picking(), "rested_on", ["a"])), "each rested_on is"),
    ("an entry that is not an ask", lambda: parse_statement(with_key(asking(), "asks", ["a"])), "each ask is"),
    ("an unsorted list", lambda: parse_statement(with_key(asking(), "options",
                                                           sorted(json.loads(asking())["options"], reverse=True))), "sorted"),
]


@pytest.mark.parametrize("what,make,line", BAD, ids=[b[0] for b in BAD])
def test_every_malformed_entry_is_refused_in_plain_words(what, make, line):
    with pytest.raises(ChangeError, match=line):
        make()


@pytest.mark.parametrize("key", ["asks", "options", "picks", "rested_on"])
@pytest.mark.parametrize("value", [[], "x"])
def test_a_key_that_is_present_and_empty_is_not_a_statement(key, value):
    with pytest.raises(ChangeError):
        parse_statement(with_key(picking(), key, value))


def test_twenty_notes_and_twelve_options_are_the_most():
    notes = [(Q1, f"researchnote-laptop-n{i:02d}") for i in range(20)]
    assert len(parse_statement(picking(rested_on=notes)).rested_on) == 20
    assert len(parse_statement(asking(options=many(12))).options) == 12


# ---- the kinds check ---------------------------------------------------------------------------

def test_the_newer_team_file_only_adds_to_the_one_on_main_before_the_questions():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert set(new.fields) - set(old.fields) == {"Question", "Option", "Pick", "Dependency", "Raised", "Session", "Ended", "Decided",
                                                       "Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer",
                                                       "TalkTurn", "Handout", "Message", "TestRun", "Room", "Taking", "RunChange", "SignIn", "GiveBack", "NotesEdit", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick", "ReportWriting", "ReportSection", "Quote", "Reading"}  # room readings, the work list; the last eight come from the listeners and rights builds  # the dependency's comes from the already-built build, the raise from the raised clash
    assert set(new.links) - set(old.links) == {"ASKS", "ASKED_UNDER", "OPTION_OF", "OFFERS_OPTION", "PICKS", "PICK_OF",
                                              "PICKED", "BECAME", "RESTED_ON", "ADDED", "CREATED", "RAISES", "RAISED_ON", "ASKED_FROM",
                                              "REGISTERED", "ENDED", "DECIDED", "ABOUT", "ASKED", "LISTED_BY", "ENDED_BY",
                                              "RESTS_ON", "HANDS", "SENT_TO", "ASKED_IN", "FOR", "MENTIONS", "DECIDED_IN", "ASKED_TEAM", "LED_TO", "READ_ROOM", "TAKES", "CHANGES_RUN", "RUNS_UNDER", "TO_SIGNIN", "GIVES_BACK", "RETURNS", "GAVE_BACK", "CARRIES", "WROTE_NOTES", "NOTES_FROM", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN", "WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}
    assert new.fields["Pick"] == {"at", "rested"} and new.fields["Question"] == {"title", "at"}
    assert ("Work", "Option") in new.links["SERVES"] and ("ResearchNote", "Option") in new.links["SUPPORTS"]
    for link in ("CONTRADICTS", "CONCERNS"):
        assert ("ResearchNote", "Option") in new.links[link]
    assert {"Question", "Option", "Pick"} <= new.signed_kinds
    assert {("ASKS", "Version", "Question"), ("ASKED_UNDER", "Question", "Choice"), ("OPTION_OF", "Option", "Question"),
            ("OFFERS_OPTION", "Version", "Option"), ("PICKS", "Version", "Pick"), ("PICK_OF", "Pick", "Question"),
            ("PICKED", "Pick", "Option"), ("BECAME", "Pick", "Choice"), ("RESTED_ON", "Pick", "ResearchNote")} <= new.signed_links
    assert not {("SERVES", "Work", "Option"), ("SUPPORTS", "ResearchNote", "Option")} & new.signed_links


def test_no_slip_grants_the_new_signed_kinds_and_links_and_a_helper_may_serve_and_support_an_option():
    kinds = load_kinds(TEAM_FILE)
    for line in ("add Question (title, at)", "add Option (title, at)", "add Pick (at, rested)",
                 "link Pick PICKED Option", "link Version ASKS Question", "link Question ASKED_UNDER Choice",
                 "link Option OPTION_OF Question", "link Version OFFERS_OPTION Option", "link Version PICKS Pick",
                 "link Pick PICK_OF Question", "link Pick BECAME Choice", "link Pick RESTED_ON ResearchNote"):
        with pytest.raises(slips.SlipError):
            slips.parse_grant(line, kinds)
    for line in ("link Work SERVES Option", "link ResearchNote SUPPORTS Option", "link ResearchNote CONTRADICTS Option",
                 "link ResearchNote CONCERNS Option"):
        slips.parse_grant(line, kinds)


def test_a_copy_made_with_the_kinds_on_main_refuses_each_key_in_one_plain_line_and_takes_them_after_the_upgrade(tmp_path):
    old_file = tmp_path / "old-team.toml"
    old_file.write_bytes(OLD_FILE.read_bytes())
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

    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert "Question" not in gk.copy.kinds.fields
        assert sign_with(gk, first()).outcome == "accepted"
        lines = set()
        for text in (asking(), picking(), picking(picks=((Q1, O1, TEXTS, "best call"),), rested_on=()),
                     build_statement(JONATHAN, "laptop", V2, IDEA, "s", "r", V1, TOP, (), (), options=[(O3, Q1, "x")])):
            with pytest.raises(ChangeError) as e:  # the page's draft and preview stop here, before any passkey is asked
                require_fields(parse_statement(text), gk.copy.kinds)
            lines.add(str(e.value))
            assert str(e.value).startswith("this copy's kinds have no Question, so it takes no change that ")
            assert str(e.value).endswith("take the newer kinds file") and "\n" not in str(e.value)
            with pytest.raises(ChangeError) as e2:
                gk.preview_change(text)
            assert str(e2.value) in lines
            out = sign_with(gk, text)  # and the record is refused on arrival the same way
            assert out.outcome == "invalid" and str(e.value) in out.reason, out
        assert len(lines) == 3  # asking, offering and picking each name what they do
        up = gk.upgrade_kinds(TEAM_FILE.read_bytes(), owner)
        assert up.outcome == "accepted", up
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert sign_with(gk, asking()).outcome == "accepted"
        assert kinds_in(gk, "Question") == [Q1]
    Gatekeeper.rebuild(root)
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert kinds_in(gk, "Question") == [Q1] and kinds_in(gk, "Option") == [O1, O2]


# ---- confirming a change that asks, offers and picks ------------------------------------------

def test_a_change_that_asks_writes_the_questions_and_options_and_the_links(world):
    laptop = asked(world)
    assert kinds_in(laptop, "Question") == [Q1] and kinds_in(laptop, "Option") == [O1, O2] and kinds_in(laptop, "Pick") == []
    assert links_in(laptop, "ASKS") == [(V2, Q1)] and links_in(laptop, "ASKED_UNDER") == [(Q1, SIGNIN)]
    assert sorted(links_in(laptop, "OPTION_OF")) == [(O1, Q1), (O2, Q1)]
    assert sorted(links_in(laptop, "OFFERS_OPTION")) == [(V2, O1), (V2, O2)]
    at = fields_of(laptop, V2)["at"]
    assert fields_of(laptop, Q1) == {"title": "Which paste flow?", "at": at, "created_by": "jonathan"}
    assert fields_of(laptop, O1)["title"] == "Keyboard row paste" and fields_of(laptop, O1)["at"] == at
    out = world.submit(laptop, build_statement(JONATHAN, "laptop", V3, IDEA, "More options.", "one more way", V2, TOP, (), (),
                                               options=[(O3, Q1, "Share sheet paste")]))
    assert out.outcome == "accepted", out
    assert sorted(links_in(laptop, "OPTION_OF")) == [(O1, Q1), (O2, Q1), (O3, Q1)]
    assert (V3, O3) in links_in(laptop, "OFFERS_OPTION")
    assert links_in(laptop, "ASKS") == [(V2, Q1)]  # the later change asks nothing


def test_a_question_about_the_whole_product_has_no_part(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = world.submit(laptop, asking(asks=[(Q1, "", "Which paste flow?")]))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "ASKED_UNDER") == []


def test_a_question_may_be_about_a_part_the_same_change_adds(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = world.submit(laptop, asking(asks=[(Q1, "choice-laptop-new", "Which paste flow?")], adds=[("choice-laptop-new", V2, "Paste")]))
    assert out.outcome == "accepted", out
    assert links_in(laptop, "ASKED_UNDER") == [(Q1, "choice-laptop-new")]


def test_a_pick_writes_one_pick_with_its_links_and_the_note_it_rested_on(world):
    laptop = asked(world)
    out = world.submit(laptop, picking())
    assert out.outcome == "accepted", out
    pid = questions.pick_item_id("laptop", V3, Q1)
    assert kinds_in(laptop, "Pick") == [pid]
    assert fields_of(laptop, pid) == {"at": fields_of(laptop, V3)["at"], "rested": "evidence", "created_by": "jonathan"}
    assert links_in(laptop, "PICKS") == [(V3, pid)] and links_in(laptop, "PICK_OF") == [(pid, Q1)]
    assert links_in(laptop, "PICKED") == [(pid, O1)] and links_in(laptop, "BECAME") == [(pid, TEXTS)]
    assert links_in(laptop, "RESTED_ON") == [(pid, NOTE1)]
    assert fields_of(laptop, TEXTS)["title"] == "Keyboard row paste"
    assert links_in(laptop, "PART_OF").count((TEXTS, V3)) == 1


def test_a_best_call_pick_writes_no_note_link(world):
    laptop = asked(world)
    out = world.submit(laptop, picking(picks=((Q1, O2, TEXTS, "best call"),), rested_on=()))
    assert out.outcome == "accepted", out
    pid = questions.pick_item_id("laptop", V3, Q1)
    assert fields_of(laptop, pid)["rested"] == "best call"
    assert links_in(laptop, "RESTED_ON") == [] and links_in(laptop, "PICKED") == [(pid, O2)]


def test_a_pick_of_a_question_that_already_has_a_pick_is_taken_on_arrival_the_drafting_checks_it(world):
    laptop = asked(world)
    assert world.submit(laptop, picking()).outcome == "accepted"
    again = picking(version="version-laptop-v4", replaces=V3, stays=(*TOP, TEXTS), picks=((Q1, O2, "choice-laptop-email", "best call"),),
                    rested_on=(), adds=[("choice-laptop-email", "version-laptop-v4", "Menu bar paste")])
    assert world.submit(laptop, again).outcome == "accepted"
    assert len(kinds_in(laptop, "Pick")) == 2


def test_replay_at_start_and_rebuild_keep_the_questions_and_picks(world):
    laptop = asked(world)
    assert world.submit(laptop, picking()).outcome == "accepted"
    before = snap(laptop)
    laptop.close()
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)
    laptop.close()
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)
    assert len(links_in(laptop, "PICKED")) == 1 and len(links_in(laptop, "RESTED_ON")) == 1


def test_a_second_copy_that_syncs_ends_with_the_same_graph(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(laptop, L)
    assert world.submit(laptop, asking()).outcome == "accepted"
    assert world.submit(laptop, picking()).outcome == "accepted"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    assert kinds_in(cloud, "Pick") == kinds_in(laptop, "Pick") and len(kinds_in(cloud, "Question")) == 1
    assert same_snapshot(snap(laptop), snap(cloud))
    laptop.close()
    cloud.close()
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


# ---- what the graph must say -------------------------------------------------------------------

def refused(world, laptop, text, line):
    out = world.submit(laptop, text)
    assert out.outcome == "invalid" and line in out.reason, out
    return out


def test_the_graph_checks(world):
    laptop = asked(world)
    # an option for a question that is neither asked here nor in the graph
    refused(world, laptop, build_statement(JONATHAN, "laptop", V3, IDEA, "s", "r", V2, TOP, (), (),
                                           options=[(O3, "question-laptop-nothing", "x")]),
            "there is no question question-laptop-nothing here to offer an option to")
    # an option id already taken
    refused(world, laptop, build_statement(JONATHAN, "laptop", V3, IDEA, "s", "r", V2, TOP, (), (),
                                           options=[(O1, Q1, "x")]), f"id {O1} is already taken")
    # a question id already taken
    refused(world, laptop, asking(version=V3, replaces=V2, asks=[(Q1, "", "T")], options=[(O3, Q1, "a"), (O4, Q1, "b")]),
            f"id {Q1} is already taken")
    # a question about a part that is dropped, that is not here, or is not a part
    refused(world, laptop, asking(version=V3, replaces=V2, asks=[(Q2, CAL, "T")], options=[(O3, Q2, "a"), (O4, Q2, "b")],
                                  stays=(SIGNIN, SHIFT), goes=(CAL,)), f"part {CAL} is not in this version")
    refused(world, laptop, asking(version=V3, replaces=V2, asks=[(Q2, "choice-laptop-nothing", "T")],
                                  options=[(O3, Q2, "a"), (O4, Q2, "b")]), "there is no part choice-laptop-nothing here")
    # a pick of something that is no question; of an option that is no option; of another question's option
    refused(world, laptop, picking(picks=((SIGNIN, O1, TEXTS, "evidence"),), rested_on=((SIGNIN, NOTE1),)),
            f"there is no question {SIGNIN} here to pick")
    refused(world, laptop, picking(picks=((Q1, SIGNIN, TEXTS, "evidence"),)), f"{SIGNIN} is not an option of question {Q1}")
    other = asking(version=V3, replaces=V2, asks=[(Q2, "", "Which colour?")], options=[(O3, Q2, "Blue"), (O4, Q2, "Green")])
    assert world.submit(laptop, other).outcome == "accepted"
    refused(world, laptop, picking(version="version-laptop-v4", replaces=V3, adds=[(TEXTS, "version-laptop-v4", "T")],
                                   stays=(*TOP,), picks=((Q1, O3, TEXTS, "best call"),), rested_on=()),
            f"{O3} is not an option of question {Q1}")
    # a note that is not a research note, and one that is not here
    refused(world, laptop, picking(version="version-laptop-v4", replaces=V3, rested_on=((Q1, SIGNIN),)),
            f"{SIGNIN} is not a research note here")
    refused(world, laptop, picking(version="version-laptop-v4", replaces=V3, rested_on=((Q1, "researchnote-laptop-nope"),)),
            "researchnote-laptop-nope is not a research note here")
    assert kinds_in(laptop, "Pick") == [] and kinds_in(laptop, "Version") == [V1, V2, V3]


def test_the_preview_and_the_draft_checks_refuse_the_same_lines(world):
    laptop = asked(world)
    bad = picking(picks=((Q1, SIGNIN, TEXTS, "evidence"),))
    with pytest.raises(ChangeError, match="is not an option of question"):
        laptop.preview_change(bad)
    st = parse_statement(bad)
    from gatekeeper import changes
    with pytest.raises(ChangeError, match="is not an option of question"):
        laptop._call(lambda: changes.check_facts(st, laptop._store.change_facts(st), "laptop"))


def test_a_pick_resting_on_a_note_this_copy_refused_is_taken_and_holds_only_the_notes_it_has(tmp_path):
    world = World(tmp_path)  # only the laptop helper may write notes; the cloud helper's slip does not grant them
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], hooks.SLIP_LINES + research.SLIP_LINES)
    for root in (world.laptop, world.cloud):
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud, TamperedGatekeeper)
    assert world.submit(laptop, first()).outcome == "accepted"
    add_note(laptop, L)
    assert world.submit(laptop, asking()).outcome == "accepted"
    out = cloud.submit(C, {"action": "add_item", "kind": "ResearchNote", "item_id": "researchnote-cloud-bad",
                           "fields": {"title": "t", "summary": "s", "address": "a", "sha256": "", "read": "2026-12-05"}})
    assert out.outcome == "accepted", out
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    assert "researchnote-cloud-bad" not in kinds_in(laptop, "ResearchNote")  # refused on arrival
    text = picking(rested_on=((Q1, NOTE1), (Q1, "researchnote-cloud-bad")))
    assert world.submit(laptop, text).outcome == "accepted"
    assert links_in(laptop, "RESTED_ON") == [(questions.pick_item_id("laptop", V3, Q1), NOTE1)]
    before = snap(laptop)
    laptop.close()
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)
    world.close_all()


# ---- three copies: waiting, and the order-free rule -------------------------------------------

@pytest.fixture
def trio(tmp_path, monkeypatch):
    def helper_slip(name, copy, public):
        return helper_slip_text(name, copy, public, list(dict.fromkeys([*HELPER_ALLOW, *hooks.SLIP_LINES, *research.SLIP_LINES])), 1)
    monkeypatch.setattr(test_three_copies, "helper_slip", helper_slip)
    (tmp_path / "t").mkdir()
    t = Trio(tmp_path / "t")
    yield t
    t.close()


def settle(trio):
    """Every copy pulls every other's records, twice over."""
    for _ in range(2):
        trio.export_all()
        for c in test_three_copies.COPIES:
            trio.pull(c)


def start(trio):
    trio.change("laptop", first())
    trio.item("laptop", "ResearchNote", NOTE1, title="t", summary="s", address="a", sha256="", read="2026-12-05")
    trio.change("laptop", asking())
    settle(trio)


def matthew_picks(option=O2, part="choice-cloud-email", version="version-cloud-v3", **kw):
    return picking(version=version, replaces=V2, picks=((Q1, option, part, "best call"),), rested_on=(), person="matthew",
                   copy="cloud", adds=[(part, version, "Menu bar paste")], **kw)


def test_a_pick_whose_question_has_not_arrived_waits_and_is_taken_once_it_has(trio):
    trio.change("laptop", first())
    trio.change("laptop", asking())
    trio.export_all()
    trio.pull("cloud")
    trio.change("cloud", matthew_picks())  # Matthew has read Jonathan's asking change
    trio.export_all()
    laptop_records = trio.gk["laptop"].own_records()
    cloud_records = trio.gk["cloud"].own_records()
    viewer = trio.make("viewer")
    try:
        out = viewer.receive(cloud_records[-1])
        assert out.outcome == "waiting" and out.waiting_for and out.waiting_for[0][0] == "laptop"
        assert "version-cloud-v3" not in [i["id"] for i in viewer.snapshot()["items"]]
        for rec in laptop_records:
            assert viewer.receive(rec).outcome == "received"
        assert viewer.receive(cloud_records[-1]).outcome == "received"
        assert [(a, b) for a, t, b, *_ in viewer.snapshot()["links"] if t == "PICKED"] == [
            (questions.pick_item_id("cloud", "version-cloud-v3", Q1), O2)]
    finally:
        viewer.close()


def test_two_copies_that_pick_the_same_question_while_apart_hold_both_picks_and_agree(trio):
    start(trio)
    trio.change("laptop", picking())  # Jonathan picks the keyboard row flow, on the laptop
    trio.change("cloud", matthew_picks())  # Matthew picks the email link, on the cloud, not having seen Jonathan's
    settle(trio)
    want = sorted([questions.pick_item_id("laptop", V3, Q1), questions.pick_item_id("cloud", "version-cloud-v3", Q1)])
    for c in test_three_copies.COPIES:
        assert sorted(i["id"] for i in trio.gk[c].snapshot()["items"] if "Pick" in i["labels"]) == want, c
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["cloud"].snapshot())
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["phone"].snapshot())
    for c in test_three_copies.COPIES:
        trio.gk[c].close()
    assert cli.main(["compare", str(trio.dirs["laptop"]), str(trio.dirs["cloud"])]) == 0
    assert cli.main(["compare", str(trio.dirs["laptop"]), str(trio.dirs["phone"])]) == 0


def test_an_option_offered_on_one_copy_to_a_question_the_other_picked_meanwhile_is_taken_on_both(trio):
    start(trio)
    trio.change("cloud", matthew_picks())
    trio.change("laptop", build_statement(JONATHAN, "laptop", V3, IDEA, "A third way.", "someone suggested a phone call", V2, TOP, (), (),
                                          options=[(O3, Q1, "Share sheet paste")]))
    settle(trio)
    for c in ("laptop", "cloud"):
        snapshot = trio.gk[c].snapshot()
        assert O3 in [i["id"] for i in snapshot["items"]], c
        assert (O3, "OPTION_OF", Q1) in [tuple(l[:3]) for l in snapshot["links"]], c
        assert len([i for i in snapshot["items"] if "Pick" in i["labels"]]) == 1, c
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["cloud"].snapshot())
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["phone"].snapshot())


# ---- the command -------------------------------------------------------------------------------

def test_the_command_with_no_subcommand_prints_usage_and_an_unknown_one_is_one_error_line(capsys):
    assert questions.main([]) == 1
    out = capsys.readouterr()
    assert out.out.startswith("usage: python -m gatekeeper.questions") and out.out.count("\n") == 1
    assert questions.main(["zap"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error:") and err.count("\n") == 1
