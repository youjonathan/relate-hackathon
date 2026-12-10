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
    # a chip pastes the copy's full text, as GET /row gives it, never a shortened label
    long_text = "Dinner at 7? I booked a table for four at the corner place on Alder Lane, ask for Sam " * 2
    phone.call("POST", "/copies", {"text": "hello", "device": "phone"})
    phone.call("POST", "/copies", {"text": long_text, "device": "phone"})
    phone.call("POST", "/copies", {"text": LINK, "device": "phone"})
    status, body = phone.call("GET", "/row")
    assert status == 200
    message_field = ""
    message_field += body["row"][0]["text"]  # a tap on the first chip puts its text into the message field
    assert message_field == LINK
    assert body["row"][1]["text"] == long_text.strip()  # the long copy is whole, not cut for the chip
    # pasting a pinned copy leaves it pinned and first
    pinned_id = body["row"][2]["id"]
    phone.call("POST", f"/pins/{pinned_id}")
    status, body = phone.call("GET", "/row")
    assert body["row"][0]["id"] == pinned_id and body["row"][0]["pinned"] is True
    pasted = body["row"][0]["text"]
    phone.call("POST", "/copies", {"text": pasted, "device": "phone"})  # the paste is copied again
    status, body = phone.call("GET", "/row")
    assert [r["id"] for r in body["row"]][0] == pinned_id
    assert body["row"][0]["pinned"] is True and len(body["row"]) == 3


def test_pinned_copy_stays_first(phone):
    _, first = phone.call("POST", "/copies", {"text": "123 Main Street", "device": "phone"})
    for text in ("two", "three", "four"):
        phone.call("POST", "/copies", {"text": text, "device": "phone"})
    phone.call("POST", f"/pins/{first['copy']['id']}")
    assert row_texts(phone) == ["123 Main Street", "four", "three"]
