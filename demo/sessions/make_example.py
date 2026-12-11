"""Make the saved example session, `demo/sessions/example/`, again (docs/replay.md).

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/sessions/make_example.py [--to FOLDER]

The scripted weekend of `team_example.py` is played through real gatekeepers on three copies,
one per laptop: Jonathan's, Matthew's and Emma's. Each laptop's helpers go through that laptop's
one helper identity; Jonathan signs versions 1 and 2 with a passkey. The copies swap records
through a temporary shared folder, and the three copies' own records are saved.

EVERYTHING SECRET HERE IS MADE FOR THE EXAMPLE. The owner key, the helper keys, Jonathan's
carrier key and Jonathan's passkey are made from fixed words in this file, and the clock is a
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

from gatekeeper import actions, changes, crew, decided, demo, demotests, event, eventtext, hooks, gatekeeper as gk_module, keys, notesrecords, passkeys, productdrawing, research, saidback, session, slips, sorting, talkrecords, team_example as ex
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.sync import sync

REPO = Path(__file__).resolve().parents[2]
TEAM_KINDS = REPO / "kinds" / "team.toml"
DEFAULT_TARGET = Path(__file__).resolve().parent / "example"
ORIGIN = "http://localhost:8765"
DAY = "2026-11-28"
COPIES = ("jonathan", "matthew", "emma")
HELPERS = {"jonathan": "jonathan-helper", "matthew": "matthew-helper", "emma": "emma-helper"}
NOTE = ("A scripted session made for the example. Its keys are fixed words made for the "
        "example and Jonathan's passkey is a software key; they protect nothing, and no private "
        "key is saved here.")
HELPER_ALLOW = [
    "add Work (title)", "add File (path)", "add Heard (at)", "add Agent (name, tool)",
    "link Work SERVES Choice", "link Work CHANGED File", "link Heard OF Version",
    "link Agent HEARD Heard", "link Agent TOOK Work", "link Choice NEEDS Choice",
    "add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version",
    "link Agent WORKS_FOR Person",
    "add Decided (chose, why, over, type, at)", "link Agent DECIDED Decided", "link Decided ABOUT Work",
    *research.SLIP_LINES,
    *talkrecords.SLIP_LINES[:2],  # add TalkTurn, link Person ASKED TalkTurn: the shelf's Talk turns
    *demotests.SLIP_LINES,
    *notesrecords.SLIP_LINES,
    *productdrawing.SLIP_LINES,
]
IDEA_TITLE = ex.IDEA_TITLE
V1_SENTENCE = "An app saves everything you copy, so you can paste it again later."  # the spec's words
V1_REASON = ""  # an idea's first version may have no reason
V2_REASON = ("iOS doesn't let an app read the clipboard in the background, so the app missed most copies; "
             "people paste from the keyboard")  # the team plan
# What the product is as of each version, a description for each part and a reason for each
# dropped part, word for word from the design's Product screen (Evidence/Page design 2026-11-28/).
# Parts are named by their key in team_example.CHOICES; _cid turns a key into the part's id.
V1_PRODUCT = ("Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you "
              "each time it saves a copy; you sign in so your copies follow you to your laptop.")
V1_PART_NOTES = {
    "background-saver": "The app watches the clipboard and saves each copy.",
    "copy-alerts": "A notice each time a copy is saved.",
    "account-sign-in": "You sign in so your copies follow you between devices.",
    "laptop-link": "What you copy on the laptop shows up on the phone.",
    "pins": "Copies you pin stay at the top and are never cleared.",
    "history": "Where copies are kept, with when and where each was copied.",
    "groundwork": "The project's setup.",
}
V2_PRODUCT = ("Everything you copied today is one tap away, in a row above the keyboard. Copies you pin stay at the "
              "top, and what you copy on your laptop shows up on your phone, with no account to sign in to.")
V2_PART_NOTES = {
    "keyboard-row": "A row above the keyboard shows your latest copies; tap one to paste it.",
    "laptop-link": "What you copy on the laptop shows up on the phone, with no account.",
    "pins": "Copies you pin stay at the top and are never cleared.",
    "history": "Where copies are kept, with when and where each was copied.",
    "groundwork": "The project's setup.",
}
# (part, reason, the team's words it came from), as the design's suggested change maps them: Background
# saver's words are Emma's, Account sign-in's are Matthew's, and Copy alerts has none ("goes with
# Background saver"). Jonathan's "Nobody opens a clipboard app in the middle of typing." belongs to the change
# as a whole, not to a part, so it is no part's words.
V2_DROP_REASONS = [
    ("background-saver", "iOS doesn't let an app read the clipboard in the background, so it missed most copies.",
     "The saver goes too"),
    ("copy-alerts", "Dropped with Background saver.", ""),
    ("account-sign-in", "Copies go only between your own phone and laptop now, so there is no account.",
     "we don't need sign-in at all"),
]
# What the two Claude Code helpers on Emma's laptop say back about version 2, each in its own
# words (at most 200 characters, one line): (agent, time on the script's clock, the line).
# The lines are written here, for the example; no real helper wrote them. The example gives the
# Codex and OpenCode helpers no line (a Codex helper can say back too; OpenCode cannot, docs/limits.md).
SAID_BACK = [
    ("emma-claude-1", "11:02:19",
     "Copy alerts went with Background saver, so my task is gone; I am stopping and leaving its files as they are."),
    ("emma-claude-2", "11:02:24",
     "Pins stay, but Account sign-in is gone; I am taking the account check out of clipboard.py "
     "and keeping pins on the laptop."),
]
# The demo story (docs/example.md): Jonathan signs four demo steps for Clipboard at 11:20 with a
# deadline, runs and signs steps 1 and 2 ("it worked"), then emma-claude-2 takes a new task under
# Pins and touches search.py for the first time. Each step is (id, parts by key, words).
# The words are written here, for the example.
DEMO_AT = "11:20:00"
DEMO_DEADLINE = f"{DAY}T17:00:00Z"
DEMO_STEPS = [
    ("demostep-jonathan-s1", ("keyboard-row", "history"),
     "Someone copies a link and pastes it into a message from the row above the keyboard."),
    ("demostep-jonathan-s2", ("pins",), "Someone pins an address and finds it at the top of the list the next morning."),
    ("demostep-jonathan-s3", ("laptop-link",), "Something copied on the laptop shows up on the phone within five seconds."),
    ("demostep-jonathan-s4", ("groundwork",), "Build and start the app on a fresh laptop with the setup steps."),
]
DEMO_RUNS = [("11:22:30", "run-jonathan-r1", "demostep-jonathan-s1"), ("11:24:10", "run-jonathan-r2", "demostep-jonathan-s2")]
# The demo tests' results (docs/example.md, "The demo check in the example") are scripted: no test ran for them.
# The project's real code is at `templates/clipboard/`. Each is (laptop, time on the script's clock,
# id, step, commit key, result, seconds, exit code, output); the commit is 40 hex made from the fixed words in
# TEST_COMMITS, and the gatekeeper sets each record's `at` from the clock, never the script.
TEST_COMMITS = {"c1": hashlib.sha1(b"example commit 1").hexdigest(), "c2": hashlib.sha1(b"example commit 2").hexdigest()}
S3_FAILED = ("============ test session starts ============\n"
             "collected 1 item\n"
             "demo-tests/test_laptop_link.py F\n"
             "FAILED demo-tests/test_laptop_link.py::test_copy_reaches_phone - ImportError: cannot import name "
             "'current_account' from 'account'\n"
             "1 failed in 0.4s")
S2_FAILED = ("============ test session starts ============\n"
             "collected 1 item\n"
             "demo-tests/test_pins.py F\n"
             "FAILED demo-tests/test_pins.py::test_pinned_on_top - KeyError: 'copied_at' (search.py, line 18)\n"
             "1 failed in 0.3s")
DEMO_TEST_RUNS = [
    ("jonathan", "11:21:00", "testrun-jonathan-t1", "demostep-jonathan-s1", "c1", "passed", 3, 0,
     "collected 1 item\ndemo-tests/test_keyboard_row.py .\n1 passed in 2.9s"),
    ("jonathan", "11:21:10", "testrun-jonathan-t2", "demostep-jonathan-s2", "c1", "passed", 2, 0,
     "collected 1 item\ndemo-tests/test_pins.py .\n1 passed in 1.8s"),
    ("jonathan", "11:21:20", "testrun-jonathan-t3", "demostep-jonathan-s3", "c1", "failed", 1, 1, S3_FAILED),
    ("jonathan", "11:21:40", "testrun-jonathan-t4", "demostep-jonathan-s4", "c1", "passed", 40, 0,
     "collected 1 item\ndemo-tests/test_fresh_start.py .\n1 passed in 39.6s"),
    ("emma", "11:27:00", "testrun-emma-t1", "demostep-jonathan-s2", "c2", "failed", 1, 1, S2_FAILED),
]


# THE EXAMPLE'S FOUR LOGGED AI DECISIONS (docs/decided.md). Each is written as `hooks.decide` writes one, through that
# laptop's helper identity: a Decided item, the DECIDED link from the helper and the ABOUT link to its current task.
# The words are the spec's, written here for the example; no real helper wrote them. Each is (agent, the task's work id,
# time on the script's clock, type, chose, why, over). Every time is after that helper's claim of the task (the claims
# are at 11:00:00). None is jonathan-opencode's: a listed helper has no hooks.
AI_DECISIONS = [
    ("matthew-codex-2", "work-matthew-history", "11:05:00", "choice",
     "Copies clear after 8 hours unless pinned",
     "The Mac's own clipboard history kept copies for up to 8 hours",
     "Keeping every copy forever"),
    ("emma-claude-2", "work-emma-pins", "11:10:00", "choice",
     "Pinned copies never clear",
     "A pin means the person wants it kept",
     "Clearing pins after 8 hours with the rest"),
    ("emma-claude-2", "work-emma-pins", "11:11:00", "left out",
     "Images; only text and links are saved",
     "Images made the keyboard row slow to open",
     "Saving every kind of copy"),
    ("matthew-codex-2", "work-matthew-history", "11:12:00", "choice",
     "One-time codes are never saved",
     "A code is useless after a minute and risky to keep",
     "Saving codes like any other copy"),
]


def record_ai_decisions(s: "Script", ids: dict, until: str, inclusive: bool = False, only: str | None = None) -> None:
    """The AI_DECISIONS not yet written whose time is before `until` (or at it, when `inclusive`), each through its
    helper's laptop (only the laptop `only`, when given). A laptop's records are a chain in time order, so a
    decision is written just before the first other record of its own laptop that is later than it
    (`record_note` asks), never after one."""
    done = s.__dict__.setdefault("decisions_done", set())
    for agent, work, hms, kind, chose, why, over in AI_DECISIONS:
        laptop = OWNER_OF_AGENT[agent]
        if hms in done or not (hms <= until if inclusive else hms < until) or only not in (None, laptop):
            continue
        done.add(hms)
        for text in (chose, why, over):
            assert saidback.clean(text) == text and len(text) <= 120, text
        s.at(hms)
        did = hooks.decided_item_id(laptop, ids[agent], kind, chose, why, over)
        s.do(laptop, {"action": "add_item", "kind": "Decided", "item_id": did,
                      "fields": {"chose": chose, "why": why, "over": over, "type": kind}})
        s.do(laptop, {"action": "add_link", "link": "DECIDED", "from_id": ids[agent], "to_id": did})
        s.do(laptop, {"action": "add_link", "link": "ABOUT", "from_id": did, "to_id": work})


# THE EXAMPLE'S TWO NOTES EDITS (docs/notes.md, docs/example.md). Each is written as `notesrecords.record_edit` writes one,
# through Jonathan's laptop's helper identity with the talk box's Agent: a NotesEdit item and the WROTE_NOTES link (no
# NOTES_FROM, as the example has no talk turn). Each is (time on the script's clock, edit id suffix, from, who, undecided,
# said). The lines are the made-up team's content (Clipboard), whole sections after each edit.
NOTES_AGENT_AT = "10:58:20"
NOTES_WHO_1 = "People who copy several things on an iPhone and paste them later, in another app."
NOTES_UNDECIDED_IMAGES = "Whether images are saved at all."
NOTES_EDITS = [
    ("10:58:30", "1", "a pasted chat, 6 lines",
     [NOTES_WHO_1], [NOTES_UNDECIDED_IMAGES],
     "Started Notes from Jonathan's paste: who it is for and one open question."),
    ("11:03:00", "2", "a pasted chat, 9 lines",
     [NOTES_WHO_1, "People who type fast and will not stop to open an app to find a copy."],
     ["How long a copy is kept without a pin: the helpers chose 8 hours; the team has not.",
      NOTES_UNDECIDED_IMAGES,
      "Whether one-time codes are kept out on purpose, or only by the helper's choice."],
     "Added who it is for from the team's chat, and two open questions about what is kept."),
]


def record_notes_edits(s: "Script", until: str, after: str) -> None:
    """The NOTES_EDITS (and, before the first, the talk box's Agent) whose time is after `after` and not after `until`,
    each through Jonathan's laptop, by Jonathan's words (`by`), as `notesrecords.record_edit` writes one."""
    agent = "agent-jonathan-talkbox"
    if after < NOTES_AGENT_AT <= until:
        s.at(NOTES_AGENT_AT)
        s.do("jonathan", {"action": "add_item", "kind": "Agent", "item_id": agent,
                          "fields": {"name": decided.TALKBOX_NAME, "tool": sorting.TALKBOX_TOOL}})
    for hms, n, source, who, undecided, said in NOTES_EDITS:
        if not after < hms <= until:
            continue
        s.at(hms)
        fields = notesrecords.fields_of({"by": "jonathan", "who": who, "undecided": undecided, "said": said,
                                         "from": source, "seq": int(n)})
        eid = f"{actions.id_prefix(notesrecords.KIND, 'jonathan')}{hooks.sha16('notes', n)}"
        s.do("jonathan", {"action": "add_item", "kind": notesrecords.KIND, "item_id": eid, "fields": fields})
        s.do("jonathan", {"action": "add_link", "link": notesrecords.WROTE, "from_id": agent, "to_id": eid})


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
# 11:04:00 matthew-codex-1 (whose first task serves Account sign-in) takes a new piece of work and changes
# account.py, after Jonathan signed version 2 at 11:02 and before it hears at 11:08: "built before it heard"
BEFORE_HEARD_AT = "11:04:00"
BEFORE_HEARD_WORK = ("work-matthew-signinbutton", "Sign-in button", "matthew-codex-1", "account-sign-in",
                     ["account.py"])
NEW_TASK_AT = "11:26:00"
NEW_TASK = ("work-emma-pinsearch", "Pin search", "emma-claude-2", "pins", ["search.py"])
# The event (docs/event.md): at 10:58:00 Jonathan signs the contest the example's team is entering, read from
# the two saved pages in demo/event/ (never retyped: each kept string is taken from its page and checked
# with eventtext.found), and at 11:28:00 (once the parts exist) the marks saying what answers each scoring line and which demo
# step shows each required item. His marks are written here, for the example.
EVENT_AT = "10:58:00"  # the event is signed first, before version 1
ANSWERS_AT = "11:28:00"
EVENT_DIR = REPO / "demo" / "event"
EVENT_ID, ANSWERS_ID = "event-jonathan-e1", "answers-jonathan-a1"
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
# How Jonathan tags the five scoring lines (docs/judgment.md): facts a helper can check with proof, taste
# the person decides, or facts a helper lists and the person judges.
LINE_KINDS = {"Relate and connected context": "mixed", "Functionality and completeness": "checkable",
              "Usefulness": "judgment", "Documentation and reproducibility": "checkable", "Creativity": "judgment"}
# Jonathan's marks. A scoring line is answered by a part: Functionality by two live parts, Documentation by
# Groundwork; Usefulness by Keyboard row and by Account sign-in, which version 2 cut at 11:02 (shown as not
# counting); Relate and connected context by History (copies, devices and pins kept as linked items); Creativity by
# Keyboard row (pasting earlier copies from above the keyboard). A required item is shown by a demo
# step: the demo item of each page by step 1 (it worked) and the setup-instructions item by step 4 (never
# run); the other items by nothing.
LINE_MARKS = [("keyboard-row", "Functionality and completeness"), ("pins", "Functionality and completeness"),
              ("account-sign-in", "Usefulness"), ("groundwork", "Documentation and reproducibility"),
              ("history", "Relate and connected context"), ("keyboard-row", "Usefulness"),
              ("keyboard-row", "Creativity")]
ITEM_MARKS = [("demostep-jonathan-s1", "rules", "A demo: "), ("demostep-jonathan-s1", "overview", "Demo video"),
              ("demostep-jonathan-s4", "rules", "Setup instructions")]
# The research notes (docs/example.md, "The research notes in the example"). Each is recorded as the
# `note` command records one (docs/research.md): a ResearchNote item, the NOTED link from its adder, one
# link for each stance, and REPLACES. They are written by the example's script, not by a real helper.
# A link target is a part key of team_example.CHOICES, "line:<scoring line's name>", or a note's key.
RESEARCH_DIR = REPO / "demo" / "research"
CHECKED = "2026-12-09"  # the day the real sources were checked
RAW = "https://example.org"
GALLERY = "https://relate.devpost.com/project-gallery"
# the research notes of the five slots: each now has a real source, checked on 9 Dec 2026, and its page in
# demo/research/ holds the team's own short summary of it, never a copy. (key, adder, time, title, summary,
# address, page file, date read, [(stance, target)], key of the note it replaces)
MADE_UP_NOTES = [
    ("thread", "matthew-codex-2", "11:01:10", "iPhone apps can't read the clipboard in the background",
     "Paste's own guide says iOS lets an app see the clipboard only while it is open, so it cannot save copies silently; "
     "on iPhone, Paste saves a copy when you open it, from the share sheet, or from its keyboard.",
     "https://pasteapp.io/blog/iphone-clipboard-history", "paste-iphone-clipboard-guide.txt", CHECKED,
     [("CONTRADICTS", "background-saver")], None),
    ("signin", "matthew-codex-1", "11:01:20", "The Mac already keeps a clipboard history",
     "macOS Tahoe's Spotlight can keep clipboard contents for up to eight hours; macOS 26.1 adds 30 minutes, 8 hours "
     "or 7 days, and a button to clear the history.",
     "https://www.macrumors.com/2025/11/04/more-spotlight-clipboard-settings-macos-26-1/", "macrumors-clipboard-history.txt",
     CHECKED, [("SUPPORTS", "history")], None),
    # Keyboard row does not exist before 11:02:00, so this first read points at the Creativity scoring line
    ("rival1", "emma-claude-2", "11:01:30", "iOS 27 beta: a paste button above the keyboard",
     "In the June iOS 27 beta, copying something adds a one-tap paste button to the bar above the keyboard, for links, "
     "text and images; the article mentions no history of earlier copies.",
     "https://www.iphoneincanada.ca/2026/06/09/this-ios-27-keyboard-feature-is-a-game-changer/", "ios27-beta-paste-button.txt",
     CHECKED, [("CONCERNS", "line:Creativity")], None),
    ("reviewer", "matthew-codex-2", "11:12:00", "Apple's keyboard guide: Full Access means keystrokes reach the developer",
     "Without Full Access a keyboard can't reach the network; with it, people are told their keystrokes are available to "
     "the keyboard's developer, so Apple asks developers to use it only when they must.",
     "https://developer.apple.com/documentation/uikit/configuring-open-access-for-a-custom-keyboard",
     "apple-keyboard-full-access.txt", CHECKED, [("CONTRADICTS", "keyboard-row")], None),
    ("rival2", "emma-claude-2", "11:15:00", "iOS 27 shipped the paste shortcut: still one copy, no history",
     "In the released iOS 27, after you copy text, a link or a photo, a paste shortcut with a preview of what's on the "
     "clipboard appears above the keyboard; there is no list of earlier copies.",
     "https://9to5mac.com/2026/09/22/ios-27-adds-convenient-new-iphone-feature-youll-use-all-the-time/",
     "ios27-paste-shortcut.txt", CHECKED, [("CONCERNS", "keyboard-row")], "rival1"),
]
# Version 2's signed statement cites this note (based_on); it must be recorded and swapped before 11:02:00.
CITED_NOTES = ["thread"]
LINE1, LINE2, LINE3, LINE4, LINE5 = (f"line:{name}" for name, _ in EVENT_LINES)
ALL_LINES = [LINE1, LINE2, LINE3, LINE4, LINE5]
# the real notes, about the contest itself (docs/example.md): (key, adder, time, title, summary, address,
# sha256 (the event's own page, else ""), date read, [(stance, target)]). Each summary says what its source
# file says; the sources are the contest's pages and the entry author's research files (read only).
REAL_NOTES = [
    ("gallery", "emma-claude-2", "11:09:00", "Gallery check, 4 Dec: 194 entries, 42 new since 2 Dec",
     "The contest's project gallery held 194 entries on 4 Dec (152 on 2 Dec), 42 of them new, and its home page showed "
     "1,342 participants. No new entry is about a hackathon team; the nearest in theme is Oculet, where agents report "
     "decisions to one Relate graph for a founder to review.",
     GALLERY, "", "2026-12-04", [("CONCERNS", LINE5)]),
    ("ideas", "emma-claude-2", "11:09:20", "The organizers' idea list: about 200 ideas in 17 groups",
     "The organizers' public list of example project ideas, about 200 in 17 groups from Learn & Teach to Meta: Graphs "
     "about Graphs. The Agent Infrastructure group has 15, among them Agent Handoff Object and Crew Org Chart.",
     "https://github.com/jexp/relate-ideas", "", "2026-11-16", [("CONCERNS", LINE5)]),
    ("untaken", "emma-claude-2", "11:09:40", "Which organizer ideas the gallery left untaken: 112 of 196 on 4 Dec",
     "Matching the gallery's 194 entries to the organizers' 196 ideas: 29 ideas have a close entry, 55 only a loose "
     "one and 112 none; 7 of the 17 groups have no close entry, and agent memory alone has 11. It is the writer's "
     "reading of the entries' own pages, not a rule.",
     GALLERY, "", "2026-12-04", [("CONCERNS", LINE5)]),
    ("judges", "matthew-codex-2", "11:10:00", "The eight judges all work at Neo4j: their public work",
     "The panel's eight judges all work at Neo4j. Their public work covers agent memory and context graphs, GraphRAG "
     "and developer advocacy; for one of the eight nothing was found. Compiled from public sources.",
     "https://neo4j.com/blog/news/meet-relate-by-neo4j-an-embedded-database-for-ai-agents/", "", "2026-11-16",
     [("CONCERNS", line) for line in ALL_LINES]),
    ("rules-setup", "jonathan", "11:10:20", "Rules: setup instructions, and where a judge enters an API key",
     "Section 4 asks for setup instructions that let a judge install and run the project. A project that uses an LLM "
     "or other paid service says which provider and model and where a judge enters a key, never commits real keys, "
     "and shows key-needing features working in its demo.",
     "https://relate.devpost.com/rules", "9d940c337f0a1eda5b18b553bfa25b08812347ebab6bb6d1dfee6a961dbbff13", "2026-11-27",
     [("CONCERNS", LINE1), ("CONCERNS", LINE4)]),
    ("readme-mode", "jonathan", "11:10:40", "README template: say which Relate mode you chose, and why",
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
    ("e-useful", "matthew-codex-2", "This entry: stand-in judges said the real user and problem were not shown",
     ABOUT + "Stand-in AI judges (12/3) took usefulness points off because the example team is invented and the problem was "
     "asserted, not shown; one quick skim read only the README's top and found no user named.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-creative", "matthew-codex-2", "This entry: stand-in judges called its graph part ordinary reachability",
     ABOUT + "Most stand-in judges (12/3) said the graph part is ordinary reachability; one added that the most original "
     "output, the \"built before it heard\" labels, is worked out without Relate.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-figures", "matthew-codex-2", "This entry: stand-in judges' figures on functionality and documentation, 12/3",
     ABOUT + "Six stand-in judgments gave functionality 17 to 20 of 25 and documentation 11 to 13 of 15. Points were lost for "
     "scripted helpers, controls that do nothing, no real model call, stale figures and missing README template headings.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-ran", "matthew-codex-2", "This entry: a stand-in judge installed and ran it from the README",
     ABOUT + "In the 12/3 round the full-run judge installed the entry and ran it from its README in clean clones: install "
     "took 3.8 s, ./try about 6 s, and the quick tests passed in 171 s. The setup instructions worked.",
     ENTRY_ROUND.format("REPORT"), SHA_REPORT, []),
    ("e-store", "matthew-codex-2", "This entry: after the file fixes judges no longer called the store or template missing",
     ABOUT + "After the committed store and README template headings were added, no judge named either as missing; they then "
     "looked at what the store shows and called the graph small and filled by scripted helpers.",
     ENTRY_ROUND.format("RERUN-1"), SHA_RERUN, []),
    ("e-moved", "matthew-codex-2", "This entry: judges moved their deductions; who-it-is-for was called unclear",
     ABOUT + "After the file fixes the totals barely moved: each judge found new reasons as old ones went. The effort check "
     "asked for one plain sentence naming the user and the pain; the rubric clerk called the sentence unclear.",
     ENTRY_ROUND.format("RERUN-1"), SHA_RERUN, []),
    ("e-records", "emma-claude-2", "This entry: its own records show the situation often and the damage rarely",
     ABOUT + "In the author's own month of work, a change of plan while helpers were working happened often, but helpers "
     "building on the old plan were rare: a partner session passed changes on soon after. One person, one unusual month.",
     "this entry's own notes: own-records count 2026-12-05 (not in this repo)", SHA_RECORDS, []),
    ("e-review1-user", "emma-claude-2", "This entry: a hostile review said its problem was not shown for a real user",
     ABOUT + "A hostile review of the entry's plan (11/27) said the problem was picked first and the evidence gathered after, "
     "and that the example team is invented, so usefulness has no real user; it asked for one real recorded session.",
     ENTRY_REVIEW.format("first hostile review"), SHA_REVIEW1, []),
    ("e-review1-script", "emma-claude-2", "This entry: a hostile review said the example is a script a judge only replays",
     ABOUT + "The same review said a printed replay of committed logs does not show the core use working, that every laptop "
     "knowing in a second held only on one Mac, and that a helper's pause can be walked round with a shell command.",
     ENTRY_REVIEW.format("first hostile review"), SHA_REVIEW1, []),
    ("e-review2-relate", "emma-claude-2", "This entry: a second hostile review said Relate sits beside the decisions",
     ABOUT + "It found the log of records decides and Relate only shows the answers, few of Relate's own features are used and a "
     "judge has nothing to click; it said the strongest entries make the check itself a query.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
    ("e-review2-shape", "emma-claude-2", "This entry: the same review said its idea has the gallery's most common shape",
     ABOUT + "It said \"what breaks if this changes\" is the gallery's most common idea, and named the one distinct part: "
     "which work was built before and after each helper heard a change, which only this entry's own records can answer.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
    ("e-review2-scope", "emma-claude-2", "This entry: the same review said there were too many pieces for the days left",
     ABOUT + "It counted fourteen build pieces in six days, none used by a person before the freeze, and said the video "
     "would claim things the build does not show (every laptop in a second, nobody types); it urged cutting to one sentence.",
     ENTRY_REVIEW.format("second hostile review"), SHA_REVIEW2, []),
]

# The scripted crew run (docs/example.md, "The crew run in the example"): written the way `crew.py` writes a run,
# its job Agents, its notes (FOUND_IN the run), a Check on each checkable line, a Card on each judgment or mixed
# line and a report, and by the same laptop's helper, as Jonathan's crew. The ids are fixed words, the texts written here.
CREW_AT = "11:17:00"
CREW_RUN = "researchrun-jonathan-5c1e0a42"
CREW_REPORT = "researchreport-jonathan-9d3b7f10"
CREW_KEYS = {job: f"crew-{job}" for job in crew.JOBS}
# (key, job, time, title, summary, address, page, read, [(stance, target)]); `crew:<job>` is the address of a note
# whose source is the job's own argument, as the runner's `--argument` makes it
CREW_NOTES = [
    ("c-problem", "problem", "11:17:30", "People who switch to iPhone miss clipboard history",
     "Someone who had just moved to iPhone listed 'no clipboard history' among the things that shocked them; Apple's "
     "own forum has threads begging for it.",
     "https://news.ycombinator.com/item?id=47004860", "problem-switchers-miss-history.txt", CHECKED,
     [("SUPPORTS", LINE3), ("SUPPORTS", "keyboard-row")]),
    ("c-field", "field", "11:17:40", "PastePal: a clipboard app for Mac, iPhone and iPad, with a keyboard",
     "A clipboard manager on the App Store for Mac, iPhone and iPad: free to download with an in-app purchase that covers "
     "every device, iCloud sync you turn on yourself, and a keyboard to reach saved copies inside other apps. Paste "
     "(note 1) is the other big paid one.",
     "https://apps.apple.com/app/id1503446680", "rival-pastepal.txt", CHECKED,
     [("CONCERNS", LINE3), ("CONCERNS", LINE5)]),
    ("c-passwords", "review-1", "11:17:50", "Reviewer: a copied password stays in the history",
     "A password or card number someone copies would sit in the history for hours and show up in the keyboard row; "
     "anything copied from a password manager, and any one-time code, should be skipped.",
     "crew:review-1", "reviewer-copied-passwords.txt", "2026-11-28",
     [("CONTRADICTS", LINE3), ("CONCERNS", "history")]),
    ("c-switching", "review-2", "11:18:00", "Reviewer: pasting means switching keyboards",
     "A custom keyboard replaces the one people type on, so every paste means switching to it and back; the row helps "
     "only if switching is one tap.",
     "crew:review-2", "reviewer-switching-keyboards.txt", "2026-11-28",
     [("CONCERNS", "keyboard-row")]),
    ("c-facts", "judge", "11:18:10", "Relate features Clipboard uses: a directory store, copy links, two saved queries",
     "Facts from the team's own project notes: a directory store on the laptop with copies and devices as items, links "
     "for where each copy came from and which are pinned, and saved queries for today's copies and copies from the "
     "laptop. Not used: search by meaning, the MCP server, the browser build.",
     "crew:judge", "clipboard-relate-use.txt", "2026-11-28",
     [("CONCERNS", LINE1)]),
]
# (line name, whole points given as text, what the helper found, its proof: the page, the line it starts at, the line it ends at)
CREW_CHECKS = [
    ("Functionality and completeness", "18",
     "Three keyboard tests pass: the row shows the latest three copies, a tap pastes the copy, a pinned copy stays first. "
     "The laptop link has no passing test, and demo step 3 is broken by version 2's cut of Account sign-in.",
     "clipboard-keyboard-test.txt", "$ python", "There is no test file"),
    ("Documentation and reproducibility", "11",
     "The README has all four of the contest's template headings (use case, how it uses Relate with the mode, setup and run, "
     "where the data lives). Its setup steps were never run on a fresh laptop: demo step 4 has no run.",
     "clipboard-readme.txt", "## Use case", "The store is the directory"),
]
# (line name, the card's one plain question: it holds no number)
CREW_CARDS = [
    ("Usefulness", "Would someone who copies all day switch keyboards to paste, and does skipping passwords matter?"),
    ("Creativity", "Is pasting earlier copies from above the keyboard a new idea, or what the paid clipboard apps already do?"),
    ("Relate and connected context", "Do the copy links change what the team can ask, or could a plain list answer the same?"),
]
# what the editor said; the runner's own `build_report` checks every id and counts what it drops
CREW_REPORT_TEXT = (
    "The crew checked the two lines it can check with proof. Functionality and completeness: the keyboard tests pass, the laptop "
    "link has no passing test and demo step 3 is broken by the cut. Documentation and reproducibility: the README has the "
    "template's headings, but its setup steps were never run. It listed the facts for Relate and connected context. "
    "Usefulness, Creativity and the Relate line wait for the team: each has one question, and no helper scored them.")
CREW_SUGGESTIONS = [
    {"sentence": "You paste earlier copies from the keyboard, and passwords and codes are never kept.",
     "reason": "A copied password would sit in the history and show up in the keyboard row.",
     "goes": [], "based_on": ["c-passwords", "c-problem"]},
    {"sentence": "You paste earlier copies from the keyboard, and it says plainly that nothing you type leaves your devices.",
     "reason": "People are told a Full Access keyboard's developer can see their keystrokes, so the keyboard has to earn that trust.",
     "goes": [], "based_on": ["reviewer"]},
]
CREW_MARKS = [{"thing": "laptop-link", "target": LINE3, "why": "Copies from the laptop showing up on the phone are what keep people using it."}]
# Jonathan answers the Usefulness card (his own made-up words); the Creativity card stays waiting
JUDGMENT_AT = "11:29:00"
JUDGMENT_ID = "judgment-jonathan-j1"
JUDGMENT_ANSWER = "yes"
JUDGMENT_WORDS = ("Yes. People who move to iPhone miss clipboard history, and the keyboard is where they paste. "
                  "Passwords and codes can simply be skipped.")
JUDGMENT_EVIDENCE = ["c-problem", "c-passwords", "c-field"]

# The research shelf in the example (docs/research-shelf.md, docs/example.md "The research shelf in the example"). The first
# report's facts come from the 11:17 to 11:18 crew notes; the words below are the design mock's (the report's prose, the
# Talk turns, the follow-up report). Everything marked stand-in is made up for the example and not from the mock's facts.
# A section's text holds `[^<key>]` marks, where the key is a note key of `notes`, worked out to the note's id when written.
SHELF_TURN_AT = "11:17:00"
SHELF_QUESTION = ("Can you send researchers out on Clipboard? I want to know if people actually want it, who already does it, "
                  "and what could go wrong.")  # the final mock's words
SHELF_TITLE = "Clipboard: what the research found"  # the final mock's words
SHELF_SHORT = ("People who move to iPhone miss clipboard history, so the idea is wanted. It isn't new: PastePal already sells a "
               "clipboard keyboard. A copied password in the row, and switching keyboards to paste, could sink it.")  # the final mock's words
SHELF_PASTEPAL = "PastePal already has a keyboard that reaches your saved copies."
SHELF_SWITCHING = "every paste means switching keyboards and back"
SHELF_PITCH = "no account, and what you copy on your laptop showing up on your phone"
SHELF_SECTIONS = [  # the final mock's words
    ("What we found",
     "The need is real: someone new to iPhone listed \"no clipboard history\" among the things that shocked them.[^c-problem] "
     f"{SHELF_PASTEPAL}[^c-field]\n\nTwo worries came up in review. A password you copy would sit in the history and show up "
     f"in the row.[^c-passwords] And {SHELF_SWITCHING}.[^c-switching]"),
    ("What it means for the product", f"To beat PastePal, Clipboard wins on {SHELF_PITCH}."),
]
# (who, time, the quote's passage or None, the person's words); emma's and jonathan's reactions to the first report
SHELF_EMMA_WORDS = "The keyboard row feels overhyped next to PastePal."  # the final mock's words
SHELF_JONATHAN_PITCH_WORDS = "Keeping this one for the pitch."  # stand-in words (picks page)
SHELF_FOLLOW_AT = "11:19:20"
SHELF_FOLLOW_WORDS = "Switching sounds like it could kill it. How much does it really cost people?"  # the final mock's words
SHELF2_TITLE = "Switching keyboards: what it really costs"  # the final mock's words
SHELF2_SHORT = ("Two taps a paste: the globe key to reach Clipboard, and again to get back. People who paste many times in a row "
                "stop noticing. People who paste once in a while find it a chore.")  # the final mock's words
SHELF2_ONE = "For one quick paste, the iPhone's own paste button wins."
SHELF2_SECTIONS = [  # the final mock's words
    ("What we found",
     "A custom keyboard stays chosen until you switch back, so pasting several copies in a row costs the two taps only once."
     "[^s-guide] Reviews of clipboard keyboards complain most about getting back to the normal keyboard afterwards.[^s-reviews]"),
    ("What it means for the product",
     "The Keyboard row is worth the switch for people who paste a lot at once, like filling in a form or moving notes between "
     f"apps. {SHELF2_ONE}"),
]
SHELF2_TEXT = ("The crew measured what switching keyboards costs: two taps a paste, and a chore only for people who paste once "
               "in a while.")  # stand-in words (picks page)
SHELF2_EMMA_WORDS = "Agreed. One paste is quicker with the normal paste button."  # the final mock's words
SHELF2_JONATHAN_WORDS = "Good. So we pitch it for pasting a lot at once."  # the final mock's words
# the compare exchange (the final mock's section 3): Jonathan picks the two reports on the shelf and asks; Talk answers from the
# reports' own lines. The pick, the "Read both reports; no new research needed" line and the offer to write it up are kept in
# Talk's own folder, not in the graph, so what the graph holds is the turn: his words, the answer, RESTS_ON each report.
SHELF_COMPARE_WORDS = "Research the difference between these two reports. What changed?"  # stand-in words (picks page)
SHELF_COMPARE_ANSWER = [  # stand-in words (picks page): the mock's two paragraphs, cut into the answer's sentences
    "The first report named switching keyboards as a risk that could sink Clipboard.",
    "The second measured it: two taps a paste, and a chore only for people who paste once in a while.",
    "So the risk shrinks to one group, and the pitch moves: the first said win on no account and laptop copies; the second "
    "adds pasting a lot at once.",
    "Nothing in the second contradicts the first.",
]
# the follow-up's two notes: (key, job, time, title, summary, page, stance target); made up pages, so no address
SHELF2_NOTES = [
    ("s-guide", "review-2", "11:19:30", "Apple's keyboard guide",
     "A custom keyboard stays the chosen keyboard until the person switches back, so pasting several copies in a row costs "
     "the two taps only once.", "keyboard-switching-guide.txt", "keyboard-row"),  # stand-in words (picks page)
    ("s-reviews", "field", "11:19:40", "App Store reviews, clipboard keyboards",
     "Most complaints are about getting back to the normal keyboard afterwards, not about the paste itself.",
     "clipboard-keyboard-reviews.txt", "keyboard-row"),  # stand-in words (picks page)
]
# the two older reports on the shelf, written on the example's own day (the example's clock is 28 Nov 2026, so they cannot
# carry the mock's Dec 2 and Dec 4): (copy, time of the turn, title, the question, short, what we found, note key)
SHELF_OLDER = [
    ("matthew", "11:15:20", "Gallery check", "Can you check what is new in the contest's project gallery?",
     "The gallery held 194 entries on 4 Dec, 42 of them new since 2 Dec. None is about a hackathon team.",
     "The contest's project gallery held 194 entries, 152 on 2 Dec. No new entry is about a hackathon team.", "gallery"),
    ("emma", "11:15:40", "The organizers' idea list", "What is on the organizers' list of project ideas?",
     "The organizers' public list has about 200 example ideas in 17 groups.",
     "The list runs from Learn & Teach to Meta: Graphs about Graphs; the Agent Infrastructure group has 15.", "ideas"),
]  # stand-in words (picks page)

# who runs which agent's work, and the id each laptop gives the ids it makes
OWNER_OF_AGENT = {"emma-claude-1": "emma", "emma-claude-2": "emma", "matthew-codex-1": "matthew",
                  "matthew-codex-2": "matthew", "jonathan-opencode": "jonathan", **{key: "jonathan" for key in CREW_KEYS.values()}}


def _fixed(label: str, salt: str = "") -> bytes:
    """The fixed bytes for `label`. A `salt` (the judge's path makes the story again with a fresh random one, so the story's
    people have keys nobody can know) is added to the words; with none, the bytes are the example's own."""
    return hashlib.sha256(f"relate example, made for the example only: {label}{salt}".encode()).digest()


def fixed_ed25519(label: str, salt: str = ""):
    private = Ed25519PrivateKey.from_private_bytes(_fixed(label, salt))
    return private, private.public_key()


class ExamplePasskey(passkeys.SoftwarePasskey):
    """A software passkey with a fixed key and credential id, and signatures that are the
    same every time (deterministic ECDSA), so the example can be made again byte for byte."""

    def __init__(self, label: str, salt: str = "") -> None:
        number = int.from_bytes(_fixed(label, salt), "big") % (2 ** 255) + 1
        self._private = ec.derive_private_key(number, ec.SECP256R1())
        self.credential_id = _fixed(label + " credential", salt)[:16]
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
    out = [_fixed(label) for label in ("owner", "jonathan carrier", *HELPERS.values())]
    out.append(_fixed("jonathan passkey"))  # the seed; the real private number is below
    out.append(ExamplePasskey("jonathan passkey")._private.private_numbers().private_value.to_bytes(32, "big"))
    return out


DRAWING_AT = "11:02:03"  # the assistant's finished drawing of version 2 is recorded three seconds after Jonathan signs it
DRAWING_BY = "Jonathan"
DRAWING_FRAME = "phone"
KIT_TREE = REPO / "src" / "gatekeeper" / "app" / "product-examples" / "clipboard.json"


def example_tree(version_parts: list[str]) -> dict:
    """The hand-made Clipboard phone drawing (the kit's gallery tree) for version 2: each tagged part id becomes the
    example's own id for that part (`_cid`). Groundwork is an underneath part (the project's setup, listed in the screen's
    "Underneath:" line) and has no block; every IN IT part of version 2 is on exactly one block."""
    tree = json.loads(KIT_TREE.read_text(encoding="utf-8"))

    def retag(block):
        if "part" in block:
            block["part"] = _cid(block["part"])
        for child in block.get("children", ()):
            retag(child)

    retag(tree)
    return productdrawing.validate_tree(tree, version_parts, DRAWING_FRAME)


def record_drawing(s: "Script", version: str, tree: dict) -> str:
    """Jonathan's laptop stores the tree and records the ProductDrawing through its helper, as `productdrawing.record_drawing`
    does for the assistant's finished drawing (that function asks a running `up`; the script's gatekeepers are in-process, so
    it writes the same item and link with the same fields), with a fixed id so two runs give the same records."""
    digest = productdrawing.store_tree(s.roots["jonathan"], tree)
    did = actions.id_prefix(productdrawing.DRAWING, "jonathan") + hooks.sha16("product drawing", version)
    s.do("jonathan", {"action": "add_item", "kind": productdrawing.DRAWING, "item_id": did,
                      "fields": {"by": DRAWING_BY, "source": "drawn", "frame": DRAWING_FRAME, "hash": digest, "ext": "json",
                                 "regions": productdrawing._regions_text("drawn", productdrawing.tagged_parts(tree))}})
    s.do("jonathan", {"action": "add_link", "link": "DRAWS", "from_id": did, "to_id": version})
    return did


class Script:
    def __init__(self, work: Path, owner=None, salt: str = ""):
        """`owner` (an Ed25519 private key) and `salt` are for the judge's path (src/gatekeeper/judgepath.py): the story is
        made again under the judge's own owner key, with throwaway keys for its people. Left out, everything is the example's own."""
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        self.clock = f"{DAY}T11:00:00Z"
        self.kinds = load_kinds(TEAM_KINDS)
        self.owner, owner_pub = (owner, owner.public_key()) if owner is not None else fixed_ed25519("owner")
        keys.save_public_key(owner_pub, work / "owner.pub")
        self.passkey = ExamplePasskey("jonathan passkey", salt)
        self.carrier, carrier_pub = fixed_ed25519("jonathan carrier", salt)
        self.helper_keys = {c: fixed_ed25519(HELPERS[c], salt) for c in COPIES}
        self.shared = work / "shared"
        self.shared.mkdir()
        self.roots = {c: init_copy(work / c, c, work / "owner.pub", TEAM_KINDS) for c in COPIES}
        texts = [slips.person_slip_text(
            "jonathan", keys.public_key_b64(carrier_pub), "jonathan",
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
        store_helper_key(Copy.open(self.roots["jonathan"]), "jonathan", self.carrier)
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
        out = self.gk["jonathan"].submit_change(
            "jonathan", statement, self.passkey.assertion(statement.encode("utf-8"), ORIGIN),
            passkeys.b64u_encode(self.passkey.credential_id))
        assert out.outcome == "accepted", out
        return out

    def sign_demo(self, statement: str):
        """Jonathan signs a demo statement (demo steps or a run) with his passkey, as `sign` does a change."""
        out = self.gk["jonathan"].submit_person_statement(
            "jonathan", statement, self.passkey.assertion(statement.encode("utf-8"), ORIGIN),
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
    """The event and the answers list as Jonathan signs them, built from the two saved pages."""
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
        lines.append((f"line-jonathan-l{n}", "rules", str(points), name, words[0]))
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
        items.append((f"item-jonathan-i{n}", key, words))
    sources = [(k, read, sha, address) for k, _name, read, address, sha in EVENT_SOURCES]
    line_id = {name: lid for lid, _k, _p, name, _w in lines}
    ev = event.build_event("jonathan", "jonathan", EVENT_ID, EVENT_NAME, sources, lines, items,
                           deadline=EVENT_DEADLINE, deadline_words=EVENT_DEADLINE_WORDS,
                           line_kinds={line_id[name]: kind for name, kind in LINE_KINDS.items()})
    marks = [(_cid(c), line_id[name]) for c, name in LINE_MARKS]
    for step, key, begins in ITEM_MARKS:
        hit = [iid for iid, k, words in items if k == key and words.startswith(begins)]
        assert len(hit) == 1, (key, begins)
        marks.append((step, hit[0]))
    return ev, event.build_answers("jonathan", "jonathan", ANSWERS_ID, "idea-jonathan-clipboardapp", EVENT_ID, marks)


def _cid(choice: str, copy: str = "jonathan") -> str:
    return f"choice-{copy}-{choice.replace('-', '')}"


def _line_id(name: str) -> str:
    """The id of the event's scoring line with this name (`line-jonathan-l<n>`, in the rules page's order)."""
    return f"line-jonathan-l{[n for n, _ in EVENT_LINES].index(name) + 1}"


def _target_id(s: "Script", target: str, notes: dict) -> str:
    if target.startswith("line:"):
        return _line_id(target[5:])
    return notes[target] if target in notes else _cid(target)


def record_note(s: "Script", ids: dict, notes: dict, key: str, adder: str, hms: str, title: str, summary: str,
                address: str, sha: str, read: str, links, replaces=None, run: str = "") -> str:
    """Record one research note the way `research.note` does: the ResearchNote item, the NOTED link from its
    adder (an Agent, or Jonathan as a Person), one link for each stance, and REPLACES. The adder's laptop's
    helper writes each step. The title and summary are held to the command's limits."""
    assert saidback.clean(title) == title and 1 <= len(title) <= research.TITLE_MAX, title
    assert saidback.clean(summary) == summary and 1 <= len(summary) <= research.SUMMARY_MAX, (title, len(summary))
    assert address or sha, title
    copy = OWNER_OF_AGENT.get(adder, adder)
    record_ai_decisions(s, ids, hms, only=copy)  # this laptop's logged decisions that fall before this note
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
    record_ai_decisions(s, ids, hms, inclusive=True, only=copy)  # a logged decision at this very minute follows the note
    notes[key] = note_id
    return note_id


def _person_id(s: "Script") -> str:
    return actions.named_item_id("Person", {s.kinds.named_by["Person"]: "jonathan"}, s.kinds)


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


def _eid(kind: str, copy: str, label: str) -> str:
    """A fixed id for a shelf record of one laptop: `<kind>-<copy>-<16 hex>`, as the helper makes them."""
    return f"{actions.id_prefix(kind, copy)}{hooks.sha16('example-shelf', copy, label)}"


def _turn(s: "Script", copy: str, label: str, words: str, about: str = "", line: str = "") -> str:
    """A Talk turn `copy`'s person asked at the clock (a helper's record, as `talkrecords.record_turn` writes it): `words`, who
    asked, and RESTS_ON the report `about` when one is named. Returns the turn's id."""
    turn_id = _eid("TalkTurn", copy, label)
    rests = [{"kind": "ResearchReport", "item": about, "line": line}] if about else []
    fields = talkrecords.fields_of({"at": s.clock, "by": copy, "asked": words, "answered": False, "rests_on": rests,
                                    "sentences": []})
    s.do(copy, {"action": "add_item", "kind": "TalkTurn", "item_id": turn_id,
                "fields": {k: v for k, v in fields.items() if k != "at"}})
    if copy == "jonathan":  # the example holds one Person item (Jonathan's); the others' turns carry their name in `by`
        s.do(copy, {"action": "add_link", "link": "ASKED", "from_id": _person_id(s), "to_id": turn_id})
    if about:
        s.do(copy, {"action": "add_link", "link": "RESTS_ON", "from_id": turn_id, "to_id": about})
    return turn_id


def _prose(s: "Script", copy: str, notes: dict, report: str, title: str, short: str, sections) -> dict:
    """What `research.write_report_prose` records, written with the same checks: the ReportWriting, one ReportSection each (a
    `[^key]` mark worked out to the note's id) and a CITES for each marked note. Returns {section heading: (id, text)}."""
    title = research._plain(title, "title", research.HEADING_MAX)
    short = research._plain(short, "short version", research.SHORT_MAX, paragraphs=True)
    writing = _eid("ReportWriting", copy, report)
    s.do(copy, {"action": "add_item", "kind": "ReportWriting", "item_id": writing, "fields": {"title": title, "short": short}})
    s.do(copy, {"action": "add_link", "link": "WRITES_UP", "from_id": writing, "to_id": report})
    out = {}
    for order, (heading, raw) in enumerate(sections, 1):
        text = raw
        for key in research.note_marks(raw):
            text = text.replace(f"[^{key}]", f"[^{notes[key]}]")
        text = research._plain(text, f"text of section {order}", research.SECTION_MAX, paragraphs=True)
        section = _eid("ReportSection", copy, f"{report}-{order}")
        s.do(copy, {"action": "add_item", "kind": "ReportSection", "item_id": section,
                    "fields": {"order": str(order), "heading": heading, "text": text}})
        s.do(copy, {"action": "add_link", "link": "PART_OF", "from_id": section, "to_id": writing})
        for note_id in research.note_marks(text):
            s.do(copy, {"action": "add_link", "link": "CITES", "from_id": section, "to_id": note_id})
        out[heading] = (section, text)
    return out


def _quote(s: "Script", copy: str, label: str, section: tuple, passage: str, words: str, turn: str) -> str:
    """A Quote of `passage` (found in the section's text, as `research.record_quote` checks) by `copy`'s person, in `turn`."""
    section_id, text = section
    start = text.index(passage)
    quote = _eid("Quote", copy, label)
    s.do(copy, {"action": "add_item", "kind": "Quote", "item_id": quote,
                "fields": {"by": copy, "text": passage, "start": str(start), "end": str(start + len(passage)), "words": words}})
    s.do(copy, {"action": "add_link", "link": "QUOTES", "from_id": quote, "to_id": section_id})
    s.do(copy, {"action": "add_link", "link": "QUOTED_IN", "from_id": quote, "to_id": turn})
    return quote


def _reading(s: "Script", copy: str, report: str, seconds: int = 60) -> None:
    """`copy`'s person has the report open for the next minute (`research.record_reading`)."""
    hh, mm, ss = (int(x) for x in s.clock[11:19].split(":"))
    total = hh * 3600 + mm * 60 + ss + seconds
    until = f"{s.clock[:11]}{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}Z"
    reading = _eid("Reading", copy, f"{report}-{s.clock}")
    s.do(copy, {"action": "add_item", "kind": "Reading", "item_id": reading, "fields": {"by": copy, "until": until}})
    s.do(copy, {"action": "add_link", "link": "READS", "from_id": reading, "to_id": report})


def _report_item(s: "Script", copy: str, report: str, text: str, ctx: dict) -> None:
    """The ResearchReport item of a pass with no suggestions and no marks (the runner's own `build_report` writes its fields)."""
    built = crew.build_report({"text": text, "suggestions": [], "marks": []}, ctx, {}, [], crew.CHECKLISTS_DONE)
    assert built["dropped"] == 0, built
    s.do(copy, {"action": "add_item", "kind": "ResearchReport", "item_id": report,
                "fields": {"stopped_by": crew.CHECKLISTS_DONE, "text": built["text"], "suggestions": built["suggestions"],
                           "marks": built["marks"]}})


def record_older_reports(s: "Script", ids: dict, notes: dict) -> None:
    """11:15:20 on: the two older reports on the shelf, each asked in a Talk turn by Matthew or Emma and citing one of the
    contest notes above. (The mock dates them Dec 4 and Dec 2; the example's day is 28 Nov, so they sit on its own day.)"""
    for copy, hms, title, question, short, found, key in SHELF_OLDER:
        record_ai_decisions(s, ids, hms, only=copy)
        s.at(hms)
        report = _eid("ResearchReport", copy, title)
        turn = _turn(s, copy, title, question)
        s.tick(int(hms[-2:]) + 5)
        _report_item(s, copy, report, short, {"top_parts": []})
        s.do(copy, {"action": "add_link", "link": "ASKED_IN", "from_id": report, "to_id": turn})
        _prose(s, copy, notes, report, title, short, [("What we found", f"{found}[^{key}]")])


def record_shelf_reactions(s: "Script", sections: dict) -> None:
    """11:19:00 on: Jonathan and Emma have the first report open (a Reading each); Emma quotes the PastePal line with her
    reaction, in a Talk turn on her laptop; Jonathan quotes the pitch line, in a turn of his."""
    section_found, section_means = sections["What we found"], sections["What it means for the product"]
    s.at("11:19:00")
    _reading(s, "jonathan", CREW_REPORT)
    s.at("11:19:05")
    _reading(s, "emma", CREW_REPORT)
    s.at("11:19:10")
    turn = _turn(s, "emma", "overhyped", SHELF_EMMA_WORDS, CREW_REPORT, SHELF_TITLE)
    _quote(s, "emma", "pastepal", section_found, SHELF_PASTEPAL, SHELF_EMMA_WORDS, turn)
    s.at("11:19:15")
    turn = _turn(s, "jonathan", "pitch", SHELF_JONATHAN_PITCH_WORDS, CREW_REPORT, SHELF_TITLE)
    _quote(s, "jonathan", "pitch", section_means, SHELF_PITCH, "", turn)


def record_followup(s: "Script", ids: dict, notes: dict, idea: str, version: str, first: dict) -> None:
    """11:19:20 on: Jonathan quotes the switching line and asks what it costs; a second crew run of two jobs writes the
    follow-up report (FOLLOWS_UP the first, ASKED_IN his turn); Emma quotes its last line, and Jonathan answers."""
    person = _person_id(s)
    section_found = first["What we found"]
    s.at(SHELF_FOLLOW_AT)
    turn = _turn(s, "jonathan", "switching", SHELF_FOLLOW_WORDS, CREW_REPORT, SHELF_TITLE)
    _quote(s, "jonathan", "switching", section_found, SHELF_SWITCHING, SHELF_FOLLOW_WORDS, turn)
    ctx = _crew_ctx(s)
    jobs = ("review-2", "field")
    rules = crew.rules_of({"minutes": crew.DEFAULT_MINUTES, "cap_usd": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
                           "model": crew.DEFAULT_MODEL})
    rules_json = json.dumps({**rules, "stop_rules": crew.rules_words(rules)}, ensure_ascii=False, separators=(",", ":"))
    jobs_json, lost = crew.fit_json([{"job": j, "checklist": [c["item"] for c in crew.checklist_of(j, ctx)]} for j in jobs])
    assert not lost and len(rules_json) <= 2000
    s.at("11:19:25")
    run = "researchrun-jonathan-7e2c41b9"
    s.do("jonathan", {"action": "add_item", "kind": "ResearchRun", "item_id": run, "fields": {"rules": rules_json, "jobs": jobs_json}})
    for target in (idea, version):
        s.do("jonathan", {"action": "add_link", "link": "RUN_OF", "from_id": run, "to_id": target})
    s.do("jonathan", {"action": "add_link", "link": "STARTED_BY", "from_id": run, "to_id": person})
    s.do("jonathan", {"action": "add_link", "link": "ASKED_IN", "from_id": run, "to_id": turn})
    for key, job, hms, title, summary, page, target in SHELF2_NOTES:
        text, sha = _page(page)
        record_note(s, ids, notes, key, CREW_KEYS[job], hms, title, summary, "", sha, DAY, [("CONCERNS", target)], run=run)
    s.at("11:19:45")
    report = "researchreport-jonathan-b4a81c37"
    _report_item(s, "jonathan", report, SHELF2_TEXT, {**ctx, "top_parts": []})
    s.do("jonathan", {"action": "add_link", "link": "REPORTS_ON", "from_id": report, "to_id": run})
    s.do("jonathan", {"action": "add_link", "link": "FOLLOWS_UP", "from_id": report, "to_id": CREW_REPORT})
    s.do("jonathan", {"action": "add_link", "link": "ASKED_IN", "from_id": report, "to_id": turn})
    s.at("11:19:50")
    sections = _prose(s, "jonathan", notes, report, SHELF2_TITLE, SHELF2_SHORT, SHELF2_SECTIONS)
    s.swap()
    s.at("11:19:53")
    turn = _turn(s, "emma", "one-paste", SHELF2_EMMA_WORDS, report, SHELF2_TITLE)
    _quote(s, "emma", "one-paste", sections["What it means for the product"], SHELF2_ONE, SHELF2_EMMA_WORDS, turn)
    s.at("11:19:56")
    _turn(s, "jonathan", "pitch-lot", SHELF2_JONATHAN_WORDS, report, SHELF2_TITLE)
    s.at("11:19:58")
    record_compare(s, report)


def record_compare(s: "Script", follow_up: str) -> None:
    """11:19:58: Jonathan picks the first report and the follow-up on the shelf and asks Talk what changed. As the Talk side
    writes a compare answer (`talkrecords.record_turn`): one answered turn by Jonathan, RESTS_ON each report, its sentences
    each resting on both. No new research, so no run and no report."""
    pair = [(CREW_REPORT, SHELF_TITLE), (follow_up, SHELF2_TITLE)]
    turn_id = _eid("TalkTurn", "jonathan", "compare")
    fields = talkrecords.fields_of({"at": s.clock, "by": "jonathan", "asked": SHELF_COMPARE_WORDS, "answered": True,
                                    "rests_on": [{"kind": "ResearchReport", "item": i, "line": t} for i, t in pair],
                                    "sentences": [{"text": t, "rests": [0, 1]} for t in SHELF_COMPARE_ANSWER]})
    s.do("jonathan", {"action": "add_item", "kind": "TalkTurn", "item_id": turn_id,
                      "fields": {k: v for k, v in fields.items() if k != "at"}})
    s.do("jonathan", {"action": "add_link", "link": "ASKED", "from_id": _person_id(s), "to_id": turn_id})
    for item, _ in pair:
        s.do("jonathan", {"action": "add_link", "link": "RESTS_ON", "from_id": turn_id, "to_id": item})


def _crew_ctx(s: "Script") -> dict:
    """What the runner's checklists and report are built from: the event's lines and the plan's top parts."""
    lines_of = {name: _line_id(name) for name, _ in EVENT_LINES}
    parts = [{"id": _cid(c), "title": dict(ex.CHOICES)[c]} for c in ("keyboard-row", "history", "pins", "laptop-link", "groundwork")]
    return {"event": {"lines": [{"id": lines_of[name], "name": name} for name, _ in EVENT_LINES]}, "parts": parts}


def record_crew_run(s: "Script", ids: dict, notes: dict, idea: str, version: str) -> dict:
    """11:17:00 on: one crew run on Jonathan's laptop, written the way `crew.py` writes it: the run (`write_run`), each job's
    Agent (`register_agents`), the jobs' notes FOUND_IN the run, a Check on each checkable line, a Card on each judgment
    or mixed line (the questions) and the report, which the runner's own `build_report` checks. Also the Talk turn that asked
    for it and the report's prose (the research shelf). Returns the card ids and the prose's sections (heading: id, text)."""
    person = _person_id(s)
    lines_of = {name: _line_id(name) for name, _ in EVENT_LINES}
    ctx = _crew_ctx(s)
    parts = ctx["parts"]
    rules = crew.rules_of({"minutes": crew.DEFAULT_MINUTES, "cap_usd": crew.DEFAULT_CAP_USD, "rounds": crew.DEFAULT_ROUNDS,
                           "model": crew.DEFAULT_MODEL})
    rules_json = json.dumps({**rules, "stop_rules": crew.rules_words(rules)}, ensure_ascii=False, separators=(",", ":"))
    jobs_json, lost = crew.fit_json([{"job": j, "checklist": [c["item"] for c in crew.checklist_of(j, ctx)]} for j in crew.JOBS])
    assert not lost and len(rules_json) <= 2000
    s.at(SHELF_TURN_AT)
    turn = _turn(s, "jonathan", "research", SHELF_QUESTION)
    s.at(CREW_AT)
    s.do("jonathan", {"action": "add_item", "kind": "ResearchRun", "item_id": CREW_RUN, "fields": {"rules": rules_json, "jobs": jobs_json}})
    s.do("jonathan", {"action": "add_link", "link": "ASKED_IN", "from_id": CREW_RUN, "to_id": turn})
    for target in (idea, version):
        s.do("jonathan", {"action": "add_link", "link": "RUN_OF", "from_id": CREW_RUN, "to_id": target})
    s.do("jonathan", {"action": "add_link", "link": "STARTED_BY", "from_id": CREW_RUN, "to_id": person})
    s.tick(5)
    for job in crew.JOBS:  # `register_agents`: the id the job's hooks work out from its session
        agent = hooks.agent_item_id("jonathan", f"example-crew-session-{job}")
        ids[CREW_KEYS[job]] = agent
        s.do("jonathan", {"action": "add_item", "kind": "Agent", "item_id": agent,
                      "fields": {"name": f"crew {job}", "tool": research.CREW_TOOL}})
        s.do("jonathan", {"action": "add_link", "link": "WORKS_FOR", "from_id": agent, "to_id": person})
    for key, job, hms, title, summary, address, page, read, links in CREW_NOTES:
        text, sha = _page(page)
        record_note(s, ids, notes, key, CREW_KEYS[job], hms, title, summary, address, sha, read, links, run=CREW_RUN)
    s.at("11:18:20")
    for name, given, found, page, first, last in CREW_CHECKS:
        text, sha = _page(page)
        proof = _proof(page, first, last, sha, text)
        assert len(found) <= crew.SENTENCE_MAX and len(proof) <= 500 and 0 <= int(given) <= dict(EVENT_LINES)[name], name
        check = f"{actions.id_prefix('Check', 'jonathan')}{hooks.sha16(CREW_RUN, lines_of[name])}"
        s.do("jonathan", {"action": "add_item", "kind": "Check", "item_id": check, "fields": {"found": found, "proof": proof, "given": given}})
        s.do("jonathan", {"action": "add_link", "link": "CHECKS", "from_id": check, "to_id": lines_of[name]})
        s.do("jonathan", {"action": "add_link", "link": "CHECKED_IN", "from_id": check, "to_id": CREW_RUN})
    s.at("11:18:30")
    cards = {}
    for name, question in CREW_CARDS:
        assert saidback.clean(question) == question and len(question) <= 300 and not any(ch.isdigit() for ch in question)
        card = f"{actions.id_prefix('Card', 'jonathan')}{hooks.sha16(CREW_RUN, lines_of[name])}"
        s.do("jonathan", {"action": "add_item", "kind": "Card", "item_id": card, "fields": {"question": question}})
        s.do("jonathan", {"action": "add_link", "link": "ASKS_ABOUT", "from_id": card, "to_id": lines_of[name]})
        s.do("jonathan", {"action": "add_link", "link": "CARD_IN", "from_id": card, "to_id": CREW_RUN})
        cards[name] = card
    s.at("11:18:50")
    ctx.update({"top_parts": [p["id"] for p in parts], "steps": []})
    editor = {"text": CREW_REPORT_TEXT,
              "suggestions": [{**sg, "based_on": [notes[k] for k in sg["based_on"]]} for sg in CREW_SUGGESTIONS],
              "marks": [{**m, "thing": _cid(m["thing"]), "target": _target_id(s, m["target"], notes)} for m in CREW_MARKS]}
    report = crew.build_report(editor, ctx, {n: {} for n in notes.values()}, [], crew.CHECKLISTS_DONE)
    assert report["dropped"] == 0, report
    s.do("jonathan", {"action": "add_item", "kind": "ResearchReport", "item_id": CREW_REPORT,
                  "fields": {"stopped_by": crew.CHECKLISTS_DONE, "text": report["text"], "suggestions": report["suggestions"],
                             "marks": report["marks"]}})
    s.do("jonathan", {"action": "add_link", "link": "REPORTS_ON", "from_id": CREW_REPORT, "to_id": CREW_RUN})
    s.do("jonathan", {"action": "add_link", "link": "ASKED_IN", "from_id": CREW_REPORT, "to_id": turn})
    s.at("11:18:55")
    return cards, _prose(s, "jonathan", notes, CREW_REPORT, SHELF_TITLE, SHELF_SHORT, SHELF_SECTIONS)


def build(work: Path, target: Path, owner=None, salt: str = "", note: str = NOTE) -> Path:
    """Play the weekend on three copies in `work`, then save the three copies as `target`. `owner`, `salt` and `note` are for
    the judge's path (see `Script`); the saved example is made with none of them."""
    s = Script(work, owner, salt) if owner is not None or salt else Script(work)   # the plain call stays as the story maker wraps it
    titles = dict(ex.CHOICES)
    v1, v2, idea = "version-jonathan-1", "version-jonathan-2", "idea-jonathan-clipboardapp"
    try:
        with mock.patch.object(gk_module, "_now", lambda: s.clock):
            # 10:58:00 Jonathan signs the event first, read from the two saved pages (his marks come at 11:28,
            # once the parts exist)
            ev, answers = event_statements()
            s.at(EVENT_AT)
            s.sign_demo(ev)
            record_notes_edits(s, "10:59:00", "00:00:00")  # 10:58:20 the talk box's Agent, 10:58:30 the first Notes edit
            s.swap()
            ids = {}  # agent id -> item id; file path -> item id
            notes = {}  # note key -> the ResearchNote's id
            # 11:00:00 Jonathan signs version 1 with his passkey
            s.at("11:00:00")
            adds = [(_cid(c), v1, titles[c]) for c, p in ex.PART_OF if p == ex.VERSION_1]
            adds += [(_cid(c), _cid(p), titles[c]) for c, p in ex.PART_OF if p in titles]
            s.sign(changes.build_statement("jonathan", "jonathan", v1, idea, V1_SENTENCE, V1_REASON, "", (), (),
                                           adds, IDEA_TITLE, V1_PRODUCT,
                                           [(_cid(c), t) for c, t in V1_PART_NOTES.items()]))
            s.swap()
            for copy, start in (("matthew", 5), ("emma", 6), ("jonathan", 7)):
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
                    if agent in ex.LISTED:  # Jonathan signs one listing: the Agent, its task, its part and who listed it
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
                if copy == "jonathan":
                    run({"action": "add_link", "link": "NEEDS", "from_id": _cid("laptop-link"),
                         "to_id": _cid("account-sign-in")})
                for aid, *_ in mine:
                    if aid in ex.LISTED:  # listed, so it has no hooks and never hears a version
                        continue
                    heard = run({"action": "add_item", "kind": "Heard", "fields": {},
                                 "item_id": f"heard-{copy}-{aid.split('-', 1)[1].replace('-', '')}v1"})
                    run({"action": "add_link", "link": "OF", "from_id": heard, "to_id": v1})
                    run({"action": "add_link", "link": "HEARD", "from_id": ids[aid], "to_id": heard})
            s.swap()
            # 11:01:10 to 11:01:30 three helpers save the made-up notes that version 2 needs: the thread (which
            # version 2 cites), the Mac clipboard history note (which supports a part version 2 keeps) and the first read
            # of the iOS 27 beta article (it points at the Creativity line, as Keyboard row does not exist yet)
            for key, adder, hms, title, summary, address, page, read, links, replaces in MADE_UP_NOTES:
                if hms < "11:02:00":
                    text, sha = _page(page)
                    record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links, replaces)
            s.swap()
            # 11:02:00 Jonathan signs version 2: the choices the helpers' work serves are the same
            s.at("11:02:00")
            stays = [_cid(c) for c in ("history", "pins", "laptop-link", "groundwork")]
            goes = [_cid(c) for c in ("background-saver", "account-sign-in")]
            s.sign(changes.build_statement("jonathan", "jonathan", v2, idea, ex.VERSION_2_SENTENCE, V2_REASON, v1,
                                           stays, goes, [(_cid("keyboard-row"), v2, titles["keyboard-row"])], None, V2_PRODUCT,
                                           [(_cid(c), t) for c, t in V2_PART_NOTES.items()],
                                           [(_cid(c), why, words) for c, why, words in V2_DROP_REASONS],
                                           (), [notes[k] for k in CITED_NOTES]))
            s.swap()
            # 11:02:03 the assistant's finished drawing of version 2 (the hand-made Clipboard phone drawing) is stored and
            # recorded on Jonathan's laptop, by Jonathan, and the tree file reaches the other two laptops through sync
            s.at(DRAWING_AT)
            record_drawing(s, v2, example_tree([_cid(c) for c in ("history", "pins", "laptop-link", "keyboard-row")]))
            s.swap()
            # seven seconds later the helpers that hear version 2 do so (Matthew's first one is away until 11:08:00)
            s.at("11:02:07")
            for copy in COPIES:
                for aid, *_ in ex.AGENTS:
                    if OWNER_OF_AGENT[aid] == copy and aid not in ("matthew-codex-1", "jonathan-opencode"):  # the listed OpenCode helper has no hooks
                        heard = s.do(copy, {"action": "add_item", "kind": "Heard", "fields": {},
                                            "item_id": f"heard-{copy}-{aid.split('-', 1)[1].replace('-', '')}v2"})
                        s.do(copy, {"action": "add_link", "link": "OF", "from_id": heard, "to_id": v2})
                        s.do(copy, {"action": "add_link", "link": "HEARD", "from_id": ids[aid], "to_id": heard})
            # 11:02:19 and 11:02:24 the two Claude Code helpers on Emma's laptop each say back, in their
            # own words, what version 2 means for their task (item id as `say-back` makes it)
            for aid, hms, line in SAID_BACK:
                s.at(hms)
                said = actions.id_prefix("SaidBack", "emma") + hooks.sha16(ids[aid], v2)
                s.do("emma", {"action": "add_item", "kind": "SaidBack", "item_id": said, "fields": {"line": line}})
                s.do("emma", {"action": "add_link", "link": "SAID", "from_id": ids[aid], "to_id": said})
                s.do("emma", {"action": "add_link", "link": "OF", "from_id": said, "to_id": v2})
            record_notes_edits(s, "11:03:30", "10:59:00")  # 11:03:00 the second Notes edit, on Jonathan's laptop
            s.swap()
            # 11:04:00 Matthew's first helper, whose task serves Account sign-in and has not heard version 2 yet, changes
            # one Account sign-in file: a new piece of work written after Jonathan signed and before it hears
            s.at(BEFORE_HEARD_AT)
            wid, title, agent, choice, paths = BEFORE_HEARD_WORK
            work_id = s.do("matthew", {"action": "add_item", "kind": "Work", "item_id": wid, "fields": {"title": title}})
            s.do("matthew", {"action": "add_link", "link": "SERVES", "from_id": work_id, "to_id": _cid(choice)})
            s.do("matthew", {"action": "add_link", "link": "TOOK", "from_id": ids[agent], "to_id": work_id})
            for path in paths:
                file_id = s.do("matthew", {"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
                s.do("matthew", {"action": "add_link", "link": "CHANGED", "from_id": work_id, "to_id": file_id})
            record_ai_decisions(s, ids, "11:05:00", inclusive=True)  # Matthew's second helper logs its first choice
            s.swap()
            # 11:08:00 Matthew's first helper comes back and hears version 2, six minutes after it was
            # signed; its one piece of work in between is the 11:04:00 one above (the time is made for the example)
            s.at("11:08:00")
            heard = s.do("matthew", {"action": "add_item", "kind": "Heard", "fields": {},
                                  "item_id": "heard-matthew-codex1v2"})
            s.do("matthew", {"action": "add_link", "link": "OF", "from_id": heard, "to_id": v2})
            s.do("matthew", {"action": "add_link", "link": "HEARD", "from_id": ids["matthew-codex-1"], "to_id": heard})
            s.swap()
            # 11:09:00 to 11:15:00 the helpers and Jonathan save the research notes: the real ones about the contest
            # itself, then the reviewer's argument and the second reading of the rival entry (which replaces the first)
            for key, adder, hms, title, summary, address, sha, read, links in REAL_NOTES:
                record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links)
            for key, adder, hms, title, summary, address, page, read, links, replaces in MADE_UP_NOTES:
                if hms > "11:02:00":
                    text, sha = _page(page)
                    record_note(s, ids, notes, key, adder, hms, title, summary, address, sha, read, links, replaces)
            s.swap()
            # 11:15:20 and 11:15:40 the two older reports on the shelf, asked in Talk by Matthew and Emma
            record_older_reports(s, ids, notes)
            s.swap()
            # 11:16:00 on, the notes about this repository's own entry (real research, labelled as such)
            record_entry_notes(s, ids, notes)
            s.swap()
            # 11:17:00 on, one scripted crew run on Jonathan's laptop, with its notes, checks, cards and report
            cards, first = record_crew_run(s, ids, notes, idea, v2)
            s.swap()
            # 11:19:00 on, the first report is read, Emma and Jonathan quote lines of it in Talk, and Jonathan's question about
            # switching keyboards starts a second crew run, whose follow-up report is quoted in turn (the research shelf; the
            # mock's 11:52 is a stand-in time: every record stays before 11:29:00 so the later steps still follow)
            record_shelf_reactions(s, first)
            s.swap()
            record_followup(s, ids, notes, idea, v2, first)
            s.swap()
            # 11:20:00 Jonathan signs the demo steps, with a deadline; 11:22:30 and 11:24:10 he runs steps 1
            # and 2 and signs "it worked" for each (the example's own software passkey, as for a version)
            s.at(DEMO_AT)
            s.sign_demo(demo.build_steps("jonathan", "jonathan", "demo-jonathan-d1", idea,
                                         [(sid, [_cid(c) for c in parts], text) for sid, parts, text in DEMO_STEPS],
                                         "", DEMO_DEADLINE))
            record_test_runs(s, "jonathan")  # 11:21:00 to 11:21:40, on Jonathan's laptop, made up
            for hms, run_id, step in DEMO_RUNS:
                s.at(hms)
                s.sign_demo(demo.build_run("jonathan", "jonathan", run_id, step))
            s.swap()
            # 11:26:00 emma-claude-2 takes a new task under Pins and touches search.py for the
            # first time (through Emma's helper slip), so step 2 reads "run it again"
            s.at(NEW_TASK_AT)
            wid, title, agent, choice, paths = NEW_TASK
            work_id = s.do("emma", {"action": "add_item", "kind": "Work", "item_id": wid, "fields": {"title": title}})
            s.do("emma", {"action": "add_link", "link": "SERVES", "from_id": work_id, "to_id": _cid(choice)})
            s.do("emma", {"action": "add_link", "link": "TOOK", "from_id": ids[agent], "to_id": work_id})
            for path in paths:
                file_id = s.do("emma", {"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
                s.do("emma", {"action": "add_link", "link": "CHANGED", "from_id": work_id, "to_id": file_id})
            s.swap()
            record_test_runs(s, "emma")  # 11:27:00, on Emma's laptop after the pin search work, made up
            s.swap()
            # 11:28:00 Jonathan signs his marks (the event was signed first, at 10:58:00)
            s.at(ANSWERS_AT)
            s.sign_demo(answers)
            s.swap()
            # 11:29:00 Jonathan answers the crew's Usefulness card, in his own words, citing three notes; the Creativity
            # card stays waiting
            s.at(JUDGMENT_AT)
            s.sign_demo(event.build_judgment("jonathan", "jonathan", JUDGMENT_ID, _line_id("Usefulness"), JUDGMENT_ANSWER,
                                             JUDGMENT_WORDS, [notes[k] for k in JUDGMENT_EVIDENCE],
                                             card=cards["Usefulness"]))
            s.swap()
    finally:
        s.close()
    return session.save([s.roots[c] for c in COPIES], target, name="example", note=note)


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
