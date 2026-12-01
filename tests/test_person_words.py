"""The words a person and an AI helper read are the decided ones: a change, parts, dropped, kept,
new, heard (docs/hooks.md, docs/sorting.md). The code's own names are not tested here."""

import os
import re
import time
from pathlib import Path

import pytest

from gatekeeper import hooks, session, trycmd
from gatekeeper.pagedata import ReadOnlyConnection

EXAMPLE = Path(__file__).resolve().parents[1] / "demo" / "sessions" / "example"
BANNED = ("change of mind", "choice", " goes", "told")


@pytest.fixture
def zone():
    """Set the laptop's time zone for one test and put it back."""
    old = os.environ.get("TZ")

    def use(name):
        os.environ["TZ"] = name
        time.tzset()
    yield use
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


@pytest.fixture(scope="module")
def example_views(tmp_path_factory):
    """Each helper's view of the example's version 2 (every answer), read from a played copy."""
    root = tmp_path_factory.mktemp("words")
    summary = session.play(EXAMPLE, root)
    conn = ReadOnlyConnection(summary.path / "graph")
    try:
        from gatekeeper import sorting
        ids = [r["id"] for r in sorting.run(conn, "MATCH (a:Agent) RETURN a.id AS id ORDER BY id")]
        return {i.removeprefix("agent-"): hooks.view_on(conn, i, None, True)["versions"]["version-maya-2"]
                for i in ids}
    finally:
        conn.close()


def test_a_stopped_helper_hears_which_part_was_dropped_by_whom_and_when(example_views, zone):
    zone("UTC")
    entry = example_views["theo-codex1"]
    assert hooks.opening_text(entry) == "Google sign-in was dropped by Maya at 11:02. That was your task. Stop."
    assert hooks.version_facts(entry, "theo-codex-1").startswith(
        "Google sign-in was dropped by Maya at 11:02. That was your task. Stop.\n")
    assert hooks.deny_reason(entry).startswith(
        "Google sign-in was dropped by Maya at 11:02. That was your task. Stop. ")


def test_a_part_dropped_with_another_says_so(example_views, zone):
    zone("UTC")
    entry = example_views["priya-claude1"]
    assert hooks.opening_text(entry) == ("Calendar view was dropped by Maya at 11:02, and Drag-to-swap with it. "
                                         "Drag-to-swap was your task. Stop.")


def test_the_time_is_the_laptops_own(example_views, zone):
    zone("America/Los_Angeles")  # the saved time is 11:02 UTC, 03:02 on the Pacific clock
    assert hooks.opening_text(example_views["theo-codex1"]) == (
        "Google sign-in was dropped by Maya at 03:02. That was your task. Stop.")


def test_a_warned_helper_and_one_that_carries_on_hear_a_plain_sentence_first(example_views, zone):
    zone("UTC")
    assert hooks.opening_text(example_views["maya-opencode"]) == (
        "Maya signed a change at 11:02. Your task may be affected.")
    assert hooks.opening_text(example_views["theo-codex2"]) == "Maya signed a change at 11:02. Your task carries on."


def test_nothing_a_helper_hears_uses_the_old_words(example_views, zone):
    zone("UTC")
    for name, entry in example_views.items():
        for text in (hooks.version_facts(entry, name), hooks.deny_reason(entry)):
            for word in BANNED:
                assert word not in text.lower(), (name, word, text)
            assert "freed" not in text.lower()


def printed_outside_the_queries(lines):
    """The report's lines without the query text itself (the lines under each `The query` line)."""
    keep, in_query = [], False
    for line in lines:
        if line.startswith("  The query"):
            in_query = False
            keep.append(line)  # its heading is words; the lines under it are the query
            in_query = True
        elif in_query and line.startswith("    "):
            continue
        else:
            in_query = False
            keep.append(line)
    return keep


def test_try_prints_none_of_the_old_words_outside_its_queries():
    lines = trycmd.run([])
    shown = printed_outside_the_queries(lines)
    assert len(shown) < len(lines)  # the query lines were left out
    for line in shown:
        for word in BANNED:
            assert word not in line.lower(), line
    assert any(re.fullmatch(r"It drops: Calendar view, Drag-to-swap, Google sign-in\.", x) for x in lines)
    assert lines[0].startswith("Version 2 (the current version of Shift Match), signed by Maya: ")
