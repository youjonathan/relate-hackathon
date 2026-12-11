"""The shelf's crew side (docs/research-shelf.md, docs/crew.md): a run's end writes a prose report (a `ReportWriting`
and three `ReportSection`s that cite the run's notes), a run started from Talk is asked in a turn and may follow up a
report, and comparing writes a report from the reports' own prose with no research job. Real `up` and real `crew`
processes in temporary folders, the crew's stand-in for `claude -p`: no model is used.
Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import copy
import json
import re
import subprocess

import pytest

from gatekeeper import crew, crewwrites, hooks, research, researchstate, talkrecords
from gatekeeper.appwrites import WriteError
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_crew import CLAUDE, crew_cli, make_world, notes_of, sample_context
from test_crew_run import FULL, calls, run_ok, stand_in_env
from test_hooks import rows
from test_research_command import ready
from test_talk_records import a_turn

JONATHAN = "jonathan"
SECTIONS = ["What we found", "What it means for the product", "What we suggest"]


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def a_talk_turn(world, words="Is the rival really close?") -> str:
    tid = talkrecords.turn_id("laptop")
    talkrecords.record_turn(world.laptop, tid, a_turn(asked=words, answered=False, sentences=[], rests_on=[], version=""), JONATHAN)
    return tid


def reports(world):
    return rows(world, "MATCH (x:ResearchReport) RETURN x.id AS id, x.text AS text, x.stopped_by AS stopped_by ORDER BY x.at, x.id")


def prose_of(world, report_id):
    [w] = rows(world, "MATCH (w:ReportWriting)-[:WRITES_UP]->(:ResearchReport {id: $r}) RETURN w.id AS id, w.title AS title, w.short AS short", r=report_id)
    sections = rows(world, "MATCH (s:ReportSection)-[:PART_OF]->(:ReportWriting {id: $w}) RETURN s.id AS id, s.order AS n, s.heading AS heading, "
                           "s.text AS text ORDER BY s.order", w=w["id"])
    return w, sections


def cites(world, section_id):
    return {r["n"] for r in rows(world, "MATCH (:ReportSection {id: $s})-[:CITES]->(n:ResearchNote) RETURN n.id AS n", s=section_id)}


def links(world, link, kind):
    return sorted((r["a"], r["b"]) for r in rows(world, f"MATCH (a:{kind})-[:{link}]->(b) RETURN a.id AS a, b.id AS b"))


def run_notes(world):
    return {r["id"] for r in rows(world, "MATCH (n:ResearchNote)-[:FOUND_IN]->(:ResearchRun) RETURN n.id AS id")}


# ---- the editor's prose ----------------------------------------------------------------------------

def test_a_run_ends_with_prose_three_sections_and_footnotes_that_cite_the_runs_notes(world, ups):
    ready(world, ups)
    run_ok(world, FULL)
    [report] = reports(world)
    writing, sections = prose_of(world, report["id"])
    assert writing["title"] == "The stand-in editor's report" and writing["short"].startswith("The notes mostly back the idea")
    assert [s["heading"] for s in sections] == SECTIONS and [s["n"] for s in sections] == ["1", "2", "3"]
    notes = run_notes(world)
    for s in sections:
        assert len(s["text"]) <= 2000
        marks = re.findall(r"\[\^([^\]\s]+)\]", s["text"])
        assert marks and set(marks) <= notes
        assert cites(world, s["id"]) == set(marks)   # every mark is a CITES link, and the other way round
    # the report keeps its old fields filled for the screens that still read them
    assert report["text"].startswith("The notes mostly back the idea") and report["stopped_by"] == "checklists done"
    # nothing about where it was asked: it came from the button
    assert links(world, "ASKED_IN", "ResearchReport") == [] and links(world, "ASKED_IN", "ResearchRun") == []


def test_a_section_over_the_cap_is_trimmed_at_a_word_and_a_mark_for_no_note_of_the_run_is_taken_out(world, ups):
    ready(world, ups)
    script = {**FULL, "editor": {**FULL["editor"], "long_section": True, "bad_footnote": True}}
    run_ok(world, script)
    [report] = reports(world)
    writing, sections = prose_of(world, report["id"])
    assert len(sections) == 3
    assert len(sections[0]["text"]) <= 2000 and sections[0]["text"].endswith("…") and "[^" not in sections[0]["text"].split("section.")[-1][-20:]
    assert "nobody" not in " ".join(s["text"] for s in sections)
    # a second report whose first section only carries the unknown mark
    script = {**FULL, "editor": {**FULL["editor"], "bad_footnote": True}}
    run_ok(world, script)
    [newest] = [r for r in reports(world) if r["id"] != report["id"]]
    _, sections = prose_of(world, newest["id"])
    assert "nobody" not in sections[0]["text"] and len(sections) == 3


def test_an_editor_with_no_sections_leaves_the_writing_with_no_section_and_the_old_text(world, ups):
    ready(world, ups)
    run_ok(world, {**FULL, "editor": {**FULL["editor"], "no_sections": True}})
    [report] = reports(world)
    writing, sections = prose_of(world, report["id"])
    assert sections == [] and writing["short"].startswith("The notes mostly back the idea")


# ---- a run asked in Talk ---------------------------------------------------------------------------

def test_a_run_asked_in_talk_links_the_run_and_its_report_to_the_turn_and_a_follow_up_to_its_parent(world, ups):
    ready(world, ups)
    turn = a_talk_turn(world)
    out = run_ok(world, FULL, "--question=Is the rival really close?", "--asked-in", turn)
    assert "ended" in out.stdout
    [first] = reports(world)
    [run] = rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id")
    assert links(world, "ASKED_IN", "ResearchReport") == [(first["id"], turn)] and links(world, "ASKED_IN", "ResearchRun") == [(run["id"], turn)]
    assert links(world, "FOLLOWS_UP", "ResearchReport") == []
    # the question is in every job's prompt
    assert all("Is the rival really close?" in c["prompt"] for c in calls(world) if "argv" in c)
    # a person quotes a passage of the first report in a second turn, and the follow-up is asked from it
    _, sections = prose_of(world, first["id"])
    passage = sections[0]["text"][4:24].strip()   # a quote keeps its words trimmed
    turn2 = a_talk_turn(world, "Why is it that close?")
    quote = research.record_quote(world.laptop, JONATHAN, sections[0]["id"], 4, 24, passage, "this feels overhyped", turn2)
    run_ok(world, FULL, "--question=Why is it that close?", "--asked-in", turn2, "--follows-up", first["id"], "--quote-id", quote)
    [second] = [r for r in reports(world) if r["id"] != first["id"]]
    assert (second["id"], first["id"]) in links(world, "FOLLOWS_UP", "ResearchReport")
    assert (second["id"], turn2) in links(world, "ASKED_IN", "ResearchReport")
    mine = [c for c in calls(world) if "argv" in c and "Why is it that close?" in c["prompt"]]
    assert mine and all(passage in c["prompt"] and "this feels overhyped" in c["prompt"] and "follows up" in c["prompt"] for c in mine)
    # the first report was not rewritten
    assert prose_of(world, first["id"])[1] == sections


def test_a_run_asked_in_a_turn_that_is_not_there_is_refused_before_anything_is_written(world, ups):
    ready(world, ups)
    done = run_ok(world, FULL, "--question=x", "--asked-in", "talkturn-laptop-00000000", expect=1)
    assert "is not a talk turn" in done.stderr
    assert rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id") == []
    done = run_ok(world, FULL, "--asked-in", "talkturn-laptop-00000000", expect=1)
    assert "--question" in done.stderr


# ---- CrewWrites -----------------------------------------------------------------------------------

def test_start_from_talk_and_compare_refuse_what_is_not_usable(tmp_path):
    w = crewwrites.CrewWrites(tmp_path, "jonathan")
    turn = "talkturn-laptop-0123456789abcdef"
    for args in (("", "q", turn), ("jonathan", "", turn), ("jonathan", "x" * 1001, turn), ("jonathan", "q", "not an id"),
                 ("jonathan", "q", turn, "bad id"), ("jonathan", "q", turn, None, "bad id")):
        answer = w.start_from_talk(*args)   # a refusal is an answer, never an error
        assert answer["started"] is False and answer["why"] and answer["pid"] is None, args
    r1, r2 = "researchreport-laptop-aaaaaaaa", "researchreport-laptop-bbbbbbbb"
    for args in (("jonathan", [r1], turn), ("jonathan", [r1, r1], turn), ("jonathan", [r1, "x y"], turn), ("jonathan", [r1, r2], "x y"),
                 ("jonathan", "nope", turn), ("", [r1, r2], turn)):
        with pytest.raises(WriteError) as e:
            w.compare_writeup(*args)
        assert e.value.status in (400, 422), args
    with pytest.raises(WriteError) as e:   # a run has no settings
        w.start({"minutes": 5})
    assert e.value.status == 400 and not hasattr(crewwrites, "overrides")


def test_start_from_talk_starts_a_run_with_the_defaults_and_compare_writeup_makes_a_report_with_no_research(world, ups, monkeypatch):
    ready(world, ups)
    for k, v in {**stand_in_env(world, FULL), "RELATE_CREW_CLAUDE": CLAUDE, "PYTHONPATH": ENV["PYTHONPATH"]}.items():
        monkeypatch.setenv(k, v)
    writes = crewwrites.CrewWrites(world.laptop, JONATHAN)
    turn = a_talk_turn(world)
    answer = writes.start_from_talk(JONATHAN, "Is the rival really close?", turn)
    assert answer["started"] is True and answer["why"] is None and isinstance(answer["pid"], int)
    first = wait_for(lambda: rows(world, "MATCH (x:ResearchReport)-[:ASKED_IN]->(:TalkTurn {id: $t}) RETURN x.id AS id", t=turn), "the first report", 120)[0]["id"]
    [run] = rows(world, "MATCH (r:ResearchRun)-[:ASKED_IN]->(:TalkTurn {id: $t}) RETURN r.id AS id, r.rules AS rules", t=turn)
    rules = json.loads(run["rules"])
    assert (rules["minutes"], rules["cap_usd"], rules["rounds"], rules["model"]) == (crew.DEFAULT_MINUTES, crew.DEFAULT_CAP_USD, crew.DEFAULT_ROUNDS, crew.DEFAULT_MODEL)
    wait_for(lambda: not crew.running_run(world.laptop.resolve()), "the first run to end", 60)
    turn2 = a_talk_turn(world, "And the other angle?")
    _, sections = prose_of(world, first)
    quote = research.record_quote(world.laptop, JONATHAN, sections[1]["id"], 0, 12, sections[1]["text"][:12], "", turn2)
    answer = writes.start_from_talk(JONATHAN, "And the other angle?", turn2, quote_id=quote, follows_up=first)
    assert answer["started"] is True
    second = wait_for(lambda: rows(world, "MATCH (x:ResearchReport)-[:FOLLOWS_UP]->(:ResearchReport {id: $p}) RETURN x.id AS id", p=first), "the follow-up", 120)[0]["id"]
    assert (second, turn2) in links(world, "ASKED_IN", "ResearchReport")
    wait_for(lambda: not crew.running_run(world.laptop.resolve()), "the second run to end", 60)
    # comparing: no research job, only the editor's call; two COMPARES links and the turn
    before = len([c for c in calls(world) if "argv" in c])
    runs_before = rows(world, "MATCH (r:ResearchRun) RETURN count(r) AS n")[0]["n"]
    notes_before = rows(world, "MATCH (n:ResearchNote) RETURN count(n) AS n")[0]["n"]
    turn3 = a_talk_turn(world, "Compare them.")
    status, _ = writes.compare_writeup(JONATHAN, [first, second], turn3)
    assert status == 202
    third = wait_for(lambda: rows(world, "MATCH (x:ResearchReport)-[:COMPARES]->(:ResearchReport) RETURN DISTINCT x.id AS id"), "the comparison", 120)[0]["id"]
    try:
        wait_for(lambda: prose_of_or_none(world, third), "the comparison's prose", 60)
    except AssertionError:
        logs = "\n".join(p.read_text() for p in sorted((world.tmp / "crew").glob("runner-*.log")))
        raise AssertionError("the comparison's prose was not written; the runners said:\n" + logs[-3000:]) from None
    assert sorted(b for a, b in links(world, "COMPARES", "ResearchReport") if a == third) == sorted([first, second])
    assert (third, turn3) in links(world, "ASKED_IN", "ResearchReport")
    new = [c for c in calls(world) if "argv" in c][before:]
    assert [c["job"] for c in new] == ["editor"], new
    assert rows(world, "MATCH (r:ResearchRun) RETURN count(r) AS n")[0]["n"] == runs_before
    assert rows(world, "MATCH (n:ResearchNote) RETURN count(n) AS n")[0]["n"] == notes_before
    assert rows(world, "MATCH (x:ResearchReport {id: $r})-[:REPORTS_ON]->() RETURN x.id AS id", r=third) == []
    writing, sections3 = prose_of(world, third)
    assert [s["heading"] for s in sections3] == ["What they agree on", "Where they differ", "What we suggest"]
    cited = set().union(*(cites(world, s["id"]) for s in sections3))
    assert cited and cited <= run_notes(world)
    # the editor was handed both reports' prose
    given = json.loads(next(p for p in (world.tmp / "crew").glob("compare-*/editor/input.json")).read_text())
    assert [r["id"] for r in given["reports"]] == [first, second] and all(r["sections"] for r in given["reports"])


# ---- an editor that gives nothing usable ----------------------------------------------------------------

UNUSABLE = {**FULL, "editor": {"fail": True}}


def test_a_run_whose_editor_gives_nothing_usable_says_so_in_the_log_and_in_one_plain_section(world, ups):
    ready(world, ups)
    done = run_ok(world, UNUSABLE)
    assert "warning: " + research.UNWRITTEN_WARNING.format(what="report") in done.stdout
    [report] = reports(world)
    writing, sections = prose_of(world, report["id"])
    assert [(s["heading"], s["text"]) for s in sections] == [(research.UNWRITTEN_HEADING, research.UNWRITTEN_TEXT)]


def test_a_comparison_whose_editor_gives_nothing_usable_warns_and_prints_no_compared_success_line(world, ups):
    ready(world, ups)
    run_ok(world, FULL)
    run_ok(world, FULL)
    first, second = [r["id"] for r in reports(world)]
    turn = a_talk_turn(world, "Compare them.")
    done = crew_cli(world, "--compare", f"{first},{second}", "--asked-in", turn, env=stand_in_env(world, UNUSABLE))
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert "warning: " + research.UNWRITTEN_WARNING.format(what="comparison") in done.stdout
    assert "reports compared" not in done.stdout and "without its write-up" in done.stdout
    [third] = rows(world, "MATCH (x:ResearchReport)-[:COMPARES]->(:ResearchReport) RETURN DISTINCT x.id AS id")
    _, sections = prose_of(world, third["id"])
    assert [(s["heading"], s["text"]) for s in sections] == [(research.UNWRITTEN_HEADING, research.UNWRITTEN_TEXT)]
    # Talk says the same under the report's card
    from gatekeeper.pagedata import PageData
    data = PageData(world.laptop)
    try:
        read = {r["id"]: r["unwritten"] for r in talkrecords.read_research(data)["reports"]}
    finally:
        data.close()
    assert read[third["id"]] is True and read[first] is False


def test_a_comparison_whose_editor_gives_an_empty_object_is_usable_as_a_run_is_with_no_warning_and_no_plain_section(world, ups):
    ready(world, ups)
    run_ok(world, FULL)
    run_ok(world, FULL)
    first, second = [r["id"] for r in reports(world)]
    turn = a_talk_turn(world, "Compare them.")
    done = crew_cli(world, "--compare", f"{first},{second}", "--asked-in", turn, env=stand_in_env(world, {**FULL, "editor": {"empty_object": True}}))
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert "could not be written" not in done.stdout
    [third] = rows(world, "MATCH (x:ResearchReport)-[:COMPARES]->(:ResearchReport) RETURN DISTINCT x.id AS id")
    assert prose_of(world, third["id"])[1] == []


def test_a_capped_run_has_no_sections_and_no_unwritten_flag_while_an_editor_that_gave_nothing_has_the_plain_section():
    ctx, notes = sample_context(), notes_of("n1")
    capped = crew.build_report(None, ctx, notes, [], "usage cap", capped=True)["prose"]
    assert capped["sections"] == [] and capped["unwritten"] is False
    failed = crew.build_report(None, ctx, notes, [], "usage cap")["prose"]
    assert failed["unwritten"] is True and [s["heading"] for s in failed["sections"]] == [research.UNWRITTEN_HEADING]
    assert research.UNWRITTEN_TEXT.endswith("Ask Talk to research it again.")
    empty = crew.build_report({}, ctx, notes, [], "usage cap")["prose"]
    assert empty["unwritten"] is False and empty["sections"] == []   # a dict is usable, in a run and in a comparison


@pytest.mark.parametrize("shelf, warned", [(True, True), (False, False)])
def test_the_unwritten_warning_is_made_only_when_the_shelf_is_on(shelf, warned, monkeypatch, capsys):
    runner = object.__new__(crew.Runner)
    runner.plan, runner.state, runner.copy = {"shelf": shelf}, None, None
    monkeypatch.setattr(research, "write_report_prose", lambda *a, **k: None)
    runner.write_shelf_records("report-1", {"title": "T", "short": "S", "sections": [], "unwritten": True}, None)
    assert (research.UNWRITTEN_WARNING.format(what="report") in capsys.readouterr().out) is warned


def prose_of_or_none(world, report_id):
    found = rows(world, "MATCH (:ReportSection)-[:PART_OF]->(:ReportWriting)-[:WRITES_UP]->(:ResearchReport {id: $r}) RETURN count(*) AS n", r=report_id)
    return found[0]["n"] > 0   # the sections are counted by their own test below


def test_the_old_title_is_the_day_and_month_of_the_reports_date():
    assert researchstate.old_title("2026-12-09T10:00:00Z") == "Research of 9 December"
    assert researchstate.old_title("2026-01-31T00:00:00Z") == "Research of 31 January"
    assert researchstate.old_title(None) == "Research" and researchstate.old_title("bad") == "Research"


def test_the_prose_builder_keeps_known_marks_trims_at_a_word_and_never_inside_a_mark():
    notes = {"researchnote-a-11111111"}
    obj = {"title": "T" * 300, "short": "Short [^researchnote-a-11111111] and [^researchnote-zz-99999999].",
           "sections": [{"heading": "what we found", "text": "word " * 600 + "[^researchnote-a-11111111]"},
                        {"heading": "Something else", "text": "Second."}, {"heading": "x", "text": ""}]}
    prose, dropped = crew.build_prose(obj, notes, "body", "2026-12-09T10:00:00Z")
    assert len(prose["title"]) <= 100 and prose["short"] == "Short [^researchnote-a-11111111] and ."
    assert [s["heading"] for s in prose["sections"]] == SECTIONS[:2]   # matched by heading, then by place; an empty one is left out
    assert len(prose["sections"][0]["text"]) <= 2000 and prose["sections"][0]["text"].endswith("…") and prose["sections"][1]["text"] == "Second."
    assert dropped >= 2
    # a cut that lands inside a mark leaves no half mark
    text, cut = crew.trim_to("x" * 1990 + " [^researchnote-a-11111111] tail", 2000)
    assert cut and "[^" not in text and len(text) <= 2000
    empty, _ = crew.build_prose({}, notes, "the runner's own line", "2026-12-09T10:00:00Z")
    assert empty == {"title": "Research of 9 December", "short": "the runner's own line", "sections": [], "unwritten": False}


# ---- R7: a refused start says why ------------------------------------------------------------------

def test_start_from_talk_says_why_before_starting_for_a_missing_turn_a_run_going_and_a_missing_claude(world, ups, monkeypatch):
    ready(world, ups)
    for k, v in {**stand_in_env(world, FULL), "RELATE_CREW_CLAUDE": CLAUDE, "PYTHONPATH": ENV["PYTHONPATH"]}.items():
        monkeypatch.setenv(k, v)
    writes = crewwrites.CrewWrites(world.laptop, JONATHAN)
    before = len(list((world.tmp / "crew").glob("runner-*.log"))) if (world.tmp / "crew").exists() else 0
    gone = writes.start_from_talk(JONATHAN, "Is the rival really close?", "talkturn-laptop-00000000")   # a turn that is not there
    assert gone["started"] is False and "talkturn-laptop-00000000" in gone["why"] and gone["pid"] is None
    after = len(list((world.tmp / "crew").glob("runner-*.log"))) if (world.tmp / "crew").exists() else 0
    assert after == before   # nothing was started to find that out
    nobody = writes.start_from_talk("nobody", "Is the rival really close?", a_talk_turn(world))
    assert nobody["started"] is False and "nobody" in nobody["why"]
    sleeper = subprocess.Popen(["sleep", "60"])   # a start still under way, as `_spawn` keeps it
    try:
        writes._starting = sleeper
        again = writes.start_from_talk(JONATHAN, "And again?", a_talk_turn(world, "A second question"))
        assert again["started"] is False and "being started" in again["why"] and again["pid"] is None
    finally:
        sleeper.kill()
        sleeper.wait()
        writes._starting = None
    # a claude command that does not run is named before anything starts
    monkeypatch.setenv("RELATE_CREW_CLAUDE", "/nonexistent/claude")
    crewwrites._CLAUDE._at = None
    missing = writes.start_from_talk(JONATHAN, "Is it still close?", a_talk_turn(world, "Third"))
    assert missing["started"] is False and "claude" in missing["why"].lower()


def test_a_job_row_has_a_topic_in_plain_words_never_the_internal_name():
    for name in crew.JOBS:
        topic = researchstate.job_topic(name)
        assert topic and topic != name and not re.search(r"[-_]|\d", topic) and topic != "the idea", name   # "rules" is an ordinary word in "the event's rules"; an internal name is a bare name, a dash or a number
    assert researchstate.job_topic("something-new") == "the idea"
