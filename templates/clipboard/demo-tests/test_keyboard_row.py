"""Demo step 1: someone copies a link and pastes it into a message from the row above the keyboard."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import pytest

from clipboard import Companion
from helpers import Clock, Phone
from store import History

LINK = "https://example.com/menu"


@pytest.fixture
def phone(tmp_path):
    history = History(tmp_path / "store", now=Clock())
    companion = Companion(history, code="TESTAB", host="127.0.0.1", port=0)
    companion.start(watch=False)
    yield Phone(companion.port, "TESTAB")
    companion.stop()
    history.close()


def row_texts(phone, n=3):
    status, body = phone.call("GET", f"/row?n={n}")
    assert status == 200
    return [r["text"] for r in body["row"]]


def test_row_shows_latest_three_copies(phone):
    for text in ("one", "two", "three", "four"):
        phone.call("POST", "/copies", {"text": text, "device": "phone"})
    assert row_texts(phone) == ["four", "three", "two"]


def test_tap_pastes_the_copy(phone):
    phone.call("POST", "/copies", {"text": "hello", "device": "phone"})
    phone.call("POST", "/copies", {"text": LINK, "device": "phone"})
    status, body = phone.call("GET", "/row")
    chip = body["row"][0]  # the person taps the first chip
    message_field = ""
    message_field += chip["text"]  # a tap puts the copy's text into the message field
    assert message_field == LINK


def test_pinned_copy_stays_first(phone):
    _, first = phone.call("POST", "/copies", {"text": "123 Main Street", "device": "phone"})
    for text in ("two", "three", "four"):
        phone.call("POST", "/copies", {"text": text, "device": "phone"})
    phone.call("POST", f"/pins/{first['copy']['id']}")
    assert row_texts(phone) == ["123 Main Street", "four", "three"]
