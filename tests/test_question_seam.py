"""The seam the open-questions pieces plug into: the switches module, the three routes (stubs answer 501), the
placeholder screen files and the question modules' stub functions. No model call; the page server is a subprocess on
a port from 8840 up, stopped by its process id."""

import json
import socket
from pathlib import Path

import pytest

from gatekeeper import pageserver, questionbranches, questiondraft, switches
import test_always_on
from test_app_writes import Page
from test_research_reads import empty  # noqa: F401  (a fixture)

APP = Path(pageserver.__file__).resolve().parent / "app"
NOT_BUILT = (501, {"ok": False, "reason": "not built yet"})


def port_from_8840() -> int:
    for port in range(8840, 8900):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as the page server's HTTPServer binds, so a port a stopped server left in TIME_WAIT counts as free
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port from 8840 to 8899")


# ---- switches.py --------------------------------------------------------------------------------

@pytest.fixture
def file(tmp_path, monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    monkeypatch.setattr(switches, "FILE", tmp_path / "switches.json")
    return switches.FILE


def test_read_follows_the_file(file):
    file.write_text('{"a": true, "b": false, "c": "yes", "d": 1}')
    assert switches.read() == {"a": True, "b": False, "c": False, "d": False}
    assert switches.on("a") and not switches.on("b") and not switches.on("c") and not switches.on("unknown")


def test_missing_file_bad_json_and_a_non_object_switch_nothing_on(file):
    assert switches.read() == {}
    file.write_text("{not json")
    assert switches.read() == {} and not switches.on("a")
    file.write_text("[true]")
    assert switches.read() == {}


def test_the_environment_turns_a_name_on(file, monkeypatch):
    file.write_text('{"a": false}')
    monkeypatch.setenv(switches.ENV, " a, new ,")
    assert switches.read() == {"a": True, "new": True}
    assert switches.on("new") and not switches.on("other")


def test_the_real_file_has_questions_off_and_keeps_its_order():
    assert list(json.loads((APP / "switches.json").read_text())) == ["research", "decided", "wake", "sayback_ask", "built", "questions", "talk", "product_lead", "demo_tests", "invite", "invite_talk", "carry_over", "room", "talk_answers", "github_keep", "overnight", "runner_next", "done_checks", "orchestrator_decides", "video", "join_paths", "team_calls", "laptop_slots", "work_list", "no_double_take", "judge_path", "notes_writer", "pins", "product_drawn", "fresh_helper", "part_reports", "pins_options", "product_live", "signin_lines", "app_setup", "tabs_seven"]
    assert json.loads((APP / "switches.json").read_text())["questions"] is False
    assert json.loads((APP / "switches.json").read_text())["product_lead"] is False
    assert pageserver.switches() == switches.read()


# ---- the routes ---------------------------------------------------------------------------------

def test_the_routes_answer_over_http(empty, tmp_path, monkeypatch):
    monkeypatch.setitem(test_always_on.ENV, "HOME", str(tmp_path))   # never the real home
    assert "/api/questions" in pageserver.ADDRESSES
    assert "/api/questions/drafts" in pageserver.WRITE_ADDRESSES and "/api/questions/<id>/build" in pageserver.WRITE_ADDRESSES
    page = Page(empty.laptop, port_from_8840())
    try:
        status, answer = page.get("/api/questions")
        assert status == 200 and answer["questions"] == [] and answer["switched_on"] is False and answer["can_build"] is False
        assert page.get("/api/questions?idea=idea-laptop-x")[1]["questions"] == []
        assert page.post("/api/questions/drafts", {"kind": "ask"}) == (409, {"ok": False, "reason": questiondraft.OFF})
        assert page.post("/api/questions/question-laptop-q1/build", {}) == NOT_BUILT
        for bad in ("Bad_Id", "1abc", "a" * 70):
            status, answer = page.post(f"/api/questions/{bad}/build", {})
            assert status == 404 and answer == {"ok": False, "reason": "there is no such question"}, (bad, answer)
        assert page.post("/api/questions/question-laptop-q1/build", {}, origin=None)[0] == 403
        assert page.post("/api/questions/question-laptop-q1", {})[0] == 405
        assert page.get("/api/questions", host="evil.example")[0] == 403
        status, _ = page.get("/app/screen-question.js")
        assert status == 200
        assert page.get("/app/screen-question.css")[0] == 200
        assert page.get("/api/switches")[1]["questions"] is False
    finally:
        page.stop()


def test_the_screen_files_are_loaded_by_index_after_the_research_screen():
    js = (APP / "screen-question.js").read_text()
    assert "App.screen('question'" in js
    html = (APP / "index.html").read_text()
    assert html.index("screen-research.css") < html.index("screen-question.css")
    assert html.index("screen-research.js") < html.index("screen-question.js")
    assert {"screen-question.js", "screen-question.css"} <= set(pageserver.APP_FILES)


# ---- the stubs ----------------------------------------------------------------------------------

def test_the_branches_stub_answers_not_built_yet(capsys):
    assert questionbranches.page_build(None, "question-laptop-q1", {}) == NOT_BUILT
    assert questionbranches.cli("build", []) == 1
    assert capsys.readouterr().err == "error: not built yet\n"
