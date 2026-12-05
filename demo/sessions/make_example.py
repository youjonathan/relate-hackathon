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
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from gatekeeper import actions, changes, demo, event, eventtext, hooks, gatekeeper as gk_module, keys, passkeys, research, saidback, session, slips, team_example as ex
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
    *research.SLIP_LINES,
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
# The lines are written here, for the example; no real helper wrote them. The Codex and OpenCode
# helpers say nothing: the say-back command is for Claude Code helpers only.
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
    ("reviewer", "maya-opencode", "11:12:00", "Reviewer: the Dashboard repeats what the spreadsheet already shows",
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
     "Hunger, Kollegger, Lyon, Hane, Lin, Smith, Reif and Chin. Their public work covers agent memory and context "
     "graphs, GraphRAG and developer advocacy; nothing was found for Yaru Lin. Compiled from public sources.",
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

# who runs which agent's work, and the id each laptop gives the ids it makes
OWNER_OF_AGENT = {"priya-claude-1": "priya", "priya-claude-2": "priya", "theo-codex-1": "theo",
                  "theo-codex-2": "theo", "maya-opencode": "maya"}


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
    ev = event.build_event("maya", "maya", EVENT_ID, EVENT_NAME, sources, lines, items,
                           deadline=EVENT_DEADLINE, deadline_words=EVENT_DEADLINE_WORDS)
    line_id = {name: lid for lid, _k, _p, name, _w in lines}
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
                address: str, sha: str, read: str, links, replaces=None) -> str:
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
    notes[key] = note_id
    return note_id


def _person_id(s: "Script") -> str:
    return actions.named_item_id("Person", {s.kinds.named_by["Person"]: "maya"}, s.kinds)


def _page(name: str) -> tuple[str, str]:
    """(the made-up page's text, its fingerprint), from demo/research/."""
    text = (RESEARCH_DIR / name).read_text(encoding="utf-8")
    return text, eventtext.sha256_text(text)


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
                    ids[aid] = run({"action": "add_item", "kind": "Agent", "item_id": f"agent-{copy}-{aid.split('-', 1)[1].replace('-', '')}",
                                    "fields": {"name": name, "tool": tool}})
                for wid, title, agent, choice, paths in ex.WORK:
                    if OWNER_OF_AGENT[agent] != copy:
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
                    if OWNER_OF_AGENT[aid] == copy and aid != "theo-codex-1":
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
            # signed; it does no work in between (the time is made for the example)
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
            # 11:20:00 Maya signs the demo steps, with a deadline; 11:22:30 and 11:24:10 she runs steps 1
            # and 2 and signs "it worked" for each (the example's own software passkey, as for a version)
            s.at(DEMO_AT)
            s.sign_demo(demo.build_steps("maya", "maya", "demo-maya-d1", idea,
                                         [(sid, [_cid(c) for c in parts], text) for sid, parts, text in DEMO_STEPS],
                                         "", DEMO_DEADLINE))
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
            # 11:28:00 Maya signs her marks (the event was signed first, at 10:58:00)
            s.at(ANSWERS_AT)
            s.sign_demo(answers)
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
