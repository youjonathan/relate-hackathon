"""Talk, its news suggestion and "what next" through the person's own Claude Code (src/gatekeeper/claudecode.py,
docs/talk.md): a real page server started with `--claude-code --person jonathan` and the stand-in `tests/claude_standin.py`
as its `claude`. No real `claude` and no real call to Anthropic is ever made."""

import json
import shlex
import shutil
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import assistant, talk, talkchat, talklookback, talknext, talkwrites
from talk_standin import StandIn
from test_assistant import FAKE_KEY, clean_env
from test_assistant_claudecode import MODEL, STANDIN, runs, start, statuses, until
from test_talk_facts import AFTER_JONATHAN_BEFORE_MATTHEW, played_until
from test_talknext_routes import news_settled, news_world, open_question, settled
from test_question_reads import clock, world  # noqa: F401  (fixtures)

WHO = "Who has not heard the change?"


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    """The saved example played to 11:05:00: version 2 is current and matthew-codex-1 has not heard it."""
    return played_until(tmp_path_factory.mktemp("example"), AFTER_JONATHAN_BEFORE_MATTHEW)


@pytest.fixture
def copy_dir(example):
    yield example
    for name in ("talk", "suggestions"):
        shutil.rmtree(example / name, ignore_errors=True)


@pytest.fixture
def env(tmp_path):
    """The page server's environment: no key, no relay, Talk on, the stand-in as `claude` answering Talk, a call log."""
    log = tmp_path / "calls.jsonl"
    e = clean_env(RELATE_ASSISTANT_CLAUDE=f"{shlex.quote(sys.executable)} {shlex.quote(str(STANDIN))}",
                  CLAUDE_STANDIN_LOG=str(log), CLAUDE_STANDIN_KIND="talk", RELATE_SWITCHES_ON="talk,questions")
    e["log"] = str(log)
    return e


def source_is(page, want):
    return until(lambda: page.get("/api/talk")[1]["source"] == want, f"source never became {want}")


def done(page, turn_id, wait=40):
    def check():
        status, turn = page.get(f"/api/talk/{turn_id}")
        assert status == 200, turn
        return turn if turn["status"] != "writing" else None
    return until(check, "the turn to be answered", wait)


def ask(page, text=WHO):
    status, body = page.post("/api/talk", {"asked": text})
    assert status == 202, body
    return body["id"]


def test_talk_says_source_claude_and_a_question_goes_from_writing_to_the_stand_ins_answer(copy_dir, env):
    env["CLAUDE_STANDIN_RUN_SLEEP"] = "1.5"
    page = start(copy_dir, env)
    try:
        source_is(page, "claude")
        listing = page.get("/api/talk")[1]
        assert listing["source"] == "claude" and listing["person"] == "jonathan" and listing["turns"] == []
        turn_id = ask(page)
        status, turn = page.get(f"/api/talk/{turn_id}")
        assert status == 200 and turn["status"] == "writing" and turn["asked"] == WHO
        assert [t["status"] for t in page.get("/api/talk")[1]["turns"]] == ["writing"]
        turn = done(page, turn_id)
        assert turn["status"] == "ready" and turn["reason"] == "" and turn["answered"] is True, turn
        sentence = next(s for s in turn["sentences"] if "matthew-codex-1" in s["text"])
        assert "has not heard the change yet" in sentence["text"]
        assert any(turn["rests_on"][i]["item"] == "agent-matthew-codex1" for i in sentence["rests"])
        (run,) = runs(env)
        argv = run["argv"]
        assert argv[argv.index("--model") + 1] == MODEL
        assert WHO in run["stdin"] and "<asked>" in run["stdin"]      # the question is on stdin ...
        assert WHO not in " ".join(argv)                                # ... never among the arguments
        assert argv[argv.index("--tools") + 1] == ""     # no tools at all, so no look-back tool
        assert "ANTHROPIC_API_KEY" not in run["env"] and "ANTHROPIC_API_KEY" not in run["env_names"]
    finally:
        out = page.stop()
    assert "Traceback" not in out


def test_one_talk_answer_through_the_stand_in_takes_this_long(copy_dir, env):
    page = start(copy_dir, env)
    try:
        source_is(page, "claude")
        began = time.monotonic()
        turn = done(page, ask(page))
        took = time.monotonic() - began
        print(f"\nTALK ANSWER THROUGH THE STAND-IN: {took:.2f} s (question posted to answer read)")
        assert turn["status"] == "ready" and took < 20
    finally:
        page.stop()


def test_the_what_next_suggestion_is_written_through_claude_code(world, clock, env):  # noqa: F811
    open_question(world, clock)
    env["CLAUDE_STANDIN_KIND"] = "talknext"
    page = start(world.laptop, env)
    try:
        source_is(page, "claude")
        answer = settled(page)
        s = answer["suggestion"]
        assert s["state"] == "ready" and s["option_title"] == "Keyboard row paste", s
        assert s["because"][0]["text"] == "The notes favour Keyboard row paste."
        (run,) = runs(env)
        assert run["argv"][run["argv"].index("--model") + 1] == MODEL
        assert "numbered facts:\nf1: " in run["stdin"] and "ANTHROPIC_API_KEY" not in run["env_names"]
    finally:
        page.stop()


def test_the_news_suggestion_is_written_through_claude_code(world, clock, env):  # noqa: F811
    news_world(world, clock)
    env["CLAUDE_STANDIN_KIND"] = "talknext"
    page = start(world.laptop, env)
    try:
        source_is(page, "claude")
        n = news_settled(page)
        assert n["summary"]["state"] == "ready" and n["more"] == 3 and len(n["summary"]["sentences"]) == 4, n
        (run,) = runs(env)
        assert "numbered lines:\nn1: " in run["stdin"] and "ANTHROPIC_API_KEY" not in run["env_names"]
    finally:
        page.stop()


def test_claude_code_not_signed_in_means_source_none_the_plain_line_and_a_readable_team_view(copy_dir, env):
    env["CLAUDE_STANDIN_SIGNED_IN"] = "0"
    page = start(copy_dir, env)
    try:
        until(lambda: statuses(env), "the sign-in check to run")
        time.sleep(0.3)
        assert page.get("/api/talk")[1]["source"] == "none"
        status, chat = page.get("/api/talk/chat")
        assert status == 200 and chat["can_ask"] is False and chat["cannot_ask"] == talkchat.NO_KEY
        assert "Claude Code on this laptop" in chat["cannot_ask"] and "ANTHROPIC_API_KEY" not in chat["cannot_ask"]
        assert isinstance(chat["team"], (list, dict)) and "you" in chat     # the Team view still reads
        status, body = page.post("/api/talk", {"asked": WHO})
        assert status == 503 and body["reason"] == talkwrites.NO_KEY, body
        assert runs(env) == []
    finally:
        page.stop()


def test_the_key_wins_and_claude_code_is_never_called(copy_dir, env):
    keyed = StandIn()
    env["ANTHROPIC_API_KEY"], env["RELATE_ANTHROPIC_URL"] = FAKE_KEY, keyed.url
    page = start(copy_dir, env)
    try:
        source_is(page, "key")
        turn = done(page, ask(page))
        assert turn["status"] == "ready" and keyed.calls == 1
        assert FAKE_KEY not in json.dumps(turn)
        assert runs(env) == []
    finally:
        page.stop()
        keyed.close()


def test_without_the_launch_option_the_stand_in_is_never_called(copy_dir, env):
    page = start(copy_dir, env, claude_code=False)
    try:
        time.sleep(1.0)
        assert page.get("/api/talk")[1]["source"] == "none"
        status, body = page.post("/api/talk", {"asked": WHO})
        assert status == 503 and body["reason"] == talkwrites.NO_KEY
        time.sleep(0.5)
    finally:
        page.stop()
    assert not (copy_dir / "talk").exists() or not list((copy_dir / "talk").glob("*.json"))
    assert not Path(env["log"]).exists()      # not once, not even `--version` or `auth status`


# ---- the look-back and the key scrub, in this process -----------------------------------------------

def test_through_claude_code_talk_answers_with_one_plain_ask_and_never_looks_back(monkeypatch):
    calls = []
    monkeypatch.setattr(assistant, "source", lambda: "claude")
    monkeypatch.setattr(assistant, "connected", lambda: True)
    monkeypatch.setattr(talk, "ask", lambda *a: calls.append("ask") or {"answered": False})
    monkeypatch.setattr(talklookback, "converse", lambda *a: calls.append("converse"))
    raw, facts, looked = talk.ask_looking_back("q", [{"id": "f1"}], None, False, None, object())
    assert calls == ["ask"] and raw == {"answered": False} and facts == [{"id": "f1"}] and looked == set()


def test_on_the_key_the_look_back_loop_is_unchanged(monkeypatch):
    calls = []
    monkeypatch.setattr(assistant, "source", lambda: "key")
    monkeypatch.setattr(assistant, "connected", lambda: True)
    monkeypatch.setattr(assistant, "_key", lambda: FAKE_KEY)
    monkeypatch.setattr(talk, "ask", lambda *a: calls.append("ask"))
    monkeypatch.setattr(talklookback, "converse", lambda *a: calls.append("converse") or ({"x": 1}, [], set()))
    assert talk.ask_looking_back("q", [], None, False, None, object()) == ({"x": 1}, [], set())
    assert calls == ["converse"]


@pytest.mark.parametrize("which", ["talk", "next", "news"])
def test_an_empty_key_never_matches_a_message_on_the_claude_code_path(monkeypatch, which):
    monkeypatch.setattr(assistant, "connected", lambda: True)
    monkeypatch.setattr(assistant, "_key", lambda: "")

    def busy(request):
        raise assistant.SuggestionError("Claude Code is busy or its limit is used up. Try again in a minute.")
    monkeypatch.setattr(assistant, "_anthropic_answer", busy)
    with pytest.raises((talk.TalkError, talknext.TalkNextError)) as e:
        if which == "talk":
            talk.ask("q", [], None)
        elif which == "next":
            talknext.ask([], [])
        else:
            talknext.ask_news([])
    assert str(e.value) not in (talk.WENT_WRONG, talknext.COULD_NOT) and "busy" in str(e.value)


def test_the_not_connected_lines_name_claude_code_and_no_key():
    for line in (talk.NO_KEY, talknext.NO_KEY, talkwrites.NO_KEY, talkchat.NO_KEY):
        assert "Claude Code on this laptop" in line and "ANTHROPIC_API_KEY" not in line
    assert talkchat.NO_KEY.startswith("Talk is not connected yet. It uses Claude Code on this laptop: open Terminal")
    assert talkchat.NO_KEY.endswith("you can read what the team has asked, but you cannot ask.")
