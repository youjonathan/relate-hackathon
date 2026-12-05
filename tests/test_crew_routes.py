"""The crew on the page (docs/page-data.md `crew` and `runs`, docs/app-writes.md `POST /api/research/crew` and
`/stop`), against a real running `up` and a real page server in temporary folders, with the crew's stand-in for
`claude -p` (`tests/crew_standin.py`): no model is used and `HOME` is a fresh temporary folder. Ports are from 8800 up.
Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import copy
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time

import pytest

from gatekeeper import crew, crewwrites
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_crew import CAL, CLAUDE, IDEA, V1, crew_cli, make_world, refused_by_crew  # noqa: F401
from test_crew_run import ALL_DONE, FULL, note, run_ok, stand_in_env  # noqa: F401
from test_event_statements import LN1
from test_pageserver import run_app
from test_research_command import ready

SMALL = {"minutes": 2, "cap_usd": 5, "rounds": 1}


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def free_port(start=8800) -> int:
    for port in range(start, start + 200):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise AssertionError("no free port from 8800 up")


class Page:
    """One page server subprocess on a world's copy, noted by its process id."""

    def __init__(self, world, script=None, person="maya", env=None, claude=CLAUDE):
        self.world, self.port = world, free_port()
        e = {**ENV, "HOME": str(world.tmp / "home"), "RELATE_NO_BROWSER": "1", "RELATE_CREW_CLAUDE": claude,
             **(stand_in_env(world, script) if script is not None else {}), **(env or {})}
        (world.tmp / "home").mkdir(exist_ok=True)
        argv = [sys.executable, "-u", "-m", "gatekeeper.pageserver", str(world.laptop), "--port", str(self.port)]
        if person:
            argv += ["--person", person]
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=e)
        line = self.proc.stdout.readline()
        assert f"listening on http://localhost:{self.port}/" in line, line

    def call(self, method, path, body=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        raw = json.dumps(body).encode() if body is not None else b""
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        if origin:
            c.putheader("Origin", f"http://localhost:{self.port}")
        if body is not None:
            c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(raw)))
        c.endheaders(raw)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, json.loads(data)

    def research(self):
        status, body = self.call("GET", "/api/research")
        assert status == 200, body
        return body

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc.stdout.close()


@pytest.fixture
def page(world, ups):
    made = []

    def make(script=None, **kw):
        p = Page(world, script, **kw)
        made.append(p)
        return p
    yield make
    for p in made:
        p.stop()
    for state in (world.tmp / "crew").glob("researchrun-*/state.json"):  # a runner left behind is stopped by its process id
        pid = (json.loads(state.read_text()) or {}).get("pid")
        if crew.command_of(pid):
            os.kill(pid, signal.SIGTERM)


def slow(script, seconds=4):
    s = copy.deepcopy(script)
    s["jobs"]["field"]["1"]["sleep"] = seconds
    return s


def test_look(world, ups, page):
    ready(world, ups)
    p = page(slow(FULL, 6))
    status, body = p.call("POST", "/api/research/crew", SMALL)
    print(status, body)
    r = p.research()
    print(json.dumps(r["runs"], indent=1), json.dumps(r["crew"]))
    status, body = p.call("POST", "/api/research/crew", {})
    print(status, body)
    wait_for(lambda: p.research()["runs"][0]["report"], "report", 120)
    r = p.research()
    print(json.dumps(r["runs"], indent=1), json.dumps(r["crew"]))
