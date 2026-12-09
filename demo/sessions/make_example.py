"""Make the saved example session, `demo/sessions/example/`, again (docs/replay.md).

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/sessions/make_example.py [--to FOLDER]

The scripted weekend of `team_example.py` is played through real gatekeepers on three copies,
one per laptop: Maya's, Theo's and Priya's. Each laptop's helpers go through that laptop's
one helper identity; Maya signs versions 1 and 2 with a passkey. The copies swap records
through a temporary shared folder, and the three copies' own records are saved.

EVERYTHING SECRET HERE IS MADE FOR THE EXAMPLE. The owner key, the helper keys, Maya's
carrier key and Maya's passkey are made from fixed words in this file, and the clock is a
fixed script, so two runs give the same records byte for byte. The passkey is a software
passkey (`passkeys.SoftwarePasskey`): its private key is an ordinary object any program
can read, so it protects nothing. None of these private keys is ever written to the saved
session. Where each text comes from is in `docs/replay.md`: version 2's reason is the team
setup plan's own words; version 1 has no reason, as the plan gives none and an idea's first
version may have none; the sentences, the product statements, the descriptions and the
reasons for dropping a part are the design's.
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from gatekeeper import actions, changes, crew, demo, demotests, event, eventtext, hooks, gatekeeper as gk_module, keys, passkeys, research, saidback, session, slips, team_example as ex
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.sync import sync

REPO = Path(__file__).resolve().parents[2]
TEAM_KINDS = REPO / "kinds" / "team.toml"
DEFAULT_TARGET = Path(__file__).resolve().parent / "example"
ORIGIN = "http://localhost:8765"
DAY = "2026-11-28"
COPIES = ("maya", "theo", "priya")
HELPERS = {"maya": "maya-helper", "theo": "theo-helper", "priya": "priya-helper"}
NOTE = ("A scripted session made for the example. Its keys are fixed words made for the "
        "example and Maya's passkey is a software key; they protect nothing, and no private "
        "key is saved here.")
HELPER_ALLOW = [
    "add Work (title)", "add File (path)", "add Heard (at)", "add Agent (name, tool)",
    "link Work SERVES Choice", "link Work CHANGED File", "link Heard OF Version",
    "link Agent HEARD Heard", "link Agent TOOK Work", "link Choice NEEDS Choice",
    "add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version",
    "link Agent WORKS_FOR Person",
    *research.SLIP_LINES,
    *demotests.SLIP_LINES,
]
IDEA_TITLE = ex.IDEA_TITLE
V1_SENTENCE = "Volunteers pick food-bank shifts on a calendar, in an app."  # the design's words
V1_REASON = ""  # an idea's first version may have no reason
V2_REASON = ("most of their volunteers are over 60 and will not install an app; "
             "they answer text messages")  # the team setup plan
# What the product is as of each version, a description for each part and a reason for each
# dropped part, word for word from the design's Product screen (Evidence/Page design 2026-11-28/).
# Parts are named by their key in team_example.CHOICES; _cid turns a key into the part's id.
V1_PRODUCT = ("A food bank fills its volunteer shifts in an app. Volunteers sign in with Google and pick "
              "shifts on a calendar; organizers see who is coming on a dashboard.")
V1_PART_NOTES = {
    "calendar-view": "Volunteers pick a shift on a calendar.",
    "drag-to-swap": "A volunteer drags a shift onto someone else to swap.",
    "google-sign-in": "Volunteers sign in with a Google account.",
    "reminders": "A reminder the day before a shift.",
    "dashboard": "Organizers see every shift and who is coming.",
    "shift-matching": "Where shifts and sign-ups are kept.",
    "groundwork": "The project's setup.",
}
V2_PRODUCT = ("A food bank fills its volunteer shifts by text message. A volunteer gets a text about an open "
              "shift and replies YES to take it; organizers see who is coming on a dashboard.")
V2_PART_NOTES = {
    "texts": "A volunteer gets a text about an open shift and replies YES to take it.",
    "reminders": "A text the day before a shift, sent to the volunteer's phone number.",
    "dashboard": "Organizers see every shift and who is coming.",
    "shift-matching": "Where shifts and sign-ups are kept.",
    "groundwork": "The project's setup.",
}
# (part, reason, the team's words it came from), as the design's suggested change maps them: Calendar
# view's words are Priya's, Google sign-in's are Theo's, and Drag-to-swap has none ("goes with
# Calendar view"). Maya's "Nobody at the food bank is going to install an app." belongs to the change
# as a whole, not to a part, so it is no part's words.
V2_DROP_REASONS = [
    ("calendar-view", "Volunteers no longer use an app, so there is no calendar to pick from.",
     "The calendar goes too"),
    ("drag-to-swap", "Dropped with Calendar view.", ""),
    ("google-sign-in", "Volunteers are known by their phone number now.", "we don't need Google sign-in at all"),
]
# What the two Claude Code helpers on Priya's laptop say back about version 2, each in its own
# words (at most 200 characters, one line): (agent, time on the script's clock, the line).
# The lines are written here, for the example; no real helper wrote them. The example gives the
# Codex and OpenCode helpers no line (a Codex helper can say back too; OpenCode cannot, docs/limits.md).
SAID_BACK = [
    ("priya-claude-1", "11:02:19",
     "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are."),
    ("priya-claude-2", "11:02:24",
     "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py "
     "and listing volunteers by phone number."),
]
# The demo story (docs/example.md): Maya signs four demo steps for Shift Match at 11:20 with a
# deadline, runs and signs steps 1 and 2 ("it worked"), then priya-claude-2 takes a new task under
# Dashboard and touches filters.py for the first time. Each step is (id, parts by key, words).
# The words are written here, for the example.
DEMO_AT = "11:20:00"
DEMO_DEADLINE = f"{DAY}T17:00:00Z"
DEMO_STEPS = [
    ("demostep-maya-s1", ("texts", "shift-matching"), "A volunteer replies YES to a text and gets the shift."),
    ("demostep-maya-s2", ("dashboard",), "The coordinator opens the dashboard and sees the filled shifts."),
    ("demostep-maya-s3", ("reminders",), "A volunteer gets a reminder the day before their shift."),
    ("demostep-maya-s4", ("groundwork",), "Start the app on a fresh laptop with the setup steps."),
]
DEMO_RUNS = [("11:22:30", "run-maya-r1", "demostep-maya-s1"), ("11:24:10", "run-maya-r2", "demostep-maya-s2")]
# The demo tests' results (docs/example.md, "The demo check in the example"), all MADE UP for the example:
# no test ran, and the example's project code is not in this repo. Each is (laptop, time on the script's clock,
# id, step, commit key, result, seconds, exit code, output); the commit is 40 hex made from the fixed words in
# TEST_COMMITS, and the gatekeeper sets each record's `at` from the clock, never the script.
TEST_COMMITS = {"c1": hashlib.sha1(b"example commit 1").hexdigest(), "c2": hashlib.sha1(b"example commit 2").hexdigest()}
S3_FAILED = ("============ test session starts ============\n"
             "collected 1 item\n"
             "demo-tests/test_reminders.py F\n"
             "FAILED demo-tests/test_reminders.py::test_reminder_text - ImportError: cannot import name "
             "'google_user' from 'signin'\n"
             "1 failed in 0.4s")
S2_FAILED = ("============ test session starts ============\n"
             "collected 1 item\n"
             "demo-tests/test_dashboard.py F\n"
             "FAILED demo-tests/test_dashboard.py::test_filled_shifts - KeyError: 'shift_date' (filters.py, line 18)\n"
             "1 failed in 0.3s")
DEMO_TEST_RUNS = [
    ("maya", "11:21:00", "testrun-maya-t1", "demostep-maya-s1", "c1", "passed", 3, 0,
     "collected 1 item\ndemo-tests/test_texts.py .\n1 passed in 2.9s"),
    ("maya", "11:21:10", "testrun-maya-t2", "demostep-maya-s2", "c1", "passed", 2, 0,
     "collected 1 item\ndemo-tests/test_dashboard.py .\n1 passed in 1.8s"),
    ("maya", "11:21:20", "testrun-maya-t3", "demostep-maya-s3", "c1", "failed", 1, 1, S3_FAILED),
    ("maya", "11:21:40", "testrun-maya-t4", "demostep-maya-s4", "c1", "passed", 40, 0,
     "collected 1 item\ndemo-tests/test_fresh_start.py .\n1 passed in 39.6s"),
    ("priya", "11:27:00", "testrun-priya-t1", "demostep-maya-s2", "c2", "failed", 1, 1, S2_FAILED),
]


def record_test_runs(s, laptop: str) -> None:
    """Each made-up demo test result of one laptop, through that laptop's own helper identity."""
    for copy, hms, tid, step, commit, result, seconds, code, output in DEMO_TEST_RUNS:
        if copy != laptop:
            continue
        s.at(hms)
        run_id = s.do(copy, {"action": "add_item", "kind": "TestRun", "item_id": tid,
                             "fields": {"result": result, "commit": TEST_COMMITS[commit], "dirty": "no",
                                        "seconds": str(seconds), "exit_code": str(code), "output": output}})
        s.do(copy, {"action": "add_link", "link": "OF", "from_id": run_id, "to_id": step})
# 11:04:00 theo-codex-1 (whose first task serves Google sign-in) takes a new piece of work and changes
# signin.py, after Maya signed version 2 at 11:02 and before it hears at 11:08: "built before it heard"
BEFORE_HEARD_AT = "11:04:00"
BEFORE_HEARD_WORK = ("work-theo-googlesigninbutton", "Google sign-in button", "theo-codex-1", "google-sign-in",
                     ["signin.py"])
NEW_TASK_AT = "11:26:00"
NEW_TASK = ("work-priya-dashboardfilters", "Dashboard filters", "priya-claude-2", "dashboard", ["filters.py"])
# The event (docs/event.md): at 10:58:00 Maya signs the contest the example's team is entering, read from
# the two saved pages in demo/event/ (never retyped: each kept string is taken from its page and checked
# with eventtext.found), and at 11:28:00 (once the parts exist) the marks saying what answers each scoring line and which demo
# step shows each required item. Her marks are written here, for the example.
EVENT_AT = "10:58:00"  # the event is signed first, before version 1
ANSWERS_AT = "11:28:00"
EVENT_DIR = REPO / "demo" / "event"
EVENT_ID, ANSWERS_ID = "event-maya-e1", "answers-maya-a1"
EVENT_NAME = "Relate by Neo4j Hackathon"
EVENT_DEADLINE_WORDS = "Dec 11, 2026 @ 6:00pm PST"
EVENT_DEADLINE = "2026-12-12T02:00:00Z"
# (key, file, date read, address, sha256) as in demo/event/README.md
EVENT_SOURCES = [
    ("rules", "relate-rules-2026-11-27.txt", "2026-11-27", "https://relate.devpost.com/rules",
     "9d940c337f0a1eda5b18b553bfa25b08812347ebab6bb6d1dfee6a961dbbff13"),
    ("overview", "relate-overview-2026-11-27.txt", "2026-11-27", "https://relate.devpost.com/",
     "f27040b406cc6acea0bd58c11bbe373cc4cdfb2cea482db463bd34ee358cd45c"),
]
# the five scoring lines of the rules page's section 5, in its order: (name, points)
EVENT_LINES = [("Relate and connected context", 30), ("Functionality and completeness", 25),
               ("Usefulness", 20), ("Documentation and reproducibility", 15), ("Creativity", 10)]
# How Maya tags the five scoring lines (docs/judgment.md): facts a helper can check with proof, taste
# the person decides, or facts a helper lists and the person judges.
LINE_KINDS = {"Relate and connected context": "mixed", "Functionality and completeness": "checkable",
              "Usefulness": "judgment", "Documentation and reproducibility": "checkable", "Creativity": "judgment"}
# Maya's marks. A scoring line is answered by a part: Functionality by two live parts, Documentation by
# Groundwork; Usefulness by Texts and by Google sign-in, which version 2 cut at 11:02 (shown as not
# counting); Relate and connected context by Shift tables (where shifts and sign-ups are kept, and which
# are linked); Creativity by Texts (signing up by replying to a text). A required item is shown by a demo
# step: the demo item of each page by step 1 (it worked) and the setup-instructions item by step 4 (never
# run); the other items by nothing.
LINE_MARKS = [("texts", "Functionality and completeness"), ("dashboard", "Functionality and completeness"),
              ("google-sign-in", "Usefulness"), ("groundwork", "Documentation and reproducibility"),
              ("shift-matching", "Relate and connected context"), ("texts", "Usefulness"),
              ("texts", "Creativity")]
ITEM_MARKS = [("demostep-maya-s1", "rules", "A demo: "), ("demostep-maya-s1", "overview", "Demo video"),
              ("demostep-maya-s4", "rules", "Setup instructions")]
# The research notes (docs/example.md, "The research notes in the example"). Each is recorded as the
# `note` command records one (docs/research.md): a ResearchNote item, the NOTED link from its adder, one
# link for each stance, and REPLACES. They are written by the example's script, not by a real helper.
# A link target is a part key of team_example.CHOICES, "line:<scoring line's name>", or a note's key.
RESEARCH_DIR = REPO / "demo" / "research"
RAW = "https://example.org"
GALLERY = "https://relate.devpost.com/project-gallery"
# the made-up notes (pages written for the example in demo/research/): (key, adder, time, title, summary,
# address, page file, date read, [(stance, target)], key of the note it replaces)
MADE_UP_NOTES = [
    ("thread", "theo-codex-2", "11:01:10", "One thing working end to end beat many half-done parts",
     "A thread about three small-team weekend projects: the teams that did best showed one path that worked "
     "from start to finish, and the team with nine half-done parts spent its demo explaining what they would do later.",
     f"{RAW}/threads/one-thing-working-end-to-end", "thread-one-thing-working.txt", "2026-11-28",
     [("SUPPORTS", "shift-matching")], None),
    ("signin", "theo-codex-1", "11:01:20", "Google sign-in cut forgotten passwords at one food bank",
     "A post from a food bank in another city: volunteers who signed in with Google forgot fewer passwords and the "
     "sign-in screen was one button; the volunteers it lost were the ones with no Google account.",
     f"{RAW}/posts/google-sign-in-for-volunteers", "post-google-sign-in.txt", "2026-11-28",
     [("SUPPORTS", "google-sign-in")], None),
    ("rival1", "priya-claude-2", "11:01:30", "SwapShift: a calendar where volunteers drag shifts to trade",
     "A rival entry as first read: a calendar app with Google sign-in, no text-message path and no organizer "
     "dashboard (its page says one is planned).",
     f"{RAW}/entries/swapshift", "rival-swapshift-first-read.txt", "2026-11-28",
     [("CONCERNS", "calendar-view")], None),
    ("reviewer", "theo-codex-2", "11:12:00", "Reviewer: the Dashboard repeats what the spreadsheet already shows",
     "A reviewer's argument: the organizer already keeps shifts in an open spreadsheet, so the Dashboard adds a second "
     "place to look unless it shows something the spreadsheet cannot, such as who has not replied to a text.",
     "", "reviewer-dashboard-argument.txt", "2026-11-28",
     [("CONTRADICTS", "dashboard")], None),
    ("rival2", "priya-claude-2", "11:15:00", "SwapShift, read again: now has text reminders and a dashboard",
     "The same entry read again: it now adds a text-message reminder the day before a shift and an organizer "
     "dashboard that lists who is coming, and still signs in with Google.",
     f"{RAW}/entries/swapshift", "rival-swapshift-second-read.txt", "2026-11-28",
     [("CONCERNS", "calendar-view")], "rival1"),
]
# Version 2's signed statement cites this note (based_on); it must be recorded and swapped before 11:02:00.
CITED_NOTES = ["thread"]
LINE1, LINE2, LINE3, LINE4, LINE5 = (f"line:{name}" for name, _ in EVENT_LINES)
ALL_LINES = [LINE1, LINE2, LINE3, LINE4, LINE5]
# the real notes, about the contest itself (docs/example.md): (key, adder, time, title, summary, address,
# sha256 (the event's own page, else ""), date read, [(stance, target)]). Each summary says what its source
# file says; the sources are the contest's pages and the entry author's research files (read only).
REAL_NOTES = [
    ("gallery", "priya-claude-2", "11:09:00", "Gallery check, 4 Dec: 194 entries, 42 new since 2 Dec",
     "The contest's project gallery held 194 entries on 4 Dec (152 on 2 Dec), 42 of them new, and its home page showed "
     "1,342 participants. No new entry is about a hackathon team; the nearest in theme is Oculet, where agents report "
     "decisions to one Relate graph for a founder to review.",
     GALLERY, "", "2026-12-04", [("CONCERNS", LINE5)]),
    ("ideas", "priya-claude-2", "11:09:20", "The organizers' idea list: about 200 ideas in 17 groups",
     "The organizers' public list of example project ideas, about 200 in 17 groups from Learn & Teach to Meta: Graphs "
     "about Graphs. The Agent Infrastructure group has 15, among them Agent Handoff Object and Crew Org Chart.",
     "https://github.com/jexp/relate-ideas", "", "2026-11-16", [("CONCERNS", LINE5)]),
    ("untaken", "priya-claude-2", "11:09:40", "Which organizer ideas the gallery left untaken: 112 of 196 on 4 Dec",
     "Matching the gallery's 194 entries to the organizers' 196 ideas: 29 ideas have a close entry, 55 only a loose "
     "one and 112 none; 7 of the 17 groups have no close entry, and agent memory alone has 11. It is the writer's "
     "reading of the entries' own pages, not a rule.",
     GALLERY, "", "2026-12-04", [("CONCERNS", LINE5)]),
    ("judges", "theo-codex-2", "11:10:00", "The eight judges all work at Neo4j: their public work",
     "The panel's eight judges all work at Neo4j. Their public work covers agent memory and context graphs, GraphRAG "
     "and developer advocacy; for one of the eight nothing was found. Compiled from public sources.",
     "https://neo4j.com/blog/news/meet-relate-by-neo4j-an-embedded-database-for-ai-agents/", "", "2026-11-16",
     [("CONCERNS", line) for line in ALL_LINES]),
    ("rules-setup", "maya", "11:10:20", "Rules: setup instructions, and where a judge enters an API key",
     "Section 4 asks for setup instructions that let a judge install and run the project. A project that uses an LLM "
     "or other paid service says which provider and model and where a judge enters a key, never commits real keys, "
     "and shows key-needing features working in its demo.",
     "https://relate.devpost.com/rules", "9d940c337f0a1eda5b18b553bfa25b08812347ebab6bb6d1dfee6a961dbbff13", "2026-11-27",
     [("CONCERNS", LINE1), ("CONCERNS", LINE4)]),
    ("readme-mode", "maya", "11:10:40", "README template: say which Relate mode you chose, and why",
     "The overview page says a README must answer how the project uses Relate and why, naming the mode (in memory, "
     "directory or single file) and the reason. Its template has the headings Use case, How it uses Relate, "
     "Setup and run and Where the data lives.",
     "https://relate.devpost.com/", "f27040b406cc6acea0bd58c11bbe373cc4cdfb2cea482db463bd34ee358cd45c", "2026-11-27",
     [("CONCERNS", LINE1), ("CONCERNS", LINE4)]),
]

# The notes about THIS repository's own entry (docs/example.md, "Research about this entry"): real research read
# from the entry author's own files (never written to), each titled "This entry:", each saying it is about the
# entry and not the example team, each linked to nothing, so it never counts as evidence for the example team. A note on Usefulness or
# Creativity gives the judges' reasons and holds no number; figures appear only on notes about checkable lines
# (Functionality, Documentation). A source's address is a plain label, with the file's own sha256.
ABOUT = "About this repo's entry, not the example team. "
ENTRY_ROUND = "this entry's own notes: AI judging round 2026-12-03, {} (not in this repo)"
ENTRY_REVIEW = "this entry's own notes: plan review 2026-11-27, {} (not in this repo)"
SHA_REPORT = "f7aa77f5bab89f611f8fab985d0001f3b03367935ee99e3c983971699f479255"
SHA_RERUN = "e031f7e3acf595c9883db07697a4741ad1a6b08cbcef60c6ec3b2a0e546d0089"
SHA_RECORDS = "41ef5217f378b44390e8bb5ab77b6881a6a63288c34f929ddb5cbfba4d8b30b0"
SHA_REVIEW1 = "5869a257361456ea508831163d8978609219e2a4c8cbad83cc14a563fa7667f8"
SHA_REVIEW2 = "4167422f69db49e883317407a05e0b04901e7162921891cec673836ecb220354"
ENTRY_READ = "2026-12-05"
ENTRY_NOTES_AT = "11:16:00"  # the first; each later one a few seconds after the one before
# (key, adder, title, summary, address, sha256, [(stance, target)])
ENTRY_NOTES = [
    ("e-useful", "theo-codex-2", "This entry: stand-in judges said the real user and problem were not shown",
     ABOUT + "Stand-in AI judges (12/3) took usefulness points off because the example team is invented and the problem was "
     "asserted, not shown; one quick skim read only the README's top and found no user named.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-creative", "theo-codex-2", "This entry: stand-in judges called its graph part ordinary reachability",
     ABOUT + "Most stand-in judges (12/3) said the graph part is ordinary reachability; one added that the most original "
     "output, the \"built before it heard\" labels, is worked out without Relate.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-figures", "theo-codex-2", "This entry: stand-in judges' figures on functionality and documentation, 12/3",
     ABOUT + "Six stand-in judgments gave functionality 17 to 20 of 25 and documentation 11 to 13 of 15. Points were lost for "
     "scripted helpers, controls that do nothing, no real model call, stale figures and missing README template headings.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-ran", "theo-codex-2", "This entry: a stand-in judge installed and ran it from the README",
     ABOUT + "In the 12/3 round the full-run judge installed the entry and ran it from its README in clean clones: install "
     "took 3.8 s, ./try about 6 s, and the quick tests passed in 171 s. The setup instructions worked.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-store", "theo-codex-2", "This entry: after the file fixes judges no longer called the store or template missing",
     ABOUT + "After the committed store and README template headings were added, no judge named either as missing; they then "
     "looked at what the store shows and called the graph small and filled by scripted helpers.",
     ENTRY_ROUND.format("RERUN-1"), SHA_RERUN, []),
    ("e-moved", "theo-codex-2", "This entry: judges moved their deductions; who-it-is-for was called unclear",
     ABOUT + "After the file fixes the totals barely moved: each judge found new reasons as old ones went. The effort check "
     "asked for one plain sentence naming the user and the pain; the rubric clerk called the sentence unclear.",
     ENTRY_ROUND.format("RERUN-1"), SHA_RERUN, []),
    ("e-records", "priya-claude-2", "This entry: its own records show the situation often and the damage rarely",
     ABOUT + "In the author's own month of work, a change of plan while helpers were working happened often, but helpers "
     "building on the old plan were rare: a partner session passed changes on soon after. One person, one unusual month.",
     "this entry's own notes: own-records count 2026-12-05 (not in this repo)", SHA_RECORDS, []),
    ("e-review1-user", "priya-claude-2", "This entry: a hostile review said its problem was not shown for a real user",
     ABOUT + "A hostile review of the entry's plan (11/27) said the problem was picked first and the evidence gathered after, "
     "and that the example team is invented, so usefulness has no real user; it asked for one real recorded session.",
     ENTRY_REVIEW.format("first hostile review"), SHA_REVIEW1, []),
    ("e-review1-script", "priya-claude-2", "This entry: a hostile review said the example is a script a judge only replays",
     ABOUT + "The same review said a printed replay of committed logs does not show the core use working, that every laptop "
     "knowing in a second held only on one Mac, and that a helper's pause can be walked round with a shell command.",
     ENTRY_REVIEW.format("first hostile review"), SHA_REVIEW1, []),
    ("e-review2-relate", "priya-claude-2", "This entry: a second hostile review said Relate sits beside the decisions",
     ABOUT + "It found the log of records decides and Relate only shows the answers, few of Relate's own features are used and a "
     "judge has nothing to click; it said the strongest entries make the check itself a query.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
    ("e-review2-shape", "priya-claude-2", "This entry: the same review said its idea has the gallery's most common shape",
     ABOUT + "It said \"what breaks if this changes\" is the gallery's most common idea, and named the one distinct part: "
     "which work was built before and after each helper heard a change, which only this entry's own records can answer.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
    ("e-review2-scope", "priya-claude-2", "This entry: the same review said there were too many pieces for the days left",
     ABOUT + "It counted fourteen build pieces in six days, none used by a person before the freeze, and said the video "
     "would claim things the build does not show (every laptop in a second, nobody types); it urged cutting to one sentence.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
]

# The scripted crew run (docs/example.md, "The crew run in the example"): written the way `crew.py` writes a run,
# its job Agents, its notes (FOUND_IN the run), a Check on each checkable line, a Card on each judgment or mixed
# line and a report, and by the same laptop's helper, as Maya's crew. The ids are fixed words, the texts written here.
CREW_AT = "11:17:00"
CREW_RUN = "researchrun-maya-5c1e0a42"
CREW_REPORT = "researchreport-maya-9d3b7f10"
CREW_KEYS = {job: f"crew-{job}" for job in crew.JOBS}
# (key, job, time, title, summary, address, page, read, [(stance, target)]); `crew:<job>` is the address of a note
# whose source is the job's own argument, as the runner's `--argument` makes it
CREW_NOTES = [
    ("c-problem", "problem", "11:17:30", "Volunteers over 60 answer texts and ignore app updates",
     "A coordinator's post: her older volunteers never installed the sign-up app or ignored its updates, but nearly all answered a text "
     "within the hour; sent as a text asking for YES, the Saturday shifts filled by evening.",
     f"{RAW}/posts/volunteers-answer-texts", "problem-volunteers-text.txt", "2026-11-28",
     [("SUPPORTS", LINE3), ("SUPPORTS", "texts")]),
    ("c-field", "field", "11:17:40", "TextRota: texts a weekly rota; no swaps and no organizer screen",
     "A rival entry: it texts each volunteer a weekly rota and takes YES or NO, with no way to swap a shift and no screen "
     "for the organizer, who reads replies in the phone's messages.",
     f"{RAW}/entries/textrota", "rival-textrota.txt", "2026-11-28",
     [("CONCERNS", LINE3), ("CONCERNS", LINE5)]),
    ("c-cancel", "review-1", "11:17:50", "Reviewer: a text path needs a way to hand a shift back",
     "A reviewer's argument: a volunteer who replied YES cannot give the shift back, so one who cannot come just does not "
     "show up and the organizer finds out at the door; a CANCEL reply that offers the shift on would close the gap.",
     "crew:review-1", "reviewer-text-cancel.txt", "2026-11-28",
     [("CONTRADICTS", LINE3), ("CONCERNS", "texts")]),
    ("c-numbers", "review-2", "11:18:00", "Reviewer: a reminder to a passed-on phone number reaches a stranger",
     "A reviewer's argument: volunteers are known by phone number, so when a number changes hands the reminder for the old "
     "volunteer's shift reaches someone else; the reminder should ask for a YES before it counts the shift as taken.",
     "crew:review-2", "reviewer-phone-numbers.txt", "2026-11-28",
     [("CONCERNS", "reminders")]),
    ("c-facts", "judge", "11:18:10", "Relate features Shift Match uses: a directory store, sign-up links, two saved queries",
     "Facts for the mixed line, read from the team's own project notes: a directory store with shifts and volunteers as items "
     "and sign-ups as links, saved queries for open shifts and who is coming. Not used: search by meaning, the MCP server, the browser build.",
     "crew:judge", "shiftmatch-relate-use.txt", "2026-11-28",
     [("CONCERNS", LINE1)]),
]
# (line name, whole points given as text, what the helper found, its proof: the page, the line it starts at, the line it ends at)
CREW_CHECKS = [
    ("Functionality and completeness", "18",
     "Three reply tests pass: YES takes the open shift, a second YES is refused, a reply to a full shift says so. The reminder "
     "text has no test, and demo step 3 is broken by version 2's cut of Google sign-in.",
     "shiftmatch-reply-test.txt", "$ python", "There is no test file"),
    ("Documentation and reproducibility", "11",
     "The README has all four of the contest's template headings (use case, how it uses Relate with the mode, setup and run, "
     "where the data lives). Its setup steps were never run on a fresh laptop: demo step 4 has no run.",
     "shiftmatch-readme.txt", "## Use case", "The store is the directory"),
]
# (line name, the card's one plain question: it holds no number)
CREW_CARDS = [
    ("Usefulness", "Would a volunteer who never installs an app still use this, and does the missing way to hand a shift back matter?"),
    ("Creativity", "Is signing up by replying to a text a new way to fill a shift, or what the other texting entries already do?"),
    ("Relate and connected context", "Do the sign-up links change what the team can ask, or could a spreadsheet answer the same?"),
]
# what the editor said; the runner's own `build_report` checks every id and counts what it drops
CREW_REPORT_TEXT = (
    "The crew checked the two lines it can check with proof. Functionality and completeness: the reply tests pass, the reminder "
    "text has no test and demo step 3 is broken by the cut. Documentation and reproducibility: the README has the template's "
    "headings, but its setup steps were never run. It listed the facts for Relate and connected context. Usefulness, Creativity "
    "and the Relate line wait for the team: each has one question, and no helper scored them.")
CREW_SUGGESTIONS = [
    {"sentence": "Volunteers sign up by text message, and give a shift back by replying CANCEL.",
     "reason": "A volunteer who replied YES has no way to hand the shift back, so the organizer finds out at the door.",
     "goes": [], "based_on": ["c-cancel", "c-problem"]},
    {"sentence": "Volunteers sign up by text message, and the dashboard shows who has not replied.",
     "reason": "The dashboard repeats the organizer's spreadsheet unless it shows something the spreadsheet cannot.",
     "goes": [], "based_on": ["reviewer"]},
]
CREW_MARKS = [{"thing": "reminders", "target": LINE3, "why": "A reminder the day before a shift keeps the volunteers who said YES."}]
# Maya answers the Usefulness card (her own made-up words); the Creativity card stays waiting
JUDGMENT_AT = "11:29:00"
JUDGMENT_ID = "judgment-maya-j1"
JUDGMENT_ANSWER = "yes"
JUDGMENT_WORDS = ("Yes. Most of their volunteers are over 60; they answer texts and won't install an app. "
                  "Handing a shift back can be one more reply: CANCEL.")
JUDGMENT_EVIDENCE = ["c-problem", "c-cancel", "c-field"]

# who runs which agent's work, and the id each laptop gives the ids it makes
OWNER_OF_AGENT = {"priya-claude-1": "priya", "priya-claude-2": "priya", "theo-codex-1": "theo",
                  "theo-codex-2": "theo", "maya-opencode": "maya", **{key: "maya" for key in CREW_KEYS.values()}}


def _fixed(label: str) -> bytes:
    return hashlib.sha256(f"relate example, made for the example only: {label}".encode()).digest()


def fixed_ed25519(label: str):
    private = Ed25519PrivateKey.from_private_bytes(_fixed(label))
    return private, private.public_key()


class ExamplePasskey(passkeys.SoftwarePasskey):
    """A software passkey with a fixed key and credential id, and signatures that are the
    same every time (deterministic ECDSA), so the example can be made again byte for byte."""

    def __init__(self, label: str) -> None:
        number = int.from_bytes(_fixed(label), "big") % (2 ** 255) + 1
        self._private = ec.derive_private_key(number, ec.SECP256R1())
        self.credential_id = _fixed(label + " credential")[:16]
        self.counter = 0

    def assertion(self, statement: bytes, origin: str, flags: int = 0x05) -> dict:
        import json
        import struct
        self.counter += 1
        cdata = json.dumps({"type": "webauthn.get",
                            "challenge": passkeys.b64u_encode(passkeys.challenge_for(statement)),
                            "origin": origin, "crossOrigin": False}).encode("utf-8")
        auth = (hashlib.sha256(passkeys.RP_ID.encode("ascii")).digest() + bytes([flags])
                + struct.pack(">I", self.counter))
        sig = self._private.sign(auth + hashlib.sha256(cdata).digest(),
                                 ec.ECDSA(hashes.SHA256(), deterministic_signing=True))
        return {"authenticator_data": passkeys.b64u_encode(auth),
                "client_data_json": passkeys.b64u_encode(cdata),
                "signature": passkeys.b64u_encode(sig)}


def private_material() -> list[bytes]:
    """Every private number this script makes, as raw bytes: the saved session must hold none."""
    out = [_fixed(label) for label in ("owner", "maya carrier", *HELPERS.values())]
    out.append(_fixed("maya passkey"))  # the seed; the real private number is below
    out.append(ExamplePasskey("maya passkey")._private.private_numbers().private_value.to_bytes(32, "big"))
    return out


class Script:
    def __init__(self, work: Path):
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        self.clock = f"{DAY}T11:00:00Z"
        self.kinds = load_kinds(TEAM_KINDS)
        self.owner, owner_pub = fixed_ed25519("owner")
        keys.save_public_key(owner_pub, work / "owner.pub")
        self.passkey = ExamplePasskey("maya passkey")
        self.carrier, carrier_pub = fixed_ed25519("maya carrier")
        self.helper_keys = {c: fixed_ed25519(HELPERS[c]) for c in COPIES}
        self.shared = work / "shared"
        self.shared.mkdir()
        self.roots = {c: init_copy(work / c, c, work / "owner.pub", TEAM_KINDS) for c in COPIES}
        texts = [slips.person_slip_text(
            "maya", keys.public_key_b64(carrier_pub), "maya",
            passkeys.b64u_encode(self.passkey.public_key_spki_der),
            passkeys.b64u_encode(self.passkey.credential_id), ORIGIN, self.kinds).encode()]
        for c in COPIES:
            allow = "".join(f'  "{a}",\n' for a in HELPER_ALLOW)
            texts.append((f'helper = "{HELPERS[c]}"\nversion = 1\n'
                          f'key = "{keys.public_key_b64(self.helper_keys[c][1])}"\ncopy = "{c}"\n'
                          f"allow = [\n{allow}]\n").encode())
        for c in COPIES:
            copy = Copy.open(self.roots[c])
            for data in texts:
                install_slip(copy, data, keys.sign(self.owner, data))
            store_helper_key(copy, HELPERS[c], self.helper_keys[c][0])
        store_helper_key(Copy.open(self.roots["maya"]), "maya", self.carrier)
        self.gk = {c: Gatekeeper.open(self.roots[c], lock_attempts=2, lock_wait=0.05) for c in COPIES}

    def at(self, hms: str) -> None:
        self.clock = f"{DAY}T{hms}Z"

    def tick(self, second: int) -> None:
        self.clock = f"{DAY}T{self.clock[11:17]}{second:02d}Z"

    def do(self, copy: str, action: dict) -> str | None:
        out = self.gk[copy].submit(HELPERS[copy], action)
        assert out.outcome == "accepted", (copy, action, out)
        return out.item_id

    def sign(self, statement: str):
        out = self.gk["maya"].submit_change(
            "maya", statement, self.passkey.assertion(statement.encode("utf-8"), ORIGIN),
            passkeys.b64u_encode(self.passkey.credential_id))
        assert out.outcome == "accepted", out
        return out

    def sign_demo(self, statement: str):
        """Maya signs a demo statement (demo steps or a run) with her passkey, as `sign` does a change."""
        out = self.gk["maya"].submit_person_statement(
            "maya", statement, self.passkey.assertion(statement.encode("utf-8"), ORIGIN),
            passkeys.b64u_encode(self.passkey.credential_id))
        assert out.outcome == "accepted", out
        return out

    def swap(self) -> None:
        """Every copy shares its records and reads the others', twice, so all of them arrive."""
        for _ in range(2):
            for c in COPIES:
                outcomes = sync(self.gk[c], self.shared)
                bad = [o for o in outcomes if o.outcome not in ("received", "skipped")]
                assert not bad, (c, bad)

    def close(self) -> None:
        for gk in self.gk.values():
            gk.close()


def event_statements() -> tuple[str, str]:
    """The event and the answers list as Maya signs them, built from the two saved pages."""
    pages = {}
    for key, name, read, address, sha in EVENT_SOURCES:
        paste = (EVENT_DIR / name).read_text(encoding="utf-8")
        assert eventtext.sha256_text(paste) == sha, name
        pages[key] = paste
    assert EVENT_NAME in pages["overview"] and eventtext.found(pages["overview"], EVENT_DEADLINE_WORDS)
    assert eventtext.deadline_utc(EVENT_DEADLINE_WORDS) == EVENT_DEADLINE
    rules = [l.strip() for l in pages["rules"].splitlines()]
    lines = []
    for n, (name, points) in enumerate(EVENT_LINES, 1):
        words = [l for l in rules if l.startswith(f"{name} ({points} points):")]
        assert len(words) == 1, name
        assert eventtext.found(pages["rules"], words[0]) and points in eventtext.points_in(words[0])
        lines.append((f"line-maya-l{n}", "rules", str(points), name, words[0]))
    start = rules.index("A complete submission includes:") + 1
    stop = next(i for i in range(start, len(rules)) if rules[i].startswith("If your project uses"))
    overview = [l.strip() for l in pages["overview"].splitlines()]
    start2 = overview.index("SUBMISSION CHECKLIST") + 1
    stop2 = overview.index("REQUIRED GITHUB TOPIC TAG")
    taken = [("rules", rules[i]) for i in range(start, stop)]
    taken += [("overview", eventtext.clean_item(l)) for l in overview[start2:stop2] if l.startswith(eventtext.BOX)]
    assert [k for k, _ in taken].count("rules") == 5 and [k for k, _ in taken].count("overview") == 6
    items = []
    for n, (key, words) in enumerate(taken, 1):
        assert eventtext.found(pages[key], words)
        items.append((f"item-maya-i{n}", key, words))
    sources = [(k, read, sha, address) for k, _name, read, address, sha in EVENT_SOURCES]
    line_id = {name: lid for lid, _k, _p, name, _w in lines}
    ev = event.build_event("maya", "maya", EVENT_ID, EVENT_NAME, sources, lines, items,
                           deadline=EVENT_DEADLINE, deadline_words=EVENT_DEADLINE_WORDS,
                           line_kinds={line_id[name]: kind for name, kind in LINE_KINDS.items()})
    marks = [(_cid(c), line_id[name]) for c, name in LINE_MARKS]
    for step, key, begins in ITEM_MARKS:
        hit = [iid for iid, k, words in items if k == key and words.startswith(begins)]
        assert len(hit) == 1, (key, begins)
        marks.append((step, hit[0]))
    return ev, event.build_answers("maya", "maya", ANSWERS_ID, "idea-maya-shiftapp", EVENT_ID, marks)


def _cid(choice: str, copy: str = "maya") -> str:
    return f"choice-{copy}-{choice.replace('-', '')}"


def _line_id(name: str) -> str:
    """The id of the event's scoring line with this name (`line-maya-l<n>`, in the rules page's order)."""
    return f"line-maya-l{[n for n, _ in EVENT_LINES].index(name) + 1}"


def _target_id(s: "Script", target: str, notes: dict) -> str:
    if target.startswith("line:"):
        return _line_id(target[5:])
    return notes[target] if target in notes else _cid(target)


def record_note(s: "Script", ids: dict, notes: dict, key: str, adder: str, hms: str, title: str, summary: str,
                address: str, sha: str, read: str, links, replaces=None, run: str = "") -> str:
    """Record one research note the way `research.note` does: the ResearchNote item, the NOTED link from its
    adder (an Agent, or Maya as a Person), one link for each stance, and REPLACES. The adder's laptop's
    helper writes each step. The title and summary are held to the command's limits."""
    assert saidback.clean(title) == title and 1 <= len(title) <= research.TITLE_MAX, title
    assert saidback.clean(summary) == summary and 1 <= len(summary) <= research.SUMMARY_MAX, (title, len(summary))
    assert address or sha, title
    copy = OWNER_OF_AGENT.get(adder, adder)
    adder_id = ids[adder] if adder in OWNER_OF_AGENT else _person_id(s)
    s.at(hms)
    note_id = research.note_item_id(copy, adder_id, sha or address, title)
    s.do(copy, {"action": "add_item", "kind": "ResearchNote", "item_id": note_id,
                "fields": {"title": title, "summary": summary, "address": address, "sha256": sha, "read": read}})
    s.do(copy, {"action": "add_link", "link": "NOTED", "from_id": adder_id, "to_id": note_id})
    for stance, target in links:
        s.do(copy, {"action": "add_link", "link": stance, "from_id": note_id, "to_id": _target_id(s, target, notes)})
    if replaces:
        s.do(copy, {"action": "add_link", "link": "REPLACES", "from_id": note_id, "to_id": notes[replaces]})
    if run:
        s.do(copy, {"action": "add_link", "link": "FOUND_IN", "from_id": note_id, "to_id": run})
    notes[key] = note_id
    return note_id


def _person_id(s: "Script") -> str:
    return actions.named_item_id("Person", {s.kinds.named_by["Person"]: "maya"}, s.kinds)


def _page(name: str) -> tuple[str, str]:
    """(the made-up page's text, its fingerprint), from demo/research/."""
    text = (RESEARCH_DIR / name).read_text(encoding="utf-8")
    return text, eventtext.sha256_text(text)


def record_entry_notes(s: "Script", ids: dict, notes: dict) -> None:
    """11:16:00 on: the notes about this repository's own entry, a few seconds apart."""
    for n, (key, adder, title, summary, address, sha, links) in enumerate(ENTRY_NOTES):
        record_note(s, ids, notes, key, adder, f"{ENTRY_NOTES_AT[:6]}{n * 4:02d}", title, summary, address, sha,
                    ENTRY_READ, links)


def _proof(name: str, first: str, last: str, sha: str, text: str) -> str:
    """What a reader can test: the file, the lines the finding rests on, and its fingerprint."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines, 1) if l.startswith(first))
    stop = next(i for i, l in enumerate(lines, 1) if l.startswith(last))
    return f"demo/research/{name}, lines {start} to {stop}; its sha256 is {sha}"


def record_crew_run(s: "Script", ids: dict, notes: dict, idea: str, version: str) -> dict:
    """11:17:00 on: one crew run on Maya's laptop, written the way `crew.py` writes it: the run (`write_run`), each job's
    Agent (`register_agents`), the jobs' notes FOUND_IN the run, a Check on each checkable line, a Card on each judgment
    or mixed line (the questions) and the report, which the runner's own `build_report` checks. Returns the card ids."""
    person = _person_id(s)
    lines_of = {name: _line_id(name) for name, _ in EVENT_LINES}
    parts = [{"id": _cid(c), "title": dict(ex.CHOICES)[c]} for c in ("texts", "shift-matching", "dashboard", "reminders", "groundwork")]
    ctx = {"event": {"lines": [{"id": lines_of[name], "name": name} for name, _ in EVENT_LINES]}, "parts": parts}
    rules = crew.rules_of({"minutes": crew.DEFAULT_MINUTES, "cap_usd": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
                           "model": crew.DEFAULT_MODEL})
    rules_json = json.dumps({**rules, "stop_rules": crew.rules_words(rules)}, ensure_ascii=False, separators=(",", ":"))
    jobs_json, lost = crew.fit_json([{"job": j, "checklist": [c["item"] for c in crew.checklist_of(j, ctx)]} for j in crew.JOBS])
    assert not lost and len(rules_json) <= 2000
    s.at(CREW_AT)
    s.do("maya", {"action": "add_item", "kind": "ResearchRun", "item_id": CREW_RUN, "fields": {"rules": rules_json, "jobs": jobs_json}})
    for target in (idea, version):
        s.do("maya", {"action": "add_link", "link": "RUN_OF", "from_id": CREW_RUN, "to_id": target})
    s.do("maya", {"action": "add_link", "link": "STARTED_BY", "from_id": CREW_RUN, "to_id": person})
    s.tick(5)
    for job in crew.JOBS:  # `register_agents`: the id the job's hooks work out from its session
        agent = hooks.agent_item_id("maya", f"example-crew-session-{job}")
        ids[CREW_KEYS[job]] = agent
        s.do("maya", {"action": "add_item", "kind": "Agent", "item_id": agent,
                      "fields": {"name": f"crew {job}", "tool": research.CREW_TOOL}})
        s.do("maya", {"action": "add_link", "link": "WORKS_FOR", "from_id": agent, "to_id": person})
    for key, job, hms, title, summary, address, page, read, links in CREW_NOTES:
        text, sha = _page(page)
        record_note(s, ids, notes, key, CREW_KEYS[job], hms, title, summary, address, sha, read, links, run=CREW_RUN)
    s.at("11:18:20")
    for name, given, found, page, first, last in CREW_CHECKS:
        text, sha = _page(page)
        proof = _proof(page, first, last, sha, text)
        assert len(found) <= crew.SENTENCE_MAX and len(proof) <= 500 and 0 <= int(given) <= dict(EVENT_LINES)[name], name
        check = f"{actions.id_prefix('Check', 'maya')}{hooks.sha16(CREW_RUN, lines_of[name])}"
        s.do("maya", {"action": "add_item", "kind": "Check", "item_id": check, "fields": {"found": found, "proof": proof, "given": given}})
        s.do("maya", {"action": "add_link", "link": "CHECKS", "from_id": check, "to_id": lines_of[name]})
        s.do("maya", {"action": "add_link", "link": "CHECKED_IN", "from_id": check, "to_id": CREW_RUN})
    s.at("11:18:30")
    cards = {}
    for name, question in CREW_CARDS:
        assert saidback.clean(question) == question and len(question) <= 300 and not any(ch.isdigit() for ch in question)
        card = f"{actions.id_prefix('Card', 'maya')}{hooks.sha16(CREW_RUN, lines_of[name])}"
        s.do("maya", {"action": "add_item", "kind": "Card", "item_id": card, "fields": {"question": question}})
        s.do("maya", {"action": "add_link", "link": "ASKS_ABOUT", "from_id": card, "to_id": lines_of[name]})
        s.do("maya", {"action": "add_link", "link": "CARD_IN", "from_id": card, "to_id": CREW_RUN})
        cards[name] = card
    s.at("11:18:50")
    ctx.update({"top_parts": [p["id"] for p in parts], "steps": []})
    editor = {"text": CREW_REPORT_TEXT,
              "suggestions": [{**sg, "based_on": [notes[k] for k in sg["based_on"]]} for sg in CREW_SUGGESTIONS],
              "marks": [{**m, "thing": _cid(m["thing"]), "target": _target_id(s, m["target"], notes)} for m in CREW_MARKS]}
    report = crew.build_report(editor, ctx, {n: {} for n in notes.values()}, [], crew.CHECKLISTS_DONE)
    assert report["dropped"] == 0, report
    s.do("maya", {"action": "add_item", "kind": "ResearchReport", "item_id": CREW_REPORT,
                  "fields": {"stopped_by": crew.CHECKLISTS_DONE, "text": report["text"], "suggestions": report["suggestions"],
                             "marks": report["marks"]}})
    s.do("maya", {"action": "add_link", "link": "REPORTS_ON", "from_id": CREW_REPORT, "to_id": CREW_RUN})
    return cards


def build(work: Path, target: Path) -> Path:
    """Play the weekend on three copies in `work`, then save the three copies as `target`."""
    s = Script(work)
    titles = dict(ex.CHOICES)
    v1, v2, idea = "version-maya-1", "version-maya-2", "idea-maya-shiftapp"
    try:
        with mock.patch.object(gk_module, "_now", lambda: s.clock):
            # 10:58:00 Maya signs the event first, read from the two saved pages (her marks come at 11:28,
            # once the parts exist)
            ev, answers = event_statements()
            s.at(EVENT_AT)
            s.sign_demo(ev)
            s.swap()
            ids = {}  # agent id -> item id; file path -> item id
            notes = {}  # note key -> the ResearchNote's id
            # 11:00:00 Maya signs version 1 with her passkey
            s.at("11:00:00")
            adds = [(_cid(c), v1, titles[c]) for c, p in ex.PART_OF if p == ex.VERSION_1]
            adds += [(_cid(c), _cid(p), titles[c]) for c, p in ex.PART_OF if p in titles]
            s.sign(changes.build_statement("maya", "maya", v1, idea, V1_SENTENCE, V1_REASON, "", (), (),
                                           adds, IDEA_TITLE, V1_PRODUCT,
                                           [(_cid(c), t) for c, t in V1_PART_NOTES.items()]))
            s.swap()
            for copy, start in (("theo", 5), ("priya", 6), ("maya", 7)):
                seconds = iter(range(start, 59, 2))

                def run(action, copy=copy, seconds=seconds):
                    s.tick(next(seconds))
                    return s.do(copy, action)

                s.at("11:00:00")
                mine = [a for a in ex.AGENTS if OWNER_OF_AGENT[a[0]] == copy]
                for aid, name, tool, _person in mine:
                    if aid in ex.LISTED:  # a person lists it below: it has no hooks, so no session writes it
                        continue
                    ids[aid] = run({"action": "add_item", "kind": "Agent", "item_id": f"agent-{copy}-{aid.split('-', 1)[1].replace('-', '')}",
                                    "fields": {"name": name, "tool": tool}})
                for wid, title, agent, choice, paths in ex.WORK:
                    if OWNER_OF_AGENT[agent] != copy:
                        continue
                    if agent in ex.LISTED:  # Maya signs one listing: the Agent, its task, its part and who listed it
                        s.tick(next(seconds))
                        ids[agent] = f"agent-{copy}-listed{agent.split('-', 1)[1]}"
                        s.sign_demo(event.build_listing(ex.LISTED[agent], copy, ids[agent], agent, "opencode",
                                                        f"work-{copy}-listed{wid[5:].replace('-', '')}", title, _cid(choice)))
                        continue
                    work_id = run({"action": "add_item", "kind": "Work", "item_id": f"work-{copy}-{wid[5:].replace('-', '')}",
                                   "fields": {"title": title}})
                    run({"action": "add_link", "link": "SERVES", "from_id": work_id, "to_id": _cid(choice)})
                    run({"action": "add_link", "link": "TOOK", "from_id": ids[agent], "to_id": work_id})
                    for path in paths:
                        file_id = run({"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
                        run({"action": "add_link", "link": "CHANGED", "from_id": work_id, "to_id": file_id})
                if copy == "maya":
                    run({"action": "add_link", "link": "NEEDS", "from_id": _cid("reminders"),
                         "to_id": _cid("google-sign-in")})
                for aid, *_ in mine:
                    if aid in ex.LISTED:  # listed, so it has no hooks and never hears a version
                        continue
                    heard = run({"action": "add_item", "kind": "Heard", "fields": {},
                                 "item_id": f"heard-{copy}-{aid.split('-', 1)[1].replace('-', '')}v1"})
                    run({"action": "add_link", "link": "OF", "from_id": heard, "to_id": v1})
                    run({"action": "add_link", "link": "HEARD", "from_id": ids[aid], "to_id": heard})
            s.swap()
            # 11:01:10 to 11:01:30 three helpers save the made-up notes that version 2 needs: the thread (which
            # version 2 cites), the Google sign-in post (version 2 drops its part) and a rival entry as first read
            for key, adder, hms, title, summary, address, page, read, links, replaces in MADE_UP_NOTES:
                if hms < "11:02:00":
                    text, sha = _page(page)
                    record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links, replaces)
            s.swap()
            # 11:02:00 Maya signs version 2: the choices the helpers' work serves are the same
            s.at("11:02:00")
            stays = [_cid(c) for c in ("shift-matching", "dashboard", "reminders", "groundwork")]
            goes = [_cid(c) for c in ("calendar-view", "google-sign-in")]
            s.sign(changes.build_statement("maya", "maya", v2, idea, ex.VERSION_2_SENTENCE, V2_REASON, v1,
                                           stays, goes, [(_cid("texts"), v2, titles["texts"])], None, V2_PRODUCT,
                                           [(_cid(c), t) for c, t in V2_PART_NOTES.items()],
                                           [(_cid(c), why, words) for c, why, words in V2_DROP_REASONS],
                                           (), [notes[k] for k in CITED_NOTES]))
            s.swap()
            # seven seconds later the helpers that hear version 2 do so (Theo's first one is away until 11:08:00)
            s.at("11:02:07")
            for copy in COPIES:
                for aid, *_ in ex.AGENTS:
                    if OWNER_OF_AGENT[aid] == copy and aid not in ("theo-codex-1", "maya-opencode"):  # the listed OpenCode helper has no hooks
                        heard = s.do(copy, {"action": "add_item", "kind": "Heard", "fields": {},
                                            "item_id": f"heard-{copy}-{aid.split('-', 1)[1].replace('-', '')}v2"})
                        s.do(copy, {"action": "add_link", "link": "OF", "from_id": heard, "to_id": v2})
                        s.do(copy, {"action": "add_link", "link": "HEARD", "from_id": ids[aid], "to_id": heard})
            # 11:02:19 and 11:02:24 the two Claude Code helpers on Priya's laptop each say back, in their
            # own words, what version 2 means for their task (item id as `say-back` makes it)
            for aid, hms, line in SAID_BACK:
                s.at(hms)
                said = actions.id_prefix("SaidBack", "priya") + hooks.sha16(ids[aid], v2)
                s.do("priya", {"action": "add_item", "kind": "SaidBack", "item_id": said, "fields": {"line": line}})
                s.do("priya", {"action": "add_link", "link": "SAID", "from_id": ids[aid], "to_id": said})
                s.do("priya", {"action": "add_link", "link": "OF", "from_id": said, "to_id": v2})
            s.swap()
            # 11:04:00 Theo's first helper, whose task serves Google sign-in and has not heard version 2 yet, changes
            # one Google sign-in file: a new piece of work written after Maya signed and before it hears
            s.at(BEFORE_HEARD_AT)
            wid, title, agent, choice, paths = BEFORE_HEARD_WORK
            work_id = s.do("theo", {"action": "add_item", "kind": "Work", "item_id": wid, "fields": {"title": title}})
            s.do("theo", {"action": "add_link", "link": "SERVES", "from_id": work_id, "to_id": _cid(choice)})
            s.do("theo", {"action": "add_link", "link": "TOOK", "from_id": ids[agent], "to_id": work_id})
            for path in paths:
                file_id = s.do("theo", {"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
                s.do("theo", {"action": "add_link", "link": "CHANGED", "from_id": work_id, "to_id": file_id})
            s.swap()
            # 11:08:00 Theo's first helper comes back and hears version 2, six minutes after it was
            # signed; its one piece of work in between is the 11:04:00 one above (the time is made for the example)
            s.at("11:08:00")
            heard = s.do("theo", {"action": "add_item", "kind": "Heard", "fields": {},
                                  "item_id": "heard-theo-codex1v2"})
            s.do("theo", {"action": "add_link", "link": "OF", "from_id": heard, "to_id": v2})
            s.do("theo", {"action": "add_link", "link": "HEARD", "from_id": ids["theo-codex-1"], "to_id": heard})
            s.swap()
            # 11:09:00 to 11:15:00 the helpers and Maya save the research notes: the real ones about the contest
            # itself, then the reviewer's argument and the second reading of the rival entry (which replaces the first)
            for key, adder, hms, title, summary, address, sha, read, links in REAL_NOTES:
                record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links)
            for key, adder, hms, title, summary, address, page, read, links, replaces in MADE_UP_NOTES:
                if hms > "11:02:00":
                    text, sha = _page(page)
                    record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links, replaces)
            s.swap()
            # 11:16:00 on, the notes about this repository's own entry (real research, labelled as such)
            record_entry_notes(s, ids, notes)
            s.swap()
            # 11:17:00 on, one scripted crew run on Maya's laptop, with its notes, checks, cards and report
            cards = record_crew_run(s, ids, notes, idea, v2)
            s.swap()
            # 11:20:00 Maya signs the demo steps, with a deadline; 11:22:30 and 11:24:10 she runs steps 1
            # and 2 and signs "it worked" for each (the example's own software passkey, as for a version)
            s.at(DEMO_AT)
            s.sign_demo(demo.build_steps("maya", "maya", "demo-maya-d1", idea,
                                         [(sid, [_cid(c) for c in parts], text) for sid, parts, text in DEMO_STEPS],
                                         "", DEMO_DEADLINE))
            record_test_runs(s, "maya")  # 11:21:00 to 11:21:40, on Maya's laptop, made up
            for hms, run_id, step in DEMO_RUNS:
                s.at(hms)
                s.sign_demo(demo.build_run("maya", "maya", run_id, step))
            s.swap()
            # 11:26:00 priya-claude-2 takes a new task under Dashboard and touches filters.py for the
            # first time (through Priya's helper slip), so step 2 reads "run it again"
            s.at(NEW_TASK_AT)
            wid, title, agent, choice, paths = NEW_TASK
            work_id = s.do("priya", {"action": "add_item", "kind": "Work", "item_id": wid, "fields": {"title": title}})
            s.do("priya", {"action": "add_link", "link": "SERVES", "from_id": work_id, "to_id": _cid(choice)})
            s.do("priya", {"action": "add_link", "link": "TOOK", "from_id": ids[agent], "to_id": work_id})
            for path in paths:
                file_id = s.do("priya", {"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
                s.do("priya", {"action": "add_link", "link": "CHANGED", "from_id": work_id, "to_id": file_id})
            s.swap()
            record_test_runs(s, "priya")  # 11:27:00, on Priya's laptop after the filters work, made up
            s.swap()
            # 11:28:00 Maya signs her marks (the event was signed first, at 10:58:00)
            s.at(ANSWERS_AT)
            s.sign_demo(answers)
            s.swap()
            # 11:29:00 Maya answers the crew's Usefulness card, in her own words, citing three notes; the Creativity
            # card stays waiting
            s.at(JUDGMENT_AT)
            s.sign_demo(event.build_judgment("maya", "maya", JUDGMENT_ID, _line_id("Usefulness"), JUDGMENT_ANSWER,
                                             JUDGMENT_WORDS, [notes[k] for k in JUDGMENT_EVIDENCE],
                                             card=cards["Usefulness"]))
            s.swap()
    finally:
        s.close()
    return session.save([s.roots[c] for c in COPIES], target, name="example", note=NOTE)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Make the saved example session again.")
    p.add_argument("--to", default=str(DEFAULT_TARGET), metavar="FOLDER",
                   help="where to save it (default demo/sessions/example; never overwrites)")
    args = p.parse_args(argv)
    work = Path(tempfile.mkdtemp(prefix="make-example-"))
    try:
        target = build(work, Path(args.to))
    except session.SessionError as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"Saved the example session to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
