"""`start --events --answer publish=yes|no` and the `ask` event (docs/start.md, "Starting in the app"), and the collaborator check
that does not stop the app (docs/start.md, docs/join.md). Nothing here calls GitHub or starts a copy: the question is reached
through `start.main` with the rest of the run replaced by a stand-in."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import githubkeys, start

REPO = Path(__file__).resolve().parent.parent
URL = "https://github.com/team/pantry"

RUNNER = """
import sys
sys.path.insert(0, %r)
from gatekeeper import start
start.repo_visibility = lambda url, also=(): %r
def run(args):
    start.GIVEN_ANSWERS = start.parse_answers(args.answer)   # what the real run does first
    answer = start.publish_step(%r, None)
    print("went on", answer["agreed_public"])
    return 0
start.run = run
sys.exit(start.main(sys.argv[1:]))
"""


def main_run(*args, seen="public"):
    code = RUNNER % (str(REPO / "src"), seen, URL)
    done = subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, cwd=REPO)
    lines = [json.loads(line) for line in done.stdout.splitlines()]   # every stdout line is one JSON object
    return done.returncode, lines


@pytest.mark.parametrize("seen", ["public", "unknown"])
def test_with_no_answer_the_app_gets_one_ask_event_and_exit_status_3(seen):
    code, lines = main_run("--events", seen=seen)
    assert code == 3
    asks = [e for e in lines if e["event"] == "ask"]
    assert len(asks) == 1 and sorted(asks[0]) == ["event", "key", "text"] and asks[0]["key"] == "publish"
    assert "anyone" in asks[0]["text"] and URL in asks[0]["text"] and "\n" not in asks[0]["text"] and "`" not in asks[0]["text"]
    assert not [e for e in lines if e["event"] in ("error", "step")] and not any("went on" in e.get("text", "") for e in lines)


def test_answer_yes_goes_on_as_a_typed_yes_would():
    code, lines = main_run("--events", "--answer", "publish=yes")
    assert code == 0 and not [e for e in lines if e["event"] == "ask"]
    assert {"event": "say", "text": "went on True"} in lines


def test_answer_no_stops_as_a_no_does_today():
    code, lines = main_run("--events", "--answer", "publish=no")
    assert code == 1 and not [e for e in lines if e["event"] == "ask"]
    errors = [e for e in lines if e["event"] == "error"]
    assert len(errors) == 1 and "not carried on" in errors[0]["text"] and "Nothing was pushed" in errors[0]["text"]


def test_a_private_repo_asks_nothing_even_with_no_answer():
    code, lines = main_run("--events", seen="private")
    assert code == 0 and not [e for e in lines if e["event"] == "ask"]


def test_only_publish_with_yes_or_no_is_known():
    assert start.parse_answers(["publish=no", "publish=yes"]) == {"publish": "yes"}
    for bad in ("publish=maybe", "opencode=yes", "publish", "=yes"):
        with pytest.raises(start.StartError, match="--answer takes publish=yes or publish=no"):
            start.parse_answers([bad])


def test_at_a_terminal_the_question_is_asked_as_before(monkeypatch, capsys):
    monkeypatch.setattr(start, "repo_visibility", lambda url, also=(): "public")
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: "yes")
    assert start.publish_step(URL, None)["agreed_public"] is True
    assert "anyone on the internet can read it" in capsys.readouterr().out


# ---- the collaborator check ----------------------------------------------------------------------------------------

def test_the_repos_own_owner_is_not_checked(monkeypatch):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: pytest.fail("the owner is not checked"))
    monkeypatch.setattr(start, "need_terminal", lambda why: pytest.fail("nothing is asked"))
    start.admit_collaborator("Team", URL)   # case does not matter
    start.admit_collaborator("team", "git@github.com:Team/pantry.git")


def test_an_unmade_check_goes_on_with_one_plain_line_when_the_app_runs_it(monkeypatch, capsys):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: None)
    monkeypatch.setattr(start, "need_terminal", lambda why: pytest.fail("the app cannot ask"))
    start.admit_collaborator("noor", URL, go_on_unchecked=True)
    out = capsys.readouterr().out
    assert out.count("Could not check that noor is a collaborator of team/pantry") == 1 and "`" not in out


def test_a_no_from_the_check_still_stops_the_app(monkeypatch):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: False)
    with pytest.raises(start.StartError, match="noor is not a collaborator of team/pantry"):
        start.admit_collaborator("noor", URL, go_on_unchecked=True)


def test_the_github_path_asks_to_stop_helpers_without_the_passkey_words(monkeypatch, capsys):
    monkeypatch.setattr(start, "processes_in", lambda folders: None)
    start.check_helpers(Path("/nonexistent"), set(), passkey=False)
    out = capsys.readouterr().out
    assert "Stop every AI coding helper working in this project before you go on." in out and "passkey" not in out.split("The check")[0]
