"""Demo step 3: something copied on the laptop shows up on the phone within five seconds."""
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
