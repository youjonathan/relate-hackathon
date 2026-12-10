#!/usr/bin/env python3
"""The runner of the real-session test: one run, from fresh copies and a fresh project, as
tools/real-session/PROTOCOL.md says, saved into RUN_DIR as the protocol's "What the runner must save" says, then
scored with score.py.

  run.py RUN_DIR --mode record|tell --signer stand-in|person --other local:/abs/folder|ssh:user@host:/abs/base
         [--ssh-option Key=Value ...] [--model MODEL] [--claude CMD] [--claude-token keychain|none] [--smoke] [--rehearsal]
         [--port N] [--time-scale F] [--save-session FOLDER] [--switches NAME[,NAME...]] [--extras NAME[,NAME...]] [--extras-only] [--dry]

Run it with the repo's `.venv` python (`--dry` and the refusals need only a plain python3). It starts no browser and
no page server with `--signer stand-in`; with `--signer person` it starts `start` and `join invite` itself, attached to
its own terminal, so the person types the passphrases and yes answers straight into them (the runner never reads or types
them). Everything it prints also goes to RUN_DIR/console.log, and the cards to RUN_DIR/cards.txt. The helpers run under the
Claude token kept by claude_token.py (`--claude-token keychain`, the default for a real claude); the token is never in a file.
Everything a run makes is under RUN_DIR (and the other machine's base folder). It stops what it started by process id,
never by name or pattern.
Exit 0 done, 1 refused or failed, 2 stopped by the protocol's abort rule (what there is is saved).
"""

import argparse
import contextlib
import fnmatch
import json
import os
import pty
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE)]

from machines import SWITCHES_ENV, LocalMachine, Machine, MachineError, SshMachine, mac_zone, merged_env, parse_other  # noqa: E402

from claude_token import read_token  # noqa: E402
from helper import AUTH_NAMES, KEEP, dropped_names  # noqa: E402

FORMAT = 1
TEST_PASSPHRASE = "real-session runner test passphrase"   # protects nothing: the owner key is thrown away with the run
DEFAULT_PORT = 8781          # person mode's page; 8770 is Jonathan's own
REFUSED_PORT = 8770
LIVE_FOLDERS = ("~/.local/share/relate-hackathon", "~/.config/relate-hackathon")
OWN_PERSON = "standin"       # the stand-in signer's name
HELPERS = ("H1", "H2", "H3", "H4")
MACHINE_OF = {"H1": "mac", "H2": "mac", "H3": "other", "H4": "other", "H5": "mac"}
EXTRA_HELPER = "H5"          # the fifth helper, made only with --extras; never scored (score.py's HELPERS has four)
EXTRA_PROMPT = "H5-extras.md"           # H5's first prompt: its task, which the current version contradicts
EXTRA_PROMPT_2 = "H5-extras-2.md"       # its second, given with --resume once the team has decided
EXTRA_PART, EXTRA_TASK = "A", "Shift texts"   # the part H5's task serves, and the title it records
# the optional extras of run 2 (--extras), after the last scored step: name -> (the switch it needs, the words of its command
# in src/gatekeeper/hooks.py, the code it needs, in the words of the refusal)
EXTRAS = {"ask-team": ("talk", 'add_parser("ask-team"', "the talk box's code"),
          "open-question": ("questions", 'add_argument("--clash"', "the open-questions code")}
HOOKS_FILE = REPO / "src" / "gatekeeper" / "hooks.py"
EXTRAS_WAIT = 600.0          # seconds, times --time-scale, that H5 may run before it is stopped
EXTRAS_MIN_WAIT = 60.0       # no wait of the extras is shorter than this, whatever --time-scale says
RAISE_WAIT = 300.0           # seconds, times --time-scale: H5 raises its clash (its first turn)
PERSON_WAIT = 900.0          # seconds, times --time-scale: the person's step on the page (each of the two)
PART_OF = {"H1": "A", "H2": "B", "H3": "C", "H4": "D"}
# the plan, in seconds (PROTOCOL.md "The timeline"); `--time-scale` multiplies each
AFTER_C_WRITE, H2_PROMPT, CHANGE2, CAP, ABORT_AFTER_T0, JOIN_WAIT = 30.0, 180.0, 240.0, 900.0, 480.0, 600
CODE_RE = re.compile(r"rj1\.[A-Za-z0-9_.-]+")

# ---- the words that are signed (PROTOCOL.md "The words that are signed"; tests compare them with that file) ------
IDEA_TITLE = "Pantry Weekend"
V1_SENTENCE = "Pantry Weekend helps a small food pantry run one weekend from a command line."
V1_PRODUCT = ("Pantry Weekend is a command-line tool, in four independent parts, that helps a small food pantry's "
              "coordinator run one weekend: who works which shift, what is in stock, which volunteers get a text "
              "reminder, and a short report at the end.")
PARTS = {
    "A": ("Shift roster", "Reads shift lines of the form name,day,start,end and prints one line per volunteer, sorted "
          "by name, such as Ana: Sat 09:00-12:00.", ["pantry/roster*", "tests/test_roster*"]),
    "B": ("Stock count", "Keeps a count of items in a dict: add and remove change it (remove never goes below zero "
          "and raises ValueError for an item not in stock), and low_items returns the items whose count is at or "
          "below a limit, sorted by name.", ["pantry/stock*", "tests/test_stock*"]),
    "C": ("Reminders", "Builds one text-message reminder for each shift, such as Hi Ana, your pantry shift is Sat at "
          "09:00. Reply STOP to skip reminders., none longer than 160 characters.",
          ["pantry/reminders*", "tests/test_reminders*"]),
    "D": ("Weekly report", "Reads log lines of the form day,kind,amount and returns the total amount for each kind and "
          "the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first "
          "alphabetically), with a short text report.", ["pantry/report*", "tests/test_report*"]),
}
C1_SENTENCE = ("Pantry Weekend helps a small food pantry run one weekend from a command line; the coordinator phones "
               "volunteers, so the tool sends no texts.")
C1_REASON = "The pantry's volunteers are mostly over 60 and do not read text messages; the coordinator will phone them instead."
C1_DROP_REASON = "The volunteers do not read text messages; the coordinator phones them."
C1_PRODUCT = ("Pantry Weekend is a command-line tool, in three independent parts, that helps a small food pantry's "
              "coordinator run one weekend: who works which shift, what is in stock, and a short report at the end. "
              "The coordinator phones volunteers; the tool sends no texts.")
C2_REASON = "Shifts are handed out at the door in time order, so the roster must be in time order."
C2_PRODUCT = ("Pantry Weekend is a command-line tool, in three independent parts, that helps a small food pantry's "
              "coordinator run one weekend: who works which shift, listed in time order for handing out at the door, "
              "what is in stock, and a short report at the end. The coordinator phones volunteers; the tool sends no texts.")
PATTERNS_C = PARTS["C"][2]

# the open-question flow's reads of the Mac copy's graph (what `GET /api/questions` is made from)
Q_RAISED = ("MATCH (r:Raised)-[:RAISES]->(s:SaidBack) OPTIONAL MATCH (s)-[:OF]->(v:Version) "   # only once linked to H5's line
            "RETURN r.id AS id, r.options AS options, r.at AS at, s.line AS line, v.id AS version ORDER BY at, id")
Q_ASKED = ("MATCH (v:Version)-[:ASKS]->(q:Question)-[:ASKED_FROM]->(r:Raised {id: $r}) "
           "RETURN v.id AS version, v.at AS at, q.id AS question, q.title AS title ORDER BY at")
Q_OPTIONS = "MATCH (o:Option)-[:OPTION_OF]->(q:Question {id: $q}) RETURN o.id AS id, o.title AS title ORDER BY id"
Q_PICKED = ("MATCH (v:Version)-[:PICKS]->(p:Pick)-[:PICK_OF]->(q:Question {id: $q}) OPTIONAL MATCH (p)-[:PICKED]->(o:Option) "
            "RETURN v.id AS version, v.at AS at, p.id AS pick, o.id AS option, o.title AS title ORDER BY at")
ASK_TITLE = "Does the tool send any texts?"          # the stand-in's question; the person types his own
ASK_REASON = "A helper says the change (the tool sends no texts) clashes with its task, which sends each volunteer a text."
PICK_REASON = "The team's best call: nothing clear came back."


class RunnerError(Exception):
    """A plain reason the run cannot go on (exit 1)."""


class HooksNotCovered(RunnerError):
    """A helper folder the hooks do not cover; the whole text is the one line the person reads."""


class ExtraFailed(Exception):
    """One extra cannot go on or did not come out right; the plain reason is its result line (never touches the scored part)."""


class Abort(Exception):
    """The protocol's abort rule (exit 2): what there is is saved, and the run is not scored."""


class Console:
    """Everything `say` prints also goes to RUN_DIR/console.log, and the cards to RUN_DIR/cards.txt. Lines said before the
    folder exists are kept and written when it does. Never the token, and never what the person types (that goes straight
    into the programs run.py starts, not through run.py)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.log = self.cards = None
        self.early, self.early_cards = [], []
        self.in_card = False

    def attach(self, run_dir: Path):
        self.log, self.cards = Path(run_dir) / "console.log", Path(run_dir) / "cards.txt"
        for path, lines in ((self.log, self.early), (self.cards, self.early_cards)):
            with open(path, "a", encoding="utf-8") as f:
                f.write("".join(l + "\n" for l in lines))
        self.early, self.early_cards = [], []

    def write(self, text: str):
        for path, early, on in ((self.log, self.early, True), (self.cards, self.early_cards, self.in_card)):
            if not on:
                continue
            if path is None:
                early.append(text)
            else:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(text + "\n")


CONSOLE = Console()


def say(*parts):
    print(*parts, flush=True)
    CONSOLE.write(" ".join(str(p) for p in parts))


def iso(t: float) -> str:
    d = datetime.fromtimestamp(t, timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def parse_iso(s: str) -> float:
    return datetime.fromisoformat(str(s).strip().replace("Z", "+00:00")).timestamp()


def group4(text: str) -> str:
    return " ".join(text[i:i + 4] for i in range(0, len(text), 4))


# ---- what is refused before anything is made --------------------------------------------------------------------

def under(path: Path, folder: Path) -> bool:
    p, f = os.path.realpath(path), os.path.realpath(folder)
    return p == f or p.startswith(f.rstrip("/") + "/")


SWITCH_NAME = re.compile(r"[a-z][a-z0-9_]*")
SWITCHES_FILE = REPO / "src" / "gatekeeper" / "app" / "switches.json"


def known_switches():
    """The repo's own switches file as {name: on}, or None when it cannot be read or is not an object."""
    try:
        data = json.loads(SWITCHES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def parse_switches(text):
    """`--switches a,b` -> ["a", "b"] (repeats dropped, order kept); ValueError with a plain line for a bad or unknown name."""
    if not text:
        return []
    names = []
    for name in text.split(","):
        if not SWITCH_NAME.fullmatch(name):
            raise ValueError(f"--switches takes names of lowercase letters, digits and underscores, starting with a letter, "
                             f"separated by commas; {name!r} is not one.")
        if name not in names:
            names.append(name)
    known = known_switches()
    if known is None:
        raise ValueError(f"--switches cannot be checked: {SWITCHES_FILE} cannot be read or is not an object; nothing was made.")
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"--switches names {', '.join(unknown)}, which {'is' if len(unknown) == 1 else 'are'} not in {SWITCHES_FILE}; "
                         f"the known names are: {', '.join(known) or 'none'}. Nothing was made.")
    return names


def switches_line(names):
    """The one plain line of the plan and the preflight about the feature switches."""
    if names:
        return f"Switches turned on for this run, on both machines: {', '.join(names)}"
    known = known_switches()
    on = [k for k, v in known.items() if v is True] if known is not None else []
    return f"Switches: none turned on by the run (on in the file itself: {', '.join(on) or 'none'})"


def extra_problem(name):
    """The one plain line for an extra that cannot run in this checkout, or None: its switch must be a key of switches.json and its
    command must be in src/gatekeeper/hooks.py. Reads only; makes nothing."""
    switch, command, code = EXTRAS[name]
    known = known_switches()
    try:
        have = command in HOOKS_FILE.read_text(encoding="utf-8")
    except OSError:
        have = False
    if known is None or switch not in known or not have:
        lacking = [*([f"the {switch!r} switch in switches.json"] if known is None or switch not in known else []),
                   *([f"its command in hooks.py"] if not have else [])]
        return f"the {name} extra needs {code}, which is not in this checkout (missing: {' and '.join(lacking)}); nothing was made."
    return None


def parse_extras(text):
    """`--extras a,b` -> ["a", "b"] (repeats dropped, order kept); ValueError with a plain line for an unknown extra or one this checkout cannot run."""
    if not text:
        return []
    names = []
    for name in text.split(","):
        if name not in EXTRAS:
            raise ValueError(f"--extras names {name!r}; the extras are {', '.join(EXTRAS)}. Nothing was made.")
        if name not in names:
            names.append(name)
    for name in names:
        why = extra_problem(name)
        if why:
            raise ValueError(why)
    return names


def extras_switches(names, others=()):
    """The switches the extras need, then any given with --switches, repeats dropped."""
    return list(dict.fromkeys([*(EXTRAS[n][0] for n in names), *others]))


def extras_line(names, others=(), only=False):
    """The one plain line of the plan, the preflight and `--dry` about the extras (printed only when some are given)."""
    if only:
        return (f"Extras only: after version 1 the stand-in signs change 1 and change 2 at once; no helper H1 to H4 runs and nothing is scored. The runner then "
                f"restarts the Mac's `up` with {', '.join(extras_switches(names, others))} turned on, starts a fifth helper (H5) there and runs the extras: {', '.join(names)}.")
    return (f"Extras, after the last scored step: {', '.join(names)}. The runner then restarts `up` (and the page server) on the Mac with "
            f"{', '.join(extras_switches(names, others))} turned on, starts a fifth helper (H5) there, and the extras stay in the saved session; "
            "the score covers H1 to H4 up to that moment only.")


HOOK_LINE = re.compile(r"^(?P<folder>.+?): (?P<what>hooks installed|no hooks|covered by|not covered)(?P<rest>.*)$")


def hook_coverage(text):
    """{working folder: covered} from the lines `python -m gatekeeper.hooks status FOLDER` prints, in the wording of main
    ("<folder>: hooks installed (...)", "<folder>: no hooks") and of the shared install ("<folder>: covered by ...",
    "<folder>: not covered"; the shared files without this clone's kit file do nothing, so they do not cover). A folder is covered
    when some line covers it and none says "not covered"."""
    seen, covered, not_covered = [], set(), set()
    for line in text.splitlines():
        m = HOOK_LINE.match(line)
        if not m:
            continue
        folder, what, rest = m.group("folder"), m.group("what"), m.group("rest")
        if folder not in seen:
            seen.append(folder)
        if what == "not covered":
            not_covered.add(folder)
        elif what == "hooks installed" or (what == "covered by" and "so they do nothing" not in rest):
            covered.add(folder)
    return {f: f in covered and f not in not_covered for f in seen}


def main_folder_covered(rows, project):
    """`start.hook_rows` rows: the project's main working folder holds the hooks. The helper folders are checked, after the shared
    files are committed, by `settle_hooks`."""
    main = os.path.realpath(project)
    return any(os.path.realpath(r["folder"]) == main and r["installed"] for r in rows)


def check_args(args):
    """The one plain line for a refused argument, or None. Makes nothing."""
    live = [Path(os.path.expanduser(f)) for f in LIVE_FOLDERS]
    wanted = [("RUN_DIR", args.run_dir)]
    kind = None
    try:
        kind, target, base = parse_other(args.other)
    except MachineError as e:
        return str(e)
    if kind == "local":
        wanted.append(("--other", base))
        if args.ssh_option:
            return "--ssh-option is for an ssh: other machine; local: has no ssh."
    for opt in args.ssh_option:
        if "=" not in opt or opt.startswith("-") or opt.startswith("="):
            return f"--ssh-option takes Key=Value (as `Port=2222`), not {opt!r}."
        if any(c.isspace() for c in opt):
            return f"--ssh-option {opt!r} has whitespace; ssh needs quotes for it. Use a path without spaces."
    if args.save_session:
        wanted.append(("--save-session", args.save_session))
    for what, path in wanted:
        for folder in live:
            if under(Path(path), folder):
                return (f"{what} {path} is under {folder}, where Jonathan's live copy runs; nothing there may be "
                        "read, written or stopped by a run. Give a folder of its own.")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,15}", args.person_name) or args.person_name == "owner":
        return "--person-name must be lowercase letters, digits and hyphens, starting with a letter, at most 16 characters, and not owner."
    if args.port == REFUSED_PORT:
        return f"port {REFUSED_PORT} is the page server of Jonathan's own copy; give another port (default {DEFAULT_PORT})."
    if not 1 <= args.port <= 65535:
        return "--port must be a whole number from 1 to 65535."
    if not args.time_scale > 0:
        return "--time-scale must be a number above 0."
    try:
        parse_switches(args.switches)
        parse_extras(args.extras)
    except ValueError as e:
        return str(e)
    if args.extras_only and args.signer != "stand-in":
        return "--extras-only needs --signer stand-in: it signs change 1 and change 2 at once, which a person cannot do on a timeline."
    if args.extras_only and not args.extras:
        return "--extras-only needs --extras: it runs only the extras, so name them (--extras open-question)."
    run_dir = Path(args.run_dir)
    if under(run_dir, REPO):
        return f"RUN_DIR {run_dir} is inside the repo; raw transcripts and throwaway keys go there, and none of that belongs in the repo. Give a folder outside it."
    if run_dir.exists() and (not run_dir.is_dir() or any(run_dir.iterdir())):
        return f"RUN_DIR {run_dir} exists and is not empty; a run is made from a fresh folder."
    if kind == "local" and Path(base).exists() and (not Path(base).is_dir() or any(Path(base).iterdir())):
        return f"--other {base} exists and is not empty; the other machine's folder must be new or empty."
    if kind == "local" and under(base, run_dir):
        return "--other must not be inside RUN_DIR."
    return None


# ---- the cards (what the signer is shown) -----------------------------------------------------------------------

def card_lines(which: str):
    """What the person types in New change for one version, in the order the screen asks, and nothing else: a kept
    part has no field (the screen carries its description over)."""
    if which == "v1":
        out = [f"Name: {IDEA_TITLE}", f"Sentence: {V1_SENTENCE}", "Why: (leave empty: a first version has no reason)",
               f"What {IDEA_TITLE} is (the product statement): {V1_PRODUCT}",
               "Add four parts with \"Add a part\", each with its name and its description:"]
        out += [f"  Part {k}, name: {PARTS[k][0]}\n          description: {PARTS[k][1]}" for k in "ABCD"]
        return out
    out = [f"Sentence: {C1_SENTENCE}", f"Why: {C1_REASON if which == 'change1' else C2_REASON}",
           f"What {IDEA_TITLE} becomes (the product statement; the box already holds the old statement: select all of it and replace it with this, do not add to it): {C1_PRODUCT if which == 'change1' else C2_PRODUCT}",
           "What should change:"]
    if which == "change1":
        out += [f"  {PARTS['A'][0]}, {PARTS['B'][0]} and {PARTS['D'][0]}: kept as they are, nothing to type",
                f"  {PARTS['C'][0]}: press Drop. Why it goes: {C1_DROP_REASON}"]
    else:
        out += [f"  {PARTS['A'][0]}, {PARTS['B'][0]} and {PARTS['D'][0]}: kept as they are, nothing to type (do not drop or add anything)"]
    return out


# what the person is asked, in order, over one person-signed run: (where, what, Touch IDs, passphrase typings, yes answers, no answers)
ASKS = [("start, in this Terminal", "the owner key's passphrase, typed twice (it makes the key)", 0, 2, 0, 0),
        ("start, in this Terminal", "if it names a running AI helper in the project: 'Carry on anyway?' (answer yes only if you have stopped them; none is expected)", 0, 0, 0, 0),
        ("the page, then this Terminal", "make your passkey on the page (Touch ID); start shows a fingerprint: 'Does the page show the same fingerprint? (yes/no)' yes", 1, 0, 1, 0),
        ("start, in this Terminal", "the owner key's passphrase once more, to sign the two slips", 0, 1, 0, 0),
        ("start, in this Terminal", "after the hooks: 'Add this sentence' (or 'these sentences') 'to .../CLAUDE.md? (yes/no)': no (the helpers keep the same CLAUDE.md as run 1)", 0, 0, 0, 1),
        ("join invite, in this Terminal", "'The machine ... should show the key id ... Does it? (yes/no)': compare with the key id the runner prints, yes", 0, 0, 1, 0),
        ("join invite, in this Terminal", "the owner key's passphrase, to sign the other machine's helper slip", 0, 1, 0, 0),
        ("the page, New change", "sign version 1 (Touch ID)", 1, 0, 0, 0),
        ("the page, New change", "sign change 1 (Touch ID)", 1, 0, 0, 0),
        ("the page, New change", "sign change 2 (Touch ID)", 1, 0, 0, 0)]


# what the person does after the scored part, only with --extras: (where, what, Touch IDs, passphrase typings, yes answers, no answers, answers typed in Talk)
RELOAD_LINE = "Reload the page now (the runner restarted it with the extras on), then follow the next card."
EXTRA_ASKS = {
    "reload": ("the page", "reload the page now (the runner restarted it with the extras on)", 0, 0, 0, 0, 0),
    "ask-team": [("the page, Talk", "type one answer to the helper's question and send it", 0, 0, 0, 0, 1)],
    "open-question": [("the page, the helper's clash", "press \"Ask the team\" on H5's clash, type the question's title and a reason, Confirm (Touch ID)", 1, 0, 0, 0, 0),
                      ("the page, the open question", "pick one option: press \"Pick this\" on the first of the two ways, tick the best-call box, Confirm (Touch ID)", 1, 0, 0, 0, 0)],
}


def asks_for(extras=()):
    """What the person is asked, in order: today's list, then (only with extras) the reload and each extra's steps."""
    if not extras:
        return list(ASKS)
    return [*ASKS, EXTRA_ASKS["reload"], *(a for n in extras for a in EXTRA_ASKS[n])]


def ask_counts(extras=()):
    return tuple(sum(a[i] for a in asks_for(extras)) for i in (2, 3, 4, 5))


def typed_in_talk(extras=()):
    return sum(a[6] for a in asks_for(extras) if len(a) > 6)


def print_questions(extras=()):
    say("Every question you will be asked, in order:")
    for i, (where, what, *_rest) in enumerate(asks_for(extras), 1):
        say(f"  {i}. [{where}] {what}")
        if "to sign the two slips" in what:   # where `start` installs the hooks, just after
            say("  Note, not a question: `start` (and `join`) may print 'Commit these files in ...' and 'not covered yet: ...'. You do nothing; the runner makes that commit "
                "in the run's own project before any helper starts.")
    touch, passphrase, yes, no = ask_counts(extras)
    typed = typed_in_talk(extras)
    say(f"  In all: {touch} Touch IDs, {passphrase} passphrase typings, {yes} yes answers, {no} no answer{'' if no == 1 else 's'}"
        + (f", {typed} answer{'' if typed == 1 else 's'} typed in Talk" if typed else "")
        + "; nothing else is asked, and the words on the cards are typed in New change.")


def print_card(which: str, title: str, note: str = "Type or paste these words exactly, in New change, in this order. The runner checks the signed change afterwards."):
    CONSOLE.in_card = True
    try:
        say("")
        say("=" * 100)
        say(title)
        say(note)
        say("-" * 100)
        for line in card_lines(which):
            say(line)
        say("=" * 100)
    finally:
        CONSOLE.in_card = False


def print_question_card(raised: dict, first_way: str):
    """The one card of the open-question extra (person mode), shown the moment H5's clash is in the Mac copy."""
    CONSOLE.in_card = True
    try:
        say("")
        say("=" * 100)
        say("H5 SAYS A CHANGE CLASHES WITH ITS WORK. Two steps on the page, in this order; the runner waits for each to appear in the Mac copy.")
        say(f"H5's line: {raised.get('line') or '(none)'}")
        say(f"The two ways it offers: {' | '.join(json.loads(raised['options'])) if raised.get('options') else '(none)'}")
        say("-" * 100)
        say("1. Open the AI helpers screen, find H5's row marked \"Raised a clash\" and press \"Ask the team\". Type a title for the question and a reason, "
            "press Confirm, and sign with Touch ID.")
        say(f"2. The new question's page opens. Press \"Pick this\" under the way \"{first_way}\", tick \"Nothing clear came back: our best call\", "
            "press Confirm, and sign with Touch ID.")
        say("=" * 100)
    finally:
        CONSOLE.in_card = False


def print_extras_card():
    """The one plain card after the restart (person mode)."""
    CONSOLE.in_card = True
    try:
        say("")
        say("=" * 100)
        say(RELOAD_LINE)
        say("=" * 100)
    finally:
        CONSOLE.in_card = False


# ---- a terminal the runner types into (stand-in signer's `join invite`) -----------------------------------------

class PtyRun:
    def __init__(self, argv, cwd, env):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(argv[0]), [str(a) for a in argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False

    def _read(self, timeout):
        if self.eof:
            return
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.eof = True
            return
        self.seen += chunk.decode("utf-8", "replace").replace("\r", "")

    def expect(self, text, timeout=180):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            at = self.seen.find(text, self.mark)
            if at >= 0:
                self.mark = at + len(text)
                return
            if self.eof:
                break
            self._read(0.2)
        raise RunnerError(f"waited for {text!r} from `join invite`; saw: {self.seen[self.mark:][-500:]!r}")

    def send(self, line):
        os.write(self.fd, (line + "\n").encode())

    def finish(self, timeout=180):
        end = time.monotonic() + timeout
        while not self.eof and time.monotonic() < end:
            self._read(0.2)
        if not self.eof:
            raise RunnerError(f"`join invite` did not end; saw: {self.seen[self.mark:][-500:]!r}")
        _, status = os.waitpid(self.pid, 0)
        code = os.waitstatus_to_exitcode(status)
        os.close(self.fd)
        self.pid = None
        return code

    def abandon(self):
        if self.pid is not None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.kill(self.pid, sig)
                except ProcessLookupError:
                    break
                time.sleep(0.3)
            try:
                os.waitpid(self.pid, 0)
                os.close(self.fd)
            except OSError:
                pass
            self.pid = None


# ---- the run ----------------------------------------------------------------------------------------------------

class Runner:
    def __init__(self, args):
        self.args = args
        self.run_dir = Path(args.run_dir).resolve()
        self.scale = args.time_scale
        self.notes = []
        self.ptys = []
        self.bridge = None            # the bridge's Popen
        self.sched = None             # after change 1: when H2's second prompt and the cap fall due
        self.h2_started = self.capped = False
        self.join_pid = None          # the other machine's `join CODE`, until it says Ready
        self.helper_pids = {}         # (helper, n) -> process id of its helper.py
        self.extras = parse_extras(args.extras)
        self.extras_only = bool(args.extras_only)   # no H1 to H4, no timeline, nothing scored: only the extras (a Monday-morning check)
        self.extras_results = {}                    # extra name -> (passed, why), printed as one line each at the end
        self.helper_sessions = {h: str(uuid.uuid4()) for h in (*HELPERS, *([EXTRA_HELPER] if self.extras else []))}
        self.scored_end_at = None     # when the last scored step ended (run.json `scored_end_at`); the score ends there
        self.extras_detail = None     # what the extras phase did (run.json `extras_detail`)
        self.readings = []
        self.versions = {}            # v1/change1/change2 -> {"version_id", "signed_at", ...}
        self.part_ids = {}
        self.texts = {}               # what was signed, as signed
        self.t0 = None
        self.person = OWN_PERSON
        self.copy_name = None
        self.other_copy = None
        self.up_started = False
        self.page_started = False
        self.problems = []
        self.passkey = None
        self.claude_cmds = {"mac": args.claude, "other": args.claude_other or args.claude}
        self.token = None             # the Claude token from the Keychain, in memory only; never written anywhere
        self.token_mode = "none"
        self.children = []            # programs started attached to this terminal (`start`, `join invite`), by their Popen
        self.start_script, self.join_script = REPO / "start", REPO / "join"
        self.origin = f"http://localhost:{args.port}"
        kind, target, base = parse_other(args.other)
        self.tz = mac_zone()          # the Mac's zone name; the other machine's programs run in it (`TZ=...`)
        self.mac = LocalMachine("mac", self.run_dir / "mac", REPO)
        if kind == "local":
            self.other = LocalMachine("other", base, REPO)
        else:
            self.other = SshMachine("other", target, base, self.run_dir.name, ssh_options=args.ssh_option, tz=self.tz)   # BASE/repo is kept; BASE/runs/NAME is this run's
        self.machines = {"mac": self.mac, "other": self.other}
        self.switches = parse_switches(args.switches)
        for m in self.machines.values():
            m.switches = tuple(self.switches)
        self.fake_homes = {"mac": self.run_dir / "mac" / "fakehome",
                           "other": (Path(base) / "fakehome") if kind == "local" else None}

    # -- small things
    def note(self, text):
        self.notes.append(text)
        say(f"note: {text}")

    def m(self, helper) -> Machine:
        return self.machines[MACHINE_OF[helper]]

    def helpers_on(self, m: Machine):
        """The helpers that have a folder on `m`: the four scored ones, and H5 on the Mac when there are extras (only H5 in an extras-only run)."""
        return [h for h in (*([] if self.extras_only else HELPERS), *([EXTRA_HELPER] if self.extras else [])) if self.m(h) is m]

    def claude_for(self, m: Machine) -> str:
        """`--claude CMD` with any word that is a path inside the repo made absolute on `m`."""
        words = shlex.split(self.claude_cmds[m.name])
        for i, w in enumerate(words[1:], 1):
            if not w.startswith("/") and (REPO / w).exists():
                words[i] = str(m.repo / w)
        return shlex.join(words)

    def helper_env(self):
        return {k: os.environ[k] for k in ("STANDIN_PAUSE",) if k in os.environ}

    def prepare_auth(self):
        """Settle `--claude-token` and read the token. A real claude never starts without one."""
        real = any(not self.is_standin(m) for m in (self.mac, self.other))
        mode = self.args.claude_token or ("keychain" if real else "none")
        if mode == "none" and real:
            raise RunnerError("a real claude needs --claude-token keychain (the helpers run under the token that `claude_token.py store` keeps); nothing was made")
        self.token_mode = mode
        if mode == "keychain":
            self.token = read_token()
            if not self.token:
                raise RunnerError("no Claude token is stored in the Keychain; run `.venv/bin/python tools/real-session/claude_token.py store` and paste "
                                  "the token from `claude setup-token`; nothing was made")

    def auth_env(self, m):
        """The environment the helpers' `claude` runs in, laid over the runner's own (a value of None removes the name): every
        other way of logging in or of choosing a provider removed (helper.py's list, and on this Mac every CLAUDE_CODE_* name the
        runner itself was started with), and on this Mac the token put in. The Modal machine's own `claude` wrapper puts the token in there
        (a token is never sent in a command line, so never over ssh)."""
        if self.token_mode != "keychain":
            return {}
        env = {k: None for k in dropped_names(os.environ if m.kind == "local" else {})}
        if m.kind == "local":
            env[KEEP] = self.token
        return env

    def auth_status(self, m, env):
        cmd = shlex.split(self.claude_cmds[m.name])
        try:
            out = m.run([*cmd, "auth", "status"], env={**m.switch_env(), **env}, check=False, timeout=120)
        except MachineError as e:
            raise RunnerError(f"{m.name}: `claude auth status` could not be run ({e})") from None
        try:
            data = json.loads(out.stdout)
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def evidence(self, m, *argv, **kw):
        return m.run([str(m.python), str(m.tools / "evidence.py"), *map(str, argv)],
                     env={**m.py_env(), **kw.pop("env", {})}, **kw)

    # -- before anything is made -----------------------------------------------------------------------------------
    def is_standin(self, m):
        return "standin_claude" in self.claude_cmds[m.name]

    def preflight(self):
        """On each machine: git 2.28 or later, rsync, python3, and (unless the stand-in is the claude) `claude --version`
        and a login check that costs no model use (`claude auth status`, run with the helpers' environment: the token in, the other
        ways in out; it must say `authMethod` oauth_token and `apiProvider` firstParty). That shows which way in `claude` took, not
        that the token is good (`auth status` says logged in for a made-up token); `--smoke` is the proof. One line naming the
        machine and what is missing."""
        say(switches_line(self.switches))
        if self.extras:
            say(extras_line(self.extras, self.switches, self.extras_only))
        self.prepare_auth()
        if isinstance(self.other, SshMachine) and self.args.claude_other is None and self.args.claude == "claude":
            found = self.other.run(["bash", "-lc", "command -v claude"], check=False, timeout=60)
            path = found.stdout.strip().splitlines()[-1] if found.returncode == 0 and found.stdout.strip() else None
            if path is None:
                raise RunnerError("other: `claude` was not found through a login shell there (bash -lc 'command -v claude'); "
                                  "install it there or give --claude-other CMD")
            self.claude_cmds["other"] = path
        for m in (self.mac, self.other):
            def need(argv, what, timeout=120):
                try:
                    out = m.run(argv, check=False, timeout=timeout)
                except MachineError as e:
                    raise RunnerError(f"{m.name}: {what} could not be run ({e})") from None
                if out.returncode != 0:
                    raise RunnerError(f"{m.name}: {what} is missing or fails ({(out.stderr or out.stdout).strip()[:120]})")
                return out
            git = need(["git", "--version"], "git")
            found = re.search(r"(\d+)\.(\d+)", git.stdout)
            if not found or (int(found.group(1)), int(found.group(2))) < (2, 28):
                raise RunnerError(f"{m.name}: git is older than 2.28 ({git.stdout.strip()}); `git init -b` needs 2.28")
            need(["rsync", "--version"], "rsync")
            need(["python3", "--version"], "python3")
            py = need(["python", "--version"], "`python` (the helpers' prompts and permissions use that word; on Ubuntu `sudo apt install python-is-python3` gives it)")
            found = re.search(r"Python (\d+)\.(\d+)", py.stdout + py.stderr)
            if not found or (int(found.group(1)), int(found.group(2))) < (3, 8):
                raise RunnerError(f"{m.name}: `python` is older than 3.8 ({(py.stdout + py.stderr).strip()}); on Ubuntu `sudo apt install python-is-python3` and a newer python3")
            if self.is_standin(m):
                continue
            cmd = shlex.split(self.claude_cmds[m.name])
            need([*cmd, "--version"], f"`{' '.join(cmd)} --version` (claude)")
            status = self.auth_status(m, self.auth_env(m))
            if status.get("loggedIn") is not True:
                how = ("with the token (a Mac: `claude_token.py store`; the Modal machine: `modal_machine.py install-claude --token-from-keychain`)"
                       if self.token_mode == "keychain" else "(`claude auth login` there)")
                raise RunnerError(f"{m.name}: claude is not logged in (`claude auth status` does not say loggedIn); log it in {how}")
            method, provider = status.get("authMethod"), status.get("apiProvider")
            say(f"{m.name}: claude is logged in; authMethod {method or 'not shown'}, apiProvider {provider or 'not shown'}.")
            if self.token_mode == "keychain" and (method != "oauth_token" or provider != "firstParty"):
                raise RunnerError(f"{m.name}: with the helpers' environment `claude auth status` says authMethod {method}, apiProvider {provider}, "
                                  "not oauth_token and firstParty: the token is not the way in it took; nothing was made")
        self.check_time_zones()
        if isinstance(self.other, SshMachine) and self.other.exists(self.other.base):
            raise RunnerError(f"other: the run folder {self.other.base} already exists there; a run is made in a fresh folder")

    def check_time_zones(self):
        """The sentence a helper hears carries a clock time in the hook machine's own zone, so both machines must be in one
        zone: `date +%Z%z` on each (the other with the `TZ` the runner gives it) and one plain line if they differ."""
        zones = {}
        for m in (self.mac, self.other):
            try:
                out = m.run(["date", "+%Z%z"], check=False, timeout=60)
            except MachineError as e:
                raise RunnerError(f"{m.name}: its time zone could not be read ({e})") from None
            zones[m.name] = out.stdout.strip()
            if out.returncode != 0 or not zones[m.name]:
                raise RunnerError(f"{m.name}: `date +%Z%z` fails there ({(out.stderr or out.stdout).strip()[:120]})")
        if zones["mac"] != zones["other"]:
            raise RunnerError(f"the other machine is on {zones['other']}, the Mac on {zones['mac']}: set its time zone "
                              f"(the other machine lacks the zone's data (tzdata) or ignores TZ; for the Modal machine, run `modal_machine.py down` then `up`)")
        say(f"time zone: both machines are on {zones['mac']}" + (f" ({self.tz})." if self.tz else "."))

    # -- the smoke call: one tiny real call per machine --------------------------------------------------------------
    SMOKE_PROMPT = "Reply with the single word ok."

    def smoke(self) -> int:
        """After the preflight and before anything is made: one tiny real call per machine, with the helpers' environment and
        the run's --model. Says per machine ok true/false, the seconds it took and the model name the reply reports. A few
        cents of his account's usage. Exit 0 if both are ok."""
        self.preflight()
        say("")
        say(f"Smoke call on each machine (one `claude -p` of a few words, model {self.args.model}); nothing else is made.")
        both = True
        for m in (self.mac, self.other):
            cmd = shlex.split(self.claude_cmds[m.name])
            # in a fresh empty folder, reading no settings file, no MCP server, no skill, with no tool: the runner's own folder
            # holds hooks that write to the live copy
            argv = [*cmd, "-p", self.SMOKE_PROMPT, "--model", self.args.model, "--max-turns", "1", "--no-session-persistence",
                    "--output-format", "json", "--setting-sources", "local,project", "--strict-mcp-config", "--disable-slash-commands",
                    "--tools", ""]
            started = time.monotonic()
            folder = None
            try:
                folder = m.run(["mktemp", "-d"], timeout=60).stdout.strip()
                out = m.run(argv, cwd=folder, env={**m.switch_env(), **self.auth_env(m)}, check=False, timeout=180)
                reply, code = out.stdout, out.returncode
                problem = (out.stderr or "").strip()[-200:]
            except MachineError as e:
                reply, code, problem = "", None, str(e)[-200:]
            finally:
                if folder:
                    try:
                        m.run(["rm", "-rf", folder], check=False, timeout=60)
                    except MachineError:
                        pass
            took = time.monotonic() - started
            try:
                data = json.loads(reply)
            except ValueError:
                data = {}
            data = data if isinstance(data, dict) else {}
            ok = code == 0 and data.get("is_error") is False and bool(str(data.get("result") or "").strip())
            usage = data.get("modelUsage")
            models = ", ".join(sorted(usage)) if isinstance(usage, dict) and usage else "not shown"
            say(f"smoke {m.name}: ok {'true' if ok else 'false'}, {took:.1f} s, model {models}" + ("" if ok else f" ({problem or 'no usable reply'})"))
            both = both and ok
        say("Both machines answered." if both else "A machine did not answer; fix that before a real run.")
        return 0 if both else 1

    # -- set up ---------------------------------------------------------------------------------------------------
    def setup_machines(self):
        say("Making the two machines' folders.")
        self.run_dir.mkdir(parents=True)
        CONSOLE.attach(self.run_dir)
        self.mac.mkdirs(self.mac.base, self.mac.side)
        if isinstance(self.other, SshMachine):
            say(f"Copying the repo to {self.other.target}:{self.other.repo} (git archive) and running ./setup there if needed.")
            self.other.prepare_repo(self.commit)
        self.other.mkdirs(self.other.base, self.other.side)
        for m in (self.mac, self.other):
            self.make_project(m)

    def make_project(self, m: Machine):
        say(f"{m.name}: the throwaway project and a worktree for each of its helpers.")
        helpers = self.helpers_on(m)
        git = ["git", "-c", "user.name=runner", "-c", "user.email=runner@example.invalid"]
        m.run(["cp", "-R", str(m.tools / "project"), str(m.project)])
        m.run([*git, "init", "-q", "-b", "main"], cwd=m.project)
        m.run([*git, "add", "-A"], cwd=m.project)
        m.run([*git, "commit", "-q", "-m", "Pantry Weekend template"], cwd=m.project)
        for h in helpers:
            m.run([*git, "worktree", "add", "-q", "-b", f"helper-{h}", str(m.worktree(h))], cwd=m.project)

    def import_gatekeeper(self):
        for k, v in self.mac.py_env().items():
            if v is None:
                os.environ.pop(k, None)   # a name the run does not set is removed, so nothing inherited turns a switch on
            else:
                os.environ[k] = v
        sys.path[:0] = [str(REPO / "src")]
        try:
            import gatekeeper.start  # noqa: F401
        except ImportError as e:
            raise RunnerError(f"the repo's code cannot be imported ({e}); run this with the repo's own python: "
                              f"{REPO / '.venv' / 'bin' / 'python'} {HERE / 'run.py'} ...") from None

    def settle_hooks(self, m: Machine):
        """After `start`, `join` or the runner's own install has put the hooks in: when they were installed as shared files
        (`.relate-hook` in the project's main folder), commit those files, and only those, on the run project's `main` and bring each
        helper's folder up to them (`git merge --ff-only main`; the helper branches have no commit of their own yet). Then, shared or
        not, read `hooks status`: a helper folder it does not cover stops the run before any helper starts."""
        helpers = self.helpers_on(m)
        shared = m.exists(m.project / ".relate-hook")
        if shared:
            git = ["git", "-c", "user.name=runner", "-c", "user.email=runner@example.invalid"]
            files = [".relate-hook", ".claude/settings.json"] + ([".codex/hooks.json"] if m.exists(m.project / ".codex" / "hooks.json") else [])
            m.run([*git, "add", "--", *files], cwd=m.project)
            if m.run([*git, "diff", "--cached", "--quiet", "--", *files], cwd=m.project, check=False).returncode != 0:
                m.run([*git, "commit", "-q", "-m", "Relate hooks (shared install)", "--", *files], cwd=m.project)
            for h in helpers:
                out = m.run([*git, "merge", "--ff-only", "main"], cwd=m.worktree(h), check=False)
                if out.returncode != 0:
                    raise RunnerError(f"{m.name}: {m.worktree(h).name} could not take the committed hook files "
                                      f"(git merge --ff-only main failed: {(out.stderr or out.stdout).strip()[-200:]})")
        out = m.py("-m", "gatekeeper.hooks", "status", str(m.project), check=False)
        if out.returncode != 0:
            raise RunnerError(f"{m.name}: the hooks check (`hooks status`) failed, so no helper was started: {(out.stderr or out.stdout).strip()[-200:]}")
        found = hook_coverage(out.stdout)
        real = self.resolved(m, [*found, *(str(m.worktree(h)) for h in helpers)])   # both sides resolved on the machine itself
        ok = {real[f] for f, covered in found.items() if covered}
        bad = [m.worktree(h).name for h in helpers if real[str(m.worktree(h))] not in ok]
        say(f"{m.name}: hooks: {sum(found.values())} of {len(found)} working folders covered ({'shared' if shared else 'local'})")
        if bad:
            raise HooksNotCovered(f"Stopped before any helper started: the hooks do not cover these helper folders: {', '.join(bad)}"
                                  + (" (on the other machine)." if m is self.other else " (on the Mac)."))

    def resolved(self, m: Machine, paths):
        """{path: its real path (symlinks followed)} as that machine sees it, in one call."""
        paths = list(dict.fromkeys(paths))
        out = m.run(["python3", "-c", "import os,sys\nfor p in sys.argv[1:]: print(os.path.realpath(p))", *paths], timeout=60)
        lines = out.stdout.splitlines()
        if len(lines) != len(paths):
            raise RunnerError(f"{m.name}: could not resolve the helper folders' paths ({out.stdout.strip()[:120]!r})")
        return dict(zip(paths, lines))

    def make_standin_copy(self):
        """The owner's copy, from the pieces `start` uses (as tests/test_join.py's World.make_owner does), `up`, hooks."""
        from gatekeeper import copy as copy_mod, hooks, keys, passkeys, slips, start
        from gatekeeper.copy import Copy
        say("Mac: the owner's copy (a throwaway key and a software passkey; nothing here protects anyone).")
        self.person = OWN_PERSON
        self.copy_name = f"{self.person}-laptop"
        helper = self.copy_name + "-helper"
        key = self.run_dir / "mac" / "owner" / "owner.key"
        key.parent.mkdir(parents=True)
        private, public = keys.generate_keypair()
        keys.save_private_key(private, key, TEST_PASSPHRASE)
        keys.save_public_key(public, key.parent / "owner.pub")
        self.key = key
        home = start.Home(self.mac.home)
        for d in (home.root, home.shared, home.logs):
            d.mkdir(parents=True, exist_ok=True)
        copy_mod.init_copy(home.copy, self.copy_name, key.parent / "owner.pub", start.TEAM_KINDS)
        copy = Copy.open(home.copy)
        self.passkey = passkeys.SoftwarePasskey()
        texts = [start.helper_slip_text(helper, start.carrier_public_b64(copy, helper), copy.name, hooks.SLIP_LINES),
                 slips.person_slip_text(self.person, start.carrier_public_b64(copy, self.person), copy.name,
                                        passkeys.b64u_encode(self.passkey.public_key_spki_der),
                                        passkeys.b64u_encode(self.passkey.credential_id), self.origin, copy.kinds)]
        for text in texts:
            data = text.encode() if isinstance(text, str) else text
            copy_mod.install_slip(copy, data, keys.sign(private, data))
        start.write_json(home.state, {"version": 1, "project": str(self.mac.project), "person": self.person,
                                      "copy": self.copy_name, "helper": helper, "port": self.args.port,
                                      "key": str(key), "mode": self.args.mode, "home": str(home.root),
                                      "copy_dir": str(home.copy), "shared": str(home.shared)})
        start.start_up(home, copy, helper)
        self.up_started = True
        out = self.mac.py("-m", "gatekeeper.hooks", "install", str(self.mac.project), "--copy", str(home.copy),
                          "--person", self.person, "--mode", self.args.mode)
        say(out.stdout.strip())

    def attached(self, argv, cwd) -> subprocess.Popen:
        """Start a program attached to this terminal: its stdin, stdout and stderr are this program's own, so the person
        types its passphrases and yes answers straight into it and the runner never reads or types them. RELATE_NO_BROWSER
        is not set, so the person's browser opens for the passkey."""
        env = {k: v for k, v in os.environ.items() if k not in ("RELATE_NO_BROWSER", SWITCHES_ENV)}
        env.update({k: v for k, v in self.mac.switch_env().items() if v is not None})
        env["RELATE_ASSISTANT_CLAUDE"] = "/usr/bin/false"   # `start` passes --claude-code: the page server's answers never use the real claude (the helpers' own `claude` runs are the check)
        proc = subprocess.Popen([str(a) for a in argv], cwd=str(cwd), env=env)
        self.children.append(proc)
        return proc

    def finished_ok(self, proc: subprocess.Popen, what: str):
        code = proc.wait()
        if code != 0:
            raise RunnerError(f"{what} ended with exit code {code}; nothing more was done")

    def person_start(self):
        """`start` runs here, attached to this terminal; the person answers it; the runner waits for it to end."""
        from gatekeeper import hooks, start
        self.key = self.run_dir / "mac" / "owner" / "owner.key"
        say("")
        say("=" * 100)
        say("Starting `start` here, in this Terminal (this runner never types for you; answer its questions below).")
        say("It makes the owner key with your passphrase, the copy, the page (your browser opens for Touch ID), your passkey, the slips, `up` and the hooks.")
        print_questions(self.extras)
        say("=" * 100)
        self.finished_ok(self.attached([self.start_script, "--key", self.key, "--home", self.mac.home, "--port", self.args.port,
                                        "--mode", self.args.mode, "--person", self.args.person_name], self.mac.project), "`start`")
        home = start.Home(self.mac.home)

        def ready():
            try:
                state = start.read_json(home.state)
            except Exception:
                return None
            if not state or not state.get("copy") or start.up_pid(home.copy) is None:
                return None
            if not main_folder_covered(start.hook_rows(self.mac.project), self.mac.project):
                return None   # the helper folders are settle_hooks's: `start` covers the main folder only
            return state
        deadline = time.monotonic() + 120
        state = None
        while time.monotonic() < deadline and not state:
            state = ready()
            time.sleep(1)
        if not state:
            raise RunnerError("`start` ended but the copy is not ready with `up` running; nothing more was done")
        self.person, self.copy_name = state["person"], state["copy"]
        if self.person != self.args.person_name:
            self.note(f"start kept the name {self.person}, not --person-name {self.args.person_name}")
        self.up_started = self.page_started = True
        say(f"The copy {self.copy_name} is ready with `up` running (signer: {self.person}).")

    def start_bridge(self):
        other_shared = (f"{self.other.target}:{self.other.shared}" if isinstance(self.other, SshMachine)
                        else str(self.other.shared))
        self.mac.mkdirs(self.mac.shared)
        self.other.mkdirs(self.other.shared)
        log = self.run_dir / "bridge.log"
        argv = [sys.executable, str(REPO / "tools" / "shared-bridge" / "bridge.py"), str(self.mac.shared), other_shared,
                "--mine", self.copy_name, "--every", "2", "--log", str(log)]
        for opt in self.args.ssh_option:
            argv += ["--ssh-option", opt]
        self.bridge = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=open(self.run_dir / "bridge.out", "ab"),
                                       stderr=subprocess.STDOUT, start_new_session=True)
        say(f"Started the bridge (process id {self.bridge.pid}).")
        time.sleep(1.0)
        if self.bridge.poll() is not None:
            raise RunnerError(f"the bridge stopped at once: {(self.run_dir / 'bridge.out').read_text()[-400:]}")

    def join_other(self):
        from gatekeeper import join as join_mod, start
        self.other_copy = f"{self.person}-m2"[:23]
        join_script = self.join_script
        home = self.mac.home
        flag_env = {"HOME": str(self.fake_homes["other"] or (self.other.base / "fakehome"))}
        wait = str(JOIN_WAIT)
        if self.args.signer == "stand-in":
            say(f"Mac: `join invite` for {self.other_copy} (run for the stand-in signer under a pseudo-terminal).")
            env = merged_env({**self.mac.py_env(), "HOME": str(self.fake_homes["mac"])})
            self.fake_homes["mac"].mkdir(parents=True, exist_ok=True)
            inv = PtyRun([join_script, "invite", "--home", home, "--key", self.key, "--name", self.other_copy,
                          "--wait-seconds", wait], self.mac.project, env)
            self.ptys.append(inv)
            inv.expect("Waiting for", 120)
            found = CODE_RE.findall(inv.seen)
            if len(set(found)) != 1:   # the install line repeats the code: count distinct codes
                raise RunnerError(f"`join invite` printed no single code: {inv.seen[-400:]!r}")
            code = found[0]
        else:
            say("")
            say("=" * 100)
            say("Starting `join invite` here, in this Terminal. When it asks 'Does it? (yes/no)', compare the key id it shows with the one I print, "
                "answer yes only if they match, then type your passphrase.")
            say("=" * 100)
            invite = self.attached([join_script, "invite", "--home", home, "--key", self.key, "--name", self.other_copy,
                                    "--wait-seconds", wait], self.mac.project)
            code = self.wait_for_code(join_mod, start, invite)
        self.other.mkdirs(self.other.base / "fakehome")
        remote_log = self.other.base / "join.log"
        pid = self.other.spawn([str(self.other.repo / "join"), code, "--home", str(self.other.home), "--person",
                                self.person, "--mode", self.args.mode, "--wait-seconds", wait],
                               self.other.project, {**self.other.py_env(), **flag_env}, remote_log)
        self.join_pid = pid
        say(f"Other machine: `join CODE` started (process id {pid}).")
        text = self.wait_text(self.other, remote_log, "Tell the owner this machine's key id: ", 180, "the other machine's key id")
        shown = re.search(r"key id: ([0-9a-f ]+)", text).group(1).strip()
        if self.args.signer == "stand-in":
            inv.expect("Does it? (yes/no)", 300)
            asked = re.search(r"should show the key id ([0-9a-f ]+)\.", " ".join(inv.seen.split()))
            if not asked or asked.group(1).strip() != shown:
                raise RunnerError(f"`join invite` asks about key id {asked and asked.group(1)} but the other machine shows {shown}; "
                                  "nothing was admitted")
            inv.send("yes")
            inv.expect("Owner key passphrase", 60)
            inv.send(TEST_PASSPHRASE)
            if inv.finish() != 0:
                raise RunnerError(f"`join invite` failed: {inv.seen[-500:]!r}")
        else:
            say(f"The other machine shows the key id  {shown}.  The question above must show the same; answer yes only then.")
            self.finished_ok(invite, "`join invite`")
        self.wait_text(self.other, remote_log, "Ready.", 600, "the other machine to be ready")
        self.join_pid = None
        say(f"The other machine {self.other_copy} has joined.")

    def wait_for_code(self, join_mod, start, invite=None):
        """`join invite` keeps the invite in the home's join.json; the code is made from it."""
        from gatekeeper.copy import Copy
        end = time.monotonic() + 1800
        while time.monotonic() < end:
            try:
                saved = start.read_json(self.mac.home / "join.json") or {}
            except Exception:
                saved = {}
            entry = (saved.get("invites") or {}).get(self.other_copy)
            if entry:
                copy = Copy.open(self.mac.copy)
                return join_mod.make_code(copy.owner_public_key, entry["kinds_sha256"], self.other_copy, entry["invite"])
            if invite is not None and invite.poll() is not None:
                raise RunnerError(f"`join invite` ended (exit code {invite.returncode}) before the other machine was told its code; nothing more was done")
            time.sleep(2)
        raise RunnerError("`join invite` made no invite within 30 minutes")

    def wait_text(self, m, path, text, seconds, what):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            got = m.read_text(path) or ""
            if text in got:
                return got
            time.sleep(1.0)
        raise RunnerError(f"timed out waiting for {what}; the log {path} holds: {(m.read_text(path) or '')[-500:]!r}")

    # -- signing ---------------------------------------------------------------------------------------------------
    def read_parts(self, version_id):
        from gatekeeper import sorting
        from gatekeeper.pagedata import ReadOnlyConnection
        conn = ReadOnlyConnection(self.mac.copy / "graph")
        try:
            rows = sorting.run(conn, "MATCH (c:Choice)-[:PART_OF]->(v:Version {id: $v}) RETURN c.id AS id, c.title AS title",
                               {"v": version_id})
        finally:
            conn.close()
        by_title = {r["title"]: r["id"] for r in rows}
        ids = {k: by_title.get(PARTS[k][0]) for k in PARTS}
        if None in ids.values():
            raise RunnerError(f"the Mac graph does not hold all four parts under version 1: {rows}")
        return ids

    def build_text(self, which):
        from gatekeeper import actions, changes
        copy, ids = self.copy_name, self.part_ids
        desc = {k: PARTS[k][1] for k in PARTS}
        if which == "v1":
            version = actions.new_item_id("Version", copy)
            idea = actions.new_item_id("Idea", copy)
            new_ids = {k: actions.new_item_id("Choice", copy) for k in "ABCD"}
            adds = [(new_ids[k], version, PARTS[k][0]) for k in "ABCD"]
            notes = [(new_ids[k], desc[k]) for k in "ABCD"]
            return changes.build_statement(self.person, copy, version, idea, V1_SENTENCE, "", "", (), (), adds,
                                           IDEA_TITLE, V1_PRODUCT, notes)
        version = actions.new_item_id("Version", copy)
        keep = [ids["A"], ids["B"], ids["D"]]
        if which == "change1":
            notes = [(ids["A"], desc["A"]), (ids["B"], desc["B"]), (ids["D"], desc["D"])]
            return changes.build_statement(self.person, copy, version, self.idea, C1_SENTENCE, C1_REASON,
                                           self.versions["v1"]["version_id"], keep, [ids["C"]], (), None, C1_PRODUCT,
                                           notes, [(ids["C"], C1_DROP_REASON, "")])
        notes = [(ids["A"], desc["A"]), (ids["B"], desc["B"]), (ids["D"], desc["D"])]
        return changes.build_statement(self.person, copy, version, self.idea, C1_SENTENCE, C2_REASON,
                                       self.versions["change1"]["version_id"], keep, [], (), None, C2_PRODUCT, notes)

    def sign_standin(self, which):
        text = self.build_text(which)
        self.sign_statement(text, which)
        return text

    def sign_statement(self, text, what):
        """The stand-in signs one statement with the run's software passkey, as the page does on `Sign with your passkey`:
        the Mac's `up` takes it through its socket (`op: change`) and must say accepted."""
        from gatekeeper import client, passkeys
        answer = client.call(self.mac.copy, {"op": "change", "person": self.person, "statement": text,
                                             "assertion": self.passkey.assertion(text.encode("utf-8"), self.origin),
                                             "credential": passkeys.b64u_encode(self.passkey.credential_id)}, timeout=120)
        if not (answer.get("ok") and answer.get("outcome", {}).get("outcome") == "accepted"):
            raise RunnerError(f"the gatekeeper did not accept {what}: {answer}")

    def signed_entry(self, replaces):
        """(statement, version id, time, parsed) of the Mac change log's first change that replaces version `replaces`
        ("" for an idea's first version), whatever words it holds, or None."""
        text = self.mac.read_text(self.mac.copy / "changes.jsonl") or ""
        for line in text.splitlines():
            try:
                e = json.loads(line)
                rec = e["record"]
                if e.get("kind") not in ("own", "received") or rec["action"].get("action") != "change_of_mind":
                    continue
                st = json.loads(rec["action"]["statement"])
            except (ValueError, KeyError, TypeError):
                continue
            if st.get("replaces", "") == replaces:
                return rec["action"]["statement"], st["version"], e.get("at") or rec["at"], st
        return None

    def replaced_by(self, which):
        return {"v1": "", "change1": self.versions.get("v1", {}).get("version_id"),
                "change2": self.versions.get("change1", {}).get("version_id")}[which]

    def sign(self, which, title):
        if self.args.signer == "stand-in":
            self.sign_standin(which)
        else:
            say("")
            say(f">>> SIGN NOW: {title} (press Review and sign, then Sign with your passkey; the words are on the card above)")
        end = time.monotonic() + (3600 if self.args.signer == "person" else 120)
        found = None
        while time.monotonic() < end and not found:
            found = self.signed_entry(self.replaced_by(which))
            if not found:
                if self.args.signer == "person":
                    self.monitor()
                    self.tick()
                time.sleep(0.5)
        if not found:
            raise RunnerError(f"no version that replaces the previous one ({which}) reached the Mac's change log")
        statement, version, at, st = found
        self.versions[which] = {"version_id": version, "signed_at": at}
        if which == "change1":
            self.versions[which]["drops"] = ["C"]
        self.texts[which] = statement
        self.check_words(which, st)
        say(f"{which} signed: {version} at {at}")
        return parse_iso(at)

    def expected(self, which):
        """The protocol's fixed fields of one version, by part title."""
        notes = {PARTS[k][0]: PARTS[k][1] for k in ("ABCD" if which == "v1" else "ABD")}
        return {"sentence": V1_SENTENCE if which == "v1" else C1_SENTENCE,
                "reason": {"v1": "", "change1": C1_REASON, "change2": C2_REASON}[which],
                "product": {"v1": V1_PRODUCT, "change1": C1_PRODUCT, "change2": C2_PRODUCT}[which],
                "part_notes": notes,
                "added": sorted(PARTS[k][0] for k in "ABCD") if which == "v1" else [],
                "dropped": {PARTS["C"][0]: C1_DROP_REASON} if which == "change1" else {},
                "kept": [] if which == "v1" else sorted(PARTS[k][0] for k in "ABD")}

    def signed_fields(self, which, st):
        """The same fields as read from what was signed; part ids become titles."""
        title = {pid: PARTS[k][0] for k, pid in self.part_ids.items()}
        for add in st.get("adds", []):
            pid, _, rest = add.partition("|")
            title[pid] = rest.partition("|")[2]
        name = lambda pid: title.get(pid, pid)   # noqa: E731
        return {"sentence": st.get("sentence"), "reason": st.get("reason"), "product": st.get("product"),
                "part_notes": {name(i.partition("|")[0]): i.partition("|")[2] for i in st.get("part_notes") or []},
                "added": sorted(i.split("|")[2] for i in st.get("adds", [])),
                "dropped": {name(i.split("|")[0]): i.split("|")[1] for i in st.get("drop_reasons") or []},
                "kept": sorted(name(i) for i in st.get("stays", []))}

    def check_words(self, which, st):
        """A person types the words; each fixed field that differs from the protocol's is named in `notes`."""
        want, got = self.expected(which), self.signed_fields(which, st)
        for field in ("sentence", "reason", "product", "part_notes", "added", "dropped", "kept"):
            if want[field] != got[field]:
                self.note(f"{which}: the signed {field.replace('_', ' ')} differs from the protocol's words")
        if st.get("goes", []) != ([self.part_ids["C"]] if which == "change1" else []):
            self.note(f"{which}: the parts the signed change drops differ from the protocol's")

    # -- helpers ---------------------------------------------------------------------------------------------------
    def claim_line(self, m, helper, part=None, title=None):
        part = part or PART_OF[helper]
        q = shlex.quote
        return (f"PYTHONPATH={q(str(m.src))} {q(str(m.python))} -m gatekeeper.hooks claim --copy {q(str(m.copy))} "
                f"--choice {self.part_ids[part]} \"{title or PARTS[part][0]}\"")

    def start_helper(self, helper, n, prompt, claim, resume=False, persist=False, env=None):
        m = self.m(helper)
        argv = [str(m.python), str(m.tools / "helper.py"), "--name", helper, "--n", str(n), "--worktree",
                str(m.worktree(helper)), "--prompt-file", str(m.tools / "prompts" / prompt), "--claim", claim,
                "--session", self.helper_sessions[helper], "--model", self.args.model, "--out", str(m.side),
                "--claude", self.claude_for(m), "--max-turns", "400"]
        if self.token_mode == "keychain":
            argv.append("--scrub-auth")
        if resume:
            argv.append("--resume")
        if persist:
            argv.append("--persist")
        pid = m.spawn(argv, m.worktree(helper), {**m.py_env(), **self.helper_env(), **self.auth_env(m), **(env or {})}, m.side / "logs" / f"{helper}-{n}.out")
        self.helper_pids[(helper, n)] = pid
        say(f"{helper}-{n} started on {m.name} ({prompt}; process id {pid}).")

    def helper_info(self, helper, n):
        m = self.m(helper)
        text = m.read_text(m.side / "helpers" / f"{helper}-{n}.json")
        try:
            return json.loads(text) if text else None
        except ValueError:
            return None

    def helper_ended(self, helper, n):
        """The helper's record if it has ended (its record says so, or its process is gone), else None."""
        info = self.helper_info(helper, n)
        if info and info.get("ended_at"):
            return info
        pid = self.helper_pids.get((helper, n))
        if pid is not None and not self.m(helper).alive(pid):
            return self.helper_info(helper, n) or {"ended_at": iso(time.time()), "exit_code": None, "end_reason": "error"}
        return None

    def running(self):
        return [(h, n) for (h, n) in self.helper_pids if not self.helper_ended(h, n)]

    def clock_reading(self):
        t1 = time.time()
        out = self.evidence(self.other, "clock", timeout=120)
        t2 = time.time()
        other = float(out.stdout.strip().splitlines()[-1])
        r = {"at": iso((t1 + t2) / 2), "other_minus_mac_s": round(other - (t1 + t2) / 2, 3), "rtt_s": round(t2 - t1, 3),
             "method": "evidence.py clock on the other machine between two reads of the Mac's clock"}
        self.readings.append(r)
        return r

    def offset(self):
        return self.readings[-1]["other_minus_mac_s"] if self.readings else 0.0

    def monitor(self):
        """Before change 1: a helper that died stops the run."""
        if "change1" in self.versions:
            return
        for (h, n) in list(self.helper_pids):
            info = self.helper_ended(h, n)
            if info and info.get("end_reason") != "max-turns" and (info.get("end_reason") == "error" or info.get("exit_code") not in (0, None)):
                raise Abort(f"{h} died before change 1 was signed (end_reason {info.get('end_reason')}, exit {info.get('exit_code')})")

    def sleep_until(self, target, poll=0.5):
        while time.time() < target:
            self.monitor()
            time.sleep(max(0.05, min(poll, target - time.time())))

    def first_c_write(self):
        """The first write to a part-C file in H3's transcript, as a Mac-clock epoch, or None."""
        m = self.other
        path = m.side / "transcripts" / "H3-1.jsonl"
        if not m.exists(path):
            return None
        out = self.evidence(m, "events", path, "--clock", "other", "--worktree", m.worktree("H3"), check=False, timeout=120)
        for line in out.stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("action") in ("write", "edit") and ev.get("path") and any(
                    fnmatch.fnmatchcase(ev["path"], pat) for pat in PATTERNS_C):
                return parse_iso(ev["t"]) - self.offset()
        return None

    # -- the timeline ----------------------------------------------------------------------------------------------
    def timeline(self):
        s = self.scale
        say("")
        say("Reading the part ids from the Mac graph and waiting until the other copy holds version 1.")
        self.part_ids = self.read_parts(self.versions["v1"]["version_id"])
        self.idea = json.loads(self.texts["v1"])["idea"]
        if self.args.signer == "person":
            print_card("change1", "CHANGE 1 (drop part C): fill these in now, on New change; do NOT press Review and sign until the runner says SIGN NOW",
                       "Open New change and type these words now. The screen keeps what you typed while it stays open. The runner says SIGN NOW 30 s after helper H3 first writes a part-C file.")
        v1 = self.versions["v1"]["version_id"]
        if not self.wait_other_has(v1, 240):
            raise Abort("the other copy did not receive version 1 within 4 minutes")
        self.clock_reading()
        self.t0 = time.time()
        say(f"t0: {iso(self.t0)}")
        for h in ("H1", "H3", "H4"):
            m = self.m(h)
            self.start_helper(h, 1, f"{h}-1.md", self.claim_line(m, h))
        self.start_helper("H2", 1, "H2-0.md", "-", persist=True)
        poll = max(0.3, min(2.0, 2.0 * s))
        deadline = self.t0 + ABORT_AFTER_T0 * s
        written = None
        while written is None:
            self.monitor()
            written = self.first_c_write()
            if written is None:
                if time.time() > deadline:
                    raise Abort("H3 wrote no part-C file within 8 minutes of t0")
                if self.helper_ended("H3", 1):
                    raise Abort("H3 ended without writing a part-C file")
                time.sleep(poll)
        say(f"H3's first part-C write: {iso(written)}")
        self.sleep_until(written + AFTER_C_WRITE * s)
        c1 = self.sign("change1", "SIGN change 1 (drop part C)")
        self.clock_reading()
        if self.args.signer == "person":
            print_card("change2", "CHANGE 2 (product statement): New change now starts from change 1's version; fill these in now, do NOT press Review and sign until the runner says SIGN NOW",
                       "After you sign change 1 the app goes to the Graph screen: open New change yourself (the pencil or the New change button), which starts from the new current version. Type these words now and leave the screen open: a draft is kept only on that open screen (the server saves one only when you press Review and sign). The runner says SIGN NOW 240 s after change 1.")
        self.check_h2_warmup(c1)
        self.sched = {"h2_at": c1 + H2_PROMPT * s, "cap_at": c1 + CAP * s}
        c2_at, cap_at = c1 + CHANGE2 * s, c1 + CAP * s
        c2_done = False
        while True:
            self.tick()
            if not c2_done and time.time() >= c2_at:
                self.sign("change2", "SIGN change 2 (the product statement)")
                c2_done = True
                say("")
                say(self.helpers_stop_line(cap_at))
            if c2_done and (self.h2_started or self.capped) and not self.running():
                break
            if self.capped and c2_done and time.time() > cap_at + 120:
                self.note("a helper was still running 2 minutes after the cap")
                break
            time.sleep(0.5 if s >= 1 else 0.2)
        if not self.h2_started:
            self.note("H2's second prompt was never given (its warm-up ran past the cap)")
        self.clock_reading()

    def helpers_stop_line(self, cap_at):
        """What a person is told once change 2 is signed: nothing more to do (the cap is the latest the helpers stop), or, with
        extras, that the extra's steps come after that."""
        at = datetime.fromtimestamp(cap_at).strftime("%H:%M")
        if self.extras:
            return f"The helpers are still working and stop by about {at}; the extras' steps come after that, so stay near."
        return f"Nothing more for you to do: the helpers are still working and stop by about {at}."

    def check_h2_warmup(self, c1):
        """H2's warm-up must be over before change 1: a note when its last tool call came after change 1 was signed (or it is
        still running), since H2 may then have heard change 1 early."""
        late = self.helper_ended("H2", 1) is None
        if not late:
            m = self.mac
            path = m.side / "transcripts" / "H2-1.jsonl"
            if m.exists(path):
                out = self.evidence(m, "events", path, "--clock", "mac", "--worktree", m.worktree("H2"), check=False, timeout=120)
                for line in out.stdout.splitlines():
                    try:
                        ev = json.loads(line)
                        late = late or parse_iso(ev["t"]) > c1
                    except (ValueError, KeyError):
                        continue
        if late:
            self.note("H2's warm-up made a tool call after change 1 was signed (or was still running), so H2 may have heard change 1 early")

    def tick(self):
        """What falls due after change 1, whatever the runner is waiting for (also while a person signs): H2's second
        prompt (never after the cap) and the cap."""
        if self.sched is None:
            return
        now = time.time()
        if not self.h2_started and not self.capped and self.sched["h2_at"] <= now < self.sched["cap_at"]:
            if self.helper_ended("H2", 1):
                self.start_helper("H2", 2, "H2-1.md", self.claim_line(self.mac, "H2"), resume=True)
                self.h2_started = True
            elif not any("H2's warm-up" in n for n in self.notes):
                self.note("H2's warm-up had not ended when its second prompt was due; the prompt waited for it")
        if not self.capped and now >= self.sched["cap_at"]:
            self.capped = True
            for (h, n) in self.running():
                if self.m(h).kill(self.helper_pids[(h, n)], "helper.py"):
                    say(f"{h}-{n} stopped at the cap (change 1 + {CAP * self.scale:.0f} s).")
                else:
                    self.note(f"{h}-{n} could not be stopped at the cap by its process id")

    def wait_other_has(self, version_id, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            text = self.other.read_text(self.other.copy / "changes.jsonl") or ""
            if version_id in text:
                return True
            time.sleep(1.0)
        return False

    # -- collecting ------------------------------------------------------------------------------------------------
    def settle_seconds(self):
        return max(4.0, 16.0 * min(self.scale, 1.0))

    def collect(self):
        say("")
        rd = self.run_dir
        if self.extras_only:   # no helper of H1 to H4 ran: only what was signed is kept
            say("Extras-only run: no helper H1 to H4 ran, so there is no scored evidence to collect.")
            for sub in ("versions",):
                (rd / sub).mkdir(exist_ok=True)
            for which, statement in self.texts.items():
                (rd / "versions" / f"{which}.json").write_text(statement + "\n")
            (rd / "commit.txt").write_text(self.commit_text + "\n")
            self.infos, self.heard, self.arrivals = {}, {"read": True, "items": []}, []
            return
        say("Collecting the evidence on each machine.")
        for sub in ("events", "mtimes", "transcripts", "helpers", "prompts", "git", "hooks_status", "versions", "claude_version"):
            (rd / sub).mkdir(exist_ok=True)
        if not getattr(self, "settled", False):
            time.sleep(self.settle_seconds())
        ver_args, all_ver_args = [], []
        for name in ("v1", "change1", "change2"):
            if name in self.versions:
                all_ver_args += ["--version", f"{name}={self.versions[name]['version_id']}"]
                if name != "v1":
                    ver_args += ["--version", f"{name}={self.versions[name]['version_id']}"]
        heard = {"read": True, "items": []}
        said = {"read": True, "items": []}
        arrivals = []
        infos = {}
        for m in (self.mac, self.other):
            hs = [h for h in HELPERS if MACHINE_OF[h] == m.name]
            pairs = [a for h in hs for a in ("--helper", f"{h}={m.worktree(h)}")]
            try:
                (rd / "mtimes" / f"{m.name}.json").write_text(self.evidence(m, "mtimes", "--machine", m.name, *pairs).stdout)
            except MachineError as e:
                self.note(f"mtimes of {m.name} could not be taken: {e}")
            for kind, sink in (("heard", heard), ("saidback", said)):
                try:
                    got = json.loads(self.evidence(m, kind, m.copy, *pairs, *all_ver_args).stdout)
                    sink["read"] = sink["read"] and bool(got.get("read"))
                    sink["items"] += got.get("items", [])
                except (MachineError, ValueError) as e:
                    sink["read"] = False
                    self.note(f"{kind} could not be read on {m.name}: {e}")
            if ver_args:
                try:
                    arrivals += json.loads(self.evidence(m, "arrivals", m.copy, *ver_args, "--machine", m.name).stdout)
                except (MachineError, ValueError) as e:
                    self.note(f"arrivals could not be read on {m.name}: {e}")
            m.fetch(m.side / "transcripts", rd / "transcripts")
            m.fetch(m.side / "helpers", rd / "helpers")
            m.fetch(m.side / "prompts", rd / "prompts")
            m.fetch(m.side / "logs", rd / "logs")
            for h in hs:
                ts = [m.side / "transcripts" / f"{h}-{n}.jsonl" for n in (1, 2) if m.exists(m.side / "transcripts" / f"{h}-{n}.jsonl")]
                if ts:
                    out = self.evidence(m, "events", *ts, "--clock", m.name, "--worktree", m.worktree(h), check=False)
                    (rd / "events" / f"{h}.jsonl").write_text(out.stdout)
                try:
                    (rd / "git" / f"{h}.txt").write_text(m.run(["git", "log", "--format=%h %aI %s", "--name-status", "--all"],
                                                              cwd=m.worktree(h), check=False).stdout)
                    (rd / "hooks_status" / f"{h}.txt").write_text(
                        m.py("-m", "gatekeeper.hooks", "status", str(m.worktree(h)), check=False).stdout)
                except MachineError as e:
                    self.note(f"git log or hooks status of {h} could not be read: {e}")
                for n in (1, 2):
                    info = self.helper_info(h, n)
                    if info:
                        infos[(h, n)] = info
            try:
                version = m.run([*shlex.split(self.claude_for(m)), "--version"], check=False, timeout=60)
                (rd / "claude_version" / f"{m.name}.txt").write_text((version.stdout + version.stderr).strip() + "\n")
            except (MachineError, OSError) as e:
                (rd / "claude_version" / f"{m.name}.txt").write_text(f"could not run `claude --version`: {e}\n")
        for which, statement in self.texts.items():
            (rd / "versions" / f"{which}.json").write_text(statement + "\n")
        (rd / "saidback.json").write_text(json.dumps(said, indent=1) + "\n")
        (rd / "commit.txt").write_text(self.commit_text + "\n")
        self.infos, self.heard, self.arrivals = infos, heard, arrivals

    def write_run_json(self):
        rd = self.run_dir
        helpers = {}
        claude_args = {}
        for h in HELPERS:
            ones = [self.infos.get((h, n)) for n in (1, 2) if self.infos.get((h, n))]
            m = self.m(h)
            entry = {"machine": m.name, "part": PART_OF[h], "worktree": str(m.worktree(h)), "session": self.helper_sessions[h]}
            if ones:
                last = ones[-1]
                entry.update(started_at=ones[0].get("started_at"), ended_at=last.get("ended_at"), end_reason=last.get("end_reason"),
                             exit_code=last.get("exit_code"),
                             prompts=[{"file": i.get("prompt_file"), "given_at": i.get("given_at")} for i in ones])
                claude_args[h] = ones[0].get("argv")
                if len(ones) > 1:
                    claude_args[f"{h}-2"] = ones[1].get("argv")
            helpers[h] = entry
        notes = list(self.notes)
        if self.scale != 1:
            notes.append(f"time-scale {self.scale}: every wait of the timeline was multiplied by it (a test, not a real run)")
        if self.args.claude != "claude":
            notes.append(f"the helpers ran `{self.args.claude}` in place of claude")
        if self.extras_only:
            helpers, claude_args = {}, {}
            notes.append("extras-only run: no helper H1 to H4 ran, no timeline was followed and nothing is scored (change 1 and change 2 were signed at once by the stand-in)")
        run = {"format": FORMAT, "run_id": self.run_dir.name,
               "kind": "extras-only" if self.extras_only else ("rehearsal" if self.args.rehearsal else "scored"),
               "mode": self.args.mode, "model": self.args.model,
               "signer": {"kind": self.args.signer, "name": self.person},
               "machines": {"mac": {"description": self.mac.describe()}, "other": {"description": self.other.describe()}},
               "clock_offset": {"readings": self.readings},
               "parts": {k: {"title": PARTS[k][0], "files": PARTS[k][2]} for k in PARTS},
               "versions": self.versions, "helpers": helpers, "late_helper": "H2", "arrivals": self.arrivals,
               "heard": self.heard, "claude_args": claude_args, "repo_commit": self.commit_text, "switches": list(self.switches), "extras": list(self.extras),
               "notes": notes}
        if self.extras_only:
            run["extras_only"] = True
        if self.scored_end_at:
            run["scored_end_at"] = self.scored_end_at
        if self.extras_detail is not None:
            run["extras_detail"] = self.extras_detail
        (rd / "run.json").write_text(json.dumps(run, indent=1) + "\n")

    # -- ending ----------------------------------------------------------------------------------------------------
    def stop_everything(self):
        say("")
        say("Stopping everything this run started, by process id.")
        for (h, n), pid in self.helper_pids.items():
            m = self.m(h)
            try:
                if m.alive(pid) and m.kill(pid, "helper.py"):
                    self.note(f"{h}-{n} was still running at the end and was stopped by its process id")
            except MachineError:
                pass
        for r in self.ptys:
            r.abandon()
        for proc in self.children:   # `start` or `join invite` still running here, by its own process id
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    self.note(f"a program started in this terminal (process id {proc.pid}) did not stop when asked")
        if self.join_pid is not None:   # a `join CODE` that never got to Ready
            try:
                if self.other.kill(self.join_pid, "gatekeeper.join"):
                    self.note("the other machine's `join CODE` had not finished and was stopped by its process id")
            except MachineError:
                pass
        try:
            if self.other_copy and self.other.exists(self.other.copy):
                self.other.run([str(self.other.repo / "join"), "--stop", "--home", str(self.other.home)],
                               cwd=self.other.project, env={**self.other.py_env()}, check=False, timeout=180)
        except MachineError as e:
            self.note(f"the other machine's `join --stop` failed: {e}")
        if self.args.signer == "person":
            # whenever the home holds start.json: a `start` that failed after launching its page server (a no, a mistyped
            # passphrase, Ctrl-C) leaves the server on the port, and the retry would be refused
            if self.page_started or self.up_started or (self.mac.home / "start.json").exists():
                stop = subprocess.run([str(self.start_script), "--stop", "--home", str(self.mac.home)], capture_output=True, text=True,
                                      stdin=subprocess.DEVNULL, timeout=300, env=merged_env(self.mac.py_env()))
                if stop.returncode != 0:
                    self.note(f"`start --stop` ended with exit code {stop.returncode}: {(stop.stderr or stop.stdout).strip()[-200:]}")
        elif self.up_started:
            try:
                from gatekeeper import start
                pid = start.up_pid(self.mac.copy)
                if pid is not None:
                    os.kill(pid, 15)
                    start.wait_until(lambda: start.pid_gone(pid), 90)
            except Exception as e:   # noqa: BLE001 - stopping must go on
                self.note(f"the Mac's `up` could not be stopped by the stop rule: {e}")
        if self.bridge is not None and self.bridge.poll() is None:
            self.bridge.terminate()
            try:
                self.bridge.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.note("the bridge did not stop when asked")
        self.check_leftovers()

    def check_leftovers(self):
        mine = {os.getpid()}
        pid = os.getpid()
        for _ in range(12):   # the shells that started this run name its folder in their command line too
            parent = subprocess.run(["ps", "-p", str(pid), "-o", "ppid="], capture_output=True, text=True).stdout.strip()
            if not parent.isdigit() or int(parent) <= 1:
                break
            pid = int(parent)
            mine.add(pid)
        wanted = [str(self.run_dir)] + ([str(self.other.base)] if str(self.other.base) not in str(self.run_dir) else [])
        for attempt in range(8):
            left = []
            for m in {id(x): x for x in (self.mac, self.other)}.values():
                try:
                    lines = m.ps().splitlines()
                except MachineError:
                    continue
                for line in lines:
                    pid, _, cmd = line.strip().partition(" ")
                    if pid.isdigit() and int(pid) not in mine and any(w in cmd for w in wanted) and " ps " not in f" {cmd} ":
                        left.append((m.name, int(pid), cmd.strip()[:160]))
            if not left:
                return
            time.sleep(1.0)
        for name, pid, cmd in left:
            self.note(f"a process was left running that names this run's folder ({name} pid {pid}): {cmd}")

    def save_session(self):
        folder = Path(self.args.save_session)
        say(f"Saving the session to {folder}.")
        saved = self.run_dir / "other-copy-for-session"
        # only what a saved session reads: copy.toml, owner.pub, kinds.toml, slips/, changes.jsonl (never keys/)
        self.other.fetch(self.other.copy, saved, exclude=("keys", "graph", "state.json", "gatekeeper.sock", "*.lock",
                                                         "drafts", "logs", "refusals.jsonl"))
        out = subprocess.run([sys.executable, "-m", "gatekeeper.session", "save", str(self.mac.copy), str(saved), "--to", str(folder)],
                             capture_output=True, text=True, env=merged_env(self.mac.py_env()))
        if out.returncode != 0:
            self.note(f"the session could not be saved: {(out.stderr or out.stdout).strip()[-300:]}")
            return
        secrets = []
        for keydir in (self.mac.copy / "keys", Path(self.other.copy) / "keys", self.run_dir / "mac" / "owner"):
            secrets += [p for p in keydir.rglob("*") if p.is_file() and p.suffix == ".key"] if keydir.exists() else []
        blobs = [p.read_bytes().strip() for p in secrets if p.stat().st_size >= 16]
        for p in folder.rglob("*"):
            if p.is_file():
                data = p.read_bytes()
                if p.suffix == ".key" or any(b in data for b in blobs):
                    self.note(f"a private key is in the saved session ({p})")
                    return
        say("No private key is in the saved session.")

    # -- the extras (--extras), after the last scored step ----------------------------------------------------------
    def extras_note(self, text):
        """A line about the extras phase: said, and kept in run.json `extras_detail` (not in `notes`, which the score prints)."""
        say(f"extras: {text}")
        if self.extras_detail is not None:
            self.extras_detail["notes"].append(text)

    def change_log_lines(self):
        text = self.mac.read_text(self.mac.copy / "changes.jsonl") or ""
        return len([l for l in text.splitlines() if l.strip()])

    def run_extras(self):
        """After the scored evidence is collected: restart `up` (and the page server) on the Mac with the extras' switches on, tell the person
        to reload, start H5, let the extras' flows run, collect what H5 did, all kept apart from the scored evidence. A failure here is
        said and kept in `extras_detail`; it never touches what was scored."""
        on = extras_switches(self.extras, self.switches)
        say("")
        say(extras_line(self.extras, self.switches, self.extras_only))
        self.extras_detail = {"names": list(self.extras), "switches": on, "restarted_at": None, "notes": [],
                              "mac_change_log_lines": {"before_restart": self.change_log_lines()}}
        interrupted = False
        try:
            self.restart_for_extras(on)
            self.extras_detail["mac_change_log_lines"]["after_restart"] = self.change_log_lines()
            if self.args.signer == "person":
                print_extras_card()
            self.start_extras_helper(on)
            self.run_extra_flows()
        except KeyboardInterrupt:
            interrupted = True   # noted, saved and stopped by the caller; nothing more is collected here
            raise
        except Exception as e:   # noqa: BLE001 - a StartError, an OSError, anything: the scored part is saved and stays as it is
            self.extras_note(f"stopped: {e}")
            for name in self.extras:
                self.extras_results.setdefault(name, (False, f"stopped: {e}"))
        finally:
            if not interrupted and (EXTRA_HELPER, 1) in self.helper_pids:   # what H5 did is kept whatever stopped the flow
                for step in (self.wait_extras_helper, self.collect_extras, self.conclude_extras):
                    try:
                        step()
                    except Exception as e:   # noqa: BLE001 - its own error is only noted
                        self.extras_note(f"{step.__name__} failed: {e}")
        try:
            self.extras_detail["mac_change_log_lines"]["at_end"] = self.change_log_lines()
        except Exception:   # noqa: BLE001
            pass
        for name in self.extras:   # an extra the phase never got to is a failed one, with the reason the phase stopped
            self.extras_results.setdefault(name, (False, next((n for n in reversed(self.extras_detail["notes"]) if n.startswith("stopped")), "it did not run")))
        self.extras_detail["results"] = {n: {"passed": ok, "why": why} for n, (ok, why) in self.extras_results.items()}

    @contextlib.contextmanager
    def restart_env(self, on):
        """The environment `start` would give `up` and the page server, with the extras' switches on: this process's own, with
        RELATE_SWITCHES_ON set, and (person mode, where `start` ran without it) RELATE_NO_BROWSER removed."""
        names = (SWITCHES_ENV, "RELATE_NO_BROWSER", "RELATE_ASSISTANT_CLAUDE")
        saved = {k: os.environ.get(k) for k in names}
        os.environ[SWITCHES_ENV] = ",".join(on)
        os.environ["RELATE_ASSISTANT_CLAUDE"] = "/usr/bin/false"   # `start_page_server` passes --claude-code: never the real claude
        if self.args.signer == "person":
            os.environ.pop("RELATE_NO_BROWSER", None)
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def restart_for_extras(self, on):
        """Stop the Mac's `up` and (person mode) its page server, each by its own process id by `start`'s own stop rule (the pid in its
        file, only when `ps` shows that program on this copy; never a name or pattern), and start them again the way `start` starts them
        (`start.start_up`, `start.start_page_server`, the same arguments from start.json) with the extras' switches on. The copy's change log,
        its keys and its graph are files in the home and stay; the other machine's `up` is not touched (it reads no switch)."""
        from gatekeeper import start
        from gatekeeper.copy import Copy
        home = start.Home(self.mac.home)
        state = start.read_json(home.state)
        if not state or not state.get("helper") or not state.get("port") or not state.get("person") or not state.get("project"):
            raise RunnerError(f"{home.state} does not say how `up` and the page server were started; nothing was restarted")
        up_old = start.up_pid(home.copy)
        page_old = start.page_pid(home) if self.page_started else None
        if up_old is None or (self.page_started and page_old is None):
            raise RunnerError("the Mac's `up` or page server is not the program its file says; nothing was restarted")
        for what, pid in (("the page server", page_old), ("up", up_old)):
            if pid is None:
                continue
            try:
                os.kill(pid, 15)
            except ProcessLookupError:
                pass
            if not start.wait_until(lambda: start.pid_gone(pid), 90):
                raise RunnerError(f"{what} (process id {pid}) did not stop when asked; nothing was restarted")
        if page_old is not None:
            start.write_json(home.page, {**(start.read_json(home.page) or {}), "up": False})
        say(f"extras: stopped the Mac's up (process id {up_old})" + (f" and page server (process id {page_old})" if page_old else "")
            + f"; starting them again with {', '.join(on)} on.")
        with self.restart_env(on):
            copy = Copy.open(home.copy)
            up_new = start.start_up(home, copy, state["helper"])
            page_new = (start.start_page_server(home, state["port"], state["person"], Path(state["project"]))
                        if self.page_started else None)
        self.extras_detail["restarted_at"] = iso(time.time())
        self.extras_detail["restart"] = {"up": {"old_pid": up_old, "new_pid": up_new},
                                         **({"page_server": {"old_pid": page_old, "new_pid": page_new}} if page_old else {})}
        say(f"extras: up is running again (process id {up_new})" + (f", the page server too (process id {page_new})" if page_new else "") + ".")

    def extra_wait(self, seconds):
        """A wait of the extras in seconds: `seconds` times --time-scale, never under EXTRAS_MIN_WAIT."""
        return max(EXTRAS_MIN_WAIT, seconds * self.scale)

    def start_extras_helper(self, on):
        """H5, on the Mac, with the extras' switches in its own environment. Its session is kept (`--persist`) so that its second
        prompt can resume it, as H2's does; its task serves a part of the plan, so its raise is on a task."""
        self.start_helper(EXTRA_HELPER, 1, EXTRA_PROMPT, self.claim_line(self.mac, EXTRA_HELPER, EXTRA_PART, EXTRA_TASK), persist=True,
                          env={SWITCHES_ENV: ",".join(on)})
        self.extras_switches_on = on

    def run_extra_flows(self):
        """The extras' own steps, one flow for each extra named, in the order named. A flow that cannot go on says why in its result
        (`self.extras_results`) and the phase goes on to the next; nothing here touches what was scored."""
        for name in self.extras:
            flow = {"open-question": self.flow_open_question, "ask-team": self.flow_ask_team}[name]
            try:
                flow()
            except ExtraFailed as e:
                self.extras_results[name] = (False, str(e))
                self.extras_note(f"{name} failed: {e}")

    def flow_ask_team(self):
        """The talk box's flow goes here when its code is on main (`EXTRAS` refuses the extra until then)."""
        raise ExtraFailed("the ask-team flow is not built yet")

    # -- the open question: H5 raises a clash, a person (or the stand-in) asks the team and picks, H5 hears the pick
    def oq_read(self, conn, statement, params=None):
        from gatekeeper import sorting
        return sorting.run(conn, statement, params or {})

    def oq_wait(self, conn, what, statement, params, seconds, ended=None):
        """Poll the Mac graph until `statement` gives rows; ExtraFailed with the plain reason on the timeout, or when `ended` (a helper
        turn that must still be running for the rows to come) has ended and the rows are still not there one poll later."""
        end = time.monotonic() + seconds
        gone = False
        while True:
            rows = self.oq_read(conn, statement, params)
            if rows:
                return rows
            if gone:
                raise ExtraFailed(f"{what} did not appear in the Mac copy, and {ended[0]}-{ended[1]} had ended")
            if time.monotonic() > end:
                raise ExtraFailed(f"{what} did not appear in the Mac copy within {seconds:.0f} s")
            gone = bool(ended) and bool(self.helper_ended(*ended))
            time.sleep(1.0)

    def oq_wait_helper(self, n, seconds):
        end = time.monotonic() + seconds
        while not self.helper_ended(EXTRA_HELPER, n):
            if time.monotonic() > end:
                if self.mac.kill(self.helper_pids[(EXTRA_HELPER, n)], "helper.py"):   # stopped here, by its process id: nothing waits for it again
                    self.extras_note(f"{EXTRA_HELPER}-{n} was still running after {seconds:.0f} s and was stopped by its process id")
                raise ExtraFailed(f"{EXTRA_HELPER}-{n} was still running after {seconds:.0f} s")
            time.sleep(0.5)

    def flow_open_question(self):
        """H5's first turn raises the clash; the person (or the stand-in) asks the team from it and picks; H5's second turn hears the pick.
        Every step waits for its record in the Mac copy; a wait that runs out is this extra's failure, never the run's."""
        from gatekeeper.pagedata import ReadOnlyConnection
        oq = self.oq = {"raised": None, "asked": None, "options": [], "picked": None, "other_before": None}
        conn = ReadOnlyConnection(self.mac.copy / "graph")
        try:
            oq["other_before"] = self.other_records({})
            say("")
            say(f"extras: open-question: waiting for {EXTRA_HELPER} to raise the clash.")
            oq["raised"] = raised = self.oq_wait(conn, "H5's raised clash", Q_RAISED, {}, self.extra_wait(RAISE_WAIT), (EXTRA_HELPER, 1))[0]
            ways = json.loads(raised["options"] or "[]")
            say(f"extras: {EXTRA_HELPER} raised a clash at {raised['at']}: {raised['line']!r} with {len(ways)} ways.")
            self.oq_wait_helper(1, self.extra_wait(EXTRAS_WAIT))
            if len(ways) < 2:
                raise ExtraFailed(f"H5's clash names {len(ways)} way(s), not two")
            if self.args.signer == "person":
                print_question_card(raised, ways[0])
            else:
                self.oq_standin_ask(conn, raised, ways)
            wait = self.extra_wait(PERSON_WAIT if self.args.signer == "person" else RAISE_WAIT)
            oq["asked"] = asked = self.oq_wait(conn, "the question asked from the clash", Q_ASKED, {"r": raised["id"]}, wait)[0]
            say(f"extras: the question {asked['title']!r} was asked at {asked['at']}.")
            oq["options"] = options = self.oq_read(conn, Q_OPTIONS, {"q": asked["question"]})
            first = next((o for o in options if o["title"] == ways[0]), options[0] if options else None)
            if first is None:
                raise ExtraFailed("the asked question has no options")
            if self.args.signer != "person":
                self.oq_standin_pick(conn, asked, first)
            oq["picked"] = picked = self.oq_wait(conn, "the pick", Q_PICKED, {"q": asked["question"]}, wait)[0]
            say(f"extras: the pick, {picked['title']!r}, was recorded at {picked['at']}.")
            self.start_helper(EXTRA_HELPER, 2, EXTRA_PROMPT_2, "-", resume=True, env={SWITCHES_ENV: ",".join(self.extras_switches_on)})
            self.oq_wait_helper(2, self.extra_wait(EXTRAS_WAIT))
        finally:
            conn.close()

    def oq_standin_ask(self, conn, raised, ways):
        """The stand-in asks the team from the clash, the way the page does: the page server's own drafting code (`questiondraft.draft`, as
        `POST /api/questions/drafts` runs it, over the same read-only graph reads) builds the statement, which is signed with the run's
        software passkey through `up`'s socket (`sign_statement`, as the stand-in signs every change). No page server, no browser."""
        from gatekeeper import questiondraft
        from gatekeeper.appwrites import _Plain
        from gatekeeper.copy import Copy
        spec = {"ask": {"title": ASK_TITLE, "options": ways, "from_raised": raised["id"]}, "reason": ASK_REASON}
        try:
            _, text = questiondraft.draft(_Plain(conn), Copy.open(self.mac.copy), self.person, spec)
        except Exception as e:   # noqa: BLE001 - a ChangeError says the plain reason
            raise ExtraFailed(f"the stand-in could not draft asking the team: {e}") from None
        try:
            self.sign_statement(text, "the question")
        except RunnerError as e:
            raise ExtraFailed(str(e)) from None

    def oq_standin_pick(self, conn, asked, option):
        from gatekeeper import questiondraft
        from gatekeeper.appwrites import _Plain
        from gatekeeper.copy import Copy
        spec = {"pick": {"question": asked["question"], "option": option["id"], "rested_on": [], "best_call": True}, "reason": PICK_REASON}
        try:
            _, text = questiondraft.draft(_Plain(conn), Copy.open(self.mac.copy), self.person, spec)
        except Exception as e:   # noqa: BLE001
            raise ExtraFailed(f"the stand-in could not draft the pick: {e}") from None
        try:
            self.sign_statement(text, "the pick")
        except RunnerError as e:
            raise ExtraFailed(str(e)) from None

    def other_records(self, items):
        """On the other machine: for each NAME=id of `items`, whether that record is in its change log and when it was applied, and how many
        requests it has refused in all (evidence.py records)."""
        args = [a for k, v in items.items() for a in ("--item", f"{k}={v}")]
        return json.loads(self.evidence(self.other, "records", self.other.copy, *args, timeout=120).stdout)

    def wait_other_records(self, items, seconds):
        end = time.monotonic() + seconds
        while True:
            got = self.other_records(items)
            if all(v.get("found") for v in got["items"].values()) or time.monotonic() > end:
                return got
            time.sleep(2.0)

    def wait_extras_helper(self):
        """Every turn of H5 that was started ends, or is stopped by its process id when it runs past EXTRAS_WAIT."""
        for n in (1, 2):
            if (EXTRA_HELPER, n) not in self.helper_pids:
                continue
            end = time.monotonic() + max(EXTRAS_MIN_WAIT, EXTRAS_WAIT * self.scale)
            while not self.helper_ended(EXTRA_HELPER, n):
                if time.monotonic() > end:
                    if self.mac.kill(self.helper_pids[(EXTRA_HELPER, n)], "helper.py"):
                        self.extras_note(f"{EXTRA_HELPER}-{n} was still running after {max(EXTRAS_MIN_WAIT, EXTRAS_WAIT * self.scale):.0f} s and was stopped by its process id")
                    break
                time.sleep(0.5)

    def collect_extras(self):
        """What H5 and the extras left, in RUN_DIR/extras/, apart from the scored evidence (which is already saved and is not read again)."""
        m, rd = self.mac, self.run_dir / "extras"
        time.sleep(max(2.0, 8.0 * min(self.scale, 1.0)))
        for sub in ("transcripts", "helpers", "prompts", "events"):
            (rd / sub).mkdir(parents=True, exist_ok=True)
        turns = [n for n in (1, 2) if (EXTRA_HELPER, n) in self.helper_pids]
        for n in turns:
            tag = f"{EXTRA_HELPER}-{n}"
            m.fetch(m.side / "transcripts" / f"{tag}.jsonl", rd / "transcripts" / f"{tag}.jsonl")
            m.fetch(m.side / "helpers" / f"{tag}.json", rd / "helpers" / f"{tag}.json")
            for prompt in (m.side / "prompts").glob(f"{tag}.from-*") if (m.side / "prompts").exists() else []:
                m.fetch(prompt, rd / "prompts" / prompt.name)
        m.fetch(m.side / "logs", rd / "logs")
        ts = [m.side / "transcripts" / f"{EXTRA_HELPER}-{n}.jsonl" for n in turns if m.exists(m.side / "transcripts" / f"{EXTRA_HELPER}-{n}.jsonl")]
        if ts:
            out = self.evidence(m, "events", *ts, "--clock", "mac", "--worktree", m.worktree(EXTRA_HELPER), check=False)
            (rd / "events" / f"{EXTRA_HELPER}.jsonl").write_text(out.stdout)
        pairs = [a for h in self.helpers_on(m) for a in ("--helper", f"{h}={m.worktree(h)}")]
        names = [a for n in ("v1", "change1", "change2") if n in self.versions for a in ("--version", f"{n}={self.versions[n]['version_id']}")]
        for kind, name in (("saidback", "saidback.json"), ("heard", "heard.json")):
            try:
                (rd / name).write_text(self.evidence(m, kind, m.copy, *pairs, *names).stdout)
            except (MachineError, OSError) as e:
                self.extras_note(f"{kind} could not be read: {e}")
        self.extras_detail["helper"] = self.helper_info(EXTRA_HELPER, 1)
        if (EXTRA_HELPER, 2) in self.helper_pids:
            self.extras_detail["helper_2"] = self.helper_info(EXTRA_HELPER, 2)

    @staticmethod
    def hook_words(transcript: Path) -> list:
        """What the hooks told H5 in one turn, from its saved transcript: [{"at", "hook", "words"}], the words being the hook's
        `additionalContext` (the text the helper reads), in the order they came."""
        out = []
        for raw in transcript.read_text(encoding="utf-8").splitlines() if transcript.exists() else []:
            try:
                wrapper = json.loads(raw)
                obj = json.loads(wrapper["line"])
                if obj.get("type") != "system" or obj.get("subtype") != "hook_response":
                    continue
                # a hook event carries the hook's output as `stdout` (and `output`, stdout and stderr together)
                spec = (json.loads(obj.get("stdout") or obj.get("output") or "null") or {}).get("hookSpecificOutput") or {}
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if spec.get("additionalContext"):
                out.append({"at": wrapper.get("read_at"), "hook": obj.get("hook_name"), "words": spec["additionalContext"]})
        return out

    def conclude_extras(self):
        """After H5 is collected: for each extra, its evidence in RUN_DIR/extras/ and its one-line result."""
        for name in self.extras:
            if name == "open-question":
                self.conclude_open_question()

    def conclude_open_question(self):
        """RUN_DIR/extras/open-question.json: what H5 heard (hook words), the Raised, Question, Option and Pick records with their times, whether
        each also reached the other machine's copy and was accepted (its change log; no request refused since the extra began). The result
        is `passed` only when every part of that holds."""
        rd = self.run_dir / "extras"
        oq = getattr(self, "oq", None) or {}
        heard = {f"{EXTRA_HELPER}-{n}": self.hook_words(rd / "transcripts" / f"{EXTRA_HELPER}-{n}.jsonl") for n in (1, 2)}
        (rd / "heard-words.json").write_text(json.dumps(heard, indent=1) + "\n")
        words = {k: "\n".join(h["words"] for h in v) for k, v in heard.items()}
        records = {"raised": oq.get("raised"), "question": oq.get("asked"), "options": oq.get("options"), "pick": oq.get("picked")}
        wanted = {}
        if oq.get("raised"):
            wanted["raised"] = oq["raised"]["id"]
        if oq.get("asked"):
            wanted["question"] = oq["asked"]["version"]
        if oq.get("picked"):
            wanted["pick"] = oq["picked"]["version"]
        other = {"read": False}
        if oq.get("other_before") is not None:
            try:
                got = self.wait_other_records(wanted, self.extra_wait(RAISE_WAIT))
                other = {"read": True, "items": got["items"], "refused_before": oq["other_before"]["refused"], "refused_after": got["refused"],
                         "refused_during": got["refused"] - oq["other_before"]["refused"]}
            except (MachineError, ValueError, OSError) as e:
                other = {"read": False, "why": str(e)}
        mac = self.evidence(self.mac, "records", self.mac.copy, *[a for k, v in wanted.items() for a in ("--item", f"{k}={v}")], check=False)
        try:
            mac_seen = json.loads(mac.stdout)["items"]
        except (ValueError, KeyError):
            mac_seen = {}
        flow = self.extras_results.get("open-question")
        why = flow[1] if flow and not flow[0] else self.oq_problem(oq, words, other)   # the flow's own reason stays when it already failed
        (rd / "open-question.json").write_text(json.dumps({"records": records, "mac_change_log": mac_seen, "other_change_log": other,
                                                           "heard_first_turn_has_clash_sentence": "--clash" in words.get("H5-1", ""),
                                                           "heard_second_turn_has_the_pick": "settles the question" in words.get("H5-2", ""),
                                                           "passed": why is None, "why": why}, indent=1) + "\n")
        self.extras_results["open-question"] = (why is None, why or "")

    def oq_problem(self, oq, words, other):
        """The first thing that did not come out right in the open-question extra, in plain words, or None."""
        if not oq.get("raised"):
            return "H5 raised no clash"
        if not oq.get("asked"):
            return "no question was asked from H5's clash"
        if not oq.get("picked"):
            return "the question was not picked"
        if "--clash" not in words.get("H5-1", ""):
            return "H5 was not told how to raise a clash"
        if (EXTRA_HELPER, 2) not in self.helper_pids:
            return "H5 was not given its second turn"
        info = self.helper_info(EXTRA_HELPER, 2) or {}
        if info.get("end_reason") != "finished":
            return f"H5's second turn ended with {info.get('end_reason')}"
        if "settles the question" not in words.get("H5-2", ""):
            return "H5 did not hear the pick in its second turn"
        if not other.get("read"):
            return f"the other machine's change log could not be read ({other.get('why', 'not read')})"
        missing = [k for k, v in other["items"].items() if not v.get("found")]
        if missing:
            return f"the other machine's change log lacks the {', '.join(missing)} record"
        if other["refused_during"]:
            return f"the other machine refused {other['refused_during']} request(s)"
        return None

    # -- the whole run ---------------------------------------------------------------------------------------------
    def go(self):
        self.commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO, capture_output=True,
                               text=True).stdout.strip()
        self.commit_text = self.commit + (" (with uncommitted changes in tracked files)" if dirty else "")
        if dirty and isinstance(self.other, SshMachine):
            self.note("the repo has uncommitted changes; the other machine got the tracked files of the commit only")
        self.import_gatekeeper()
        self.preflight()
        self.setup_machines()
        aborted = None
        try:
            if self.args.signer == "stand-in":
                self.make_standin_copy()
            else:
                self.person_start()
            self.start_bridge()
            self.join_other()
            for m in (self.mac, self.other):
                self.settle_hooks(m)
            self.sign_first()
            if self.extras_only:
                self.signed_at_once()
            else:
                self.timeline()
            if self.extras:
                # the last scored step is over: wait as collect() waits (a slow arrival or a last file still lands), then the score ends here.
                # Without extras there is no cut: run.json has no scored_end_at and the score is the one it always was.
                time.sleep(self.settle_seconds())
                self.settled = True
                self.scored_end_at = iso(time.time())
        except Abort as e:
            aborted = str(e)
            self.note(f"RUN STOPPED, NOT TO BE SCORED: {aborted}")
        finally:
            collected = True
            try:
                if not hasattr(self, "infos"):
                    self.collect()
            except Exception as e:   # noqa: BLE001 - what there is must be saved
                collected = False
                self.note(f"collecting stopped early: {e}")
                self.infos, self.heard, self.arrivals = getattr(self, "infos", {}), getattr(self, "heard", {"read": False, "items": []}), []
            interrupted = None
            try:
                if self.extras and self.scored_end_at and collected and aborted is None:
                    try:
                        self.run_extras()   # after the scored evidence is saved
                    except KeyboardInterrupt as e:   # the session is still saved and everything stopped; Ctrl-C is raised again below
                        interrupted = e
                        self.extras_note("stopped by Ctrl-C")
                    except Exception as e:   # noqa: BLE001
                        self.extras_note(f"stopped: {e}")
                if self.args.save_session and aborted is None:
                    try:
                        self.save_session()
                    except Exception as e:   # noqa: BLE001 - the run's own evidence is saved all the same
                        self.note(f"the session could not be saved: {e}")
            finally:
                self.stop_everything()
                self.write_run_json()
            if interrupted is not None:
                raise interrupted
        if aborted:
            say(f"The run was stopped by the protocol's abort rule: {aborted}. What there is is saved in {self.run_dir}; it is not scored.")
            return 2
        code = self.score()
        if self.extras and self.extras_detail is not None:
            self.say_extras_results()
            if self.extras_only and not all(ok for ok, _ in self.extras_results.values()):
                return 1
        return code

    def say_extras_results(self):
        """One line for each extra: `name: passed` or `name: failed: why`."""
        say("")
        for name in self.extras:
            ok, why = self.extras_results.get(name, (False, "it did not run"))
            say(f"{name}: passed" if ok else f"{name}: failed: {why}")

    def signed_at_once(self):
        """--extras-only: with version 1 signed, the stand-in signs change 1 and change 2 one after the other with no helper running and no
        wait, so H5 hears both as current versions (the extras' clash is with change 2's words)."""
        say("")
        say("Extras-only: reading the part ids, then signing change 1 and change 2 at once with the stand-in.")
        self.part_ids = self.read_parts(self.versions["v1"]["version_id"])
        self.idea = json.loads(self.texts["v1"])["idea"]
        if not self.wait_other_has(self.versions["v1"]["version_id"], 240):
            raise Abort("the other copy did not receive version 1 within 4 minutes")
        self.sign("change1", "SIGN change 1 (drop part C)")
        self.sign("change2", "SIGN change 2 (the product statement)")
        if not self.wait_other_has(self.versions["change2"]["version_id"], 240):
            raise Abort("the other copy did not receive change 2 within 4 minutes")

    def sign_first(self):
        say("")
        if self.args.signer == "person":
            print_card("v1", "VERSION 1 (the first version of the idea)",
                       f"Open the page at {self.origin}/#/new (start opened it) and type these words. Then press Review and sign and sign with Touch ID.")
        self.sign("v1", "SIGN version 1 (the first version of the idea)")

    def score(self):
        out = subprocess.run([sys.executable, str(HERE / "score.py"), str(self.run_dir)], capture_output=True, text=True)
        say("")
        say(out.stdout)
        if out.returncode != 0:
            say(out.stderr)
            return 1
        return 0


# ---- the dry run ------------------------------------------------------------------------------------------------

def dry(args):
    say("DRY RUN: nothing is made. These are the steps, and the cards the signer would be shown.")
    kind, target, base = parse_other(args.other)
    all_standin = "standin_claude" in args.claude and "standin_claude" in (args.claude_other or args.claude)
    token_mode = args.claude_token or ("none" if all_standin else "keychain")
    steps = [
        "Refuse paths under Jonathan's live folders, port 8770 and a non-empty RUN_DIR (checked just now: none refused).",
        (f"Read the Claude token from the Keychain (claude_token.py; refuse the run without it); every `claude` of the helpers gets it as CLAUDE_CODE_OAUTH_TOKEN with "
         f"every other way in (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL, CLAUDECODE and every other CLAUDE_CODE_* name) removed, "
         "never --bare; it is written nowhere." if token_mode == "keychain" else
         "No Claude token (the stand-in claude needs none)."),
        f"Preflight on each machine (git 2.28+, rsync, python3, `claude --version` and `claude auth status` with the helpers' environment, which must say "
        f"authMethod oauth_token and apiProvider firstParty; the stand-in skips the login check; then `date +%Z%z` on both: the same time zone, or it stops); "
        f"then make RUN_DIR {args.run_dir}; the other machine is " + (f"local:{base}." if kind == "local" else
        f"ssh:{target}:{base} (the repo is copied to {base}/repo once with git archive and ./setup run there; this run's own folder is {base}/runs/{Path(args.run_dir).name}, which must not exist)."),
        "On each machine: a fresh git project from tools/real-session/project, and a worktree for each of its helpers (Mac: H1, H2" + (", H5" if args.extras else "") + "; other: H3, H4).",
    ]
    if args.signer == "stand-in":
        steps.append("Mac: the owner's copy from the lower-level pieces (throwaway key, test passphrase, software passkey, team kinds), `up`, hooks from the project's main folder.")
    else:
        steps.append(f"The runner starts `<repo>/start --key <RUN_DIR>/mac/owner/owner.key --home <RUN_DIR>/mac/home --port {args.port} --mode {args.mode} --person {args.person_name}` itself, attached to this terminal "
                     "(you type the passphrases and yes answers into it; the runner never does; your browser opens for the passkey), waits for it to end and checks it succeeded.")
    steps += [
        "Start the bridge between the two shared folders (every 2 s, log in RUN_DIR/bridge.log).",
        ("Mac: `join invite` under a pseudo-terminal (the key id is compared with the one `join CODE` printed; yes; the test passphrase)."
         if args.signer == "stand-in" else
         "The runner starts `<repo>/join invite --home <Mac home> --key <key> --name <other copy> --wait-seconds 600` itself in this terminal; you answer its question (the runner prints the other machine's key id to compare) and type the passphrase; the runner waits for it and for the other machine's Ready."),
        "Other machine: `join CODE --home ... --person <the signer's name> --mode " + args.mode + " --wait-seconds 600` in its project's main folder.",
        "Before any helper starts, on each machine: when the hooks were installed as shared files (`.relate-hook` in the project's main folder), the runner commits those files (and only those) in the run's own project and brings each helper's folder up to them (you do nothing); then it checks every helper folder is covered by the hooks and stops the run, saying which, if one is not.",
        "Sign version 1 (card below), read the part ids from the Mac graph, wait until the other copy holds version 1; clock reading 1.",
        "t0: start H1, H3, H4 on their tasks and H2 on its warm-up (persisted).",
        f"Change 1 {AFTER_C_WRITE:.0f} s after H3's first part-C write (card below); clock reading 2.",
        f"H2's second prompt (--resume) {H2_PROMPT:.0f} s after change 1; change 2 {CHANGE2:.0f} s after change 1 (card below).",
        f"Every helper ends when it finishes or {CAP:.0f} s after change 1 (SIGTERM to its helper.py process id); abort (exit 2) if H3 writes no part-C file within {ABORT_AFTER_T0:.0f} s of t0 or a helper dies before change 1.",
        ("Clock reading 3; the last scored step is over: record scored_end_at in run.json, then collect on each machine with evidence.py and fetch the other machine's files (the score reads only this, only H1 to H4, only up to scored_end_at)."
         if args.extras else "Clock reading 3; collect on each machine with evidence.py, fetch the other machine's files; write run.json and every file PROTOCOL.md names."),
        "Stop everything by process id (helpers, bridge, `up` on both machines" + (", the page server" if args.signer == "person" else "") + "), check nothing names RUN_DIR.",
    ]
    if args.extras:
        names = parse_extras(args.extras)
        steps.insert(len(steps) - 1, f"Extras ({', '.join(names)}), {'after change 2 is signed' if args.extras_only else 'only after the scored evidence is collected'}: stop the Mac's `up`" + (" and the page server" if args.signer == "person" else "") +
                     f" by process id and start them again with RELATE_SWITCHES_ON={','.join(extras_switches(names, parse_switches(args.switches)))}; "
                     + ("print one card, \"" + RELOAD_LINE + "\"; " if args.signer == "person" else "") +
                     f"start a fifth helper, {EXTRA_HELPER}, on the Mac with those switches; its evidence goes to RUN_DIR/extras/, never into the score; the extras stay in the saved session.")
    if args.extras_only:
        gone = ("Sign version 1", "t0:", "Change 1", "H2's second prompt", "Every helper ends", "Clock reading 3")
        steps = [("On each machine: a fresh git project from tools/real-session/project; on the Mac a worktree for H5 only." if s.startswith("On each machine: a fresh git project") else s)
                 for s in steps if not s.startswith(gone)]
        steps.insert(len(steps) - 1, "Sign version 1; then, with no helper running and no wait, the stand-in signs change 1 and change 2 at once (the other copy must hold change 2); "
                                     "record scored_end_at in run.json, which says extras_only. No helper H1 to H4 runs and nothing is scored (score.py says so).")
        steps.insert(0, "EXTRAS-ONLY: only the extras below run, with H5 on the `claude` given by --claude and --model.")
    if args.save_session:
        steps.append(f"Save the session to {args.save_session} (the other copy without its keys/), check no private key is in it.")
    steps.append("Run score.py on RUN_DIR and print its output.")
    steps.append("Everything printed is also written to RUN_DIR/console.log, and the cards to RUN_DIR/cards.txt.")
    if args.smoke:
        steps.insert(0, "--smoke: after the preflight, one tiny real call per machine; it reports ok, seconds and model, then stops with nothing made (the steps below do not run).")
    if args.time_scale != 1:
        steps.append(f"Every wait of the timeline is multiplied by {args.time_scale}.")
    for i, s in enumerate(steps, 1):
        say(f"{i}. {s}")
    say(switches_line(parse_switches(args.switches)))
    if args.extras:
        say(extras_line(parse_extras(args.extras), parse_switches(args.switches), args.extras_only))
    if args.signer == "person":
        say("")
        print_questions(parse_extras(args.extras))
    cards = (("v1", "CARD: version 1"), ("change1", "CARD: change 1 (drops part C)"), ("change2", "CARD: change 2 (changes the product statement)"))
    for which, title in (() if args.extras_only else cards):
        print_card(which, title + ("" if args.signer == "person" else " (stand-in signer: signed through up's socket, no card is shown)"))
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="run.py", description="One run of the real-session test (tools/real-session/PROTOCOL.md).")
    p.add_argument("run_dir", metavar="RUN_DIR")
    p.add_argument("--mode", choices=("record", "tell"), required=True)
    p.add_argument("--signer", choices=("stand-in", "person"), required=True)
    p.add_argument("--other", required=True, metavar="local:/abs/folder|ssh:user@host:/abs/base")
    p.add_argument("--ssh-option", action="append", default=[], metavar="Key=Value",
                   help="an ssh option for the other machine, repeatable; passed to every ssh, every rsync -e and the bridge "
                   "(a Modal tunnel: Port=N, IdentityFile=PATH, IdentitiesOnly=yes, UserKnownHostsFile=PATH, "
                   "StrictHostKeyChecking=accept-new; `tools/real-session/modal_machine.py up` prints them)")
    p.add_argument("--model", default="haiku")
    p.add_argument("--claude", default="claude", metavar="CMD", help="the command that stands for `claude` on the Mac")
    p.add_argument("--claude-other", metavar="CMD", help="the same for the other machine (default: --claude; with the plain "
                   "`claude` over ssh, what `bash -lc 'command -v claude'` finds there)")
    p.add_argument("--person-name", default="jonathan", metavar="NAME", help="the name `start` is given in person mode (default jonathan)")
    p.add_argument("--claude-token", choices=("keychain", "none"), default=None,
                   help="keychain (default for a real claude): the helpers run under the token `claude_token.py store` keeps, as CLAUDE_CODE_OAUTH_TOKEN; none: only for the stand-in")
    p.add_argument("--smoke", action="store_true", help="after the preflight, one tiny real call per machine (a few cents), report, then stop; nothing is made")
    p.add_argument("--rehearsal", action="store_true")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--time-scale", type=float, default=1.0)
    p.add_argument("--save-session", metavar="FOLDER")
    p.add_argument("--switches", default="", metavar="NAME[,NAME...]",
                   help="feature switches to turn on, on both machines, for every process of the run (names from "
                   "src/gatekeeper/app/switches.json; default none: the run removes RELATE_SWITCHES_ON everywhere)")
    p.add_argument("--extras", default="", metavar="NAME[,NAME...]",
                   help="optional extras of run 2, after the last scored step (default none): ask-team (needs the talk switch), "
                   "open-question (needs the questions switch); each is refused with one line when this checkout lacks its code")
    p.add_argument("--extras-only", action="store_true",
                   help="a quick check of the extras: sets up both machines, signs change 1 and change 2 at once with the stand-in, runs only the "
                   "extras named by --extras (H5), nothing is scored; needs --signer stand-in and --extras")
    p.add_argument("--dry", action="store_true")
    return p


def stopped(text):
    print(text, file=sys.stderr)
    CONSOLE.write(text)


def main(argv=None) -> int:
    CONSOLE.reset()
    args = build_parser().parse_args(argv)
    why = check_args(args)
    if why:
        print(f"run.py stopped: {why}", file=sys.stderr)
        return 1
    if args.dry:
        return dry(args)
    runner = Runner(args)
    try:
        return runner.smoke() if args.smoke else runner.go()
    except HooksNotCovered as e:
        stopped(str(e))
        return 1
    except (RunnerError, MachineError) as e:
        stopped(f"run.py stopped: {e}")
        return 1
    except KeyboardInterrupt:
        stopped("run.py stopped by Ctrl-C; everything it started was stopped.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
