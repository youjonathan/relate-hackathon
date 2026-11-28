import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gatekeeper.passkeys import SoftwarePasskey, b64u_encode

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "tools" / "passkey-check" / "serve.py"


@pytest.fixture
def server():
    env = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"}
    proc = subprocess.Popen(
        [sys.executable, "-u", str(SERVE), "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT,
    )
    try:
        line = proc.stdout.readline()
        assert "listening on http://localhost:" in line, line
        port = int(line.split("localhost:")[1].split("/")[0])
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def call(port, path, body=None, host=None, origin=None):
    headers = {"Host": host or f"localhost:{port}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Origin"] = origin or f"http://localhost:{port}"
    elif origin:
        headers["Origin"] = origin
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_page_is_served(server):
    code, body = call(server, "/")
    assert code == 200 and b"Passkey device check" in body


def test_software_passkey_verifies_and_changed_statement_is_refused(server):
    pk = SoftwarePasskey()
    origin = f"http://localhost:{server}"
    code, body = call(server, "/statement")
    statement = json.loads(body)["statement"].encode()
    code, body = call(server, "/register", {"public_key": b64u_encode(pk.public_key_spki_der)})
    assert code == 200 and json.loads(body)["ok"]
    code, body = call(server, "/verify", {"assertion": pk.assertion(statement, origin)})
    assert json.loads(body) == {"ok": True}
    changed = statement.replace(b"jonathan", b"jonathen")
    code, body = call(server, "/verify", {"assertion": pk.assertion(changed, origin)})
    reply = json.loads(body)
    assert not reply["ok"] and "challenge" in reply["reason"]


def test_verify_before_register_is_refused(server):
    pk = SoftwarePasskey()
    code, body = call(server, "/verify", {"assertion": pk.assertion(b"{}", f"http://localhost:{server}")})
    assert code == 400 and "no passkey" in json.loads(body)["reason"]


def test_assertion_for_another_origin_is_refused(server):
    pk = SoftwarePasskey()
    code, body = call(server, "/statement")
    statement = json.loads(body)["statement"].encode()
    call(server, "/register", {"public_key": b64u_encode(pk.public_key_spki_der)})
    code, body = call(server, "/verify", {"assertion": pk.assertion(statement, "http://localhost:1")})
    assert not json.loads(body)["ok"] and "origin" in json.loads(body)["reason"]


def test_wrong_origin_header_is_refused(server):
    pk = SoftwarePasskey()
    code, body = call(server, "/register", {"public_key": b64u_encode(pk.public_key_spki_der)},
                      origin="http://evil.example")
    assert code == 403
    code, _ = call(server, "/statement", origin="http://localhost:1")
    assert code == 403


def test_wrong_host_header_is_refused(server):
    code, _ = call(server, "/", host="evil.example")
    assert code == 403
    code, _ = call(server, "/statement", host="localhost:1")
    assert code == 403


def test_bad_key_and_bad_body_are_refused(server):
    code, body = call(server, "/register", {"public_key": "AAAA"})
    assert code == 400 and not json.loads(body)["ok"]
    code, body = call(server, "/register", {"public_key": "a$"})
    assert code == 400
    req = urllib.request.Request(f"http://127.0.0.1:{server}/verify", data=b"nope",
                                 headers={"Host": f"localhost:{server}", "Origin": f"http://localhost:{server}"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 400
