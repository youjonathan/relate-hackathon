"""The page server (docs/page-data.md): each address, a wrong Host, a wrong Origin and a POST."""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_pagedata import make_copy

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    copy = make_copy(tmp_path_factory.mktemp("page") / "copy")
    port = free_port()
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), DO_NOT_TRACK="1")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "gatekeeper.pageserver", str(copy), "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT)
    try:
        line = proc.stdout.readline()
        assert f"listening on http://localhost:{port}/" in line, line
        yield proc, port, copy
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def call(port, path, method="GET", host=None, origin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Host": host or f"localhost:{port}"}
    if origin:
        headers["Origin"] = origin
    c.putrequest(method, path, skip_host=True)
    for k, v in headers.items():
        c.putheader(k, v)
    c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    body = r.read().decode("utf-8")
    c.close()
    return r.status, body


def test_every_address_answers(server):
    _, port, _ = server
    status, body = call(port, "/")
    assert status == 200 and "not built yet" in body
    assert all(a in body for a in ("/api/copies", "/api/changes", "/api/changes/<id>", "/api/helpers", "/api/graph"))
    assert len(body.strip().splitlines()) == 1
    got = {}
    for path in ("/api/copies", "/api/changes", "/api/changes/version-2", "/api/helpers", "/api/graph",
                 "/api/graph?version=version-2"):
        status, body = call(port, path)
        assert status == 200, (path, body)
        got[path] = json.loads(body)
        assert got[path]["coverage"], path
    assert got["/api/copies"]["copy"] == "maya-laptop"
    assert [c["id"] for c in got["/api/changes"]["changes"]] == ["version-2", "version-1"]
    assert got["/api/changes/version-2"]["coverage"] == "5 of 5 helpers with work sorted; 4 of 5 have heard version-2"
    assert got["/api/helpers"]["coverage"].startswith("5 of 5 helpers")
    assert got["/api/graph"]["paths"] == [] and len(got["/api/graph?version=version-2"]["paths"]) == 5


def test_other_addresses(server):
    _, port, _ = server
    assert call(port, "/api/changes/version-99")[0] == 404
    assert call(port, "/api/graph?version=version-99")[0] == 404
    assert call(port, "/api/nothing")[0] == 404
    assert call(port, "/api/changes/")[0] == 200


def test_the_127_host_is_allowed(server):
    _, port, _ = server
    assert call(port, "/api/copies", host=f"127.0.0.1:{port}")[0] == 200


def test_a_wrong_host_is_refused(server):
    _, port, _ = server
    for host in ("evil.example", f"localhost:{port + 1}", "localhost", f"localhost.evil.example:{port}"):
        assert call(port, "/api/copies", host=host)[0] == 403, host


def test_a_wrong_origin_is_refused(server):
    _, port, _ = server
    for origin in ("http://evil.example", f"http://localhost:{port + 1}", f"https://localhost:{port}", "null"):
        assert call(port, "/api/copies", origin=origin)[0] == 403, origin
    assert call(port, "/api/copies", origin=f"http://localhost:{port}")[0] == 200


def test_anything_but_get_is_405(server):
    _, port, _ = server
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        assert call(port, "/api/changes", method=method)[0] == 405, method
    assert call(port, "/api/changes", method="POST", host="evil.example")[0] == 403


def test_binds_to_127_only(server):
    _, port, _ = server
    out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    assert f"127.0.0.1:{port}" in out and "*:" not in out


def test_one_line_per_request_then_stops_by_its_process_id(server):
    proc, port, copy = server
    call(port, "/api/helpers")
    proc.terminate()  # the id this test started
    out, _ = proc.communicate(timeout=20)
    assert "GET /api/helpers -> 200" in out
    assert out.strip().endswith("stopped")
    assert proc.returncode == 0
    deadline = time.time() + 10
    while time.time() < deadline:
        found = subprocess.run(["pgrep", "-f", f"--database {copy / 'graph'}"], capture_output=True, text=True)
        if not found.stdout.strip():
            break
        time.sleep(0.2)
    assert found.stdout.strip() == "", "the read-only server is still running"
