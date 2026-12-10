"""The page server's write side (docs/app-writes.md): drafts, preview, the confirm step, signing
and admitting a passkey, against a real running `up` and a real page server in temporary folders.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): its private key is an
ordinary object in memory, so these tests show the checks work, not that a real passkey
protects anyone. Real protection needs a real passkey in a real device (docs/passkeys.md).
"""

import http.client
import json
import hashlib
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_changes
from test_always_on import ENV, Up, ups, wait_for  # noqa: F401  (ups is a fixture)
from test_changes import World, L, C, JONATHAN

from gatekeeper import cli, keys, passkeys, slips
from gatekeeper.copy import Copy

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Page:
    """One page server subprocess, stopped by its process id."""

    def __init__(self, copy, port, person=JONATHAN, project=None):
        self.copy, self.port = Path(copy), port
        self.origin = f"http://localhost:{port}"
        args = [sys.executable, "-u", "-m", "gatekeeper.pageserver", str(copy), "--port", str(port)]
        if person:
            args += ["--person", person]
        if project:
            args += ["--project", str(project)]
        # the server's output (its log lines and stderr) goes to a file in the test's folder, kept after the test, so a
        # failure names the server's own reason; nothing reads a pipe that could fill
        self.log = self.copy.parent / f"page-server-{port}.log"
        self._log = open(self.log, "w", encoding="utf-8")
        self.proc = subprocess.Popen(args, stdout=self._log, stderr=subprocess.STDOUT,
                                     text=True, env=ENV, cwd=ROOT)
        self.pid = self.proc.pid
        deadline = time.monotonic() + 120
        while f"listening on http://localhost:{port}/" not in self.log_tail(50):
            assert self.proc.poll() is None and time.monotonic() < deadline, self.log_tail(50)
            time.sleep(0.05)

    def request(self, method, path, body=None, *, host=None, origin="own", ctype="application/json",
                raw=None, length=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        data = raw if raw is not None else (b"" if body is None else json.dumps(body).encode("utf-8"))
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", host or f"localhost:{self.port}")
        if origin == "own":
            origin = self.origin
        if origin:
            c.putheader("Origin", origin)
        if ctype:
            c.putheader("Content-Type", ctype)
        c.putheader("Content-Length", str(len(data) if length is None else length))
        c.endheaders()
        if length is None:
            c.send(data)
        r = c.getresponse()
        text = r.read().decode("utf-8")
        c.close()
        assert "Traceback" not in text
        if not 200 <= r.status < 300:
            print(f"page server log after {method} {path} answered {r.status}:\n{self.log_tail()}")   # pytest shows it when the test fails
        try:
            return r.status, json.loads(text)
        except ValueError:
            return r.status, text

    def log_tail(self, lines=8):
        """The last lines the page server wrote to stderr."""
        log = getattr(self, "_log", None)   # a subclass that builds its own server has no log file
        if log is None:
            return ""
        log.flush()
        return "".join(self.log.read_text(encoding="utf-8", errors="replace").splitlines(True)[-lines:])

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        if body is None and "raw" not in kw:
            body = {}
        return self.request("POST", path, body, **kw)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if getattr(self, "_log", None) is not None:
            self._log.close()


class App:
    def __init__(self, world, up, page):
        self.world, self.up, self.page = world, up, page

    def draft(self, **fields):
        status, answer = self.page.post("/api/drafts", fields)
        assert status == 201, answer
        return answer["id"], answer["statement"]

    def first_draft(self):
        return self.draft(idea_title="Clipboard", sentence="an app saves everything you copy", reason="",
                          add=["Background saver", "Account sign-in", "History"])

    def assertion(self, text, passkey=None):
        return (passkey or self.world.passkey).assertion(text.encode("utf-8"), self.page.origin)

    def confirm(self, draft_id):
        status, answer = self.page.post(f"/api/drafts/{draft_id}/challenge")
        assert status == 200, answer
        return answer

    def sign(self, draft_id, text=None, assertion=None, passkey=None):
        shown = self.confirm(draft_id)["statement"]
        return self.page.post(f"/api/drafts/{draft_id}/sign", {
            "statement": shown if text is None else text,
            "assertion": assertion or self.assertion(shown, passkey)})

    def signed(self, draft_id):
        status, answer = self.sign(draft_id)
        assert status == 200 and answer["outcome"] == "accepted", answer
        return answer

    def change_ids(self):
        status, answer = self.page.get("/api/changes")
        assert status == 200
        return [c["id"] for c in answer["changes"]]

    def first_signed(self):
        draft_id, text = self.first_draft()
        self.signed(draft_id)
        wait_for(lambda: draft_id in self.change_ids(), "the signed change on /api/changes")
        adds = json.loads(text)["adds"]
        return draft_id, [a.split("|")[0] for a in adds]

    def second_draft(self, version, choice_ids):
        return self.draft(replaces=version, goes=[choice_ids[0]],
                          sentence="You paste earlier copies from the keyboard, not from an app.",
                          reason="nobody opens a clipboard app in the middle of typing", add=["Keyboard row"])


@pytest.fixture
def world(tmp_path, monkeypatch):
    port = free_port()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = World(tmp_path)
    w.port = port
    yield w
    w.close_all()


@pytest.fixture
def app(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = Page(world.laptop, world.port)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


# ---- 1. draft, preview, confirm, sign, and the other copy gets it ------------------------

def test_a_change_is_drafted_previewed_confirmed_signed_and_the_other_copy_receives_it(world, ups):
    laptop = ups(world.laptop, world.shared, L, every="30").ready()
    cloud = ups(world.cloud, world.shared, C, every="0.3").ready()
    page = Page(world.laptop, world.port)
    try:
        a = App(world, laptop, page)
        v1, choices = a.first_signed()
        assert wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 1,
                        "the cloud copy to hear the first change", timeout=25)

        v2, text2 = a.second_draft(v1, choices)
        assert page.get("/api/drafts")[1]["coverage"] == "2 of 2 draft files read (a file that is not a change is not listed)"
        assert page.get(f"/api/drafts/{v2}")[1]["statement"] == text2
        assert {d["id"] for d in page.get("/api/drafts")[1]["drafts"]} == {v1, v2}

        graph_before = page.get("/api/graph")[1]
        log_before = (world.laptop / "changes.jsonl").read_bytes()
        status, preview = page.post(f"/api/drafts/{v2}/preview")
        assert status == 200 and preview["ok"] and preview["note"] == "nothing was saved", preview
        assert preview["preview"]["coverage"]
        assert (world.laptop / "changes.jsonl").read_bytes() == log_before
        assert page.get("/api/graph")[1] == graph_before

        shown = a.confirm(v2)
        assert shown["statement"] == text2 and shown["origin"] == page.origin and shown["person"] == JONATHAN
        assert shown["credential"] == world.credential()
        import base64, hashlib
        assert shown["challenge"] == base64.urlsafe_b64encode(
            hashlib.sha256(text2.encode()).digest()).rstrip(b"=").decode()

        a.signed(v2)
        wait_for(lambda: v2 in a.change_ids(), "the second change on /api/changes")
        change = next(c for c in page.get("/api/changes")[1]["changes"] if c["id"] == v2)
        assert change["signer"] == JONATHAN and change["current"] and change["replaces"] == [v1]
        wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 2,
                 "the cloud copy to hear the second change", timeout=25)
    finally:
        page.stop()
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


# ---- 2. refusals of the signature ---------------------------------------------------------

def test_a_wrong_passkey_is_refused_and_changes_nothing(app):
    v1, choices = app.first_signed()
    v2, _ = app.second_draft(v1, choices)
    status, answer = app.sign(v2, passkey=passkeys.SoftwarePasskey())
    assert status == 409 and answer["ok"] is False and answer["outcome"] != "accepted", answer
    assert answer["headline"] and answer["note"] == "nothing was signed or changed"
    assert app.change_ids() == [v1]


def test_changed_text_is_refused_by_the_server_before_the_gatekeeper_sees_it(app):
    v1, choices = app.first_signed()
    v2, text2 = app.second_draft(v1, choices)
    changed = text2.replace("from the keyboard", "from the keyboars")
    assert changed != text2
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    status, answer = app.sign(v2, text=changed, assertion=app.assertion(changed))
    assert status == 409 and "byte for byte" in answer["reason"], answer
    # the same hash trick with a different spelling of the same JSON is refused too
    spaced = json.dumps(json.loads(text2), indent=1)
    assert app.sign(v2, text=spaced, assertion=app.assertion(spaced))[0] == 409
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before
    assert app.change_ids() == [v1]


def test_an_assertion_moved_from_another_statement_is_refused(app):
    v1, choices = app.first_signed()
    v2, _ = app.second_draft(v1, choices)
    v3, text3 = app.draft(replaces=v1, goes=[choices[1]], sentence="a different second plan",
                          reason="another reason")
    moved = app.assertion(text3)  # a real signature, over the other draft
    status, answer = app.sign(v2, assertion=moved)
    assert status == 409 and answer["outcome"] != "accepted", answer
    assert app.change_ids() == [v1]


def test_signing_twice_changes_nothing(app):
    v1, choices = app.first_signed()
    v2, text2 = app.second_draft(v1, choices)
    shown = app.confirm(v2)["statement"]
    assertion = app.assertion(shown)
    body = {"statement": shown, "assertion": assertion}
    assert app.page.post(f"/api/drafts/{v2}/sign", body)[0] == 200
    wait_for(lambda: v2 in app.change_ids(), "the change")
    graph = app.page.get("/api/graph")[1]
    log = (app.world.laptop / "changes.jsonl").read_bytes()
    status, answer = app.page.post(f"/api/drafts/{v2}/sign", body)  # the same bytes again
    assert status == 409 and answer["outcome"] != "accepted", answer
    assert app.sign(v2)[0] == 409  # and with a fresh assertion
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log
    assert app.page.get("/api/graph")[1] == graph
    assert app.change_ids().count(v2) == 1


def test_nothing_is_signed_for_another_person_or_without_one(app, world):
    v1, _ = app.first_draft()
    status, answer = app.page.post("/api/drafts", {"idea_title": "x", "sentence": "s", "person": "matthew"})
    assert status == 400 and "person" in answer["reason"]
    page = Page(world.laptop, free_port(), person=None)
    try:
        assert page.post("/api/drafts", {"idea_title": "x", "sentence": "s"})[0] == 503
        assert page.get(f"/api/drafts/{v1}")[0] == 200  # reading a draft needs no person
    finally:
        page.stop()


def test_a_draft_naming_someone_else_is_not_confirmed_or_signed(app, world):
    matthews = Page(world.laptop, free_port(), person="matthew")  # a draft that names matthew, on the same copy
    try:
        status, answer = matthews.post("/api/drafts", {"idea_title": "x", "sentence": "s"})
        assert status == 201, answer
        theirs = answer["id"]
    finally:
        matthews.stop()
    status, answer = app.page.post(f"/api/drafts/{theirs}/challenge")
    assert status == 409 and "Matthew" in answer["reason"] and JONATHAN.capitalize() in answer["reason"], answer
    text = app.page.get(f"/api/drafts/{theirs}")[1]["statement"]
    status, answer = app.page.post(f"/api/drafts/{theirs}/sign",
                                   {"statement": text, "assertion": app.assertion(text)})
    assert status == 409 and "Matthew" in answer["reason"], answer
    assert app.change_ids() == []


# ---- 3. the guards on every write route ---------------------------------------------------

WRITES = [("/api/drafts", {"idea_title": "x", "sentence": "s"}),
          ("/api/drafts/version-laptop-aaaa/preview", {}),
          ("/api/drafts/version-laptop-aaaa/challenge", {}),
          ("/api/drafts/version-laptop-aaaa/sign", {}),
          ("/api/admission", {})]


def drafts_folder_is_empty(app):
    folder = app.world.laptop / "drafts"
    return not folder.exists() or not list(folder.iterdir())


def test_a_missing_or_wrong_origin_is_refused_on_every_write_route(app):
    for path, body in WRITES:
        assert app.page.post(path, body, origin=None)[0] == 403, path
        for origin in ("http://evil.example", f"http://localhost:{app.page.port + 1}",
                       f"https://localhost:{app.page.port}", "null", f"http://127.0.0.1:{app.page.port}"):
            assert app.page.post(path, body, origin=origin)[0] == 403, (path, origin)
    assert drafts_folder_is_empty(app)


def test_a_wrong_host_is_refused_on_every_write_route(app):
    for path, body in WRITES:
        for host in ("evil.example", f"localhost:{app.page.port + 1}", "localhost", f"localhost.evil.example:{app.page.port}"):
            assert app.page.post(path, body, host=host)[0] == 403, (path, host)
    assert app.page.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, host=f"127.0.0.1:{app.page.port}")[0] == 201
    assert not (app.world.laptop / "admission").exists()


def test_a_body_that_is_not_json_is_refused(app):
    p = app.page
    assert p.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, ctype="text/plain")[0] == 415
    assert p.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, ctype=None)[0] == 415
    assert p.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, ctype="application/x-www-form-urlencoded")[0] == 415
    assert p.post("/api/drafts", raw=b"not json")[0] == 400
    assert p.post("/api/drafts", raw=b"[1, 2]")[0] == 400
    assert p.post("/api/drafts", raw=b"\xff\xfe")[0] == 400
    assert p.post("/api/drafts", raw=b"[" * 100000)[0] == 400
    assert p.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, ctype="application/json; charset=utf-8")[0] == 201
    assert len(list((app.world.laptop / "drafts").iterdir())) == 1


def test_an_oversize_body_is_refused_without_being_read(app):
    status, answer = app.page.post("/api/drafts", raw=b"", length=1_100_000)
    assert status == 413 and "limit" in answer["reason"]
    assert drafts_folder_is_empty(app)
    assert app.page.get("/api/copies")[0] == 200  # the server carries on


def test_a_refused_write_with_a_body_is_answered_not_reset(app):
    big = {"idea_title": "x" * 400_000, "sentence": "s"}
    for path, body in WRITES:
        assert app.page.post(path, body, origin="http://evil.example")[0] == 403, path
        assert app.page.post(path, body, host="evil.example")[0] == 403, path
    assert app.page.post("/api/drafts", big, origin=None)[0] == 403
    assert app.page.post("/api/changes", big)[0] == 405
    assert app.page.request("PUT", "/api/drafts", big)[0] == 405
    assert app.page.post("/api/drafts", {"idea_title": "x", "sentence": "s"}, ctype="text/plain")[0] == 415
    assert drafts_folder_is_empty(app)


def test_other_methods_and_addresses_stay_refused(app):
    p = app.page
    assert p.post("/api/changes", {})[0] == 405
    assert p.post("/api/helpers", {})[0] == 405
    assert p.request("PUT", "/api/drafts", {})[0] == 405
    assert p.request("DELETE", "/api/drafts/version-laptop-aaaa")[0] == 405
    assert p.post("/api/drafts/version-laptop-aaaa/other", {})[0] == 405
    assert p.get("/api/drafts/../../copy.toml")[0] == 404
    assert p.get("/api/drafts/nothing")[0] == 404
    assert p.post("/api/drafts/nothing/sign", {"statement": "", "assertion": {}})[0] == 404


def test_bad_requests_get_plain_errors(app):
    p = app.page
    for body in ({}, {"sentence": "s"}, {"idea_title": "x"}, {"idea_title": "x", "sentence": 5},
                 {"idea_title": "x", "sentence": "s", "replaces": "version-laptop-aaaa"},
                 {"replaces": "version-laptop-nothere", "sentence": "s", "reason": "r"},
                 {"idea_title": "x", "sentence": "s", "goes": ["choice-laptop-a"]},
                 {"idea_title": "x", "sentence": "s", "add_under": [["only one"]]},
                 {"idea_title": "x", "sentence": "s", "surprise": "no"}):
        status, answer = p.post("/api/drafts", body)
        assert status in (400, 422) and answer["ok"] is False and answer["reason"], (body, answer)
    assert drafts_folder_is_empty(app)
    v1, _ = app.first_draft()
    assert p.post(f"/api/drafts/{v1}/sign", {"assertion": {}})[0] == 400
    assert p.post(f"/api/drafts/{v1}/sign", {"statement": "x"})[0] == 400
    assert p.post(f"/api/drafts/{v1}/preview")[0] == 422  # a first version has nothing to compare


# ---- 4. the gatekeeper is down ------------------------------------------------------------

def test_with_up_down_preview_and_sign_give_a_plain_error(app):
    v1, choices = app.first_signed()
    v2, _ = app.second_draft(v1, choices)
    shown = app.confirm(v2)["statement"]
    assert app.up.stop() == 0
    status, answer = app.page.post(f"/api/drafts/{v2}/preview")
    assert status == 503 and "All-Nighter (up) is not running" in answer["reason"], answer
    status, answer = app.page.post(f"/api/drafts/{v2}/sign",
                                   {"statement": shown, "assertion": app.assertion(shown)})
    assert status == 503 and "All-Nighter (up) is not running" in answer["reason"], answer
    assert app.page.get("/api/changes")[0] == 200  # reads and drafts still work
    assert app.page.post("/api/drafts", {"idea_title": "x", "sentence": "s"})[0] == 201  # drafting needs no `up`
    assert app.change_ids() == [v1]


# ---- 5. admitting a teammate's passkey ----------------------------------------------------

def test_admission_writes_the_request_file_and_the_fingerprint_matches_slip_sign(app, world, capsys, tmp_path):
    theirs = passkeys.SoftwarePasskey()
    body = {"name": "matthew", "passkey": passkeys.b64u_encode(theirs.public_key_spki_der),
            "credential": passkeys.b64u_encode(theirs.credential_id), "origin": app.page.origin}
    status, answer = app.page.post("/api/admission", body)
    assert status == 200 and answer["ok"], answer
    assert answer["fingerprint"] == passkeys.key_fingerprint(theirs.public_key_spki_der)
    request = Path(answer["request_file"])
    assert request.parent == world.laptop / "admission"
    assert json.loads(request.read_text()) == {k: body[k] for k in ("passkey", "credential", "origin")}
    assert not (world.laptop / "keys" / "matthew.key").exists()  # the page server makes no key
    assert len(answer["owner_commands"]) == 3 and "person-slip" in answer["owner_commands"][0]
    assert str(request) in answer["owner_commands"][0] and "slip-sign" in answer["owner_commands"][1]
    assert app.page.post("/api/admission", body)[0] == 200  # asking again changes nothing
    assert list((world.laptop / "admission").iterdir()) == [request]

    # the owner's commands, run as given: person-slip --from FILE, slip-sign, slip-install
    out = world.laptop / "admission" / (request.stem + ".slip.toml")
    assert cli.main(["person-slip", str(world.laptop), "matthew", "--from", str(request), str(out)]) == 0
    owner_key = tmp_path / "owner.key"
    keys.save_private_key(world.owner, owner_key)
    capsys.readouterr()
    kinds = Copy.open(world.laptop).kinds_path
    assert cli.main(["slip-sign", str(out), "--key", str(owner_key), "--kinds", str(kinds)]) == 0
    printed = capsys.readouterr().out
    assert f"passkey fingerprint: {answer['fingerprint']}" in printed
    assert cli.main(["slip-install", str(world.laptop), str(out)]) == 0
    slip = slips.parse_slip(out.read_bytes(), kinds=Copy.open(world.laptop).kinds)
    assert slip.passkey_fingerprint == answer["fingerprint"] and slip.is_person


def test_admission_refuses_a_key_that_is_not_p256_and_other_bad_input(app, world):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519
    good = passkeys.SoftwarePasskey()
    cred = passkeys.b64u_encode(good.credential_id)

    def spki(key):
        return passkeys.b64u_encode(key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))

    def body(**kw):
        return {"name": "matthew", "passkey": passkeys.b64u_encode(good.public_key_spki_der),
                "credential": cred, "origin": app.page.origin, **kw}

    for bad in (spki(ec.generate_private_key(ec.SECP384R1())), spki(ed25519.Ed25519PrivateKey.generate()),
                "not-a-key", "", passkeys.b64u_encode(b"\x00" * 10)):
        status, answer = app.page.post("/api/admission", body(passkey=bad))
        assert status == 422 and answer["ok"] is False and answer["reason"], (bad, answer)
    assert app.page.post("/api/admission", body(origin="http://localhost:1"))[0] == 422
    assert app.page.post("/api/admission", body(origin="https://example.com"))[0] == 422
    assert app.page.post("/api/admission", body(name="Matthew Smith"))[0] == 400
    assert app.page.post("/api/admission", body(name="../x"))[0] == 400
    assert app.page.post("/api/admission", body(credential=""))[0] == 422
    assert app.page.post("/api/admission", {"name": "matthew"})[0] == 400
    assert app.page.post("/api/admission", body(extra="x"))[0] == 400
    assert not (world.laptop / "admission").exists() or not list((world.laptop / "admission").iterdir())


# ---- 6. the page server never opens the store for writing and never holds a key -----------

def open_files(pid):
    """(access mode, name) for each file a process has open, from lsof."""
    out = subprocess.run(["lsof", "-nP", "-F", "an", "-p", str(pid)], capture_output=True, text=True).stdout
    files, mode = [], None
    for line in out.splitlines():
        if line.startswith("a"):
            mode = line[1:]
        elif line.startswith("n"):
            files.append((mode, line[1:]))
    return files


ALLOWED_WRITE_OPEN = {".cypherlite.lock", "wal/.cypherlite.lock"}   # and the one current log segment, wal/NNNNNNNN.log


def graph_sums(graph):
    """{path under graph/: (size, sha256)} for every file, and the folder listing: the store's whole content."""
    out = {}
    for dirpath, dirs, names in os.walk(graph):
        for d in dirs:
            out[os.path.relpath(os.path.join(dirpath, d), graph) + "/"] = None
        for n in names:
            p = os.path.join(dirpath, n)
            out[os.path.relpath(p, graph)] = (os.path.getsize(p), hashlib.sha256(Path(p).read_bytes()).hexdigest())
    return out


def children(pid):
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    found = [int(p) for p in out]
    return found + [g for p in found for g in children(p)]


def test_the_page_server_opens_no_graph_for_writing_and_holds_no_key(app, world):
    v1, choices = app.first_signed()
    v2, _ = app.second_draft(v1, choices)
    app.page.post(f"/api/drafts/{v2}/preview")
    app.signed(v2)  # busy: reads, preview and a sign have all happened
    wait_for(lambda: v2 in app.change_ids(), "the change")
    graph, keys_dir = str(world.laptop / "graph"), str(world.laptop / "keys")
    # the check can see a writer: the gatekeeper itself holds files under graph/ open for writing
    up_files = open_files(app.up.pid)
    assert any(m in ("w", "u") and graph in n for m, n in up_files), up_files
    mine = [app.page.pid, *children(app.page.pid)]
    assert len(mine) >= 2  # the page server and its read-only Relate server
    for pid in mine:
        for mode, name in open_files(pid):
            # The read-only server may hold exactly these files under graph/ open with write access: the two
            # lock files and the current log segment (on Linux in Modal lsof shows them that way; checks/f_readonly_server_writes.py
            # shows the kernel's own flags say read only, and docs/relate-notes.md says why). It writes neither:
            # test_the_page_server_changes_no_byte_of_the_store below compares the bytes. No other file under
            # graph/ may be open for writing, and no key file may be open at all.
            if mode in ("w", "u") and name.startswith(graph + "/"):
                assert name[len(graph) + 1:] in ALLOWED_WRITE_OPEN or re.fullmatch(
                    r"wal/\d{8}\.log", name[len(graph) + 1:]), (pid, mode, name)
                continue
            assert not (graph in name and mode in ("w", "u")), (pid, mode, name)
            assert keys_dir not in name, (pid, name)
    assert any(graph in n for pid in mine for _, n in open_files(pid))  # it does read the graph
    src = (ROOT / "src" / "gatekeeper" / "appwrites.py").read_text() + (ROOT / "src" / "gatekeeper" / "pageserver.py").read_text()
    assert "Store.open" not in src and "relate.connect" not in src and "keys.load" not in src


def test_the_page_server_changes_no_byte_of_the_store(app, world):
    v1, choices = app.first_signed()
    v2, _ = app.second_draft(v1, choices)
    app.signed(v2)
    wait_for(lambda: v2 in app.change_ids(), "the change")
    app.page.stop()
    assert app.up.stop() == 0  # no writer runs from here on
    graph = world.laptop / "graph"
    before = graph_sums(graph)
    assert before
    page = Page(world.laptop, free_port())
    try:
        for _ in range(20):
            for path in ("/api/copies", "/api/changes", "/api/helpers", "/api/graph", f"/api/changes/{v2}"):
                assert page.get(path)[0] == 200, path
        assert any(graph.as_posix() in n for pid in [page.pid, *children(page.pid)] for _, n in open_files(pid))
        assert graph_sums(graph) == before  # after the reads, with the server still running
    finally:
        page.stop()
    assert graph_sums(graph) == before  # and after its shutdown
