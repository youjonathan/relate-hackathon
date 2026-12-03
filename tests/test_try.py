"""`./try` (src/gatekeeper/trycmd.py): the printed report, the what-if and the bad arguments."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def try_cmd(*args, stdin=""):
    return subprocess.run([str(ROOT / "try"), *args], capture_output=True, text=True, input=stdin,
                          env=dict(os.environ), timeout=120)


def test_try_prints_the_example_sorting():
    r = try_cmd()
    assert r.returncode == 0 and r.stderr == ""
    out = r.stdout
    assert 'signed by Maya: "Volunteers sign up by text message, not in an app."' in out
    block = {}
    current = None
    for line in out.splitlines():
        for title in ("STOP", "WARNING", "CARRY ON", "NOT HEARD", "HEARD LATE", "SAID BACK"):
            if line.startswith(title):
                current = title
                block[current] = []
        if current:
            block[current].append(line)
    text = {k: "\n".join(v) for k, v in block.items()}
    assert "STOP: 2 of 5" in text["STOP"]
    assert "priya-claude" in text["STOP"] and "theo-codex-1" in text["STOP"]
    assert "WARNING: 2 of 5" in text["WARNING"]
    assert "priya-claude-2" in text["WARNING"] and "app.py" in text["WARNING"]
    assert "maya-opencode" in text["WARNING"] and '"Reminders" needs "Google sign-in"' in text["WARNING"]
    assert "CARRY ON: 1 of 5" in text["CARRY ON"] and "theo-codex-2" in text["CARRY ON"]
    assert "NOT HEARD version 2: 0 of 5" in text["NOT HEARD"] and "  nobody" in text["NOT HEARD"]
    assert "HEARD LATE version 2: 1 of 5 helpers" in text["HEARD LATE"]
    assert "  theo-codex-1: heard at 11:08:00, 6 min after the change" in text["HEARD LATE"]
    assert "max(h.at) AS at" in text["HEARD LATE"]
    for t in text.values():
        assert "The query" in t and "MATCH" in t
    assert out.index("HEARD LATE") < out.index("5 of 5 helpers with work sorted") and out.index("NOT HEARD") < out.index("HEARD LATE")
    assert "SAID BACK version 2: 2 of 5 helpers" in text["SAID BACK"]
    said = [l for l in text["SAID BACK"].splitlines() if l.startswith("  priya-")]
    assert len(said) == 2 and said[0].startswith('  priya-claude: said at 11:02:19: "Drag-to-swap went with Calendar view')
    assert said[1].startswith('  priya-claude-2: said at 11:02:24: "The dashboard stays')
    assert not any(n in text["SAID BACK"] for n in ("theo-", "maya-opencode"))
    assert "(a:Agent)-[:SAID]->(s:SaidBack)" in text["SAID BACK"]
    assert out.index("HEARD LATE") < out.index("SAID BACK") < out.index("5 of 5 helpers with work sorted")
    assert out.rstrip().endswith("5 of 5 helpers with work sorted; 5 of 5 have heard version 2")
    assert "freed" not in out


def test_whatif_with_flags_says_nothing_was_saved():
    r = try_cmd("whatif", "--drop", "dashboard", "--sentence", "no dashboard for now")
    assert r.returncode == 0
    assert 'Sentence: "no dashboard for now"' in r.stdout
    assert "Nothing was saved" in r.stdout
    assert "5 of 5 helpers with work sorted; 0 of 5 have heard the draft" in r.stdout
    out = r.stdout
    assert "STOP: 3 of 5" in out and "WARNING: 1 of 5" in out and "CARRY ON: 1 of 5" in out
    assert out.count("dropped by version 2") >= 3 and 'serves "Dashboard", dropped by this draft' in out
    assert 'draft -REPLACES-> version 2 -DROPS-> part "Google sign-in"' in out
    assert '"Reminders" needs "Google sign-in"' in out


def test_whatif_asks_by_name_or_number():
    r = try_cmd("whatif", stdin="1, reminders\nno dashboard, no reminders\n")
    assert r.returncode == 0
    assert "  1. Dashboard" in r.stdout and "Nothing was saved" in r.stdout
    assert "It drops: Dashboard, Reminders." in r.stdout


def test_bad_arguments_give_one_line_and_exit_1():
    for args in (["nope"], ["whatif", "--drop", "zzz", "--sentence", "x"], ["whatif", "--drop", "dashboard"],
                 ["whatif", "--sentence"], ["whatif", "--what"]):
        r = try_cmd(*args)
        assert r.returncode == 1, args
        assert len(r.stdout.strip().splitlines()) == 1, (args, r.stdout)


def test_try_plays_the_saved_example_and_removes_the_copy(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path))
    r = subprocess.run([str(ROOT / "try")], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and r.stderr == ""
    assert r.stdout.startswith('Version 2 (the current version of Shift Match), signed by Maya: ')
    assert list(tmp_path.iterdir()) == []  # the fresh copy is gone


def test_try_keeps_the_copy_with_keep_1(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path), KEEP="1")
    r = subprocess.run([str(ROOT / "try")], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "kept: " in r.stderr
    kept = list(tmp_path.iterdir())
    assert len(kept) == 1 and (kept[0] / "maya" / "changes.jsonl").stat().st_size > 0


def test_try_with_a_pace_shows_the_records_arrive_then_the_same_report():
    plain = try_cmd()
    paced = try_cmd("--pace", "5000")
    assert paced.returncode == 0 and paced.stderr == ""
    head, _, report = paced.stdout.partition("Played 79 of 79 saved records")
    assert head.count("\n") == 79 and "accepted" in head
    assert "79 accepted, 0 refused, 0 stopped" in paced.stdout
    assert paced.stdout.endswith(plain.stdout)
    assert try_cmd("whatif", "--pace", "5000", "--drop", "dashboard", "--sentence", "x").returncode == 0


def test_try_with_a_stretch_pace_ends_on_the_late_hearing():
    paced = try_cmd("--pace", "20000x until 11:02:30, 5000x")
    assert paced.returncode == 0 and paced.stderr == ""
    records = paced.stdout.partition("Played 79 of 79")[0].splitlines()
    assert records[-1].startswith("11:08:00  theo") and "accepted" in records[-1]


def test_try_refuses_a_bad_pace_in_one_line():
    for args in (("--pace",), ("--pace", "fast"), ("--pace", "20x until 11:01:00")):
        r = try_cmd(*args)
        assert r.returncode == 1 and len(r.stdout.strip().splitlines()) == 1


def test_the_said_back_section_cleans_a_line_and_prints_nobody_only_for_a_copy_without_the_kind(tmp_path):
    import relate
    from gatekeeper import saidback, trycmd
    from gatekeeper.store import Store
    assert saidback.shown("a\x00b\n  c\x85d\u2028e\u200ef") == "a b c d e f"
    assert "\n" not in saidback.shown("one\ntwo\x1b[0m") and len(saidback.shown("x" * 300)) == 200
    # the real path: a graph made with the shop's kinds (no SaidBack) answers with no rows
    Store.open(tmp_path / "graph")._conn.close()
    conn = relate.connect(str(tmp_path / "graph"), read_only=True)
    try:
        assert trycmd._said_back(conn, "version-maya-2") == []
    finally:
        conn.close()

    class Broken:  # any other error is not hidden
        def __call__(self, statement, params):
            raise RuntimeError("the read failed")
    with pytest.raises(RuntimeError, match="the read failed"):
        trycmd._said_back(Broken(), "version-maya-2")
