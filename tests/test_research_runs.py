"""The crew's runs read from the graph (`researchstate.read_runs`, docs/page-data.md `runs`) and put together with this
laptop's state file (`crewwrites.runs_view`), on canned graph rows (what the reads answer is the graph's own, tested
with real runs in `test_crew_routes.py`)."""

import json

from gatekeeper import crewwrites, researchstate
from gatekeeper.demostate import Reader
from gatekeeper.kinds import Kinds


class Canned(Reader):
    """A Reader whose answers are given by statement."""

    def __init__(self, answers):
        super().__init__(None)
        self.answers = answers

    def __call__(self, statement, params=None):
        for name in ("RUNS", "RUN_NOTES", "REPORTS", "PARTS", "STEPS", "LINES", "ITEMS"):
            if statement == getattr(researchstate, name):
                return [dict(r) for r in self.answers.get(name, [])]
        raise AssertionError(statement)


def kinds():
    from pathlib import Path
    from gatekeeper.pagedata import load_kinds_file
    return load_kinds_file(Path(__file__).resolve().parent.parent / "kinds" / "team.toml")


RULES = json.dumps({"minutes": 30.0, "cap_usd": 10.0, "rounds": 4, "saturation_rounds": 2, "model": "sonnet", "stop_rules": ["x"]})
JOBS = json.dumps([{"job": "rules", "checklist": ["a", "b"]}, {"job": "field"}])


def run_row(id_="run-1", **kw):
    return {"id": id_, "at": "2026-12-05T11:00:00Z", "rules": RULES, "jobs": JOBS, "idea": "idea-1", "version": "v1", "started_by": "jonathan", **kw}


def test_a_run_has_its_idea_version_person_rules_jobs_and_note_count():
    reader = Canned({"RUNS": [run_row()], "RUN_NOTES": [{"run": "run-1", "note": "n1"}, {"run": "run-1", "note": "n2"}]})
    [r] = researchstate.read_runs(reader, kinds(), [])
    assert r == {"id": "run-1", "at": "2026-12-05T11:00:00Z", "idea": "idea-1", "version": "v1", "started_by": "jonathan",
                 "rules": {"minutes": 30.0, "cap_usd": 10.0, "rounds": 4, "saturation": 2, "model": "sonnet"},
                 "jobs": [{"name": "rules", "status": None, "checklist": [{"item": "a", "done": False}, {"item": "b", "done": False}]},
                          {"name": "field", "status": None, "checklist": []}], "notes": 2, "report": None}


def test_a_report_names_its_parts_notes_things_and_targets():
    report = {"id": "rep-1", "at": "t", "stopped_by": "saturation", "text": "Text", "run": "run-1",
              "suggestions": json.dumps([{"sentence": "S", "reason": "R", "goes": ["c1", "c-gone"], "based_on": ["n1", "n-unknown"]}]),
              "marks": json.dumps([{"thing": "c1", "target": "l1", "why": "w"}, {"thing": "s1", "target": "i1", "why": "x"}, {"thing": "zz", "target": "l1"}])}
    reader = Canned({"RUNS": [run_row()], "REPORTS": [report],
                     "PARTS": [{"id": "c1", "kind": "Choice", "name": "Calendar"}], "STEPS": [{"id": "s1", "kind": "DemoStep", "name": "Open it"}],
                     "LINES": [{"id": "l1", "kind": "ScoringLine", "name": "Usefulness"}], "ITEMS": [{"id": "i1", "kind": "RequiredItem", "name": "A video"}]})
    [r] = researchstate.read_runs(reader, kinds(), [{"id": "n1", "title": "A note"}])
    rep = r["report"]
    assert rep["suggestions"] == [{"sentence": "S", "reason": "R", "goes": [{"id": "c1", "title": "Calendar"}, {"id": "c-gone", "title": "c-gone"}],
                                   "based_on": [{"id": "n1", "title": "A note"}, {"id": "n-unknown", "title": "n-unknown"}]}]
    assert rep["marks"][0] == {"thing": {"id": "c1", "kind": "Choice", "name": "Calendar"},
                               "target": {"id": "l1", "kind": "ScoringLine", "name": "Usefulness"}, "why": "w"}
    assert rep["marks"][1]["thing"]["kind"] == "DemoStep" and rep["marks"][1]["target"] == {"id": "i1", "kind": "RequiredItem", "name": "A video"}
    assert rep["marks"][2]["thing"] == {"id": "zz", "kind": None, "name": "zz"} and rep["marks"][2]["why"] == ""
    assert set(rep) == {"id", "at", "stopped_by", "text", "suggestions", "marks"}


def test_text_that_is_not_the_expected_json_gives_empty_lists_not_an_error():
    report = {"id": "rep-1", "at": "t", "stopped_by": "x", "text": "T", "run": "run-1", "suggestions": "not json", "marks": '{"a": 1}'}
    [r] = researchstate.read_runs(Canned({"RUNS": [run_row(rules="oops", jobs="[1, 2]")], "REPORTS": [report]}), kinds(), [])
    assert r["report"]["suggestions"] == [] and r["report"]["marks"] == [] and r["jobs"] == []
    assert r["rules"] == {"minutes": None, "cap_usd": None, "rounds": None, "saturation": None, "model": None}


def test_a_copy_whose_kinds_have_no_crew_has_no_runs_and_asks_nothing():
    old = Kinds(name="old", add_only=True, fields={"Idea": frozenset({"title"})}, named_by={}, links={}, sha256="0")
    assert researchstate.read_runs(Canned({}), old, []) == [] and researchstate.kinds_have_runs(old) is False
    assert researchstate.kinds_have_runs(kinds()) is True


def test_the_runs_reads_are_named_in_the_queries_and_start_with_match():
    names = [q["name"] for q in researchstate.QUERIES]
    assert "the crew's runs" in names and "the notes each run found" in names and "the crew's reports" in names
    assert all(q["cypher"].lstrip().startswith("MATCH") for q in researchstate.QUERIES)


def test_the_overrides_are_flags_only_for_what_was_sent():
    assert crewwrites.overrides({}) == []
    assert crewwrites.overrides({"minutes": 2, "cap_usd": 0.5, "rounds": 3, "model": "opus"}) == [
        "--minutes", "2", "--cap-usd", "0.5", "--rounds", "3", "--model", "opus"]
    assert crewwrites.overrides({"rounds": 3.0}) == ["--rounds", "3"] and crewwrites.overrides({"model": "sonnet"}) == ["--model", "sonnet"]
    assert crewwrites.overrides({"model": "claude-sonnet-4-5"}) == ["--model", "claude-sonnet-4-5"]
