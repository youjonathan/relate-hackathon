"""`GET /api/switches` and the talk and question readers agree: the copy folder's run file counts for every switch."""
import json

from gatekeeper import alreadybuilt, pageserver, switches


def test_the_run_file_turns_talk_questions_and_wake_on_for_the_page_and_the_readers(tmp_path, monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    (tmp_path / switches.RUN_FILE).write_text(json.dumps({"on": ["talk", "questions", "wake"]}), encoding="utf-8")
    page = pageserver.switches(tmp_path)
    assert page["talk"] is True and page["questions"] is True and page["wake"] is True and page["sayback_ask"] is False
    assert pageserver.talk_on(tmp_path) is True and switches.on("questions", tmp_path) is True
    assert pageserver.talk_on(tmp_path) == page["talk"] and switches.on("questions", tmp_path) == page["questions"]
    assert switches.is_on("wake", tmp_path) is True   # the hooks and `up` read the same file
    assert pageserver.talk_on() is False   # with no copy folder only the file and the environment count


def test_the_run_file_turns_built_and_decided_on_for_the_page_and_the_already_built_code(tmp_path, monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    (tmp_path / switches.RUN_FILE).write_text(json.dumps({"on": ["built", "decided"]}), encoding="utf-8")
    page = pageserver.switches(tmp_path)
    assert page["built"] is True and page["decided"] is True
    assert alreadybuilt.switched_on(tmp_path) is True and switches.is_on("decided", tmp_path) is True
    assert page["talk"] is False and page["questions"] is False


def test_the_environment_turns_every_name_on_for_the_page(tmp_path, monkeypatch):
    monkeypatch.setenv(switches.ENV, "talk,questions")
    (tmp_path / switches.RUN_FILE).write_text(json.dumps({"on": ["sayback_ask"]}), encoding="utf-8")
    page = pageserver.switches(tmp_path)
    assert page["talk"] is True and page["questions"] is True and page["sayback_ask"] is True
    assert pageserver.talk_on(tmp_path) is True and switches.on("questions", tmp_path) is True
