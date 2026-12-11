"""The `overnight` switch (src/gatekeeper/app/switches.json): with it off the command `./all-nighter` refuses `start`, `parts`
and `done-when` and keeps `status`, `stop` and `summary`; the page server answers every `/api/agents` address as an unknown
address; the Agents screen's address is unknown. `RELATE_SWITCHES_ON=overnight` and the copy's `switches-on.json` turn it on.
Stand-ins only: no model call, no Claude Code or Codex, the Keychain never read (the guard in conftest covers this module)."""
import json
import subprocess

import pytest

from gatekeeper import switches
from gatekeeper.overnight.__main__ import SWITCHED_OFF
from test_agentroutes import Page, page  # noqa: F401  (the `page` fixture)
from test_overnight_run import kitchen  # noqa: F401
from test_always_on import ups  # noqa: F401
from test_hooks import world  # noqa: F401
from test_pageserver import run_app
from test_screen_agents import SCREEN, answer, spec

REVIEW = "screen-review.js"
LINE = "error: All-Nighter is switched off here (the switch overnight in src/gatekeeper/app/switches.json)\n"
GUARDED = (["start", "--parts", "x", "--until", "08:00", "--cap", "6"], ["parts"], ["done-when", "x", "--add", "one"],
           ["done-when", "x", "--accept"], ["done-when", "x", "--show"], ["done-when", "x"])
READS = ("/api/agents", "/api/agents/weekly/week-1", "/api/agents/20261205-100000/1/diff")
WRITES = ("/api/agents/start", "/api/agents/overnight", "/api/agents/weekly", "/api/agents/20261205-100000/1/merge")


def branches(repo):
    return subprocess.run(["git", "-C", str(repo), "branch", "--list", "--format=%(refname)"], capture_output=True,
                          text=True).stdout


def test_the_shipped_file_has_the_switch_and_it_is_not_what_these_tests_rely_on():
    assert "overnight" in json.loads(switches.FILE.read_text(encoding="utf-8"))


# ---- the command ----------------------------------------------------------------------------------------------------

def test_off_start_parts_and_done_when_refuse_in_one_line_and_make_nothing(overnight_off, kitchen):
    before = branches(kitchen.repo)
    for argv in GUARDED:
        done = kitchen.cli(*argv, *kitchen.where())
        assert (done.returncode, done.stdout, done.stderr) == (1, "", LINE), (argv, done)
    assert SWITCHED_OFF + "\n" == LINE[len("error: "):]
    assert not kitchen.home.exists() and kitchen.runs() == []
    assert branches(kitchen.repo) == before
    assert not (kitchen.repo / ".git" / "worktrees").exists()


def test_off_status_stop_and_summary_still_answer(overnight_off, kitchen):
    for word in ("status", "stop", "summary"):
        done = kitchen.cli(word, *kitchen.where())
        assert LINE not in done.stderr and SWITCHED_OFF not in done.stdout + done.stderr, (word, done)
        assert "error: " not in done.stdout
    run = kitchen.home / "overnight" / "20261205-100000"   # a made-up run folder is looked up, not refused
    for word in ("status", "stop", "summary"):
        done = kitchen.cli(word, str(run), *kitchen.where())
        assert SWITCHED_OFF not in done.stdout + done.stderr, (word, done)
    assert not kitchen.home.exists()


def test_the_environment_name_turns_the_command_on_over_a_false_file(overnight_off, kitchen):
    done = kitchen.cli("parts", *kitchen.where(), env={"RELATE_SWITCHES_ON": "overnight"})
    assert done.returncode == 0 and "History: can start" in done.stdout, done


def test_the_copys_switches_on_file_turns_the_command_on(overnight_off, kitchen, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "overnight")
    assert switches.write_run(kitchen.world.laptop)   # as `up` writes it
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    done = kitchen.cli("parts", *kitchen.where())
    assert done.returncode == 0 and "History: can start" in done.stdout, done
    switches.clear_run(kitchen.world.laptop)
    assert kitchen.cli("parts", *kitchen.where()).stderr == LINE


# ---- the page server ------------------------------------------------------------------------------------------------

def test_off_every_agents_address_answers_as_an_unknown_one_and_starts_nothing(overnight_off, kitchen, page):
    unknown_get = page.get("/api/nothing-here")
    unknown_post = page.post("/api/nothing-here")
    assert unknown_get[0] == 404 and unknown_post[0] == 405   # an unknown POST address answers 405 today, a GET one 404
    for path in READS:
        assert page.get(path) == unknown_get, path
    for path in WRITES:
        assert page.post(path, {"part": "x", "program": "claude"}) == unknown_post, path
    assert kitchen.runs() == []
    assert page.get("/api/switches")[1]["overnight"] is False


def test_on_through_the_environment_name_over_a_false_file(overnight_off, kitchen, page, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "overnight")
    code, body = page.get("/api/agents")
    assert (code, body["ok"]) == (200, True), body
    assert page.get("/api/switches")[1]["overnight"] is True


def test_the_copys_switches_on_file_turns_the_page_server_on_and_off_again(overnight_off, kitchen, page, monkeypatch):
    assert page.get("/api/agents")[0] == 404
    monkeypatch.setenv("RELATE_SWITCHES_ON", "overnight")
    switches.write_run(kitchen.world.laptop)
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    assert page.get("/api/agents")[0] == 200   # checked at each request
    switches.clear_run(kitchen.world.laptop)
    assert page.get("/api/agents")[0] == 404


# ---- the screen -----------------------------------------------------------------------------------------------------

def test_the_screens_addresses_are_unknown_when_off_and_known_when_on():
    for hash_ in ("#/agents", "#/agents/run-1/1", "#/review/run-1/1", "#/review/run-1/1/code"):
        for off in ({"overnight": False}, {}, {"$fail": True}):
            out = run_app(spec(hash_=hash_, steps=[{"interval": True}, {"fire": 5000}],
                               extra={"/api/switches": off}), SCREEN, REVIEW)
            assert not [p for p in out["fetched"] if p.startswith("/api/agents")], (hash_, off)
            assert out["posted"] == []
            unknown = run_app({"hash": "#/nothing-here", "answers": {"/api/switches": off}, "steps": [{"interval": True}]}, SCREEN, REVIEW)
            assert out["screen"] == unknown["screen"], (hash_, off)
        on = run_app(spec(hash_=hash_, steps=[{"interval": True}], extra={"/api/switches": {"overnight": True}}), SCREEN, REVIEW)
        assert [p for p in on["fetched"] if p.startswith("/api/agents")], hash_
        assert on["screen"] != unknown["screen"]
