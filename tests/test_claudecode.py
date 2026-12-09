"""The one place that runs the person's own Claude Code for an answer (src/gatekeeper/claudecode.py).

No real `claude` is ever run: every test points RELATE_ASSISTANT_CLAUDE at tests/claude_standin.py, which has the
real command's flags and result shape and makes no model call. Keys in these tests are made-up values.
"""

import json
import os
import shlex
import stat
import sys
import time
from pathlib import Path

import pytest

from test_assistant import PASTED, STATE

from gatekeeper import assistant, claudecode
from gatekeeper.assistant import SuggestionError

ROOT = Path(__file__).resolve().parent.parent
STANDIN = ROOT / "tests" / "claude_standin.py"
FAKE_KEY = "sk-ant-test-0123456789-not-a-real-key"
REQUEST = assistant.anthropic_body(STATE, PASTED)


@pytest.fixture
def standin(monkeypatch, tmp_path):
    """The stand-in as the command, with a call log; Claude Code state back to the start."""
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv(claudecode.COMMAND_ENV, f"{shlex.quote(sys.executable)} {shlex.quote(str(STANDIN))}")
    monkeypatch.setenv("CLAUDE_STANDIN_LOG", str(log))
    monkeypatch.setenv("CLAUDE_STANDIN_KIND", "notes")
    for name in ("CLAUDE_STANDIN_SIGNED_IN", "CLAUDE_STANDIN_FAIL", "CLAUDE_STANDIN_ANSWER", "CLAUDE_STANDIN_STATUS_SLEEP"):
        monkeypatch.delenv(name, raising=False)
    claudecode._reset()
    yield log
    claudecode._reset()


def calls(log: Path) -> list:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def gone(pid: int, wait: float = 5) -> bool:
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def until(check, what, wait=10):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError(what)


# ---- the run -----------------------------------------------------------------------------------

def test_the_run_holds_the_required_flags_and_never_bare_or_the_message(standin):
    answer = claudecode.ask(REQUEST)
    (call,) = calls(standin)
    argv = call["argv"]
    for flag in ("-p", "--output-format", "--model", "--system-prompt", "--json-schema", "--tools", "--disallowedTools",
                 "--max-turns", "--no-session-persistence", "--restricted", "--strict-mcp-config",
                 "--disable-slash-commands", "--safe-mode"):
        assert flag in argv, flag
    assert "--bare" not in argv
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--model") + 1] == assistant.CONTRACT["model"] == REQUEST["model"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--disallowedTools") + 1] == claudecode.DENIED_TOOLS
    assert argv[argv.index("--system-prompt") + 1] == assistant.CONTRACT["system"]
    assert json.loads(argv[argv.index("--json-schema") + 1]) == REQUEST["output_config"]["format"]["schema"]
    message = REQUEST["messages"][0]["content"]
    assert not any(message in a or PASTED.strip() in a for a in argv), "the team's words are on the command line"
    assert answer["fits"] is True


def test_the_message_goes_on_stdin(standin):
    claudecode.ask(REQUEST)
    (call,) = calls(standin)
    assert call["stdin"] == REQUEST["messages"][0]["content"]


def test_no_key_or_other_sign_in_name_reaches_the_run(standin, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY", "CLAUDECODE",
                 "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_SIMPLE"):
        monkeypatch.setenv(name, FAKE_KEY)
    claudecode.ask(REQUEST)
    (call,) = calls(standin)
    assert call["env"].get("ANTHROPIC_API_KEY") is None
    names = call["env_names"]
    for gone_name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY",
                      "CLAUDECODE", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_SIMPLE"):
        assert gone_name not in names, gone_name
    assert {n for n in names if n.startswith("CLAUDE_CODE_")} == set(claudecode.ISOLATION_ENV)
    assert FAKE_KEY not in json.dumps(call)
    assert call["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" and call["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_the_login_token_the_person_made_is_kept(standin, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "made-up-oauth-value")
    claudecode.ask(REQUEST)
    (call,) = calls(standin)
    assert call["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "made-up-oauth-value"


def test_the_working_folder_is_a_fresh_empty_one_that_is_gone_after(standin):
    claudecode.ask(REQUEST)
    claudecode.ask(REQUEST)
    first, second = calls(standin)
    assert first["listing"] == [] and second["listing"] == []
    assert first["cwd"] != second["cwd"]
    for call in (first, second):
        assert not Path(call["cwd"]).exists()
        assert ROOT not in Path(call["cwd"]).resolve().parents


def test_the_structured_answer_is_read_and_so_is_a_result_that_holds_it_as_text(standin, monkeypatch):
    assert claudecode.ask(REQUEST)["new_parts"][0]["title"] == "Text replies"
    monkeypatch.setenv("CLAUDE_STANDIN_FAIL", "text_result")
    assert claudecode.ask(REQUEST)["new_parts"][0]["title"] == "Text replies"


def test_the_program_folder_is_first_on_the_child_path(standin, tmp_path, monkeypatch):
    wrapper = tmp_path / "bin" / "claude"
    wrapper.parent.mkdir()
    wrapper.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(STANDIN))} \"$@\"\n")
    wrapper.chmod(0o755)
    monkeypatch.setenv(claudecode.COMMAND_ENV, str(wrapper))
    claudecode.ask(REQUEST)
    (call,) = calls(standin)
    assert call["env"]["PATH"].split(os.pathsep)[0] == str(wrapper.parent)


# ---- what goes wrong ---------------------------------------------------------------------------

FAILURES = {"not_signed_in": claudecode.NOT_SIGNED_IN, "limit": claudecode.BUSY, "garbage": claudecode.COULD_NOT,
            "exit1": claudecode.COULD_NOT}


@pytest.mark.parametrize("mode,line", sorted(FAILURES.items()))
def test_each_failure_is_one_plain_line_and_leaves_no_process(standin, monkeypatch, mode, line):
    monkeypatch.setenv("CLAUDE_STANDIN_FAIL", mode)
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST)
    text = str(e.value)
    assert text in (line, claudecode.UNREADABLE) and "\n" not in text
    assert "html" not in text and "Not logged in" not in text and "usage limit" not in text
    assert gone(calls(standin)[0]["pid"])


def test_garbage_that_exits_clean_is_one_plain_line_too(standin, monkeypatch):
    monkeypatch.setenv("CLAUDE_STANDIN_FAIL", "garbage")
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST)
    assert str(e.value) in (claudecode.UNREADABLE, claudecode.COULD_NOT)


def test_a_hang_past_the_limit_is_stopped_and_gives_one_plain_line(standin, monkeypatch):
    monkeypatch.setenv("CLAUDE_STANDIN_FAIL", "hang")
    start = time.monotonic()
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST, timeout=1.5)
    assert str(e.value) == claudecode.TIMED_OUT
    assert time.monotonic() - start < 20
    (call,) = calls(standin)
    assert gone(call["pid"]) and not Path(call["cwd"]).exists()


def test_an_answer_that_is_not_an_object_is_unreadable(standin, monkeypatch, tmp_path):
    answer = tmp_path / "answer.json"
    answer.write_text("[1, 2]")
    monkeypatch.setenv("CLAUDE_STANDIN_ANSWER", str(answer))
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST)
    assert str(e.value) == claudecode.UNREADABLE


def test_no_command_at_all_is_one_plain_line(monkeypatch):
    monkeypatch.delenv(claudecode.COMMAND_ENV)
    monkeypatch.delenv("RELATE_CREW_CLAUDE", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(claudecode, "INSTALL_PLACES", ("/nonexistent/claude",))
    assert claudecode.command() is None
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST)
    assert str(e.value) == claudecode.NOT_FOUND


def test_a_message_over_the_contract_limit_is_refused_before_anything_runs(standin):
    big = {**REQUEST, "messages": [{"role": "user", "content": "x" * (assistant.LIMITS["max_body_bytes"] + 1)}]}
    with pytest.raises(SuggestionError, match="too long to send"):
        claudecode.ask(big)
    assert calls(standin) == []


# ---- which command -----------------------------------------------------------------------------

def test_the_assistant_override_wins_over_the_crews_and_the_crews_over_the_path(monkeypatch):
    monkeypatch.setenv(claudecode.COMMAND_ENV, "python3 /a/standin.py")
    monkeypatch.setenv("RELATE_CREW_CLAUDE", "python3 /b/crew.py")
    assert claudecode.command() == ["python3", "/a/standin.py"]
    monkeypatch.delenv(claudecode.COMMAND_ENV)
    assert claudecode.command() == ["python3", "/b/crew.py"]


def test_command_finds_a_program_in_an_install_place_when_the_path_lacks_it(monkeypatch, tmp_path):
    place = tmp_path / ".local" / "bin" / "claude"
    place.parent.mkdir(parents=True)
    place.write_text("#!/bin/sh\nexit 0\n")
    place.chmod(place.stat().st_mode | stat.S_IXUSR)
    monkeypatch.delenv(claudecode.COMMAND_ENV)
    monkeypatch.delenv("RELATE_CREW_CLAUDE", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(claudecode, "INSTALL_PLACES", ("~/.local/bin/claude", "/nonexistent/claude"))
    assert claudecode.command() == [str(place)]
    place.chmod(0o644)   # present but not a program: not taken
    assert claudecode.command() is None


def test_the_install_places_are_the_contracts():
    assert claudecode.INSTALL_PLACES == ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude",
                                         "/usr/local/bin/claude")


# ---- signed in ---------------------------------------------------------------------------------

def test_it_is_not_signed_in_until_turned_on_and_asks_nothing_before(standin):
    assert claudecode.enabled() is False and claudecode.signed_in() is False
    time.sleep(0.2)
    assert calls(standin) == []


def test_signed_in_never_waits_for_the_check_and_is_true_once_it_ends(standin, monkeypatch):
    monkeypatch.setenv("CLAUDE_STANDIN_STATUS_SLEEP", "1.5")
    monkeypatch.setattr(claudecode, "FIRST_CHECK_WAIT", 0)   # `enable` waiting for the first check has its own test
    claudecode.enable()
    assert claudecode.enabled() is True
    start = time.monotonic()
    assert claudecode.signed_in() is False   # the first answer, before the first check ends
    assert time.monotonic() - start < 0.5
    until(claudecode.signed_in, "signed_in never became true")
    assert len([c for c in calls(standin) if c["argv"][:2] == ["auth", "status"]]) == 1


def test_a_check_older_than_a_minute_starts_again_in_the_background(standin, monkeypatch):
    claudecode.enable()
    until(claudecode.signed_in, "signed_in never became true")
    monkeypatch.setenv("CLAUDE_STANDIN_SIGNED_IN", "0")
    assert claudecode.signed_in() is True   # still the last check; no new one yet
    assert len(calls(standin)) == 1
    monkeypatch.setattr(claudecode, "_checked_at", time.monotonic() - claudecode.CHECK_EVERY - 1)
    start = time.monotonic()
    claudecode.signed_in()
    assert time.monotonic() - start < 0.5
    until(lambda: claudecode.signed_in() is False, "the refresh never said not signed in")
    assert len(calls(standin)) == 2


def test_not_signed_in_says_so_and_a_failed_run_starts_a_fresh_check(standin, monkeypatch):
    claudecode.enable()
    until(claudecode.signed_in, "signed_in never became true")
    monkeypatch.setenv("CLAUDE_STANDIN_SIGNED_IN", "0")
    with pytest.raises(SuggestionError) as e:
        claudecode.ask(REQUEST)
    assert str(e.value) == claudecode.NOT_SIGNED_IN
    until(lambda: claudecode.signed_in() is False, "signed_in stayed true after the run said not signed in")


def test_the_conftest_stub_is_the_default_and_says_not_signed_in(monkeypatch):
    # no standin fixture: the command is what conftest.py set for every test
    claudecode._reset()
    try:
        assert "claude-stub" in claudecode.command()[0]
        claudecode.enable()
        time.sleep(1.0)
        assert claudecode.signed_in() is False
        with pytest.raises(SuggestionError):
            claudecode.ask(REQUEST)
    finally:
        claudecode._reset()
