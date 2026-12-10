"""The "done when" checklist of All-Nighter (`gatekeeper.overnight.donewhen`): its storage, the reading of a
helper's last message, and the `done-when` subcommand. Temporary folders and homes only; no model."""
import json
import sys
from pathlib import Path

import pytest

from gatekeeper import session, trycmd
from gatekeeper.launcher import KIT_NAME
from gatekeeper.overnight import donewhen, layout
from gatekeeper.overnight.__main__ import main as overnight_main
from test_overnight_seam import ROOT, COMMIT, git

PART = {"id": "choice-jonathan-history", "title": "Shift tables"}


# ---- storage ------------------------------------------------------------------------------------------------

def test_a_persons_list_is_accepted_at_once_and_replaces_an_earlier_one(tmp_path):
    assert donewhen.load(tmp_path, PART["id"]) is None and donewhen.accepted_items(tmp_path, PART["id"]) == []
    data = donewhen.write_person(tmp_path, PART, ["it loads", "it saves"])
    assert data["status"] == "accepted" and data["by"] == "person" and data["at"]
    assert donewhen.path_of(tmp_path, PART["id"]) == tmp_path / "overnight" / "done-when" / "choice-jonathan-history.json"
    assert json.loads(donewhen.path_of(tmp_path, PART["id"]).read_text())["items"] == ["it loads", "it saves"]
    donewhen.write_person(tmp_path, PART, ["only this"])
    assert donewhen.accepted_items(tmp_path, PART["id"]) == ["only this"]


def test_a_draft_is_not_enforced_and_never_replaces_an_accepted_list(tmp_path):
    draft = donewhen.save_draft(tmp_path, PART, ["a", "b"])
    assert draft["status"] == "draft" and draft["by"] == "ai"
    assert donewhen.accepted_items(tmp_path, PART["id"]) == []
    donewhen.save_draft(tmp_path, PART, ["c"])  # a draft may be replaced by a newer draft
    assert donewhen.load(tmp_path, PART["id"])["items"] == ["c"]
    donewhen.write_person(tmp_path, PART, ["mine"])
    assert donewhen.save_draft(tmp_path, PART, ["theirs"]) is None
    assert donewhen.load(tmp_path, PART["id"])["items"] == ["mine"] and donewhen.load(tmp_path, PART["id"])["by"] == "person"


def test_accept_turns_a_draft_into_an_accepted_list_made_by_ai(tmp_path):
    assert donewhen.accept(tmp_path, PART["id"]) is None
    donewhen.save_draft(tmp_path, PART, ["a", "b"])
    data = donewhen.accept(tmp_path, PART["id"])
    assert data["status"] == "accepted" and data["by"] == "ai" and data["accepted_at"]
    assert donewhen.accepted_items(tmp_path, PART["id"]) == ["a", "b"]
    assert donewhen.accept(tmp_path, PART["id"]) is None  # nothing is left to accept


def test_items_are_cleaned_cut_to_200_and_at_most_12(tmp_path):
    long = "x" * 300
    data = donewhen.write_person(tmp_path, PART, ["  spaced \n  out\t", "", "   ", long, "spaced out"])
    assert data["items"] == ["spaced out", "x" * 200]
    many = donewhen.write_person(tmp_path, PART, [f"item {i}" for i in range(20)])
    assert len(many["items"]) == 12 and many["items"][-1] == "item 11"
    assert donewhen.write_person(tmp_path, PART, ["", "  "]) is None
    assert donewhen.load(tmp_path, PART["id"])["items"][0] == "item 0"  # an empty list changes nothing


def test_a_part_id_cannot_leave_the_folder(tmp_path):
    path = donewhen.path_of(tmp_path, "../../etc/passwd")
    assert path.parent == tmp_path / "overnight" / "done-when"


# ---- the helper's last message --------------------------------------------------------------------------------

def test_report_lines_read_pass_and_fail_with_odd_spacing_and_dashes():
    text = "\n".join([
        "All done.",
        "DONE-WHEN 1: PASS - ran `pytest`, 4 passed",
        "  DONE-WHEN 2 :  FAIL   –  the file is missing",
        "- DONE-WHEN 3: PASS: curl returned 200",
        "**DONE-WHEN 4: fail — no test**",
        "DONE-WHEN 5: PASS",
        "DONE-WHEN 9: PASS - not an item",
        "DONE-WHEN 0: PASS - not an item",
        "DONE-WHEN x: PASS - not a number",
    ])
    found = donewhen.report_lines(text, 5)
    assert sorted(found) == [1, 2, 3, 4, 5]
    assert found[1] == {"passed": True, "proof": "ran `pytest`, 4 passed"}
    assert found[2] == {"passed": False, "proof": "the file is missing"}
    assert found[3] == {"passed": True, "proof": "curl returned 200"}
    assert found[4]["passed"] is False and found[4]["proof"].startswith("no test")
    assert found[5] == {"passed": True, "proof": ""}
    assert donewhen.report_lines("", 3) == {} and donewhen.report_lines(None, 3) == {}
    assert donewhen.report_lines("DONE-WHEN 1: PASS - a\nDONE-WHEN 1: FAIL - b", 1) == {1: {"passed": False, "proof": "b"}}


def test_draft_lines_read_only_draft_lines():
    text = "DONE-WHEN DRAFT: the page loads\nDONE-WHEN 1: PASS - x\n  - DONE-WHEN DRAFT:   it   saves \nDONE-WHEN DRAFT:"
    assert donewhen.draft_lines(text) == ["the page loads", "it saves"]
    assert donewhen.draft_lines("nothing here") == []
    assert donewhen.report_lines("DONE-WHEN DRAFT: item", 3) == {}


def test_verdict_all_pass_a_fail_and_a_missing_line():
    items = ["one", "two", "three"]
    ok = donewhen.verdict(items, donewhen.report_lines("DONE-WHEN 1: PASS - a\nDONE-WHEN 2: PASS - b\nDONE-WHEN 3: PASS - c", 3))
    assert ok["all_passed"] is True and [i["passed"] for i in ok["items"]] == [True, True, True]
    assert ok["items"][1] == {"k": 2, "item": "two", "passed": True, "proof": "b"}
    bad = donewhen.verdict(items, donewhen.report_lines("DONE-WHEN 1: PASS - a\nDONE-WHEN 2: FAIL - gap\nDONE-WHEN 3: PASS - c", 3))
    assert bad["all_passed"] is False and [i["passed"] for i in bad["items"]] == [True, False, True]
    missing = donewhen.verdict(items, donewhen.report_lines("DONE-WHEN 1: PASS - a\nDONE-WHEN 3: PASS - c", 3))
    assert missing["all_passed"] is False and missing["items"][1]["passed"] is None and missing["items"][1]["proof"] == ""
    assert donewhen.verdict([], {})["all_passed"] is False


# The real draft lines of a real run (a helper's last message).
REAL_DRAFT = ("DONE-WHEN DRAFT: `pantry/greeting.py` defines `greet(name)` returning `'Hello, <name>!'`\n"
              "DONE-WHEN DRAFT: `tests/test_greeting.py` has a unittest covering `greet`\n"
              "DONE-WHEN DRAFT: `python3 -m unittest` passes")


def test_a_draft_item_keeps_its_closing_backtick():
    assert donewhen.draft_lines(REAL_DRAFT) == [
        "`pantry/greeting.py` defines `greet(name)` returning `'Hello, <name>!'`",
        "`tests/test_greeting.py` has a unittest covering `greet`",
        "`python3 -m unittest` passes"]
    # leading marks still go; so do trailing spaces
    assert donewhen.draft_lines("  - `DONE-WHEN DRAFT: it loads`  ") == ["it loads`"]
    assert donewhen.report_lines("DONE-WHEN 1: PASS - ran `x`", 1) == {1: {"passed": True, "proof": "ran `x`"}}


def test_a_bold_line_keeps_no_closing_marks():
    assert donewhen.draft_lines("**DONE-WHEN DRAFT: the page loads**") == ["the page loads"]
    assert donewhen.report_lines("**DONE-WHEN 1: PASS - it loads**", 1) == {1: {"passed": True, "proof": "it loads"}}
    assert donewhen.draft_lines("- **DONE-WHEN DRAFT: it ends in a star*") == ["it ends in a star*"]


def test_an_item_that_names_a_refused_call_is_marked_when_the_draft_is_saved(tmp_path):
    items = ["`farewell(\"Ada\")` returns `\"Goodbye, Ada!\"`.", "The branch is pushed to the remote.",
             "It runs `npm publish`", "It runs `vercel deploy --prod`", "It runs `gh pr create`",
             "the tests pass"]
    data = donewhen.save_draft(tmp_path, PART, items)
    assert sorted(data["refused"]) == ["2", "3", "4", "5"]
    assert data["refused"]["2"] == "pushing is a person's act"
    assert donewhen.refused_items(donewhen.load(tmp_path, PART["id"]))[3] == "publishing a package is public"
    assert donewhen.refused_why("the tests pass") is None and donewhen.refused_why("it opens the page") is None


@pytest.mark.parametrize("item", [
    "The login page shows an error for a wrong password",
    "A user can sign in with the seeded test account",
    "The contact form sends the message",
    "`stack.push(3)` then `stack.pop()` returns 3",
    "Push notifications are shown as a toast",
    "The Publish button is disabled until the form is valid",
    "The `modal` closes on Escape",
    "`open(path)` is used with a context manager",
    "scripts/deploy.sh exists and passes shellcheck",
    "Users can log in with their email and password",
    "Log in with your test account and the dashboard shows 3 projects",
    "Sign in with Google button is shown on /login",
    "docs/DEPLOY.md explains how to deploy to production",
    "A password reset email is sent to the user's address (captured by the dev mail catcher)"])
def test_ordinary_words_are_not_marked(item):
    assert donewhen.refused_why(item) is None


@pytest.mark.parametrize("item,why", [
    ("The branch is pushed to the remote.", "pushing is a person's act"),
    ("The work is pushed to origin", "pushing is a person's act"),
    ("Push the branch when the tests pass", "pushing is a person's act"),
    ("`git push` succeeds", "pushing is a person's act"),
    ("`git push --force origin main` is not needed", "pushing is a person's act"),
    ("`npm test && npm publish` works", "publishing a package is public"),
    ("`npm publish` runs", "publishing a package is public"),
    ("`vercel deploy --prod` works", "deploying is a person's act"),
    ("`gh pr create` opens a pull request", "GitHub is public and sends things to people")])
def test_an_item_naming_the_act_is_marked(item, why):
    assert donewhen.refused_why(item) == why


# ---- the subcommand ----------------------------------------------------------------------------------------------

@pytest.fixture
def where(tmp_path):
    """A kit on a temporary git project whose copy is the saved example played into a temporary home."""
    played = session.play(trycmd.EXAMPLE, tmp_path / "home", pace="instant")
    assert played.ok
    repo = tmp_path / "proj"
    repo.mkdir()
    git("init", "-q", "-b", "main", cwd=repo)
    (repo / "a.txt").write_text("x\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    kit = {"RELATE_PY": sys.executable, "RELATE_SRC": str(ROOT / "src"), "RELATE_PROGRAM": "",
           "RELATE_COPY": str(played.path), "RELATE_MODE": "tell", "RELATE_PERSON": "p1"}
    (repo / ".git" / KIT_NAME).write_text("".join(f"{k}='{v}'\n" for k, v in kit.items()))
    return ["--project", str(repo), "--home", str(played.path.parent)], played.path.parent


def say(capsys):
    out = capsys.readouterr()
    return out.out + out.err


def test_add_show_and_accept(where, capsys):
    args, home = where
    assert overnight_main(["done-when", PART["id"], *args]) == 0
    assert "No 'done when' list for Shift tables" in say(capsys)
    assert overnight_main(["done-when", PART["id"], "--add", "it loads", "it saves", *args]) == 0
    text = say(capsys)
    assert "Saved 2 items" in text and "1. it loads" in text and "2. it saves" in text
    assert donewhen.accepted_items(home, PART["id"]) == ["it loads", "it saves"]
    assert overnight_main(["done-when", "Shift Tables", "--show", *args]) == 0  # by title, any case
    assert "accepted, written by a person" in say(capsys)
    # --add replaces the earlier list
    assert overnight_main(["done-when", PART["id"], "--add", "only one", *args]) == 0
    assert donewhen.accepted_items(home, PART["id"]) == ["only one"]
    say(capsys)
    # a draft is shown with the command that accepts it, and --accept accepts it
    donewhen.path_of(home, PART["id"]).unlink()
    donewhen.save_draft(home, PART, ["drafted item"])
    assert overnight_main(["done-when", PART["id"], *args]) == 0
    text = say(capsys)
    assert "a draft from a helper" in text and f"all-nighter done-when {PART['id']} --accept" in text
    assert overnight_main(["done-when", PART["id"], "--accept", *args]) == 0
    assert "accepted, drafted by a helper and accepted" in say(capsys)
    assert donewhen.accepted_items(home, PART["id"]) == ["drafted item"]
    assert overnight_main(["done-when", PART["id"], "--accept", *args]) == 0
    assert "already accepted" in say(capsys)


def test_accepting_a_draft_with_an_item_no_helper_can_meet_warns_once_per_item_and_still_accepts(where, capsys):
    args, home = where
    donewhen.save_draft(home, PART, ["it loads", "The branch is pushed to the remote.", "It runs `npm publish`"])
    assert overnight_main(["done-when", PART["id"], "--accept", *args]) == 0
    text = say(capsys)
    warnings = [line for line in text.splitlines() if line.startswith("Warning:")]
    assert len(warnings) == 2 and "item 2" in warnings[0] and "pushing is a person's act" in warnings[0]
    assert "item 3" in warnings[1]
    assert len(donewhen.accepted_items(home, PART["id"])) == 3


def test_an_unknown_part_and_bad_use_are_one_line_errors(where, capsys):
    args, home = where
    assert overnight_main(["done-when", "Nothing like it", *args]) == 1
    text = say(capsys)
    assert text.startswith("error: ") and "no part matches 'Nothing like it'" in text
    assert overnight_main(["done-when", PART["id"], "--accept", *args]) == 1
    assert "has no list to accept" in say(capsys)
    assert overnight_main(["done-when", PART["id"], "--add", "x", "--accept", *args]) == 1
    assert "not both" in say(capsys)
    assert overnight_main(["done-when", PART["id"], "--add", " ", *args]) == 1
    assert "empty" in say(capsys)
    assert overnight_main(["done-when", PART["id"], "--add", *[f"i{n}" for n in range(13)], *args]) == 1
    assert "at most 12" in say(capsys)
    assert donewhen.load(home, PART["id"]) is None


def test_every_printed_command_carries_the_project_the_home_and_the_idea(where, capsys):
    args, home = where
    idea = "idea-jonathan-clipboardapp"
    carried = f" {' '.join(args)} --idea {idea}"
    assert overnight_main(["done-when", PART["id"], *args, "--idea", idea]) == 0
    text = say(capsys)
    assert "Write one with: " in text and f"'the first thing that must be true' 'the next'{carried}" in text
    donewhen.save_draft(home, PART, ["drafted item"])
    assert overnight_main(["done-when", PART["id"], *args, "--idea", idea]) == 0
    assert f"--accept{carried}" in say(capsys)
    assert overnight_main(["done-when", "Nothing like it", *args, "--idea", idea]) == 1
    assert f"listed by {layout.SCRIPT} parts{carried}" in say(capsys)
    assert overnight_main(["done-when", PART["id"], *args]) == 0  # no idea given: none printed
    assert "--idea" not in say(capsys)


def test_one_command_helper_writes_the_command_in_full():
    assert layout.command("status") == f"{layout.SCRIPT} status"
    assert layout.command("parts", "/p x", "/h", "i1") == f"{layout.SCRIPT} parts --project '/p x' --home /h --idea i1"
