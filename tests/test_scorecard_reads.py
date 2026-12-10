"""The scorecard on `GET /api/research` (docs/research.md, "The scorecard") and the tags on `GET /api/event`, on real copies
built through the gatekeeper: a person's event with tagged scoring lines, the helpers' Checks and Cards, notes of the crew's
Agents and a person's signed Judgments. Also what `python -m gatekeeper research` and `./try` print of it, the Graph leaving
out the crew's Agents (docs/crew.md) and, in one test, the real JSON fed to the Research and Event screens.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import event, hooks, keys, passkeys, research, researchstate, trycmd
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.event import build_event, build_judgment
from gatekeeper.pagedata import PageData
from test_always_on import ENV
from test_changes import L, JONATHAN, ORIGIN, World, b64, first, snap
from test_demo_statements import sign as sign_statement
from test_event_statements import DEADLINE, EV1, I1, SRC, event_text
from test_pageserver import run_app
from test_research_notes import helper_slip_text, old_team_toml
from test_screen_event import SCREEN as EVENT_SCREEN
from test_screen_event import text as screen_text

ROOT = Path(__file__).resolve().parent.parent
BEFORE = ROOT / "tests" / "fixtures" / "team-before-judgment.toml"
FN, DOC, USE, CRE, REL, POL = ("line-laptop-fn", "line-laptop-doc", "line-laptop-use", "line-laptop-cre", "line-laptop-rel",
                               "line-laptop-pol")
LINES = [(FN, "devpost", "30", "Functionality", "Functionality (30 points): the demo runs"),
         (DOC, "devpost", "10", "Documentation", "Documentation (10 points): the README has the template's sections"),
         (USE, "devpost", "20", "Usefulness", "Usefulness (20 points): how useful it is"),
         (CRE, "devpost", "25", "Creativity", "Creativity (25 points): how original the idea is"),
         (REL, "devpost", "5", "Relate features", "Relate features (5 points): which features it uses"),
         (POL, "devpost", "10", "Polish", "Polish (10 points): shows care")]
TAGS = {FN: "checkable", DOC: "checkable", USE: "judgment", CRE: "judgment", REL: "mixed"}   # Polish has no tag
AGENT_FIELD, AGENT_JUDGE, AGENT_MATTHEW = "agent-laptop-field", "agent-laptop-judge", "agent-laptop-matthew"
RUN = "researchrun-laptop-r1"
N = {k: f"researchnote-laptop-{k}" for k in ("for", "against", "about", "rival", "facts", "late", "other")}
J1, J2 = "judgment-laptop-j1", "judgment-laptop-j2"


def tick():
    """The record's own time has a one second grain: wait so that the next record is later."""
    time.sleep(1.1)


def put(gk, request):
    out = gk.submit(L, request)
    assert out.outcome == "accepted", (request, out)


def item(gk, kind, id_, **fields):
    put(gk, {"action": "add_item", "kind": kind, "item_id": id_, "fields": fields})


def link(gk, name, a, b):
    put(gk, {"action": "add_link", "link": name, "from_id": a, "to_id": b})


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def event_with(tags=TAGS, lines=LINES):
    return build_event(JONATHAN, "laptop", EV1, "Relate Hackathon", [SRC], lines, [I1], "", *DEADLINE, line_kinds=tags)


def start(world, tags=TAGS, lines=LINES):
    """The laptop with Jonathan's idea, a tagged event, the crew's two Agents and one run."""
    gk = world.open(world.laptop)
    assert world.submit(gk, first()).outcome == "accepted"
    assert sign_statement(world, gk, event_with(tags, lines)).outcome == "accepted"
    [jonathan] = [i["id"] for i in snap(gk)["items"] if "Person" in i["labels"]]
    for agent, name in ((AGENT_FIELD, "crew field"), (AGENT_JUDGE, "crew judge")):
        item(gk, "Agent", agent, name=name, tool=research.CREW_TOOL)
        link(gk, "WORKS_FOR", agent, jonathan)
    item(gk, "Agent", AGENT_MATTHEW, name="matthew-claude", tool="claude-code")
    link(gk, "WORKS_FOR", AGENT_MATTHEW, jonathan)
    item(gk, "ResearchRun", RUN, rules="{}", jobs="[]")
    link(gk, "RUN_OF", RUN, "idea-laptop-i1")
    link(gk, "RUN_OF", RUN, "version-laptop-v1")
    link(gk, "STARTED_BY", RUN, jonathan)
    return gk


def note(gk, key, adder, title, **links):
    item(gk, "ResearchNote", N[key], title=title, summary=f"{title}: what it says", address=f"https://example.org/{key}",
         sha256="", read="2026-12-05")
    link(gk, "NOTED", adder, N[key])
    for stance, targets in links.items():
        for t in targets:
            link(gk, stance.upper(), N[key], t)


def check(gk, id_, line, given, found="the demo runs end to end", proof="clipboard.py lines 1 to 40"):
    item(gk, "Check", id_, found=found, proof=proof, given=str(given))
    link(gk, "CHECKS", id_, line)
    link(gk, "CHECKED_IN", id_, RUN)


def card(gk, id_, line, question):
    item(gk, "Card", id_, question=question)
    link(gk, "ASKS_ABOUT", id_, line)
    link(gk, "CARD_IN", id_, RUN)


def judge(world, gk, id_, line, answer="yes", words="It is useful: people would use it.", evidence=(), replaces="", card_id=None):
    out = sign_statement(world, gk, build_judgment(JONATHAN, "laptop", id_, line, answer, words, sorted(evidence), replaces, card_id))
    assert out.outcome == "accepted", out


def scorecard(world):
    with PageData(world.laptop) as data:
        answer = data.research()
    return answer["scorecard"], answer


def by_line(card_):
    return {l["id"]: l for l in card_["lines"]}


# ---- the shape and the tags ------------------------------------------------------------------

def test_a_line_carries_its_tag_and_an_untagged_line_counts_as_a_judgment_line(world):
    start(world)
    sc, answer = scorecard(world)
    assert list(answer) == ["kinds", "command", "notes", "queries", "crew", "runs", "scorecard"]
    assert sc["event"] == EV1 and sc["total"] is None
    assert [l["id"] for l in sc["lines"]] == [x[0] for x in LINES]   # the order the event lists them
    for l in sc["lines"]:
        assert list(l) == ["id", "name", "points", "words", "kind", "tagged", "check", "facts", "card", "judgment", "waiting",
                           "question", "evidence"]
        assert list(l["evidence"]) == ["for", "against", "about", "rivals"]
    got = {i: (l["kind"], l["tagged"]) for i, l in by_line(sc).items()}
    assert got == {FN: ("checkable", True), DOC: ("checkable", True), USE: ("judgment", True), CRE: ("judgment", True),
                   REL: ("mixed", True), POL: ("judgment", False)}
    assert by_line(sc)[FN]["points"] == 30 and by_line(sc)[FN]["words"].startswith("Functionality (30 points)")


def test_a_copy_with_no_event_has_an_empty_scorecard_and_one_with_no_tags_treats_every_line_as_judgment(world):
    gk = world.open(world.laptop)
    assert world.submit(gk, first()).outcome == "accepted"
    assert scorecard(world)[0] == {"event": None, "lines": [], "total": None}
    assert sign_statement(world, gk, event_text()).outcome == "accepted"
    sc, _ = scorecard(world)
    assert [(l["kind"], l["tagged"], l["waiting"]) for l in sc["lines"]] == [("judgment", False, True)] * 2


def test_the_event_answer_carries_the_tags_as_line_kinds(world):
    start(world)
    with PageData(world.laptop) as data:
        assert data.event()["line_kinds"] == TAGS
    world.close_all()
    gk = world.open(world.laptop)
    assert sign_statement(world, gk, build_event(JONATHAN, "laptop", "event-laptop-e2", "Relate Hackathon", [SRC], [
        ("line-laptop-z1", "devpost", "5", "Zest", "Zest (5 points): fun")], [I1], EV1, *DEADLINE)).outcome == "accepted"
    with PageData(world.laptop) as data:
        a = data.event()
        assert "line_kinds" not in a and [l["id"] for l in a["lines"]] == ["line-laptop-z1"]   # the newest event, with no tags


def test_no_event_answer_has_line_kinds_empty(world):
    gk = world.open(world.laptop)
    assert world.submit(gk, first()).outcome == "accepted"
    with PageData(world.laptop) as data:
        assert "line_kinds" not in data.event()


# ---- checkable lines -------------------------------------------------------------------------

def test_a_checkable_line_shows_its_newest_check_with_its_proof_and_who_ran_the_crew(world):
    gk = start(world)
    check(gk, "check-laptop-c1", FN, 10, found="a first look")
    tick()
    check(gk, "check-laptop-c2", FN, 24, found="the demo runs", proof="sha256 of ./demo output: ab12")
    lines = by_line(scorecard(world)[0])
    c = lines[FN]["check"]
    assert set(c) == {"id", "given", "unreadable", "found", "proof", "by", "person", "at"}
    assert (c["id"], c["given"], c["found"], c["proof"], c["by"], c["person"]) == (
        "check-laptop-c2", 24, "the demo runs", "sha256 of ./demo output: ab12", "crew judge", "jonathan")   # the AI that made it, then the person it works for
    assert c["at"].endswith("Z")
    assert lines[DOC]["check"] is None   # not checked yet
    for l in lines.values():
        if l["kind"] != "checkable":
            assert l["check"] is None


def test_the_total_shows_only_when_every_line_is_checkable_and_checked(world):
    gk = start(world, tags={FN: "checkable", DOC: "checkable"}, lines=LINES[:2])
    check(gk, "check-laptop-c1", FN, 24)
    assert scorecard(world)[0]["total"] is None   # one line is not checked
    check(gk, "check-laptop-c2", DOC, 7)
    assert scorecard(world)[0]["total"] == {"given": 31, "points": 40}


def test_a_total_is_never_made_when_a_line_is_judged_by_people(world):
    gk = start(world)
    for i, line in enumerate((FN, DOC)):
        check(gk, f"check-laptop-c{i}", line, 3)
    judge(world, gk, J1, USE)
    assert scorecard(world)[0]["total"] is None


# ---- judgment and mixed lines ----------------------------------------------------------------

def test_a_judgment_line_never_carries_a_number_anywhere(world):
    gk = start(world)
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    card(gk, "card-laptop-q1", USE, "Would people use this?")
    judge(world, gk, J1, USE, evidence=[N["for"]])
    # a helper's note says "0 of 20" in words: it is a note's own text, not a score the scorecard makes
    lines = by_line(scorecard(world)[0])
    for line in (USE, CRE, POL):
        l = lines[line]
        assert l["check"] is None and l["facts"] is None
        for key in ("given", "score", "points_given"):
            assert key not in l
    assert lines[USE]["judgment"]["answer"] == "yes" and "check" not in json.dumps(lines[USE]["judgment"])


def test_the_current_judgment_is_the_one_no_judgment_supersedes_with_the_notes_it_weighed(world):
    gk = start(world)
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    note(gk, "against", AGENT_MATTHEW, "Nobody asked", contradicts=[USE])
    judge(world, gk, J1, USE, answer="no", words="At first I thought not.", evidence=[N["against"]])
    tick()
    judge(world, gk, J2, USE, answer="yes", words="Now I think yes.", evidence=[N["for"], N["against"]], replaces=J1)
    j = by_line(scorecard(world)[0])[USE]["judgment"]
    assert (j["id"], j["answer"], j["words"], j["by"]) == (J2, "yes", "Now I think yes.", "jonathan")
    assert j["evidence"] == [{"id": N["against"], "title": "Nobody asked"}, {"id": N["for"], "title": "People asked for it"}]
    assert set(j) == {"id", "answer", "words", "by", "at", "evidence"}


def test_two_current_judgments_of_one_line_pick_the_newest_then_the_larger_id(world):
    gk = start(world)
    judge(world, gk, "judgment-laptop-a", CRE, answer="no", words="First.")
    tick()
    judge(world, gk, "judgment-laptop-b", CRE, answer="unsure", words="Second.")   # does not replace the first
    assert by_line(scorecard(world)[0])[CRE]["judgment"]["id"] == "judgment-laptop-b"


def test_a_line_waits_until_the_person_answers_and_again_when_newer_evidence_arrives(world):
    gk = start(world)
    lines = by_line(scorecard(world)[0])
    assert [lines[i]["waiting"] for i in (USE, CRE, REL, POL)] == [True] * 4 and lines[FN]["waiting"] is False
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    card(gk, "card-laptop-q1", USE, "Would people use this?")
    tick()
    judge(world, gk, J1, USE, evidence=[N["for"]], card_id="card-laptop-q1")
    l = by_line(scorecard(world)[0])[USE]
    assert l["waiting"] is False and l["judgment"]["id"] == J1   # answered after the newest note
    tick()
    note(gk, "late", AGENT_MATTHEW, "A late voice", concerns=[USE])
    l = by_line(scorecard(world)[0])[USE]
    assert l["waiting"] is True and l["judgment"]["id"] == J1   # the old answer stays, marked waiting
    tick()
    card(gk, "card-laptop-q2", CRE, "Is this original?")   # a card on another line leaves this line alone
    assert by_line(scorecard(world)[0])[USE]["waiting"] is True


def test_a_newer_card_alone_does_not_make_an_answered_line_wait_again(world):
    gk = start(world)
    judge(world, gk, J1, CRE, words="Original.")
    assert by_line(scorecard(world)[0])[CRE]["waiting"] is False   # no evidence yet at all
    tick()
    card(gk, "card-laptop-q1", CRE, "Is this still original, given the rival?")
    assert by_line(scorecard(world)[0])[CRE]["waiting"] is False   # only a newer note reopens it


def test_the_question_is_the_newest_cards_else_the_default_for_the_line(world):
    gk = start(world)
    lines = by_line(scorecard(world)[0])
    assert lines[USE]["question"] == "Is this actually usefulness?" and lines[USE]["card"] is None
    assert lines[REL]["question"] == "Is this actually relate features?"
    card(gk, "card-laptop-q1", USE, "Would people use this?")
    tick()
    card(gk, "card-laptop-q2", USE, "Would a person pick this over a spreadsheet?")
    l = by_line(scorecard(world)[0])[USE]
    assert l["question"] == "Would a person pick this over a spreadsheet?"
    assert set(l["card"]) == {"id", "question", "at"} and l["card"]["id"] == "card-laptop-q2"
    assert by_line(scorecard(world)[0])[FN]["card"] is None   # a checkable line is never asked


def test_the_evidence_is_grouped_by_stance_and_the_crew_fields_notes_are_the_rivals(world):
    gk = start(world)
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    note(gk, "against", AGENT_MATTHEW, "Nobody asked", contradicts=[USE])
    note(gk, "about", AGENT_MATTHEW, "A talk", concerns=[USE, CRE])
    note(gk, "rival", AGENT_FIELD, "A close rival", contradicts=[USE], concerns=[CRE])
    note(gk, "other", AGENT_MATTHEW, "Another line's note", supports=[FN])
    e = by_line(scorecard(world)[0])[USE]["evidence"]
    ids = {k: [n["id"] for n in v] for k, v in e.items()}
    assert ids == {"for": [N["for"]], "against": [N["against"]], "about": [N["about"]], "rivals": [N["rival"]]}
    assert set(e["for"][0]) == {"id", "title", "summary"} and e["for"][0]["summary"] == "People asked for it: what it says"
    cre = by_line(scorecard(world)[0])[CRE]["evidence"]
    assert [n["id"] for n in cre["about"]] == [N["about"]] and [n["id"] for n in cre["rivals"]] == [N["rival"]]
    assert all(not v for v in by_line(scorecard(world)[0])[REL]["evidence"].values())


def test_a_mixed_lines_facts_are_the_newest_note_of_the_crews_judge_on_it(world):
    gk = start(world)
    note(gk, "other", AGENT_MATTHEW, "A person's helper writes about it", concerns=[REL])
    assert by_line(scorecard(world)[0])[REL]["facts"] is None
    tick()
    note(gk, "facts", AGENT_JUDGE, "Used for Relate features: the graph and the helpers", concerns=[REL])
    f = by_line(scorecard(world)[0])[REL]["facts"]
    assert set(f) == {"note", "title", "summary", "by", "person", "at"} and f["note"] == N["facts"]
    assert (f["by"], f["person"]) == ("crew judge", "jonathan")
    assert by_line(scorecard(world)[0])[REL]["waiting"] is True   # the facts are evidence: the person has not answered
    for line in (USE, CRE, FN):
        assert by_line(scorecard(world)[0])[line]["facts"] is None


# ---- a copy whose kinds lack the judgment, the plain-words printout, the Graph --------------------

def test_a_copy_made_before_the_judgment_kinds_still_answers_with_every_line_a_judgment_line(tmp_path):
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", BEFORE)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(Copy.open(root), data, keys.sign(owner, data))
    store_helper_key(Copy.open(root), JONATHAN, carrier)
    from gatekeeper.gatekeeper import Gatekeeper
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        for text in (first(), event_text()):
            out = gk.submit_change(JONATHAN, text, pk.assertion(text.encode(), ORIGIN), passkeys.b64u_encode(pk.credential_id)) \
                if text == first() else gk.submit_person_statement(JONATHAN, text, pk.assertion(text.encode(), ORIGIN),
                                                                    passkeys.b64u_encode(pk.credential_id))
            assert out.outcome == "accepted", out
    with PageData(root) as d:
        sc = d.research()["scorecard"]
        assert [(l["kind"], l["tagged"], l["check"], l["judgment"]) for l in sc["lines"]] == [("judgment", False, None, None)] * 2
        assert "line_kinds" not in d.event()


def test_the_command_and_try_print_each_line_with_its_tag_and_never_a_score_for_a_judgment_line(world):
    gk = start(world)
    check(gk, "check-laptop-c1", FN, 24, found="the demo runs", proof="clipboard.py lines 1 to 40")
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    note(gk, "facts", AGENT_JUDGE, "Used for Relate features: graph", concerns=[REL])
    tick()
    judge(world, gk, J1, CRE, answer="yes", words="It is fresh.")
    world.close_all()
    lines = researchstate.scorecard_lines(scorecard(world)[0])
    done = subprocess.run([sys.executable, "-m", "gatekeeper", "research", str(world.laptop)], capture_output=True, text=True,
                          env=ENV, cwd=ROOT, timeout=180)
    assert done.returncode == 0, done.stderr
    for l in lines:
        assert "  " + l in done.stdout
    text = "\n".join(lines)
    assert "Functionality [checkable]" in text and "  24 of 30, found: the demo runs (proof: clipboard.py lines 1 to 40)" in text
    assert "Documentation [checkable]\n  not checked" in text
    assert "Usefulness [judgment]\n  waiting for a person's answer\n  question: Is this actually usefulness?" in text
    assert "Creativity [judgment]\n  Jonathan answered yes: It is fresh." in text
    assert "Relate features [mixed]\n  facts the AI listed: Used for Relate features: graph: what it says" in text.replace("\n  waiting", "")
    assert "Polish [judgment, not tagged]" in text
    # no score on any line a person judges, and no total
    for name in ("Usefulness", "Creativity", "Relate features", "Polish"):
        block = text.split(name, 1)[1].split("\n")[1:3]
        assert not any(re.search(r"\d+ of \d+", b) for b in block), (name, block)
    assert "Total" not in text
    # `./try` prints the saved example's scorecard the same way; its event is tagged, so each line carries its tag
    # (the untagged case, `[judgment, not tagged]`, is the Polish line above)
    out = "\n".join(trycmd.run([]))
    card = out.split("How would we score right now?", 1)[1].split('\n  "', 1)[0]   # up to the first note
    assert "[checkable]" in card and "[judgment]" in card and "[mixed]" in card
    assert "not tagged" not in card
    assert "Jonathan answered yes:" in card and "waiting for a person's answer" in card
    for tag in ("judgment", "mixed"):
        for block in card.split("[%s]" % tag)[1:]:
            first_lines = block.split("\n")[1:3]
            assert not any(re.search(r"\d+ of \d+", b) for b in first_lines), (tag, first_lines)
    assert "[checkable]\n      18 of 25, found:" in card
    assert "Total:" not in out


def test_the_graph_leaves_out_the_crews_agents_and_their_links(world):
    gk = start(world)
    note(gk, "rival", AGENT_FIELD, "A close rival", concerns=[CRE])
    with PageData(world.laptop) as data:
        g = data.graph()
    ids = {i["id"] for i in g["items"]}
    assert AGENT_MATTHEW in ids and N["rival"] in ids
    assert AGENT_FIELD not in ids and AGENT_JUDGE not in ids
    assert not [e for e in g["links"] if AGENT_FIELD in (e["from"], e["to"]) or AGENT_JUDGE in (e["from"], e["to"])]
    assert any(e["from"] == AGENT_MATTHEW and e["link"] == "WORKS_FOR" for e in g["links"])
    with PageData(world.laptop) as data:   # the helpers answer left them out already
        assert {h["id"] for h in data.helpers()["helpers"]} == {AGENT_MATTHEW}


# ---- both sides: the real JSON fed to the screens -----------------------------------------------

def test_the_real_scorecard_and_event_tags_are_what_the_screens_draw(world):
    gk = start(world)
    check(gk, "check-laptop-c1", FN, 24, found="the demo runs end to end", proof="clipboard.py lines 1 to 40")
    note(gk, "for", AGENT_MATTHEW, "People asked for it", supports=[USE])
    note(gk, "against", AGENT_MATTHEW, "Nobody asked", contradicts=[USE])
    note(gk, "rival", AGENT_FIELD, "A close rival", concerns=[USE])
    card(gk, "card-laptop-q1", USE, "Would people use this?")
    judge(world, gk, J1, CRE, answer="yes", words="It is fresh.")
    with PageData(world.laptop) as data:
        research_answer, event_answer = data.research(), data.event()
    switches = {"/api/switches": {"research": True}}
    out = run_app({"hash": "#/research", "answers": {"/api/research": research_answer, **switches}}, "screen-research.js")
    s = out["screen"]
    t = screen_text(s)
    assert "How we would score now" in t
    assert "24 of 30" in t and "Found: the demo runs end to end" in t and "clipboard.py lines 1 to 40" not in t   # the proof sits behind Show proof
    opened = run_app({"hash": "#/research", "answers": {"/api/research": research_answer, **switches},
                      "steps": [{"click": {"attrs": {"data-pf": "check:" + FN}, "tag": "BUTTON"}}]}, "screen-research.js")["steps"][-1]["screen"]
    assert "Proof" in screen_text(opened) and "clipboard.py lines 1 to 40" in screen_text(opened)
    assert "not checked yet" in t   # Documentation
    assert "No tag was set for this line, so it is treated as a judgment line." in t   # Polish
    assert "Your answer" in t and "Yes" in t and "It is fresh." in t   # a line with no answer says "Your answer"; the answered one shows its words under How we know
    assert "Total" not in t
    # a card with its question and its evidence, drawn by the shared renderer: Research draws the cards once the newest crew run has a
    # report; the Event screen's "Before the write-up" is one line that points to Research
    report = {"id": "report-1", "at": "2026-12-05T12:00:00Z", "stopped_by": "saturation", "text": "t", "suggestions": [], "marks": []}
    with_report = dict(research_answer, runs=[{"id": "run-1", "at": "2026-12-05T11:00:00Z", "idea": "idea-1", "report": report}])
    cards = run_app({"hash": "#/research", "person": "jonathan", "answers": {"/api/research": with_report, **switches}}, "screen-research.js")
    et = screen_text(cards["screen"])
    assert "Your turn" in et and "Would people use this?" in et
    assert "People asked for it" in et and "Nobody asked" in et and "A close rival" in et
    assert "Rival entries" in et and "Is this actually relate features?" in et
    ev = run_app({"hash": "#/event", "person": "jonathan", "answers": {"/api/event": event_answer, "/api/research": research_answer,
                                                                     "/api/assistant": {"source": "none", "model": "m", "relay_host": None},
                                                                     **switches}}, EVENT_SCREEN)
    assert "Before the write-up" in screen_text(ev["screen"]) and 'data-go="#/research"' in ev["screen"]
    # the Event editor's choices are prefilled from the real line_kinds
    edit = run_app({"hash": "#/event", "person": "jonathan", "steps": [{"click": {"attrs": {"data-ev": "edit"}}}],
                    "answers": {"/api/event": event_answer, "/api/research": research_answer,
                                "/api/assistant": {"source": "none", "model": "m", "relay_host": None}, **switches}}, EVENT_SCREEN)
    s2 = edit["steps"][-1]["screen"]
    chosen = re.findall(r'data-kind="(\w+)"[^>]*aria-checked="true"|aria-checked="true"[^>]*data-kind="(\w+)"', s2)
    assert sorted(a or b for a, b in chosen) == sorted(TAGS.values())
