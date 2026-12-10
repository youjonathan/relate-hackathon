"""The page server's routes for "Can we demo right now?" (docs/app-writes.md, docs/page-data.md):
the state read, a demo-steps draft, a run, the challenge and sign routes taking those drafts, and
`needs` and `breaks` on a change. A real `up` and a real page server run in temporary folders and
sign with a software passkey (`passkeys.SoftwarePasskey`), which gives none of the protection a
real passkey gives.
"""

import json
import os
import subprocess

import pytest

from test_always_on import wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, free_port, world, ROOT  # noqa: F401  (world is a fixture)
from test_changes import L, JONATHAN

from gatekeeper import passkeys

NO_DEADLINE = {"at": None, "hours_left": None, "minutes_left": None, "seconds_left": None, "passed": None,
               "span": None, "line": "No deadline is set.", "source": None, "words": None}
STARTED = []  # every page server this module started (stopped by process id in each test's finally)


def page_for(world, project=None, person=JONATHAN):
    page = Page(world.laptop, world.port, person=person, project=project)
    STARTED.append(page)
    return page


class Demo(App):
    def demo(self, **query):
        suffix = "?idea=" + query["idea"] if "idea" in query else ""
        status, answer = self.page.get("/api/demo" + suffix)
        assert status == 200, answer
        return answer

    def sign_demo(self, item_id):
        """The demo draft through challenge, the passkey and sign."""
        status, answer = self.sign(item_id)
        assert status == 200 and answer["outcome"] == "accepted", answer
        return answer

    def steps(self, steps, deadline="", **extra):
        status, answer = self.page.post("/api/demo/drafts", {"steps": steps, "deadline": deadline, **extra})
        assert status == 201, answer
        return answer

    def run(self, step):
        status, answer = self.page.post("/api/demo/runs", {"step": step})
        assert status == 201, answer
        return answer

    def with_idea(self):
        v1, parts = self.first_signed()
        return v1, parts

    def states(self):
        return {s["id"]: s["state"] for s in self.demo()["demo"]["steps"]}

    def two_steps(self, parts):
        draft = self.steps([{"text": "Open the background saver", "parts": [parts[0]]},
                            {"text": "See the history", "parts": [parts[2]]}])
        self.sign_demo(draft["id"])
        wait_for(lambda: self.demo()["demo"], "the signed demo on GET /api/demo")
        return [s["id"] for s in sorted(self.demo()["demo"]["steps"], key=lambda s: s["number"])]


@pytest.fixture
def app(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        yield Demo(world, up, page)
    finally:
        page.stop()


# ---- GET /api/demo ----------------------------------------------------------------------------

def test_a_copy_with_no_idea_answers_no_demo_and_no_parts(app):
    answer = app.demo()
    assert answer == {"ok": True, "idea": None, "demo": None, "parts": [], "person": JONATHAN,
                      "deadline": NO_DEADLINE}


def test_an_idea_with_no_demo_yet_lists_its_parts_for_the_step_editor(app):
    v1, parts = app.with_idea()
    answer = app.demo()
    assert answer["demo"] is None and answer["person"] == JONATHAN and answer["idea"]
    assert answer["deadline"] == NO_DEADLINE
    assert answer["parts"] == sorted(
        [{"id": p, "title": t} for p, t in zip(parts, ["Background saver", "Account sign-in", "History"])],
        key=lambda p: p["id"])
    assert app.demo(idea=answer["idea"]) == answer
    status, refused = app.page.get("/api/demo?idea=idea-laptop-nope")
    assert status == 404 and refused["ok"] is False and "no idea" in refused["reason"]


def test_the_top_level_deadline_is_the_demos_own_when_no_event_is_signed(app):
    from datetime import datetime, timedelta, timezone
    v1, parts = app.with_idea()
    due = (datetime.now(timezone.utc) + timedelta(hours=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
    app.sign_demo(app.steps([{"text": "Open the background saver", "parts": [parts[0]]}], deadline=due)["id"])
    answer = wait_for(lambda: app.demo() if app.demo()["demo"] else None, "the demo on GET /api/demo")
    top = answer["deadline"]
    assert top["source"] == "demo" and top["at"] == due and top["passed"] is False
    assert 39.8 <= top["hours_left"] <= 40.0 and "hours left" in top["line"]
    assert top["line"] == answer["demo"]["deadline"]["line"] or top["hours_left"] == answer["demo"]["deadline"]["hours_left"]


def test_a_demo_steps_draft_signed_through_challenge_and_sign_shows_in_the_state(app):
    v1, parts = app.with_idea()
    draft = app.steps([{"text": "Open the background saver", "parts": [parts[0]]},
                       {"text": "Sign in | and see the tables", "parts": [parts[1], parts[2]]}],
                      deadline="2026-12-05T17:00:00Z")
    assert draft["ok"] and draft["id"].startswith("demo-laptop-")
    d = json.loads(draft["statement"])
    assert d["what"] == "demo steps" and d["person"] == JONATHAN and d["replaces"] == ""
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    assert app.demo()["demo"] is None  # a draft is not a team record

    app.sign_demo(draft["id"])
    answer = wait_for(lambda: app.demo()["demo"], "the demo on GET /api/demo")
    assert answer["demo"]["id"] == draft["id"] and answer["demo"]["signer"] == JONATHAN
    steps = sorted(answer["steps"], key=lambda s: s["number"])
    assert [s["text"] for s in steps] == ["Open the background saver", "Sign in | and see the tables"]
    assert {s["state"] for s in steps} == {"never run"}
    assert "2026-12-05T17:00:00Z" in json.dumps(answer["deadline"])
    assert answer["files"]["compared"] is False and answer["project"] is None
    # a second list replaces the first and reuses a step by its id
    again = app.steps([{"id": steps[0]["id"], "text": "Open the background saver", "parts": [parts[0]]},
                       {"text": "A new last step", "parts": [parts[2]]}])
    assert json.loads(again["statement"])["replaces"] == draft["id"]
    app.sign_demo(again["id"])
    wait_for(lambda: app.demo()["demo"]["demo"]["id"] == again["id"], "the second list")
    assert steps[0]["id"] in [s["id"] for s in app.demo()["demo"]["steps"]]


def test_a_run_signed_the_same_way_turns_a_step_to_worked(app):
    v1, parts = app.with_idea()
    s1, s2 = app.two_steps(parts)
    assert app.states() == {s1: "never run", s2: "never run"}
    run = app.run(s1)
    assert run["id"].startswith("run-laptop-") and json.loads(run["statement"])["step"] == s1
    app.sign_demo(run["id"])
    wait_for(lambda: app.states()[s1] == "worked", "the step to say worked")
    assert app.states()[s2] == "never run"
    shown = next(s for s in app.demo()["demo"]["steps"] if s["id"] == s1)
    assert shown["run"]["who"] == JONATHAN


# ---- refusals and guards ----------------------------------------------------------------------

def test_a_statement_that_no_longer_fits_is_refused_at_challenge_before_any_passkey(app):
    v1, parts = app.with_idea()
    draft = app.steps([{"text": "Open the background saver", "parts": [parts[0]]}])
    app.sign_demo(draft["id"])
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    status, answer = app.page.post(f"/api/drafts/{draft['id']}/challenge")
    assert status == 409 and answer["ok"] is False and "already taken" in answer["reason"], answer
    assert "challenge" not in answer
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before


def test_drafts_that_do_not_fit_are_refused_with_plain_reasons(app):
    v1, parts = app.with_idea()
    post = lambda body: app.page.post("/api/demo/drafts", body)
    status, a = post({"steps": [{"text": "x", "parts": ["choice-laptop-nope"]}]})
    assert status == 422 and a["ok"] is False and "no part" in a["reason"], a
    status, a = post({"steps": [{"text": "x", "parts": []}]})
    assert status == 422 and a["ok"] is False, a
    status, a = post({"steps": [{"id": "demostep-cloud-ghost", "text": "x", "parts": [parts[0]]}]})
    assert status == 422 and a["ok"] is False, a
    status, a = post({"steps": [{"text": "x", "parts": [parts[0]]}], "deadline": "tomorrow"})
    assert status == 422 and "deadline" in a["reason"], a
    status, a = post({"steps": []})
    assert status == 400, a
    status, a = post({"steps": [{"text": "x", "parts": [parts[0]], "colour": "red"}]})
    assert status == 400 and "colour" in a["reason"], a
    status, a = post({"steps": [{"text": "x", "parts": parts[0]}]})
    assert status == 400, a
    status, a = app.page.post("/api/demo/runs", {"step": "demostep-laptop-ghost"})
    assert status == 422 and "no demo step" in a["reason"], a
    status, a = app.page.post("/api/demo/runs", {})
    assert status == 400, a
    assert not any(p.name.startswith(("demo-", "run-")) for p in (app.world.laptop / "drafts").glob("*"))


def test_a_request_naming_a_person_is_refused_as_before(app):
    v1, parts = app.with_idea()
    status, a = app.page.post("/api/demo/drafts", {"person": "noor", "steps": [
        {"text": "x", "parts": [parts[0]]}]})
    assert status == 400 and "person" in a["reason"], a
    status, a = app.page.post("/api/demo/runs", {"person": "noor", "step": "demostep-laptop-s1"})
    assert status == 400, a
    # a change draft naming a person with the new field is still refused
    status, a = app.page.post("/api/drafts", {"person": "noor", "idea_title": "x", "sentence": "s"})
    assert status == 400 and "person" in a["reason"], a


def test_the_write_guards_cover_the_new_routes_and_get_only_the_state(app):
    for path in ("/api/demo/drafts", "/api/demo/runs"):
        assert app.page.post(path, {}, origin=None)[0] == 403
        assert app.page.post(path, {}, origin="http://evil.example")[0] == 403
        assert app.page.post(path, {}, ctype="text/plain")[0] == 415
        assert app.page.post(path, raw=b"[1]")[0] == 400
        assert app.page.get(path)[0] == 404
    assert app.page.post("/api/demo", {})[0] == 405
    assert app.page.get("/api/demo", host="evil.example")[0] == 403


def test_a_page_server_without_a_person_answers_the_state_but_refuses_to_draft(world, ups):  # noqa: F811
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world, person=None)
    try:
        status, answer = page.get("/api/demo")
        assert status == 200 and answer["person"] is None
        assert page.post("/api/demo/drafts", {"steps": [{"text": "x", "parts": ["choice-a-b"]}]})[0] == 503
        assert page.post("/api/demo/runs", {"step": "demostep-laptop-s1"})[0] == 503
    finally:
        page.stop()


def test_with_no_gatekeeper_running_a_demo_draft_cannot_be_challenged_or_signed(app):
    v1, parts = app.with_idea()
    draft = app.steps([{"text": "Open the background saver", "parts": [parts[0]]}])
    assert app.up.stop() == 0
    status, answer = app.page.post(f"/api/drafts/{draft['id']}/challenge")
    assert status == 503 and "All-Nighter (up) is not running" in answer["reason"], answer
    assert app.page.get("/api/demo")[0] == 200  # reading needs no up


def test_demo_drafts_are_absent_from_the_change_drafts(app):
    v1, parts = app.with_idea()
    v2, _ = app.draft(replaces=v1, sentence="s", reason="r", goes=[])
    draft = app.steps([{"text": "Open the background saver", "parts": [parts[0]]}])
    status, listed = app.page.get("/api/drafts")
    assert status == 200 and {d["id"] for d in listed["drafts"]} == {v1, v2}
    assert draft["id"] not in {d["id"] for d in listed["drafts"]}
    assert listed["coverage"] == "2 of 2 draft files read (a file that is not a change is not listed)"
    assert app.page.get(f"/api/drafts/{draft['id']}")[0] == 404
    status, refused = app.page.post(f"/api/drafts/{draft['id']}/preview")
    assert status == 422 and "no preview" in refused["reason"]


# ---- needs and breaks on a change -------------------------------------------------------------

def test_a_change_draft_with_needs_writes_the_needs_link_once_signed(app):
    v1, parts = app.with_idea()
    s1, s2 = app.two_steps(parts)
    # a part of the new version, named by its title in the same draft, and an old one by id
    v2, text = app.draft(replaces=v1, sentence="Add a sign-up screen", reason="people need it",
                         add=["Sign-up screen"], needs=[[parts[0], "Sign-up screen"], [parts[2], parts[1]]])
    needs = json.loads(text)["needs"]
    new_id = json.loads(text)["adds"][0].split("|")[0]
    assert needs == sorted([f"{parts[0]}|{new_id}", f"{parts[2]}|{parts[1]}"])
    assert app.page.post("/api/drafts", {"replaces": v1, "sentence": "s", "reason": "r",
                                         "needs": [[parts[0]]]})[0] == 400
    assert app.page.post("/api/drafts", {"replaces": v1, "sentence": "s", "reason": "r",
                                         "needs": [[parts[0], "No such part"]]})[0] == 422
    app.signed(v2)
    wait_for(lambda: v2 in app.change_ids(), "the change")
    steps = {s["id"]: s for s in app.demo()["demo"]["steps"]}
    needed_by_s1 = {u["id"]: u["how"] for u in steps[s1]["under"]}
    needed_by_s2 = {u["id"]: u["how"] for u in steps[s2]["under"]}
    assert needed_by_s1.get(new_id) == "needed" and needed_by_s2.get(parts[1]) == "needed"


def test_the_preview_says_nothing_of_a_demo_when_there_is_none_and_which_steps_a_cut_breaks_when_there_is(app):
    v1, parts = app.with_idea()
    v2, _ = app.draft(replaces=v1, sentence="Drop the tables", reason="r", goes=[parts[2]])
    status, preview = app.page.post(f"/api/drafts/{v2}/preview")
    assert status == 200 and preview["breaks"] is None and preview["preview"]["coverage"]

    s1, s2 = app.two_steps(parts)
    status, preview = app.page.post(f"/api/drafts/{v2}/preview")
    assert status == 200 and preview["note"] == "nothing was saved"
    breaks = preview["breaks"]
    assert set(breaks) == {"break", "run_again", "already_broken"}
    assert [b["id"] for b in breaks["break"]] == [s2] and breaks["run_again"] == [] and breaks["already_broken"] == []
    assert breaks["break"][0]["reasons"]
    # nothing was saved by asking
    assert set(app.states().values()) == {"never run"}
    # once a signed change makes the background saver need sign-in, dropping sign-in breaks the background saver step too
    needs, _ = app.draft(replaces=v1, sentence="The background saver needs sign-in", reason="r", needs=[[parts[0], parts[1]]])
    app.signed(needs)
    wait_for(lambda: needs in app.change_ids(), "the change with the need")
    v3, _ = app.draft(replaces=needs, sentence="Drop sign-in", reason="r", goes=[parts[1]])
    status, preview = app.page.post(f"/api/drafts/{v3}/preview")
    assert status == 200 and [b["id"] for b in preview["breaks"]["break"]] == [s1], preview["breaks"]
    through = preview["breaks"]["break"][0]["reasons"][0]
    assert parts[1] in json.dumps(through)
    # and a draft that drops nothing a step uses leaves both steps alone
    v4, _ = app.draft(replaces=needs, sentence="Add keyboard row", reason="r", add=["Keyboard row"])
    status, preview = app.page.post(f"/api/drafts/{v4}/preview")
    assert status == 200 and preview["breaks"] == {"break": [], "run_again": [], "already_broken": []}


def test_a_cut_that_cannot_be_read_says_why_in_a_note_and_not_as_no_demo(monkeypatch):
    from types import SimpleNamespace
    from gatekeeper import appwrites, demo, demostate
    page = SimpleNamespace(data=SimpleNamespace(conn=None, _read=lambda ask: ask()))
    st = SimpleNamespace(idea="idea-x", goes=(), adds=(), needs=())
    monkeypatch.setattr(demostate, "Reader", lambda conn: lambda *a, **k: [])
    monkeypatch.setattr(demo, "pick_current", lambda rows: {"id": "demo-1"})

    def cannot(*a, **kw):
        raise demostate.DemoStateError("'Tables' is nested under 'Reports'")
    monkeypatch.setattr(demostate, "cut_breaks", cannot)
    assert appwrites.AppWrites._breaks(page, st) == (
        None, "This cut could not be read against the demo steps: 'Tables' is nested under 'Reports'.")
    monkeypatch.setattr(demo, "pick_current", lambda rows: None)
    assert appwrites.AppWrites._breaks(page, st) == (None, None)   # no demo: no note
    monkeypatch.setattr(demo, "pick_current", lambda rows: {"id": "demo-1"})
    done = {"breaks": [], "run_again": [], "already_broken": [], "versions": ["v2a", "v2b"]}
    monkeypatch.setattr(demostate, "cut_breaks", lambda *a, **kw: done)
    assert appwrites.AppWrites._breaks(page, st) == (
        {"break": [], "run_again": [], "already_broken": []},
        "This cut was read against all 2 current versions of the idea.")
    done["versions"] = ["v1"]
    assert appwrites.AppWrites._breaks(page, st)[1] is None


# ---- --project --------------------------------------------------------------------------------

def test_project_reaches_the_file_time_source(world, ups, tmp_path):  # noqa: F811
    project = tmp_path / "the-project"
    project.mkdir()
    ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world, project=project)
    try:
        a = Demo(world, None, page)
        v1, parts = a.with_idea()
        a.two_steps(parts)
        answer = a.demo()["demo"]
        assert answer["project"] == str(project) and answer["files"]["compared"] is True
        assert any("file modification times" in s and str(project) in s for s in answer["other_sources"])
        assert all("were not compared" not in s["worked_means"] for s in answer["steps"])
    finally:
        page.stop()


def test_a_project_that_is_not_a_folder_stops_the_page_server_with_one_plain_line(world, tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
    r = subprocess.run([os.sys.executable, "-m", "gatekeeper.pageserver", str(world.laptop), "--port", "0",
                        "--project", str(tmp_path / "not-there")], capture_output=True, text=True, env=env,
                       cwd=ROOT, timeout=60)
    assert r.returncode == 1 and "is not a folder" in r.stderr and "Traceback" not in r.stderr


# ---- nothing left running ---------------------------------------------------------------------

def test_zz_no_page_server_or_up_of_this_run_is_still_running(tmp_path_factory):
    assert [p.pid for p in STARTED if p.proc.poll() is None] == []
    base = str(tmp_path_factory.getbasetemp())  # every folder of this pytest run's tests
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    left = [line for line in out.splitlines()
            if base in line and ("gatekeeper up" in line or "gatekeeper.pageserver" in line)]
    assert left == []
