"""Demo step 2: someone pins an address and finds it at the top of the list the next morning."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import pytest

import pins
from helpers import Clock
from search import search_pins
from store import History


def test_pinned_on_top(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        address = history.add("42 Elm Street, Apt 3", "phone")["copy"]
        clock.advance(minutes=5)
        history.add("some text", "laptop")
        clock.advance(minutes=5)
        history.add("https://example.com", "phone")
        pins.pin(history, address["id"])
        clock.advance(hours=14)  # the next morning
        history.add("a fresh copy", "phone")
        texts = [c["text"] for c in history.copies()]
        assert texts == ["42 Elm Street, Apt 3", "a fresh copy"]
        assert history.copies()[0]["pinned"] is True


def test_pin_order_and_unpin(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        a = history.add("alpha", "phone")["copy"]["id"]
        b = history.add("beta", "phone")["copy"]["id"]
        history.add("gamma", "phone")
        pins.pin(history, a)
        clock.advance(minutes=1)
        pins.pin(history, b)
        assert [c["text"] for c in history.copies()] == ["beta", "alpha", "gamma"]
        pins.unpin(history, a)
        clock.advance(hours=9)
        assert [c["text"] for c in history.copies()] == ["beta"]


def test_old_copies_clear_after_eight_hours_and_codes_are_skipped(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        history.add("keep me a while", "phone")
        assert history.add("Your code is 482913", "phone") == {"skipped": "one-time code"}
        assert history.add("   ", "phone") == {"skipped": "empty"}
        assert history.add("a\x00b", "phone") == {"skipped": "not text"}
        assert history.add("x" * 100_001, "phone") == {"skipped": "not text"}
        assert history.add("x" * 100_000, "phone")["copy"]["text"] == "x" * 100_000
        assert history.add(None, "phone") == {"skipped": "not text"}
        clock.advance(hours=7, minutes=59)
        assert len(history.copies()) == 2
        clock.advance(minutes=1)  # exactly 8 hours: cleared
        assert history.copies() == []


@pytest.mark.parametrize("text", [
    "482913", "  482913  ", "Your code is 482913", "482913 is your verification code",
    "G-482913 is your Google verification code", "Verification number: 482913", "Your code is\n482913",
    "Your PIN is 4821", "OTP 123456",
])
def test_one_time_codes_are_skipped(tmp_path, text):
    with History(tmp_path / "store", now=Clock()) as history:
        assert history.add(text, "phone") == {"skipped": "one-time code"}
        assert history.copies() == []


@pytest.mark.parametrize("text", [
    "Zip code 94301", "742 Alder Lane, Palo Alto, CA 94301", "Gate 14, boarding 6:40 PM", "123",
    "Your code is " + "x" * 120 + " 482913", "Order 12345678901 shipped",
])
def test_other_text_is_kept(tmp_path, text):
    with History(tmp_path / "store", now=Clock()) as history:
        assert history.add(text, "phone")["copy"]["text"] == text


def test_text_is_trimmed_and_a_repeat_moves_up_with_its_pin(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        first = history.add("  alpha \n", "phone")["copy"]
        assert first["text"] == "alpha"
        history.add("beta", "phone")
        pins.pin(history, first["id"])
        clock.advance(minutes=5)
        again = history.add("alpha", "laptop")["copy"]
        assert again["id"] == first["id"] and again["pinned"] is True and again["device"] == "laptop"
        assert again["copied_at"] > first["copied_at"]
        assert [c["text"] for c in history.copies()] == ["alpha", "beta"]
        clock.advance(minutes=1)
        history.add("beta", "phone")  # not pinned: it moves up, past nothing pinned
        assert [c["text"] for c in history.copies()] == ["alpha", "beta"]
        assert [c["text"] for c in history.from_laptop()] == ["alpha"]


def test_pinning_a_copy_that_is_gone_is_a_key_error(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        copy = history.add("short lived", "phone")["copy"]
        clock.advance(hours=9)
        with pytest.raises(KeyError):
            pins.pin(history, copy["id"])
        with pytest.raises(KeyError):
            pins.pin(history, "c-nope")


def test_saved_queries(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        history.add("from phone", "phone")
        clock.advance(minutes=1)
        history.add("from laptop", "laptop")
        assert [c["text"] for c in history.from_laptop()] == ["from laptop"]
        assert [c["text"] for c in history.today()] == ["from laptop", "from phone"]


def test_pin_search(tmp_path):
    clock = Clock()
    with History(tmp_path / "store", now=clock) as history:
        a = history.add("42 Elm Street, Apt 3", "phone")["copy"]["id"]
        history.add("Elm tree notes", "phone")
        pins.pin(history, a)
        found = search_pins(history.full_copies(), "elm STREET")
        assert [c["text"] for c in found] == ["42 Elm Street, Apt 3"]  # only pinned copies, any case
        assert search_pins(history.full_copies(), "notes") == []


def test_search_handles_a_record_with_no_copied_at():
    records = [{"id": "x", "text": "Water bill", "pinned": True},
               {"id": "y", "text": "Water filter", "copied_at": "2026-11-28T09:00:00.000Z", "pinned": True}]
    assert {r["id"] for r in search_pins(records, "water")} == {"x", "y"}
