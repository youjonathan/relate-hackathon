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
    assert 'made by Jonathan: "You paste earlier copies from the keyboard, not from an app."' in out
    block = {}
    current = None
    for line in out.splitlines():
        for title in ("STOP", "WARNING", "CARRY ON", "NOT HEARD", "HEARD LATE", "SAID BACK", "RESEARCH"):
            if line.startswith(title):
                current = title
                block[current] = []
        if current:
            block[current].append(line)
    text = {k: "\n".join(v) for k, v in block.items()}
    assert "STOP: 2 of 5" in text["STOP"]
    assert "emma-claude" in text["STOP"] and "matthew-codex-1" in text["STOP"]
    assert "WARNING: 2 of 5" in text["WARNING"]
    assert "emma-claude-2" in text["WARNING"] and "app.py" in text["WARNING"]
    assert "jonathan-opencode" in text["WARNING"] and '"Laptop link" needs "Account sign-in"' in text["WARNING"]
    assert "CARRY ON: 1 of 5" in text["CARRY ON"] and "matthew-codex-2" in text["CARRY ON"]
    # jonathan-opencode is a listed helper whose program has no hooks: it cannot hear, so it is not "not heard"
    assert "NOT HEARD version 2: 0 of 5 helpers\n  nobody" in text["NOT HEARD"]
    assert "\n  jonathan-opencode\n" not in text["NOT HEARD"].split("CANNOT HEAR")[0]
    assert ("CANNOT HEAR version 2: 1 of 5 helpers\n  jonathan-opencode: All-Nighter has no hooks for OpenCode, so it cannot hear."
            in text["NOT HEARD"])
    assert "4 of 5 have heard version 2; 1 cannot hear" in out
    assert "HEARD LATE version 2: 1 of 5 helpers" in text["HEARD LATE"]
    assert "  matthew-codex-1: heard at 11:08:00, 6 min after the change" in text["HEARD LATE"]
    assert "max(h.at) AS at" in text["HEARD LATE"]
    for t in text.values():
        assert "The query" in t and "MATCH" in t
    assert out.index("HEARD LATE") < out.index("5 of 5 helpers with work sorted") and out.index("NOT HEARD") < out.index("HEARD LATE")
    assert "SAID BACK version 2: 2 of 5 helpers" in text["SAID BACK"]
    said = [l for l in text["SAID BACK"].splitlines() if l.startswith("  emma-")]
    assert len(said) == 2 and said[0].startswith('  emma-claude: said at 11:02:19: "Copy alerts went with Background saver')
    assert said[1].startswith('  emma-claude-2: said at 11:02:24: "The dashboard stays')
    assert not any(n in text["SAID BACK"] for n in ("matthew-", "jonathan-opencode"))
    assert "(a:Agent)-[:SAID]->(s:SaidBack)" in text["SAID BACK"]
    assert out.index("HEARD LATE") < out.index("SAID BACK") < out.index("5 of 5 helpers with work sorted")
    assert "5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear\n\nDEMO (Clipboard)" in out
    assert out.index("DEMO (Clipboard)") < out.index("\nEVENT (Relate by Neo4j Hackathon)")
    assert "freed" not in out


def test_try_prints_no_line_with_sign_as_a_word():
    """Plain words (docs/app-screens.md): what ./try prints says "made" and "confirmed", never "sign", "signs",
    "signed" or "signer". The example's own sentences ("People sign up by text", "Account sign-in") and the
    printed queries (the store's `SIGNED_BY`, `AS signer`) stay."""
    import re
    r = try_cmd()
    assert r.returncode == 0
    allowed = re.compile(r"\bsign(?:s|ed|ing)?[- ](?:in|up)s?\b", re.I)
    banned = re.compile(r"\b(?:sign|signs|signed|signer|signers|signing|signature|signatures|unsigned)\b", re.I)
    code = re.compile(r"SIGNED_BY|\bAS signer\b")  # the printed Cypher keeps the store's own names
    bad = [line for line in r.stdout.splitlines() if not code.search(line) and banned.search(allowed.sub(" ", line))]
    assert bad == []


def test_try_prints_the_demo_section_after_the_others():
    out = try_cmd().stdout
    head, _, demo = out.partition("\nDEMO (Clipboard)")
    demo = demo.partition("\nEVENT (")[0]
    assert head.rstrip().endswith("5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear")
    assert "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left." in demo
    lines = demo.splitlines()
    steps = [l for l in lines if l.startswith("  ") and l[2:3].isdigit() and "  [" in l]
    assert [s.split("  [")[1] for s in steps] == ["broken (test failed)]", "broken by a cut]", "worked]", "never run]"]
    assert [s[2] for s in steps] == ["2", "3", "1", "4"]  # broken first, then the demo's order
    assert "broken: 'Laptop link' needs 'Account sign-in': 'Account sign-in' was cut by jonathan at 2026-11-28T11:02:00Z" in demo
    assert "last run: jonathan at 11:22:30, and no new work and no file touched for the first time under this step" in demo
    assert "last run: jonathan at 11:24:10" in demo
    assert "changed since the run: file filters.py touched for the first time by 'Dashboard filters' (emma-claude-2)" in demo
    assert "changed since the run: new work 'Dashboard filters' for 'Dashboard', taken by emma-claude-2" in demo
    assert "work-emma" not in demo and "agent-emma" not in demo
    assert "choice-jonathan-pins" not in demo
    assert "1 broken by a cut, 1 never run, 1 worked, 1 broken (test failed) (of 4 steps" in demo
    assert "MATCH (s:DemoStep)-[:STEP_OF]->(:Demo {id: $d})" in demo and "MATCH (r:Run)-[:OF]->(s:DemoStep)" in demo
    assert "$d = the demo's id" in demo and "graph reads in all" in demo


def test_try_prints_the_event_section_after_the_demo_section():
    out = try_cmd().stdout
    event = out.partition("\nEVENT (Relate by Neo4j Hackathon)")[2].partition("\nRESEARCH")[0]
    assert event and event.rstrip().endswith("nothing here judges whether it does.")
    assert "Confirmed by jonathan at 10:58:00; its rules came from https://relate.devpost.com/rules (read 2026-11-27), " \
           "https://relate.devpost.com/ (read 2026-11-27)." in event
    assert "Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left." in event
    assert "Scoring lines (5):" in event and "Required items (11):" in event
    assert "    30 points, Relate and connected context: History" in event
    assert "    25 points, Functionality and completeness: Dashboard, Texts" in event
    assert ("    20 points, Usefulness: Texts\n      does not count: Account sign-in: Jonathan cut it "
            "at 2026-11-28T11:02:00Z") in event
    assert "    15 points, Documentation and reproducibility: Groundwork" in event
    assert "    10 points, Creativity: Texts" in event
    shown = [l for l in event.splitlines() if "step '" in l]
    assert len(shown) == 3 and sum("[worked]" in l for l in shown) == 2 and sum("[never run]" in l for l in shown) == 1
    assert event.count("nothing in the record shows it yet") == 8
    assert "    Demo video, 1-2 minutes. A screen share or presentation is fine.: step 'A volunteer replies YES" in event
    assert "MATCH (a:Answers {id: $a})<-[:MARK_IN]-(m:Mark)-[:MARK_THING]->(c:Choice)" in event
    assert "MATCH (a:Answers {id: $a})<-[:MARK_IN]-(m:Mark)-[:MARK_THING]->(s:DemoStep)" in event
    assert "$a = the idea's current answers list" in event and "choice-jonathan" not in event and "line-jonathan" not in event


def test_try_whatif_has_no_demo_or_event_section():
    out = try_cmd("whatif", "--drop", "dashboard", "--sentence", "x").stdout
    assert "DEMO" not in out and "EVENT" not in out and "RESEARCH" not in out


def test_the_demo_story_is_in_the_saved_example_and_signed_by_jonathan():
    import json
    records = [json.loads(l) for l in (ROOT / "demo/sessions/example/records/jonathan.jsonl").read_text().splitlines()]
    people = [r for r in records if r["action"]["action"] == "person_statement"]
    assert [r["at"] for r in people] == ["2026-11-28T10:58:00Z", "2026-11-28T11:00:07Z", "2026-11-28T11:20:00Z",
                                         "2026-11-28T11:22:30Z", "2026-11-28T11:24:10Z", "2026-11-28T11:28:00Z",
                                         "2026-11-28T11:29:00Z"]   # the second is Jonathan's listing of jonathan-opencode
    listing = json.loads(people[1]["action"]["statement"])
    assert listing["what"] == "list-helper" and listing["name"] == "jonathan-opencode" and listing["program"] == "opencode"
    event, answers = (json.loads(people[i]["action"]["statement"]) for i in (0, 5))
    assert event["what"] == "event" and event["name"] == "Relate by Neo4j Hackathon"
    assert event["deadline"] == "2026-12-12T02:00:00Z" and event["deadline_words"] == "Dec 11, 2026 @ 6:00pm PST"
    assert [s.split("|")[0] for s in event["sources"]] == ["rules", "overview"]
    assert [l.split("|")[2] for l in event["lines"]] == ["30", "25", "20", "15", "10"] and len(event["items"]) == 11
    assert answers["what"] == "answers" and answers["event"] == event["event"] and len(answers["marks"]) == 10
    steps = json.loads(people[2]["action"]["statement"])
    assert steps["what"] == "demo steps" and steps["deadline"] == "2026-11-28T17:00:00Z" and len(steps["steps"]) == 4
    assert [json.loads(r["action"]["statement"])["step"] for r in people[3:5]] == [
        "demostep-jonathan-s1", "demostep-jonathan-s2"]
    assert all(r["helper"] == "jonathan" for r in people)  # a person's own carrier key, never a helper's
    emma = [json.loads(l) for l in (ROOT / "demo/sessions/example/records/emma.jsonl").read_text().splitlines()]
    new = [r for r in emma if r["at"] >= "2026-11-28T11:26:00Z"]
    assert len(new) == 7 and {r["helper"] for r in new} == {"emma-helper"}  # the helper's records go through its slip: five, then one scripted TestRun (add and link)
    assert new[0]["action"]["item_id"] == "work-emma-pinsfilters"


def test_whatif_with_flags_says_nothing_was_saved():
    r = try_cmd("whatif", "--drop", "dashboard", "--sentence", "no dashboard for now")
    assert r.returncode == 0
    assert 'Sentence: "no dashboard for now"' in r.stdout
    assert "Nothing was saved" in r.stdout
    assert "5 of 5 helpers with work sorted; 0 of 5 have heard the draft" in r.stdout
    out = r.stdout
    assert "STOP: 3 of 5" in out and "WARNING: 1 of 5" in out and "CARRY ON: 1 of 5" in out
    assert out.count("dropped by version 2") >= 3 and 'serves "Dashboard", dropped by this draft' in out
    assert 'draft -REPLACES-> version 2 -DROPS-> part "Account sign-in"' in out
    assert '"Laptop link" needs "Account sign-in"' in out


def test_whatif_asks_by_name_or_number():
    r = try_cmd("whatif", stdin="1, reminders\nno dashboard, no reminders\n")
    assert r.returncode == 0
    assert "  1. Dashboard" in r.stdout and "Nothing was saved" in r.stdout
    assert "It drops: Dashboard, Laptop link." in r.stdout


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
    assert r.stdout.startswith('Version 2 (the current version of Clipboard), made by Jonathan: ')
    assert list(tmp_path.iterdir()) == []  # the fresh copy is gone


def test_try_keeps_the_copy_with_keep_1(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path), KEEP="1")
    r = subprocess.run([str(ROOT / "try")], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "kept: " in r.stderr
    kept = list(tmp_path.iterdir())
    assert len(kept) == 1 and (kept[0] / "jonathan" / "changes.jsonl").stat().st_size > 0


def test_try_with_a_pace_shows_the_records_arrive_then_the_same_report():
    plain = try_cmd()
    paced = try_cmd("--pace", "5000")
    assert paced.returncode == 0 and paced.stderr == ""
    head, _, report = paced.stdout.partition("Played 214 of 214 saved records")
    assert head.count("\n") == 214 and "accepted" in head
    assert "214 accepted, 0 refused, 0 stopped" in paced.stdout
    assert paced.stdout.endswith(plain.stdout)
    assert try_cmd("whatif", "--pace", "5000", "--drop", "dashboard", "--sentence", "x").returncode == 0


def test_try_with_a_stretch_pace_ends_on_the_event_story():
    paced = try_cmd("--pace", "20000x until 11:02:30, 5000x")
    assert paced.returncode == 0 and paced.stderr == ""
    records = paced.stdout.partition("Played 214 of 214")[0].splitlines()
    assert [r for r in records if r.startswith("11:08:00  matthew")] and records[-1].startswith("11:29:00  jonathan")
    assert all("accepted" in r for r in records)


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
        assert trycmd._said_back(conn, "version-jonathan-2") == []
    finally:
        conn.close()

    class Broken:  # any other error is not hidden
        def __call__(self, statement, params):
            raise RuntimeError("the read failed")
    with pytest.raises(RuntimeError, match="the read failed"):
        trycmd._said_back(Broken(), "version-jonathan-2")


def test_try_with_an_event_and_no_answers_list_says_nothing_answers_each_line(tmp_path, monkeypatch, capsys):
    """A small copy of the saved example without its last two records (jonathan's answers list and her judgment): `./try` must not crash."""
    import shutil
    from gatekeeper import trycmd
    small = tmp_path / "example"
    shutil.copytree(ROOT / "demo" / "sessions" / "example", small)
    jonathan = small / "records" / "jonathan.jsonl"
    lines = jonathan.read_text().splitlines()
    assert '"person_statement"' in lines[-1] and '"person_statement"' in lines[-2]
    jonathan.write_text("\n".join(lines[:-2]) + "\n")
    monkeypatch.setattr(trycmd, "EXAMPLE", small)
    out = "\n".join(trycmd.run([]))
    event = out.partition("\nEVENT (Relate by Neo4j Hackathon)")[2].partition("\nRESEARCH")[0]
    assert event.count("nothing answers it") == 5 and "Scoring lines (5):" in event
    assert event.count("nothing in the record shows it yet") == 11 and "Required items (11):" in event
    assert "does not count" not in event and "step '" not in event
    assert "MATCH (a:Answers" not in event   # the two walks never ran, so no query is printed for them
    assert event.rstrip().endswith("nothing here judges whether it does.")
