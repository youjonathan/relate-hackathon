"""GET /api/passkey (docs/app-writes.md): where the page server's person stands with their passkey.

It answers for the server's `--person` only, from files: the copy's admission/ folder (a request)
and its installed owner-signed slips. It writes nothing. `AppWrites.passkey_state` is called
directly for each state; one real page server shows the route, its read guards and that a
request that names someone else is not heard.
"""
import json
import time
from pathlib import Path

import pytest
import relate

from gatekeeper import keys, passkeys
from gatekeeper.appwrites import AppWrites, WriteError
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.team_example import write_example

from test_app_writes import Page, free_port
from test_changes import JONATHAN, TEAM_FILE, b64

ORIGIN = "http://localhost:8770"


class Place:
    """A copy folder with an owner key, and the passkeys people make for it."""

    def __init__(self, tmp_path):
        self.root = tmp_path
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp_path / "owner.pub")
        self.copy_dir = init_copy(tmp_path / "laptop", "laptop", tmp_path / "owner.pub", TEAM_FILE)

    def with_graph(self):
        """A graph for the page server's read-only side to open (the reads need one)."""
        if any((self.copy_dir / "graph").iterdir()):
            return self
        c = relate.connect(str(self.copy_dir / "graph"))
        try:
            write_example(c)
        finally:
            c.close()
        return self

    def request(self, name, passkey, origin=ORIGIN):
        """What POST /api/admission writes; returns the key's fingerprint."""
        folder = self.copy_dir / "admission"
        folder.mkdir(exist_ok=True)
        fp = passkeys.key_fingerprint(passkey.public_key_spki_der)
        (folder / f"{name}-{fp.replace(' ', '')}.json").write_text(json.dumps({
            "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id), "origin": origin}, indent=2) + "\n")
        return fp

    def install(self, name, passkey, origin=ORIGIN, signed_by=None):
        _, carrier_pub = keys.generate_keypair()
        data = (f'helper = "{name}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
                f'passkey = "{passkeys.b64u_encode(passkey.public_key_spki_der)}"\n'
                f'credential = "{passkeys.b64u_encode(passkey.credential_id)}"\n'
                f'origin = "{origin}"\nallow = ["add Choice (text, title)"]\n').encode()
        install_slip(Copy.open(self.copy_dir), data, keys.sign(signed_by or self.owner, data))

    def writes(self, person=JONATHAN, origin=ORIGIN):
        return AppWrites(self.copy_dir, person, None, origin)

    def files(self):
        return sorted(str(p.relative_to(self.copy_dir)) for p in self.copy_dir.rglob("*"))


@pytest.fixture
def place(tmp_path):
    return Place(tmp_path)


def state(place, **kw):
    status, answer = place.writes(**kw).passkey_state()
    assert status == 200 and answer["ok"] is True
    return answer


def test_nothing_made_yet_is_none_with_no_fingerprint(place):
    assert state(place) == {"ok": True, "person": JONATHAN, "state": "none", "fingerprint": None, "slip_origin": None}


def test_a_request_with_no_slip_is_waiting_and_carries_the_keys_fingerprint(place):
    fp = place.request(JONATHAN, passkeys.SoftwarePasskey())
    answer = state(place)
    assert answer["state"] == "waiting" and answer["fingerprint"] == fp and answer["person"] == JONATHAN


def test_a_slip_for_this_page_with_a_passkey_is_admitted_with_that_keys_fingerprint(place):
    key = passkeys.SoftwarePasskey()
    place.request(JONATHAN, key)
    place.install(JONATHAN, key)
    answer = state(place)
    assert answer["state"] == "admitted" and answer["fingerprint"] == passkeys.key_fingerprint(key.public_key_spki_der)


def test_a_slip_for_another_page_is_reported_and_not_admitted(place):
    key = passkeys.SoftwarePasskey()
    place.install(JONATHAN, key, origin="http://localhost:9999")
    answer = state(place)
    assert answer["state"] == "none" and answer["slip_origin"] == "http://localhost:9999" and answer["fingerprint"] is None
    fp = place.request(JONATHAN, passkeys.SoftwarePasskey())   # a request made on this page afterwards: waiting
    answer = state(place)
    assert answer["state"] == "waiting" and answer["fingerprint"] == fp and answer["slip_origin"] == "http://localhost:9999"


def test_a_request_made_for_another_page_does_not_make_this_page_wait(place):
    place.request(JONATHAN, passkeys.SoftwarePasskey(), origin="http://localhost:9999")
    assert state(place)["state"] == "none"


def test_a_slip_the_owner_did_not_sign_is_not_installed_so_it_is_not_admitted(place):
    other, _ = keys.generate_keypair()
    key = passkeys.SoftwarePasskey()
    place.request(JONATHAN, key)
    with pytest.raises(Exception):   # install_slip checks the owner's signature and writes nothing
        place.install(JONATHAN, key, signed_by=other)
    assert state(place)["state"] == "waiting"


def test_other_peoples_requests_and_slips_and_stray_files_are_not_this_persons(place):
    place.request("matthew", passkeys.SoftwarePasskey())
    place.request("jonathan-lee", passkeys.SoftwarePasskey())
    place.install("matthew", passkeys.SoftwarePasskey())
    folder = place.copy_dir / "admission"
    (folder / "jonathan-0123456789abcdef.json").write_text("not json")
    (folder / "jonathan-0123456789abcdee.json").write_text('{"passkey": 1}')
    (folder / "jonathan-0123456789abcdef.slip.toml").write_text("x")
    assert state(place)["state"] == "none"


def test_with_two_requests_the_newest_one_is_the_fingerprint_shown(place):
    place.request(JONATHAN, passkeys.SoftwarePasskey())
    time.sleep(0.02)
    newest = place.request(JONATHAN, passkeys.SoftwarePasskey())
    import os
    for p in (place.copy_dir / "admission").glob("*.json"):
        if newest.replace(" ", "") not in p.name:
            os.utime(p, (1, 1))
    assert state(place)["fingerprint"] == newest


def test_a_folder_with_no_owner_key_still_answers_from_the_request_files(place):
    fp = place.request(JONATHAN, passkeys.SoftwarePasskey())
    (place.copy_dir / "owner.pub").unlink()
    assert state(place)["state"] == "waiting" and state(place)["fingerprint"] == fp


def test_without_a_person_it_says_so_plainly(place):
    with pytest.raises(WriteError) as e:
        place.writes(person=None).passkey_state()
    assert e.value.status == 503 and "--person" in e.value.reason


def test_reading_the_state_writes_nothing(place):
    key = passkeys.SoftwarePasskey()
    place.request(JONATHAN, key)
    place.install(JONATHAN, key)
    before = {p: (place.copy_dir / p).stat().st_mtime_ns for p in place.files() if (place.copy_dir / p).is_file()}
    names = place.files()
    state(place)
    assert place.files() == names
    assert before == {p: (place.copy_dir / p).stat().st_mtime_ns for p in names if (place.copy_dir / p).is_file()}


# ---- the route on a real page server ----

def test_the_route_answers_for_the_servers_person_and_ignores_a_name_in_the_request(place):
    port = free_port()
    key = passkeys.SoftwarePasskey()
    fp = place.request(JONATHAN, key)
    place.request("matthew", passkeys.SoftwarePasskey())
    page = Page(place.with_graph().copy_dir, port)
    try:
        status, answer = page.get("/api/passkey")
        assert status == 200 and answer["person"] == JONATHAN and answer["state"] == "none"   # a request for another port's page
    finally:
        page.stop()
    # a request made on this very page
    port = free_port()
    page = Page(place.with_graph().copy_dir, port)
    try:
        fp = place.request(JONATHAN, key, origin=page.origin)
        status, answer = page.get("/api/passkey")
        assert (status, answer["state"], answer["fingerprint"]) == (200, "waiting", fp)
        for q in ("?person=matthew", "?name=matthew&person=matthew", "/matthew"):
            status, answer = page.get("/api/passkey" + q)
            if status == 200:
                assert answer["person"] == JONATHAN and answer["fingerprint"] == fp, q
            else:
                assert status == 404
        place.install(JONATHAN, key, origin=page.origin)
        status, answer = page.get("/api/passkey")
        assert (status, answer["state"], answer["fingerprint"]) == (200, "admitted", fp)
    finally:
        page.stop()


def test_the_route_has_the_read_guards_and_takes_no_post(place):
    page = Page(place.with_graph().copy_dir, free_port())
    try:
        for host in ("evil.example", f"localhost:{page.port + 1}", "localhost", f"localhost.evil.example:{page.port}"):
            assert page.get("/api/passkey", host=host)[0] == 403, host
        for origin in ("http://evil.example", f"http://localhost:{page.port + 1}", f"https://localhost:{page.port}", "null"):
            assert page.get("/api/passkey", origin=origin)[0] == 403, origin
        assert page.get("/api/passkey", origin=None)[0] == 200
        assert page.get("/api/passkey", host=f"127.0.0.1:{page.port}")[0] == 200
        for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE"):
            assert page.request(method, "/api/passkey", {} if method in ("POST", "PUT", "PATCH") else None)[0] == 405, method
        assert page.request("POST", "/api/passkey", {}, host="evil.example")[0] == 403
        assert "admission" not in {p.name for p in place.copy_dir.iterdir()}
    finally:
        page.stop()


def test_the_route_without_a_person_answers_503_with_a_plain_line(place):
    page = Page(place.with_graph().copy_dir, free_port(), person=None)
    try:
        status, answer = page.get("/api/passkey")
        assert status == 503 and answer["ok"] is False and "--person" in answer["reason"]
    finally:
        page.stop()
