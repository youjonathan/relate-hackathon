"""Demo step 3: something copied on the laptop shows up on the phone within five seconds."""
import http.client
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

from clipboard import Companion
from helpers import Phone
from store import History


class FakeLaptopClipboard:
    def __init__(self):
        self.text = ""

    def __call__(self):
        return self.text


def test_copy_reaches_phone(tmp_path):
    laptop = FakeLaptopClipboard()
    history = History(tmp_path / "store")
    companion = Companion(history, code="PAIR42", host="127.0.0.1", port=0, reader=laptop, poll=0.1)
    companion.start()
    try:
        phone = Phone(companion.port, "PAIR42")
        laptop.text = "copied on the laptop"
        deadline = time.monotonic() + 5
        seen = []
        while time.monotonic() < deadline and not seen:
            status, body = phone.call("GET", "/copies")
            assert status == 200
            seen = [c for c in body["copies"] if c["text"] == "copied on the laptop"]
            time.sleep(0.1)
        assert seen, "the phone did not see the laptop's copy within five seconds"
        assert seen[0]["device"] == "laptop"
        status, _ = phone.call("GET", "/copies", code="WRONG1")
        assert status == 401
        status, _ = phone.call("GET", "/copies", code="")
        assert status == 401
    finally:
        companion.stop()
        history.close()


def started(tmp_path):
    history = History(tmp_path / "store")
    companion = Companion(history, code="PAIR42", host="127.0.0.1", port=0)
    companion.start(watch=False)
    return history, companion


def raw(companion, request_lines):
    """Send request lines as they are and give the status the companion answers with."""
    conn = http.client.HTTPConnection("127.0.0.1", companion.port, timeout=5)
    conn.putrequest("POST", "/copies", skip_accept_encoding=True)
    for name, value in request_lines:
        conn.putheader(name, value)
    conn.endheaders()
    try:
        return conn.getresponse().status
    finally:
        conn.close()


def test_a_header_with_other_letters_is_a_401_not_a_crash(tmp_path):
    history, companion = started(tmp_path)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", companion.port, timeout=5)
        conn.request("GET", "/copies", headers={"X-Pairing-Code": "PAIR\u00e9\u00e9"})
        assert conn.getresponse().status == 401
        conn.close()
        assert Phone(companion.port, "PAIR42").call("GET", "/copies")[0] == 200
    finally:
        companion.stop()
        history.close()


def test_bad_bodies_are_refused(tmp_path):
    history, companion = started(tmp_path)
    try:
        code = ("X-Pairing-Code", "PAIR42")
        assert raw(companion, [code]) == 411  # no Content-Length
        assert raw(companion, [code, ("Content-Length", "-5")]) == 400
        assert raw(companion, [code, ("Content-Length", "many")]) == 400
        assert raw(companion, [code, ("Content-Length", str(400_000 + 1024 + 1))]) == 413
        phone = Phone(companion.port, "PAIR42")
        assert phone.call("POST", "/copies", {"text": "x" * 100_001, "device": "phone"})[1] == {"skipped": "not text"}
        conn = http.client.HTTPConnection("127.0.0.1", companion.port, timeout=5)
        deep = b"[" * 100_000
        conn.request("POST", "/copies", body=deep, headers={"X-Pairing-Code": "PAIR42"})
        assert conn.getresponse().status == 400  # nested too deep to read
        conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", companion.port, timeout=5)
        conn.request("POST", "/copies", body=b"{not json", headers={"X-Pairing-Code": "PAIR42"})
        assert conn.getresponse().status == 400
        conn.close()
    finally:
        companion.stop()
        history.close()


def test_pinning_a_copy_that_is_not_there_is_a_404(tmp_path):
    history, companion = started(tmp_path)
    try:
        assert Phone(companion.port, "PAIR42").call("POST", "/pins/c-nope")[0] == 404
    finally:
        companion.stop()
        history.close()


def test_a_companion_that_never_started_can_stop(tmp_path):
    history = History(tmp_path / "store")
    companion = Companion(history, code="PAIR42", host="127.0.0.1", port=0)
    companion.stop()  # returns at once; shutdown() would wait for ever
    history.close()
