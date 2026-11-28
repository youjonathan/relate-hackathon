"""`./try` (src/gatekeeper/trycmd.py): the printed report, the what-if and the bad arguments."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def try_cmd(*args, stdin=""):
    return subprocess.run([str(ROOT / "try"), *args], capture_output=True, text=True, input=stdin,
                          env=dict(os.environ), timeout=120)


def test_try_prints_the_example_sorting():
    r = try_cmd()
    assert r.returncode == 0 and r.stderr == ""
    out = r.stdout
    assert 'signed by Maya: "by text message; no app for volunteers"' in out
    block = {}
    current = None
    for line in out.splitlines():
        for title in ("STOP", "WARNING", "CARRY ON", "NOT HEARD"):
            if line.startswith(title):
                current = title
                block[current] = []
        if current:
            block[current].append(line)
    text = {k: "\n".join(v) for k, v in block.items()}
    assert "STOP: 2 of 5" in text["STOP"]
    assert "Priya's first Claude Code helper" in text["STOP"] and "Theo's first Codex helper" in text["STOP"]
    assert "WARNING: 2 of 5" in text["WARNING"]
    assert "Priya's second Claude Code helper" in text["WARNING"] and "app.py" in text["WARNING"]
    assert "Maya's OpenCode helper" in text["WARNING"] and '"reminders" needs "Google sign-in"' in text["WARNING"]
    assert "CARRY ON: 1 of 5" in text["CARRY ON"] and "Theo's second Codex helper" in text["CARRY ON"]
    assert "NOT HEARD version 2: 1 of 5" in text["NOT HEARD"] and "Theo's first Codex helper" in text["NOT HEARD"]
    for t in text.values():
        assert "The query" in t and "MATCH" in t
    assert out.rstrip().endswith("5 of 5 helpers with work sorted; 4 of 5 have heard version 2")
    assert "freed" not in out


def test_whatif_with_flags_says_nothing_was_saved():
    r = try_cmd("whatif", "--drop", "dashboard", "--sentence", "no dashboard for now")
    assert r.returncode == 0
    assert 'Sentence: "no dashboard for now"' in r.stdout
    assert "Nothing was saved" in r.stdout
    assert "5 of 5 helpers with work sorted; 0 of 5 have heard the draft" in r.stdout
    out = r.stdout
    assert "STOP: 3 of 5" in out and "WARNING: 1 of 5" in out and "CARRY ON: 1 of 5" in out
    assert out.count("dropped by version 2") >= 3 and 'serves "dashboard", dropped by this draft' in out
    assert 'draft -REPLACES-> version 2 -DROPS-> choice "Google sign-in"' in out
    assert '"reminders" needs "Google sign-in"' in out


def test_whatif_asks_by_name_or_number():
    r = try_cmd("whatif", stdin="1, reminders\nno dashboard, no reminders\n")
    assert r.returncode == 0
    assert "  1. dashboard" in r.stdout and "Nothing was saved" in r.stdout
    assert "It drops: dashboard, reminders." in r.stdout


def test_bad_arguments_give_one_line_and_exit_1():
    for args in (["nope"], ["whatif", "--drop", "zzz", "--sentence", "x"], ["whatif", "--drop", "dashboard"],
                 ["whatif", "--sentence"], ["whatif", "--what"]):
        r = try_cmd(*args)
        assert r.returncode == 1, args
        assert len(r.stdout.strip().splitlines()) == 1, (args, r.stdout)
