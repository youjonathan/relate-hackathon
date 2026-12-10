"""No program the page server starts holds a sign-in name (docs/assistant.md, docs/crew.md): `ANTHROPIC_API_KEY` and the
other names in `crew.AUTH_NAMES` are taken out of the environment of the crew's runner, of each job's `claude -p`, of
the Claude Code answer run and of anything else the page server starts (git, the demo's tests). The page server keeps the
key it was started with in memory (`assistant.hold_key`) so that its own children cannot inherit it.

Real page servers (key path: a made-up key in the environment; Claude Code path: `--claude-code` and the stand-ins).
No real model call and no real `claude` is ever made."""

import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import assistant, crew, demotests
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_assistant import PASTED, ROOT, clean_env
from test_assistant_claudecode import STANDIN
from test_crew_routes import SMALL, Page, a_report, free_port, page, world  # noqa: F401  (fixtures and helpers)
from test_crew import CLAUDE, V1
from test_crew_run import FULL, calls, stand_in_env
from test_research_command import ready

CANARY = "sk-ant-canary-0123456789-child-env"
OTHERS = {"ANTHROPIC_AUTH_TOKEN": "canary-auth-token", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9/canary",
          "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_FOUNDRY_API_KEY": "canary-foundry"}


def children_env_names(world) -> list:
    """The sign-in names each of the crew stand-in's calls (one `claude -p` per job) had in its environment."""
    return [c["env"] for c in calls(world) if "argv" in c]


def environment_of(pid: int) -> str:
    """The environment a running process was started with (own processes only): /proc on Linux, `ps -Eww` on macOS."""
    proc = Path(f"/proc/{pid}/environ")
    if proc.exists():
        return " ".join(proc.read_bytes().decode("utf-8", "replace").split("\0"))
    return subprocess.run(["ps", "-Eww", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout


def test_key_path_the_crew_runner_and_every_job_get_no_sign_in_name(world, ups, page):  # noqa: F811
    ready(world, ups)
    p = page(FULL, env={"ANTHROPIC_API_KEY": CANARY, **OTHERS, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:9/never"})
    status, answer = p.call("POST", "/api/research/crew", SMALL)
    assert status == 202, answer
    runner = answer["pid"]
    seen = environment_of(runner)
    assert "PATH=" in seen, "ps could not show the runner's environment"
    assert CANARY not in seen
    for name in crew.AUTH_NAMES:
        assert f" {name}=" not in f" {seen}", name
    a_report(p)
    rows = children_env_names(world)
    assert len(rows) >= 6, rows            # the six jobs and the editor each ran `claude -p`
    for names in rows:
        assert not set(names) & set(crew.AUTH_NAMES), names
    assert CANARY not in (world.tmp / "calls.jsonl").read_text(encoding="utf-8")


def test_claude_code_path_the_crew_and_the_answer_run_get_no_sign_in_name(world, ups, tmp_path):  # noqa: F811
    ready(world, ups)
    log = tmp_path / "claude-calls.jsonl"
    extra = {"RELATE_ASSISTANT_CLAUDE": f"{shlex.quote(sys.executable)} {shlex.quote(str(STANDIN))}",
             "CLAUDE_STANDIN_LOG": str(log), "CLAUDE_STANDIN_KIND": "notes", **OTHERS}
    p = CCPage(world, FULL, extra)
    try:
        wait_for(lambda: p.call("GET", "/api/assistant")[1]["source"] == "claude", "source claude")
        status, answer = p.call("POST", "/api/research/crew", SMALL)
        assert status == 202, answer
        assert CANARY not in environment_of(answer["pid"])
        a_report(p)
        status, made = p.call("POST", "/api/suggestions", {"pasted": PASTED, "version": V1})
        assert status == 202, made

        def finished():
            got = p.call("GET", f"/api/suggestions/{made['id']}")[1]
            return got if got["status"] != "writing" else None
        assert wait_for(finished, "the suggestion")["status"] == "ready"
    finally:
        p.stop()
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()]
    assert any("-p" in r["argv"] for r in rows) and any(r["argv"][:2] == ["auth", "status"] for r in rows)
    for r in rows:
        assert not set(r["env_names"]) & set(crew.AUTH_NAMES), r["env_names"]
    for names in children_env_names(world):
        assert not set(names) & set(crew.AUTH_NAMES), names
    assert "canary" not in log.read_text(encoding="utf-8").lower().replace("claude_standin", "")


class CCPage(Page):
    """`Page` started with `--claude-code`, `extra` added to its environment."""

    def __init__(self, world, script, extra):
        self.world, self.port = world, free_port()
        e = {**ENV, "HOME": str(world.tmp / "home"), "RELATE_NO_BROWSER": "1", "RELATE_CREW_CLAUDE": CLAUDE,
             "RELATE_SWITCHES_ON": "talk", **stand_in_env(world, script), **extra}
        (world.tmp / "home").mkdir(exist_ok=True)
        argv = [sys.executable, "-u", "-m", "gatekeeper.pageserver", str(world.laptop), "--port", str(self.port),
                "--person", "jonathan", "--claude-code"]
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
        line = self.proc.stdout.readline()
        assert f"listening on http://localhost:{self.port}/" in line, line


def test_hold_key_takes_the_key_out_of_the_environment_so_no_child_inherits_it_and_the_key_still_answers():
    code = ("import os, subprocess, sys\n"
            "from gatekeeper import assistant\n"
            "assistant.hold_key()\n"
            "out = subprocess.run(['/usr/bin/env'], capture_output=True, text=True).stdout\n"
            f"assert 'ANTHROPIC_API_KEY' not in os.environ and {CANARY!r} not in out\n"
            f"assert assistant._key() == {CANARY!r}\n"
            "print('held')\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                          env=clean_env(ANTHROPIC_API_KEY=CANARY))
    assert done.returncode == 0 and done.stdout.strip() == "held", done.stderr


def test_a_demo_test_and_a_crew_child_get_no_sign_in_name_even_when_the_process_has_them(monkeypatch):
    for name in (*crew.AUTH_NAMES, "CLAUDE_CODE_SOMETHING"):
        monkeypatch.setenv(name, "canary")
    assert not set(demotests._environment("step", "/x")) & set(crew.AUTH_NAMES)
    assert not set(crew.child_env()) & set(crew.AUTH_NAMES) and "CLAUDE_CODE_SOMETHING" not in crew.child_env()


def test_hold_key_is_idempotent_and_an_environment_key_set_later_still_wins(monkeypatch):
    monkeypatch.setattr(assistant, "_HELD_KEY", "")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assistant.hold_key()
    assert assistant._key() == ""
    monkeypatch.setenv("ANTHROPIC_API_KEY", CANARY)
    assistant.hold_key()
    assistant.hold_key()
    assert "ANTHROPIC_API_KEY" not in os.environ and assistant._key() == CANARY
    monkeypatch.setattr(assistant, "_HELD_KEY", "")
