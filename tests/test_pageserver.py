"""The page server (docs/page-data.md): each address, a wrong Host, a wrong Origin and a POST."""

import http.client
import json
import os
import signal
import socket
import threading
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_pagedata import make_copy, relate_pids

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


def call_full(port, path, method="GET", host=None, origin=None):
    """(status, headers, body bytes)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", host or f"localhost:{port}")
    if origin:
        c.putheader("Origin", origin)
    c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    body = r.read()
    headers = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, headers, body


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
    assert status == 200 and "<html" in body  # the page itself (the next tests look at it)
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
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "CONNECT", "FOO"):
        assert call(port, "/api/changes", method=method)[0] == 405, method
    assert call(port, "/api/changes", method="POST", host="evil.example")[0] == 403


def test_binds_to_127_only(server):
    _, port, _ = server
    out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    assert f"127.0.0.1:{port}" in out and "*:" not in out


def test_a_dead_relate_server_is_restarted_on_the_next_request(server):
    _, port, copy = server
    assert call(port, "/api/helpers")[0] == 200
    pids = relate_pids(copy / "graph")
    assert len(pids) == 1  # the check can see the running server
    os.kill(int(pids[0]), signal.SIGKILL)  # the child the page server started, by its id
    time.sleep(0.5)
    status, body = call(port, "/api/helpers")
    assert status == 200, body
    assert call(port, "/api/helpers")[0] == 200
    assert len(relate_pids(copy / "graph")) == 1


def test_an_unexpected_error_is_a_json_500_and_the_server_goes_on(tmp_path, capsys):
    from gatekeeper.pageserver import make_server
    server = make_server(make_copy(tmp_path / "copy"), 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        server.data.helpers = lambda: 1 / 0
        status, body = call(port, "/api/helpers")
        assert status == 500 and json.loads(body)["ok"] is False
        assert "failed: ZeroDivisionError" in capsys.readouterr().out
        assert call(port, "/api/copies")[0] == 200
        def broken():
            from gatekeeper.pagedata import PageDataError
            raise PageDataError("the read-only server did not start for x")
        server.data.changes = broken
        status, body = call(port, "/api/changes")
        assert status == 503 and "read-only server" in json.loads(body)["reason"]
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        server.data.close()


APP = ROOT / "src" / "gatekeeper" / "app"
STATIC = {"index.html": "text/html", "look.css": "text/css", "app.js": "text/javascript"}


def test_the_root_is_the_page(server):
    _, port, _ = server
    status, headers, body = call_full(port, "/")
    assert status == 200 and headers["content-type"] == "text/html; charset=utf-8"
    assert body == (APP / "index.html").read_bytes()
    assert call_full(port, "/app/index.html")[2] == body


def test_each_static_file_answers_with_its_type(server):
    _, port, _ = server
    for name, kind in STATIC.items():
        status, headers, body = call_full(port, f"/app/{name}")
        assert status == 200, name
        assert headers["content-type"] == f"{kind}; charset=utf-8", name
        assert body == (APP / name).read_bytes(), name
        assert headers["cache-control"] == "no-store", name
    # bloom.js is in the table; it answers when the file is there and is 404 when it is not
    status, headers, _ = call_full(port, "/app/bloom.js")
    assert status == (200 if (APP / "bloom.js").exists() else 404)
    if status == 200:
        assert headers["content-type"] == "text/javascript; charset=utf-8"


def test_nothing_else_under_app_answers(server):
    _, port, _ = server
    for path in ("/app/nothing.js", "/app/../pageserver.py", "/app/%2e%2e/x", "/app/%2e%2e/pageserver.py",
                 "/app/", "/app", "/app//index.html", "/app/index.html/../look.css", "/app/sub/app.js",
                 "/app/APP.JS", "/app/app.js%00", "/app/..%2fpageserver.py", "/app/__init__.py"):
        status, headers, body = call_full(port, path)
        assert status == 404, (path, status)
        assert b"def " not in body and b"<html" not in body, path


def test_the_page_has_a_security_header(server):
    _, port, _ = server
    for path in ("/", "/app/index.html", "/app/look.css", "/app/app.js"):
        policy = call_full(port, path)[1]["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self'" in policy, path
        assert "https://fonts.googleapis.com" in policy and "https://fonts.gstatic.com" in policy, path
        assert "frame-ancestors 'none'" in policy, path
    assert "content-security-policy" not in call_full(port, "/api/copies")[1]


def test_the_static_addresses_keep_the_server_rules(server):
    _, port, _ = server
    for path in ("/", "/app/index.html", "/app/look.css", "/app/app.js"):
        assert call_full(port, path, host=f"127.0.0.1:{port}")[0] == 200, path
        for host in ("evil.example", f"localhost:{port + 1}", "localhost", f"localhost.evil.example:{port}"):
            assert call_full(port, path, host=host)[0] == 403, (path, host)
        for origin in ("http://evil.example", f"http://localhost:{port + 1}", f"https://localhost:{port}", "null"):
            assert call_full(port, path, origin=origin)[0] == 403, (path, origin)
        assert call_full(port, path, origin=f"http://localhost:{port}")[0] == 200, path
        for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "CONNECT", "FOO"):
            assert call_full(port, path, method=method)[0] == 405, (path, method)
        assert call_full(port, path, method="POST", host="evil.example")[0] == 403, path


def test_one_line_per_request_then_stops_by_its_process_id(server):
    proc, port, copy = server
    call(port, "/api/helpers")
    proc.terminate()  # the id this test started
    out, _ = proc.communicate(timeout=20)
    assert "GET /api/helpers -> 200" in out
    assert out.strip().endswith("stopped")
    assert proc.returncode == 0
    deadline = time.time() + 10
    while time.time() < deadline and relate_pids(copy / "graph"):
        time.sleep(0.2)
    assert relate_pids(copy / "graph") == [], "the read-only server is still running"

