"""The crew's judge (docs/crew.md): the prompt gives each scoring line's tag; the judge checks the lines the event tagged
checkable (with proof), lists the facts for mixed lines and writes one plain question for every other line, never a number; the
runner validates its closing lists and writes them through `up` as the laptop's helper identity (a Check, a note, a Card), drops
what is not valid and counts it in the report's last line. Against a real running `up` and the stand-in for `claude -p`
(`tests/crew_standin.py`): no model is used. Passkeys are software passkeys."""

import json

import pytest

from gatekeeper import crew, hooks
from gatekeeper.event import build_event
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_crew import crew_cli, make_world, render, sample_context
from test_crew_run import ALL_DONE, calls, one_report, reports, run_ok, starts, state
from test_event_statements import DEADLINE, EV1, I1, SRC
from test_changes import JONATHAN
from test_hooks import rows
from test_research_command import started

FN, DOC, USE, CRE, REL, POL = ("line-laptop-fn", "line-laptop-doc", "line-laptop-use", "line-laptop-cre", "line-laptop-rel",
                               "line-laptop-pol")
LINES = [(FN, "devpost", "30", "Functionality", "Functionality (30 points): the demo runs"),
         (DOC, "devpost", "10", "Documentation", "Documentation (10 points): the README has the template's sections"),
         (USE, "devpost", "20", "Usefulness", "Usefulness (20 points): how useful it is"),
         (CRE, "devpost", "25", "Creativity", "Creativity (25 points): how original the idea is"),
         (REL, "devpost", "5", "Relate features", "Relate features (5 points): which features it uses"),
         (POL, "devpost", "10", "Polish", "Polish (10 points): shows care")]
TAGS = {FN: "checkable", DOC: "checkable", USE: "judgment", CRE: "judgment", REL: "mixed"}   # Polish has no tag


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def ready_tagged(world, ups, tags=TAGS):
    up, _ = started(world, ups)
    text = build_event(JONATHAN, "laptop", EV1, "A Contest", [SRC], LINES, [I1], "", *DEADLINE, line_kinds=tags)
    answer = up.call({"op": "person_statement", "person": JONATHAN, "statement": text,
                      "assertion": world.sign(text), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return up


def judge_script(**entry):
    return {"jobs": {"judge": {"1": {**ALL_DONE, **entry}}}, "editor": {"text": "The judge checked what it could."}}


GOOD = judge_script(
    checks=[{"line": FN, "given": 24, "found": "the demo runs end to end", "proof": "clipboard.py lines 1 to 40"},
            {"line": DOC, "given": "7", "found": "the README has two of three sections", "proof": "README.md headings"},
            {"line": USE, "given": 20, "found": "it is useful", "proof": "my opinion"},          # a judgment line: dropped
            {"line": CRE, "given": 25, "found": "very original", "proof": "none"}],               # a judgment line: dropped
    facts=[{"line": REL, "summary": "It uses the graph and the helpers and nothing else."},
           {"line": FN, "summary": "A fact on a checkable line"}],                               # not a mixed line: dropped
    questions=[{"line": USE, "question": "Would someone pick this over the clipboard they already have?"},
               {"line": CRE, "question": "Is this actually creative, given the closest rival?"}])


def written(world):
    return {
        "checks": rows(world, "MATCH (c:Check)-[:CHECKS]->(l:ScoringLine) OPTIONAL MATCH (c)-[:CHECKED_IN]->(r:ResearchRun) "
                              "RETURN c.id AS id, l.id AS line, c.given AS given, c.found AS found, c.proof AS proof, c.at AS at, "
                              "r.id AS run ORDER BY line"),
        "cards": rows(world, "MATCH (c:Card)-[:ASKS_ABOUT]->(l:ScoringLine) OPTIONAL MATCH (c)-[:CARD_IN]->(r:ResearchRun) "
                             "RETURN c.id AS id, l.id AS line, c.question AS question, r.id AS run ORDER BY line"),
        "facts": rows(world, "MATCH (a:Agent)-[:NOTED]->(n:ResearchNote)-[:CONCERNS]->(l:ScoringLine) "
                             "OPTIONAL MATCH (n)-[:FOUND_IN]->(r:ResearchRun) "
                             "RETURN n.id AS id, a.name AS by, a.tool AS tool, l.id AS line, n.summary AS summary, "
                             "n.address AS address, r.id AS run ORDER BY line"),
    }


# ---- the prompt ------------------------------------------------------------------------------------

def tagged_context():
    ctx = sample_context()
    for ln, kind in zip(ctx["event"]["lines"], ("checkable", "mixed")):
        ln["kind"] = kind
    return ctx


def test_the_judge_prompt_gives_each_lines_tag_and_says_what_to_do_with_each():
    text = render("judge", ctx=tagged_context())
    assert ", 25, tagged checkable:" in text and ", 10, tagged mixed:" in text
    assert "checked with proof: Creativity" in text and "facts listed and a question asked: Polish" in text
    assert "evidence gathered and a question asked" not in text   # both lines are tagged
    for words in ('"checks"', '"facts"', '"questions"', "whole number from 0 to the line's points", "proof a reader can test",
                  "never give such a line a score", "no number in it", "--about-people"):
        assert words in text, words
    untagged = render("judge")   # the sample's lines carry no tag: each counts as a judgment line
    assert "evidence gathered and a question asked: Creativity" in untagged and ", 25, tagged judgment:" in untagged
    assert "scored:" not in text and "scored:" not in untagged


def test_only_the_judge_is_given_the_tags_and_the_closing_lists():
    ctx = tagged_context()
    assert "tagged" not in render("rules", ctx=ctx) and '"checks"' not in render("field", ctx=ctx)
    assert '"checks": [...], "facts": [...], "questions": [...]' in render("judge", ctx=ctx)


def test_the_judge_checklist_has_one_item_per_line_worded_by_its_tag():
    items = [c["item"] for c in crew.checklist_of("judge", tagged_context())]
    assert items[0].startswith("checked with proof: Creativity") and items[1].startswith("facts listed and a question asked: Polish")
    assert [c["key"] for c in crew.checklist_of("judge", tagged_context())] == [x["id"] for x in tagged_context()["event"]["lines"]]
    assert crew.done_items(crew.checklist_of("judge", tagged_context()), [items[0]], []) == [True, False]


def test_rules_and_field_say_a_note_that_names_a_person_uses_about_people():
    for job in ("rules", "field"):
        text = render(job)
        assert "--about-people" in text and "kept on this laptop only" in text


# ---- a whole run -----------------------------------------------------------------------------------

def test_a_run_writes_the_valid_checks_facts_and_cards_and_counts_what_it_dropped(world, ups):
    ready_tagged(world, ups)
    run_ok(world, GOOD, "--jobs", "judge")
    got = written(world)
    run_id = rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id")[0]["id"]
    # one Check for each valid check, on the lines tagged checkable only, linked to the run
    assert [(c["line"], c["given"], c["found"], c["proof"], c["run"]) for c in got["checks"]] == [
        (DOC, "7", "the README has two of three sections", "README.md headings", run_id),
        (FN, "24", "the demo runs end to end", "clipboard.py lines 1 to 40", run_id)]
    assert all(c["at"].endswith("Z") for c in got["checks"])
    # one note for the one valid fact: it concerns the mixed line, is FOUND_IN the run and is the crew judge's own
    assert [(f["line"], f["by"], f["tool"], f["summary"], f["address"], f["run"]) for f in got["facts"]] == [
        (REL, "crew judge", "crew", "It uses the graph and the helpers and nothing else.", "crew:judge", run_id)]
    # one Card for each line tagged judgment or mixed or not tagged: the judge's question, else the default
    assert {c["line"]: c["question"] for c in got["cards"]} == {
        USE: "Would someone pick this over the clipboard they already have?", CRE: "Is this actually creative, given the closest rival?",
        REL: "Is this actually relate features?", POL: "Is this actually polish?"}
    assert all(c["run"] == run_id for c in got["cards"]) and len(got["cards"]) == 4
    # dropped: two checks for judgment lines, one fact for a checkable line (the stand-in's marks are none)
    report = one_report(world, "checklists done")
    last = report["text"].splitlines()[-1]
    assert last == "Checked by the runner: 0 suggestions and 0 marks kept; 3 dropped (an id not in this run, or not valid)."
    # the report says what was checked and what waits, and gives no number to a line the team judges
    line = report["text"].splitlines()[-2]
    assert line == ("The judge checked with proof: Functionality (24 of 30), Documentation (7 of 10). "
                    "Waiting for the team's answer: Usefulness, Creativity, Relate features, Polish.")
    assert json.loads((state_folder(world) / "report.json").read_text())["dropped"] == 3


def state_folder(world):
    return next((world.tmp / "crew").glob("researchrun-*"))


def test_the_scorecard_reads_what_a_run_wrote(world, ups):
    ready_tagged(world, ups)
    run_ok(world, GOOD, "--jobs", "judge")
    with PageData(world.laptop) as data:
        sc = data.research()["scorecard"]
    lines = {l["id"]: l for l in sc["lines"]}
    assert (lines[FN]["check"]["given"], lines[FN]["check"]["proof"], lines[FN]["check"]["by"], lines[FN]["check"]["person"]) == (24, "clipboard.py lines 1 to 40", "crew judge", "jonathan")
    assert lines[DOC]["check"]["given"] == 7 and sc["total"] is None
    assert lines[USE]["question"] == "Would someone pick this over the clipboard they already have?" and lines[USE]["card"]["question"] == lines[USE]["question"]
    assert lines[USE]["judgment"] is None and lines[USE]["waiting"] is True and lines[USE]["check"] is None
    assert lines[REL]["facts"]["summary"] == "It uses the graph and the helpers and nothing else."
    assert lines[POL]["question"] == "Is this actually polish?"


def test_invalid_checks_questions_and_facts_are_dropped_never_repaired(world, ups):
    ready_tagged(world, ups)
    long_q = "Is this actually creative? " + "very " * 80
    script = judge_script(
        checks=[{"line": FN, "given": 31, "found": "over the points", "proof": "p"},        # more than the line's points
                {"line": FN, "given": -1, "found": "below zero", "proof": "p"},
                {"line": FN, "given": 12.5, "found": "not whole", "proof": "p"},
                {"line": FN, "given": True, "found": "a bool", "proof": "p"},
                {"line": FN, "given": "ten", "found": "text", "proof": "p"},
                {"line": FN, "given": 5, "found": "no proof", "proof": ""},
                {"line": FN, "given": 5, "found": "", "proof": "p"},
                {"line": FN, "given": 5, "found": "x" * 301, "proof": "p"},
                {"line": FN, "given": 5, "found": "ok", "proof": "y" * 501},
                {"line": "line-nowhere", "given": 1, "found": "no such line", "proof": "p"},
                {"given": 1, "found": "no line", "proof": "p"}, "junk"],
        facts=[{"line": REL, "summary": ""}, {"line": REL, "summary": "z" * 301}, {"line": "line-nowhere", "summary": "x"}],
        questions=[{"line": CRE, "question": long_q}, {"line": FN, "question": "Is this checkable?"},
                   {"line": "line-nowhere", "question": "Who?"}])
    run_ok(world, script, "--jobs", "judge")
    got = written(world)
    assert got["checks"] == [] and got["facts"] == []
    # every line that is not checkable still gets its Card: the default when the judge's question was not valid
    assert {c["line"]: c["question"] for c in got["cards"]} == {USE: "Is this actually usefulness?", CRE: "Is this actually creativity?",
                                                               REL: "Is this actually relate features?", POL: "Is this actually polish?"}
    report = one_report(world, "checklists done")
    assert report["text"].splitlines()[-1].startswith("Checked by the runner: 0 suggestions and 0 marks kept; 18 dropped")
    assert report["text"].splitlines()[-2] == ("The judge checked with proof: no line. Waiting for the team's answer: "
                                               "Usefulness, Creativity, Relate features, Polish.")


def test_a_later_rounds_check_replaces_an_earlier_one_for_the_same_line(world, ups):
    ready_tagged(world, ups)
    script = {"jobs": {"judge": {
        "1": {"done": [], "left": [], "cost": 0.1, "checks": [{"line": FN, "given": 10, "found": "first look", "proof": "a"}]},
        "2": {**ALL_DONE, "checks": [{"line": FN, "given": 22, "found": "second look", "proof": "b"}]}}},
        "editor": {}}
    run_ok(world, script, "--jobs", "judge")
    assert [(c["given"], c["found"]) for c in written(world)["checks"]] == [("22", "second look")]


def test_a_run_without_the_judge_writes_no_check_and_no_card(world, ups):
    ready_tagged(world, ups)
    run_ok(world, {"jobs": {"problem": {"default": {**ALL_DONE}}}}, "--jobs", "problem")
    got = written(world)
    assert got["checks"] == [] and got["cards"] == [] and got["facts"] == []
    report = one_report(world, "checklists done")
    assert "The judge checked" not in report["text"]


def test_a_judge_that_gave_no_closing_lists_still_leaves_a_card_for_every_line_the_team_judges(world, ups):
    ready_tagged(world, ups)
    run_ok(world, {"jobs": {"judge": {"default": {**ALL_DONE}}}, "editor": {}}, "--jobs", "judge")
    got = written(world)
    assert got["checks"] == [] and sorted(c["line"] for c in got["cards"]) == sorted([USE, CRE, REL, POL])
    last = one_report(world, "checklists done")["text"].splitlines()
    assert last[-1].startswith("Checked by the runner: 0 suggestions and 0 marks kept; 0 dropped")
    assert last[-2].startswith("The judge checked with proof: no line.")


def test_the_judge_is_given_the_tags_in_its_real_prompt_and_the_crew_agent_wrote_the_records(world, ups):
    ready_tagged(world, ups)
    run_ok(world, GOOD, "--jobs", "judge")
    [call] = starts(world, "judge")
    assert f"{FN}: Functionality, 30, tagged checkable:" in call["prompt"] and f"{POL}: Polish, 10, tagged judgment:" in call["prompt"]
    assert f"- [ ] checked with proof: Functionality ({FN})" in call["prompt"]
    assert f"- [ ] facts listed and a question asked: Relate features ({REL})" in call["prompt"]
    assert f"- [ ] evidence gathered and a question asked: Usefulness ({USE})" in call["prompt"]
    agents = rows(world, "MATCH (a:Agent) WHERE a.tool = 'crew' RETURN a.name AS name")
    assert [a["name"] for a in agents] == ["crew judge"]
