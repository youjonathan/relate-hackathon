"""The Notes assistant and the event suggestion through the person's own Claude Code (src/gatekeeper/claudecode.py,
docs/assistant.md): a real page server started with `--claude-code` and the stand-in `tests/claude_standin.py` as its
`claude`, checked the way the key path's suggestions are. No real `claude` and no real call to Anthropic is ever made.
"""

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_app_writes import Page, free_port
from test_assistant import FAKE_KEY, PASTED, ROOT, StandIn, clean_env, poll
from test_pagedata import make_copy

from gatekeeper import assistant, eventtext

STANDIN = ROOT / "tests" / "claude_standin.py"
RULES = (ROOT / "demo" / "event" / "relate-rules-2026-11-27.txt").read_text(encoding="utf-8")
MODEL = json.loads((ROOT / "src" / "gatekeeper" / "assistant_contract.json").read_text(encoding="utf-8"))["model"]


class CPage(Page):
    """A page server with this test's own environment and, when asked, `--claude-code`."""

    def __init__(self, copy_dir, port, env, claude_code=True):
        self.copy, self.port = Path(copy_dir), port
        self.origin = f"http://localhost:{port}"
        args = [sys.executable, "-u", "-m", "gatekeeper.pageserver", str(copy_dir), "--port", str(port),
                "--person", "jonathan"]
        if claude_code:
            args.append("--claude-code")
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT)
        self.pid = self.proc.pid
        line = self.proc.stdout.readline()
        assert f"listening on http://localhost:{port}/" in line, line

    def stop(self) -> str:
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=30)
        out = self.proc.stdout.read()
        self.proc.stdout.close()
        return out


@pytest.fixture
def copy_dir(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def env(tmp_path):
    """The page server's environment: no key, no relay, the stand-in as `claude`, a call log."""
    log = tmp_path / "calls.jsonl"
    e = clean_env(RELATE_ASSISTANT_CLAUDE=f"{shlex.quote(sys.executable)} {shlex.quote(str(STANDIN))}",
                  CLAUDE_STANDIN_LOG=str(log), CLAUDE_STANDIN_KIND="notes")
    e["log"] = str(log)
    return e


def start(copy_dir, env, **kw):
    e = {k: v for k, v in env.items() if k != "log"}
    return CPage(copy_dir, free_port(), e, **kw)


def runs(env) -> list:
    path = Path(env["log"])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return [r for r in rows if "-p" in r["argv"]]


def statuses(env) -> list:
    path = Path(env["log"])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return [r for r in rows if r["argv"][:2] == ["auth", "status"]]


def until(check, what, wait=15):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError(what)


def source_is(page, want):
    return until(lambda: page.get("/api/assistant")[1]["source"] == want, f"source never became {want}")


def wait_event(page, sid):
    def ready():
        status, a = page.get(f"/api/event/suggest/{sid}")
        assert status == 200, a
        return a if a["status"] != "writing" else None
    return until(ready, "the event suggestion to be written", 40)


def test_a_notes_suggestion_is_made_through_claude_code_and_saved_like_the_keys(copy_dir, env):
    page = start(copy_dir, env)
    try:
        source_is(page, "claude")
        assert page.get("/api/assistant") == (200, {"source": "claude", "model": MODEL, "relay_host": None})
        status, answer = page.post("/api/suggestions", {"pasted": PASTED, "version": "version-2"})
        assert status == 202 and answer["status"] == "writing" and answer["ok"] is True
        done = poll(page, answer["id"])
        assert done["status"] == "ready", done
        assert set(done) == {"id", "created_at", "person", "version", "source", "pasted", "state", "status", "suggestion"}
        assert done["source"] == "claude" and done["person"] == "jonathan" and done["pasted"] == PASTED.strip()
        s = done["suggestion"]
        assert s["fits"] and [p["part"] for p in s["parts"]] == sorted(
            p["id"] for p in done["state"]["parts"] if p["under"] is None)
        assert s["new_parts"][0]["title"] == "Paste row"
        (run,) = runs(env)
        assert run["argv"][run["argv"].index("--model") + 1] == MODEL
        assert "ANTHROPIC_API_KEY" not in run["env"] and PASTED.strip() in run["stdin"]
    finally:
        out = page.stop()
    assert "Traceback" not in out


def test_an_event_suggestion_is_made_through_claude_code_and_saved_like_the_keys(copy_dir, env):
    env["CLAUDE_STANDIN_KIND"] = "event"
    page = start(copy_dir, env)
    try:
        source_is(page, "claude")
        status, started = page.post("/api/event/suggest", {"source": "a", "paste": "  " + RULES + "\n"})
        assert status == 202 and started["ok"] and started["status"] == "writing", started
        a = wait_event(page, started["id"])
        assert a["status"] == "ready", a
        assert a["sha256"] == eventtext.sha256_text(RULES.strip()) and a["name"] == "Relate by Neo4j Hackathon"
        assert a["deadline"] == {"words": "Dec 11, 2026 @ 6:00pm PST", "utc": "2026-12-12T02:00:00Z"}
        assert len(a["lines"]) == 5 and len(a["items"]) == 5 and a["left_out"] == []
        (path,) = (copy_dir / "suggestions").glob("suggestion-*.json")
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        assert on_disk["kind"] == "event" and on_disk["source"] == "claude" and on_disk["status"] == "ready"
        (run,) = runs(env)
        assert RULES.strip().replace("@", "\uff20") in run["stdin"] and RULES.strip() not in " ".join(run["argv"])
    finally:
        out = page.stop()
    assert "Traceback" not in out


def test_without_claude_code_the_stand_in_is_never_called_even_when_it_says_signed_in(copy_dir, env):
    page = start(copy_dir, env, claude_code=False)
    try:
        time.sleep(1.5)
        assert page.get("/api/assistant") == (200, {"source": "none", "model": MODEL, "relay_host": None, "step": "signin"})
        status, answer = page.post("/api/suggestions", {"pasted": PASTED, "version": "version-2"})
        assert status == 503 and answer["reason"] == assistant.NOT_CONNECTED
        status, answer = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 503 and "Claude Code on this laptop" in answer["reason"]
    finally:
        page.stop()
    assert not Path(env["log"]).exists()


def test_a_key_in_the_environment_wins_and_the_stand_in_is_never_called(copy_dir, env):
    anthropic = StandIn()
    env["ANTHROPIC_API_KEY"] = FAKE_KEY
    env["RELATE_ANTHROPIC_URL"] = f"http://127.0.0.1:{anthropic.port}/v1/messages"
    page = start(copy_dir, env)
    try:
        time.sleep(1.5)   # the sign-in check has ended, so "claude" would show if it could
        assert statuses(env), "the stand-in's sign-in check should have run"
        assert page.get("/api/assistant") == (200, {"source": "key", "model": MODEL, "relay_host": None})
        status, answer = page.post("/api/suggestions", {"pasted": PASTED, "version": "version-2"})
        assert status == 202
        done = poll(page, answer["id"])
        assert done["status"] == "ready" and done["source"] == "key", done
        assert len(anthropic.seen) == 1 and anthropic.seen[0][1]["x-api-key"] == FAKE_KEY
        assert runs(env) == []
    finally:
        out = page.stop()
        anthropic.close()
    assert FAKE_KEY not in out
    for f in (copy_dir / "suggestions").glob("*"):
        assert FAKE_KEY not in f.read_text(encoding="utf-8")


def test_a_stand_in_that_is_not_signed_in_gives_none_and_the_plain_line(copy_dir, env):
    env["CLAUDE_STANDIN_SIGNED_IN"] = "0"
    page = start(copy_dir, env)
    try:
        until(lambda: statuses(env), "the sign-in check never ran")
        time.sleep(0.5)
        assert page.get("/api/assistant") == (200, {"source": "none", "model": MODEL, "relay_host": None, "step": "signin"})
        status, answer = page.post("/api/suggestions", {"pasted": PASTED, "version": "version-2"})
        assert status == 503 and answer["ok"] is False
        assert answer["reason"] == ("The assistant needs Claude Code on this laptop. "
                                    "Open Terminal, run claude once and sign in.")
        status, answer = page.post("/api/event/suggest", {"source": "a", "paste": RULES})
        assert status == 503 and answer["reason"] == ("The event suggestion needs Claude Code on this laptop. "
                                                      "Open Terminal, run claude once and sign in.")
        assert page.get("/api/suggestions")[1]["suggestions"] == []
    finally:
        page.stop()
    assert runs(env) == []
