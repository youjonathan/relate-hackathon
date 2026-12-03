"""The event's text side (src/gatekeeper/eventtext.py): finding a line word for word in a pasted page,
the deadline's UTC time and the limits. Pure functions; the saved example's pages are the source text."""

import hashlib
import re
from pathlib import Path

import pytest

from gatekeeper import assistant, eventtext
from gatekeeper.eventtext import clean_item, deadline_utc, found, normal, points_in, sha256_text

ROOT = Path(__file__).resolve().parent.parent
RULES = (ROOT / "demo" / "event" / "relate-rules-2026-11-27.txt").read_text(encoding="utf-8")
OVERVIEW = (ROOT / "demo" / "event" / "relate-overview-2026-11-27.txt").read_text(encoding="utf-8")

SECTION_5 = [
    "Relate and connected context (30 points): How effectively the project uses Relate's graph relationships "
    "to support its main use case. This includes how easily judges can follow the instructions, run the "
    "project, and explore it, with Relate working as described.",
    "Functionality and completeness (25 points): How much of the project's core use case works.",
    "Usefulness (20 points): How clearly the project addresses a real problem for an intended user, who "
    "benefits, and whether the project shows this clearly.",
    "Documentation and reproducibility (15 points): How clearly the README explains the project and how to try it.",
    "Creativity (10 points): How fresh the project idea or its use of Relate is. Higher scores go to projects "
    "that present an original idea or an inventive way to use Relate.",
]


def test_normal_folds_every_kind_of_white_space():
    assert normal("  a  b\n\nc \t d\r\n ") == "a b c d"
    assert normal("") == "" and normal("  \n") == ""
    assert normal("one two") == "one two"


def test_the_five_section_5_sentences_are_found_in_the_saved_rules_page():
    for line in SECTION_5:
        assert found(RULES, line), line
    assert found(RULES, "Usefulness (20 points):\n  How clearly the project")  # white space only differs


def test_the_briefs_old_paraphrases_are_not_found():
    assert not found(RULES, "Deadline: Dec 11, 6:00pm PST")
    assert not found(RULES, "the `relate` topic tag")
    assert found(RULES, "Deadline: Dec 11, 2026 @ 6:00pm PST")


def test_found_needs_words_and_is_case_exact():
    assert not found(RULES, "") and not found(RULES, "  \n")
    assert not found(RULES, "usefulness (20 points)")
    assert not found("", "x")


def test_clean_item_drops_a_leading_checklist_box_on_the_overview_pages_lines():
    lines = [l for l in OVERVIEW.splitlines() if l.startswith("☐")]
    assert len(lines) == 6
    for l in lines:
        item = clean_item(l)
        assert not item.startswith("☐") and item == item.strip()
        assert found(OVERVIEW, item)
    assert clean_item("☐  Demo video, 1-2 minutes. A screen share or presentation is fine.") == \
        "Demo video, 1-2 minutes. A screen share or presentation is fine."
    assert clean_item("☐  x") == "x" and clean_item("  plain ") == "plain"
    assert clean_item("a ☐ b") == "a ☐ b"  # only a leading box


def test_points_in_gives_the_whole_numbers():
    assert points_in(SECTION_5[0]) == [30]
    assert points_in("Creativity: 10 points") == [10]
    assert points_in("out of 100, 2026 and 7") == [100, 2026, 7]
    assert points_in("2.5 points") == [] and points_in("v1.2.3") == []
    assert points_in("no numbers") == [] and points_in("") == []
    assert points_in("A1B22") == [1, 22]


@pytest.mark.parametrize("words,want", [
    ("Dec 11, 2026 @ 6:00pm PST", "2026-12-12T02:00:00Z"),
    ("December 11, 2026 at 9:00pm EST", "2026-12-12T02:00:00Z"),
    ("Jul 4, 2026 @ 12:00pm PDT", "2026-07-04T19:00:00Z"),
    ("Jul 4, 2026 @ 12:30am MDT", "2026-07-04T06:30:00Z"),
    ("Jan 1, 2027 @ 11pm CST", "2027-01-02T05:00:00Z"),
    ("Aug 9, 2026 @ 8:15am CDT", "2026-08-09T13:15:00Z"),
    ("Mar 3, 2026 @ 5:00pm MST", "2026-03-04T00:00:00Z"),
    ("Nov 2, 2026 @ 1:00pm EDT", "2026-11-02T17:00:00Z"),
    ("Dec 11, 2026 @ 6:00pm UTC", "2026-12-11T18:00:00Z"),
    ("Dec 11, 2026 @ 6:00pm GMT", "2026-12-11T18:00:00Z"),
    ("Dec  11, 2026 @ 6:00pm   PST", "2026-12-12T02:00:00Z"),
    ("Dec. 11, 2026 @ 6:00PM pst", "2026-12-12T02:00:00Z"),
])
def test_deadline_utc_reads_the_forms_it_knows(words, want):
    assert deadline_utc(words) == want


@pytest.mark.parametrize("words", [
    "December 11 at 9:00pm EST",             # no year
    "Dec 11, 2026 @ 6:00pm",                 # no zone
    "Dec 11, 2026 @ 6:00pm IST",             # unknown zone
    "Dec 11, 2026 @ 6:00pm Pacific",
    "Feb 30, 2026 @ 6:00pm PST",             # no such day
    "Dec 11, 2026 @ 13:00pm PST",            # no such hour
    "Dec 11, 2026 @ 6:75pm PST",
    "Foo 11, 2026 @ 6:00pm PST",             # no such month
    "Decem 11, 2026 @ 6:00pm PST",
    "Deadline: Dec 11, 2026 @ 6:00pm PST",   # more than the date and time
    "Dec 11, 2026 @ 6:00pm PST or Dec 12",
    "soon", "",
])
def test_deadline_utc_never_guesses(words):
    assert deadline_utc(words) is None


def test_the_deadline_on_the_saved_rules_page_reads():
    words = re.search(r"Deadline: (.+)", RULES).group(1)
    assert words == "Dec 11, 2026 @ 6:00pm PST" and deadline_utc(words) == "2026-12-12T02:00:00Z"


def test_sha256_text_is_of_the_utf8_bytes():
    assert sha256_text("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert sha256_text("\u00e9") == hashlib.sha256(b"\xc3\xa9").hexdigest()
    assert sha256_text(RULES) == hashlib.sha256(RULES.encode("utf-8")).hexdigest()


def test_the_saved_pages_match_the_hashes_in_their_readme():
    readme = (ROOT / "demo" / "event" / "README.md").read_text(encoding="utf-8")
    for name in ("relate-rules-2026-11-27.txt", "relate-overview-2026-11-27.txt"):
        raw = (ROOT / "demo" / "event" / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() in readme
    assert (len(RULES), len(OVERVIEW)) == (22658, 9184)  # 22,662 and 9,227 bytes


def test_the_limits():
    assert (eventtext.PASTE_MAX, eventtext.LINES_MAX, eventtext.ITEMS_MAX,
            eventtext.WORDS_MAX, eventtext.NAME_MAX) == (60000, 30, 30, 2000, 200)
    assert len(RULES) <= eventtext.PASTE_MAX
    ev = assistant.CONTRACT["event"]
    assert (ev["pasted_max_chars"], ev["lines_max"], ev["items_max"], ev["words_max"], ev["name_max"]) == (
        eventtext.PASTE_MAX, eventtext.LINES_MAX, eventtext.ITEMS_MAX, eventtext.WORDS_MAX, eventtext.NAME_MAX)


def test_name_ok():
    ok = eventtext.name_ok
    assert ok("Relate and connected context") and ok("x" * 200)
    assert not ok("x" * 201) and not ok("a|b") and not ok("a\nb") and not ok("a b")
    assert not ok("") and not ok("  ") and not ok(None) and not ok(5)


def test_name_ok_refuses_every_control_and_format_character():
    ok = eventtext.name_ok
    for c in ["\t", "\x00", "\x1b", "\x7f", "\x85", "\x1c", "\u200b", "\u200d", "\ufeff", "\u202e", "\u2060", "\u00ad",
              "\u2028", "\u2029"]:
        assert not ok("Relate" + c), repr(c)
        assert not ok(c + "Relate"), repr(c)
        assert not ok("Rel" + c + "ate"), repr(c)
    assert ok("Relate by Neo4j: \u00e9t\u00e9 \u2014 24\u00a0hours") and ok("\u4e2d\u6587\u540d")
