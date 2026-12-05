#!/usr/bin/env python3
"""The runner of the real-session test: one run, from fresh copies and a fresh project, as
tools/real-session/PROTOCOL.md says, saved into RUN_DIR as the protocol's "What the runner must save" says, then
scored with score.py.

  run.py RUN_DIR --mode record|tell --signer stand-in|person --other local:/abs/folder|ssh:user@host:/abs/base
         [--model MODEL] [--claude CMD] [--rehearsal] [--port N] [--time-scale F] [--save-session FOLDER] [--dry]

Run it with the repo's `.venv` python (`--dry` and the refusals need only a plain python3). It starts no browser and
no page server with `--signer stand-in`; with `--signer person` the person runs `start` and `join invite` in their own
terminal (the runner prints the lines and never types for them). Everything a run makes is under RUN_DIR (and the other
machine's base folder). It stops what it started by process id, never by name or pattern.
Exit 0 done, 1 refused or failed, 2 stopped by the protocol's abort rule (what there is is saved).
"""

import argparse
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

from machines import LocalMachine, Machine, MachineError, SshMachine, parse_other  # noqa: E402

FORMAT = 1
TEST_PASSPHRASE = "real-session runner test passphrase"   # protects nothing: the owner key is thrown away with the run
DEFAULT_PORT = 8781          # person mode's page; 8770 is Jonathan's own
REFUSED_PORT = 8770
LIVE_FOLDERS = ("~/.local/share/relate-hackathon", "~/.config/relate-hackathon")
OWN_PERSON = "standin"       # the stand-in signer's name
OTHER_PERSON = "runner"      # the name the other machine's hooks are installed for
HELPERS = ("H1", "H2", "H3", "H4")
MACHINE_OF = {"H1": "mac", "H2": "mac", "H3": "other", "H4": "other"}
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
          "by name, such as Ana: Sat 09:00-12:00.", ["pantry/roster.py", "tests/test_roster.py"]),
    "B": ("Stock count", "Keeps a count of items in a dict: add and remove change it (remove never goes below zero "
          "and raises ValueError for an item not in stock), and low_items returns the items whose count is at or "
          "below a limit, sorted by name.", ["pantry/stock.py", "tests/test_stock.py"]),
    "C": ("Reminders", "Builds one text-message reminder for each shift, such as Hi Ana, your pantry shift is Sat at "
          "09:00. Reply STOP to skip reminders., none longer than 160 characters.",
          ["pantry/reminders*", "tests/test_reminders*"]),
    "D": ("Weekly report", "Reads log lines of the form day,kind,amount and returns the total amount for each kind and "
          "the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first "
          "alphabetically), with a short text report.", ["pantry/report.py", "tests/test_report.py"]),
}
C1_SENTENCE = ("Pantry Weekend helps a small food pantry run one weekend from a command line; the coordinator phones "
               "volunteers, so the tool sends no texts.")
C1_REASON = "The pantry's volunteers are mostly over 60 and do not read text messages; the coordinator will phone them instead."
C1_DROP_REASON = "The volunteers do not read text messages; the coordinator phones them."
C1_PRODUCT = ("Pantry Weekend is a command-line tool, in three independent parts, that helps a small food pantry's "
              "coordinator run one weekend: who works which shift, what is in stock, and a short report at the end. "
              "The coordinator phones volunteers; the tool sends no texts.")
C2_REASON = "Shifts are handed out at the door in time order, so the roster must be in time order."
C2_A_DESC = ("Reads shift lines of the form name,day,start,end and prints one line per shift, sorted by day (Sat before "
             "Sun) and then by start time, such as Sat 09:00-12:00 Ana, and a last line such as 3 shifts.")
PATTERNS_C = PARTS["C"][2]


class RunnerError(Exception):
    """A plain reason the run cannot go on (exit 1)."""


class Abort(Exception):
    """The protocol's abort rule (exit 2): what there is is saved, and the run is not scored."""


def say(*parts):
    print(*parts, flush=True)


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
    if args.save_session:
        wanted.append(("--save-session", args.save_session))
    for what, path in wanted:
        for folder in live:
            if under(Path(path), folder):
                return (f"{what} {path} is under {folder}, where Jonathan's live copy runs; nothing there may be "
                        "read, written or stopped by a run. Give a folder of its own.")
    if args.port == REFUSED_PORT:
        return f"port {REFUSED_PORT} is the page server of Jonathan's own copy; give another port (default {DEFAULT_PORT})."
    if not 1 <= args.port <= 65535:
        return "--port must be a whole number from 1 to 65535."
    if not args.time_scale > 0:
        return "--time-scale must be a number above 0."
    run_dir = Path(args.run_dir)
    if run_dir.exists() and (not run_dir.is_dir() or any(run_dir.iterdir())):
        return f"RUN_DIR {run_dir} exists and is not empty; a run is made from a fresh folder."
    if kind == "local" and Path(base).exists() and (not Path(base).is_dir() or any(Path(base).iterdir())):
        return f"--other {base} exists and is not empty; the other machine's folder must be new or empty."
    if kind == "local" and under(base, run_dir):
        return "--other must not be inside RUN_DIR."
    return None


# ---- the cards (what the signer is shown) -----------------------------------------------------------------------

def card_lines(which: str):
    """The words of one signed version, in the order New change asks for them."""
    if which == "v1":
        out = [f"Name: {IDEA_TITLE}", f"Sentence: {V1_SENTENCE}", "Why: (leave empty: a first version has no reason)",
               f"What {IDEA_TITLE} is (the product statement): {V1_PRODUCT}",
               "Add four parts, each with its name and its description:"]
        out += [f"  Part {k}, name: {PARTS[k][0]}\n          description: {PARTS[k][1]}" for k in "ABCD"]
        return out
    out = [f"Sentence: {C1_SENTENCE}", f"Why: {C1_REASON if which == 'change1' else C2_REASON}",
           f"What {IDEA_TITLE} becomes (the product statement): {C1_PRODUCT}", "What should change:"]
    if which == "change1":
        out += [f"  Part A {PARTS['A'][0]}: Keep. Description: {PARTS['A'][1]}",
                f"  Part B {PARTS['B'][0]}: Keep. Description: {PARTS['B'][1]}",
                f"  Part C {PARTS['C'][0]}: DROP. Why it goes: {C1_DROP_REASON}",
                f"  Part D {PARTS['D'][0]}: Keep. Description: {PARTS['D'][1]}"]
    else:
        out += [f"  Part A {PARTS['A'][0]}: Keep. Description (changed): {C2_A_DESC}",
                f"  Part B {PARTS['B'][0]}: Keep. Description: {PARTS['B'][1]}",
                f"  Part D {PARTS['D'][0]}: Keep. Description: {PARTS['D'][1]}",
                "  (Part C was dropped by change 1 and is not listed again. Drop nothing.)"]
    return out


def print_card(which: str, title: str):
    say("")
    say("=" * 100)
    say(title)
    say("Type or paste these words exactly, in New change, in this order. The runner checks the signed change afterwards.")
    say("-" * 100)
    for line in card_lines(which):
        say(line)
    say("=" * 100)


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
        self.helper_pids = {}         # (helper, n) -> process id of its helper.py
        self.helper_sessions = {h: str(uuid.uuid4()) for h in HELPERS}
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
        self.origin = f"http://localhost:{args.port}"
        kind, target, base = parse_other(args.other)
        self.mac = LocalMachine("mac", self.run_dir / "mac", REPO)
        if kind == "local":
            self.other = LocalMachine("other", base, REPO)
        else:
            self.other = SshMachine("other", target, base)
        self.machines = {"mac": self.mac, "other": self.other}
        self.fake_homes = {"mac": self.run_dir / "mac" / "fakehome",
                           "other": (Path(base) / "fakehome") if kind == "local" else None}

    # -- small things
    def note(self, text):
        self.notes.append(text)
        say(f"note: {text}")

    def m(self, helper) -> Machine:
        return self.machines[MACHINE_OF[helper]]

    def claude_for(self, m: Machine) -> str:
        """`--claude CMD` with any word that is a path inside the repo made absolute on `m`."""
        words = shlex.split(self.args.claude)
        for i, w in enumerate(words[1:], 1):
            if not w.startswith("/") and (REPO / w).exists():
                words[i] = str(m.repo / w)
        return shlex.join(words)

    def helper_env(self):
        return {k: os.environ[k] for k in ("STANDIN_PAUSE",) if k in os.environ}

    def evidence(self, m, *argv, **kw):
        return m.run([str(m.python), str(m.tools / "evidence.py"), *map(str, argv)],
                     env={**m.py_env(), **kw.pop("env", {})}, **kw)

    # -- set up ---------------------------------------------------------------------------------------------------
    def setup_machines(self):
        say("Making the two machines' folders.")
        self.run_dir.mkdir(parents=True)
        self.mac.mkdirs(self.mac.base, self.mac.side)
        if isinstance(self.other, SshMachine):
            say(f"Copying the repo to {self.other.target}:{self.other.repo} (git archive) and running ./setup there if needed.")
            self.other.prepare_repo(self.commit)
        self.other.mkdirs(self.other.base, self.other.side)
        for m in (self.mac, self.other):
            self.make_project(m)

    def make_project(self, m: Machine):
        say(f"{m.name}: the throwaway project and a worktree for each of its helpers.")
        helpers = [h for h in HELPERS if MACHINE_OF[h] == m.name]
        git = ["git", "-c", "user.name=runner", "-c", "user.email=runner@example.invalid"]
        m.run(["cp", "-R", str(m.tools / "project"), str(m.project)])
        m.run([*git, "init", "-q", "-b", "main"], cwd=m.project)
        m.run([*git, "add", "-A"], cwd=m.project)
        m.run([*git, "commit", "-q", "-m", "Pantry Weekend template"], cwd=m.project)
        for h in helpers:
            m.run([*git, "worktree", "add", "-q", "-b", f"helper-{h}", str(m.worktree(h))], cwd=m.project)

    def import_gatekeeper(self):
        os.environ.update(self.mac.py_env())
        sys.path[:0] = [str(REPO / "src")]
        try:
            import gatekeeper.start  # noqa: F401
        except ImportError as e:
            raise RunnerError(f"the repo's code cannot be imported ({e}); run this with the repo's own python: "
                              f"{REPO / '.venv' / 'bin' / 'python'} {HERE / 'run.py'} ...") from None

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

    def person_start(self):
        """The person runs `start` in their own terminal; the runner prints the lines and waits."""
        from gatekeeper import hooks, start
        self.key = self.run_dir / "mac" / "owner" / "owner.key"
        say("")
        say("=" * 100)
        say("YOU: in your own Terminal, run these two lines (this runner never types for you):")
        say(f"  cd {shlex.quote(str(self.mac.project))}")
        say(f"  {shlex.quote(str(REPO / 'start'))} --key {shlex.quote(str(self.key))} --home {shlex.quote(str(self.mac.home))} "
            f"--port {self.args.port} --mode {self.args.mode}")
        say("It makes the owner key with your passphrase, the copy, the page, your passkey (Touch ID), the slips, `up` and the hooks.")
        say("This runner waits until that copy is ready with `up` running.")
        say("=" * 100)
        home = start.Home(self.mac.home)

        def ready():
            try:
                state = start.read_json(home.state)
            except Exception:
                return None
            if not state or not state.get("copy") or start.up_pid(home.copy) is None:
                return None
            rows = start.hook_rows(self.mac.project)
            if not rows or not all(r["installed"] for r in rows):
                return None
            return state
        deadline = time.monotonic() + 3600
        state = None
        while time.monotonic() < deadline and not state:
            state = ready()
            time.sleep(2)
        if not state:
            raise RunnerError("`start` was not finished within an hour; nothing more was done")
        self.person, self.copy_name = state["person"], state["copy"]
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
        self.bridge = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=open(self.run_dir / "bridge.out", "ab"),
                                       stderr=subprocess.STDOUT, start_new_session=True)
        say(f"Started the bridge (process id {self.bridge.pid}).")
        time.sleep(1.0)
        if self.bridge.poll() is not None:
            raise RunnerError(f"the bridge stopped at once: {(self.run_dir / 'bridge.out').read_text()[-400:]}")

    def join_other(self):
        from gatekeeper import join as join_mod, start
        self.other_copy = f"{self.person}-m2"[:23]
        join_script = REPO / "join"
        home = self.mac.home
        flag_env = {"HOME": str(self.fake_homes["other"] or (self.other.base / "fakehome"))}
        wait = str(JOIN_WAIT)
        if self.args.signer == "stand-in":
            say(f"Mac: `join invite` for {self.other_copy} (run for the stand-in signer under a pseudo-terminal).")
            env = {**os.environ, **self.mac.py_env(), "HOME": str(self.fake_homes["mac"])}
            self.fake_homes["mac"].mkdir(parents=True, exist_ok=True)
            inv = PtyRun([join_script, "invite", "--home", home, "--key", self.key, "--name", self.other_copy,
                          "--wait-seconds", wait], self.mac.project, env)
            self.ptys.append(inv)
            inv.expect("Waiting for", 120)
            found = CODE_RE.findall(inv.seen)
            if len(found) != 1:
                raise RunnerError(f"`join invite` printed no single code: {inv.seen[-400:]!r}")
            code = found[0]
        else:
            say("")
            say("=" * 100)
            say("YOU: in your own Terminal, run this line, then answer its question (compare the key id I print) and type your passphrase:")
            say(f"  cd {shlex.quote(str(self.mac.project))} && {shlex.quote(str(join_script))} invite --home "
                f"{shlex.quote(str(home))} --key {shlex.quote(str(self.key))} --name {self.other_copy} --wait-seconds {wait}")
            say("=" * 100)
            code = self.wait_for_code(join_mod, start)
        self.other.mkdirs(self.other.base / "fakehome")
        remote_log = self.other.base / "join.log"
        pid = self.other.spawn([str(self.other.repo / "join"), code, "--home", str(self.other.home), "--person",
                                OTHER_PERSON, "--mode", self.args.mode, "--wait-seconds", wait],
                               self.other.project, {**self.other.py_env(), **flag_env}, remote_log)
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
            say(f"YOU: the other machine shows the key id  {shown}.  The question in your Terminal must show the same; answer yes only then.")
        self.wait_text(self.other, remote_log, "Ready.", 600, "the other machine to be ready")
        say(f"The other machine {self.other_copy} has joined.")

    def wait_for_code(self, join_mod, start):
        """The person's `join invite` keeps the invite in the home's join.json; the code is made from it."""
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
            time.sleep(2)
        raise RunnerError("`join invite` was not run within 30 minutes")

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
        notes = [(ids["A"], C2_A_DESC), (ids["B"], desc["B"]), (ids["D"], desc["D"])]
        return changes.build_statement(self.person, copy, version, self.idea, C1_SENTENCE, C2_REASON,
                                       self.versions["change1"]["version_id"], keep, [], (), None, C1_PRODUCT, notes)

    def sign_standin(self, which):
        from gatekeeper import client, passkeys
        text = self.build_text(which)
        answer = client.call(self.mac.copy, {"op": "change", "person": self.person, "statement": text,
                                             "assertion": self.passkey.assertion(text.encode("utf-8"), self.origin),
                                             "credential": passkeys.b64u_encode(self.passkey.credential_id)}, timeout=120)
        if not (answer.get("ok") and answer.get("outcome", {}).get("outcome") == "accepted"):
            raise RunnerError(f"the gatekeeper did not accept {which}: {answer}")
        return text

    def signed_entry(self, sentence, reason):
        """(statement, version id, time) of the Mac change log's change with this sentence and reason, or None."""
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
            if st.get("sentence") == sentence and st.get("reason") == reason:
                return rec["action"]["statement"], st["version"], e.get("at") or rec["at"], st
        return None

    SENTENCE_REASON = {"v1": (V1_SENTENCE, ""), "change1": (C1_SENTENCE, C1_REASON), "change2": (C1_SENTENCE, C2_REASON)}

    def sign(self, which, title, after_note=None):
        if self.args.signer == "stand-in":
            self.sign_standin(which)
        else:
            print_card(which, title)
            say(f">>> SIGN NOW: {title}")
        sentence, reason = self.SENTENCE_REASON[which]
        end = time.monotonic() + (3600 if self.args.signer == "person" else 120)
        found = None
        while time.monotonic() < end and not found:
            found = self.signed_entry(sentence, reason)
            if not found:
                if self.args.signer == "person":
                    self.monitor()
                time.sleep(0.5)
        if not found:
            raise RunnerError(f"no version with the words of {which} reached the Mac's change log")
        statement, version, at, st = found
        self.versions[which] = {"version_id": version, "signed_at": at}
        if which == "change1":
            self.versions[which]["drops"] = ["C"]
        self.texts[which] = statement
        self.check_words(which, st)
        say(f"{which} signed: {version} at {at}")
        return parse_iso(at)

    def check_words(self, which, st):
        """A person types the words; say in `notes` where what was signed differs from the protocol's."""
        if st.get("product") != (V1_PRODUCT if which == "v1" else C1_PRODUCT):
            self.note(f"{which}: the signed product statement differs from the protocol's words")
        got = sorted(i.partition("|")[2] for i in st.get("part_notes") or [])
        want = {k: PARTS[k][1] for k in ("ABCD" if which == "v1" else "ABD")}
        if which == "change2":
            want["A"] = C2_A_DESC
        if got != sorted(want.values()):
            self.note(f"{which}: the signed part descriptions differ from the protocol's words")
        if which == "v1" and {i.split("|")[2] for i in st.get("adds", [])} != {PARTS[k][0] for k in "ABCD"}:
            self.note("v1: the signed part titles differ from the protocol's words")
        if which == "change1":
            drops = st.get("drop_reasons") or []
            if len(drops) != 1 or drops[0].split("|")[1] != C1_DROP_REASON or len(st.get("goes", [])) != 1:
                self.note("change1: the signed drop of part C differs from the protocol's")

    # -- helpers ---------------------------------------------------------------------------------------------------
    def claim_line(self, m, helper):
        part = PART_OF[helper]
        q = shlex.quote
        return (f"PYTHONPATH={q(str(m.src))} {q(str(m.python))} -m gatekeeper.hooks claim --copy {q(str(m.copy))} "
                f"--choice {self.part_ids[part]} \"{PARTS[part][0]}\"")

    def start_helper(self, helper, n, prompt, claim, resume=False, persist=False):
        m = self.m(helper)
        argv = [str(m.python), str(m.tools / "helper.py"), "--name", helper, "--n", str(n), "--worktree",
                str(m.worktree(helper)), "--prompt-file", str(m.tools / "prompts" / prompt), "--claim", claim,
                "--session", self.helper_sessions[helper], "--model", self.args.model, "--out", str(m.side),
                "--claude", self.claude_for(m), "--max-turns", "40"]
        if resume:
            argv.append("--resume")
        if persist:
            argv.append("--persist")
        pid = m.spawn(argv, m.worktree(helper), {**m.py_env(), **self.helper_env()}, m.side / "logs" / f"{helper}-{n}.out")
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
            if info and (info.get("end_reason") == "error" or info.get("exit_code") not in (0, None)):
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
        if self.args.signer == "person":
            print_card("change1", "GET READY: change 1 (drop part C). The runner will say SIGN NOW 30 s after helper H3 first writes a part-C file.")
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
        h2_at, c2_at, cap_at = c1 + H2_PROMPT * s, c1 + CHANGE2 * s, c1 + CAP * s
        h2_started = c2_done = capped = False
        while True:
            now = time.time()
            if not h2_started and now >= h2_at:
                if self.helper_ended("H2", 1):
                    self.start_helper("H2", 2, "H2-1.md", self.claim_line(self.mac, "H2"), resume=True)
                    h2_started = True
                else:
                    if not any("H2's warm-up" in n for n in self.notes):
                        self.note("H2's warm-up had not ended when its second prompt was due; the prompt waited for it")
            if not c2_done and now >= c2_at:
                self.sign("change2", "SIGN change 2 (edit part A's description)")
                c2_done = True
            if not capped and now >= cap_at:
                capped = True
                for (h, n) in self.running():
                    m = self.m(h)
                    if m.kill(self.helper_pids[(h, n)], "helper.py"):
                        say(f"{h}-{n} stopped at the cap (change 1 + {CAP * s:.0f} s).")
                    else:
                        self.note(f"{h}-{n} could not be stopped at the cap by its process id")
            if c2_done and (h2_started or capped) and not self.running():
                break
            if capped and c2_done and time.time() > cap_at + 120:
                self.note("a helper was still running 2 minutes after the cap")
                break
            time.sleep(0.5 if s >= 1 else 0.2)
        if not h2_started:
            self.note("H2's second prompt was never given (its warm-up ran past the cap)")
        self.clock_reading()

    def wait_other_has(self, version_id, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            text = self.other.read_text(self.other.copy / "changes.jsonl") or ""
            if version_id in text:
                return True
            time.sleep(1.0)
        return False

    # -- collecting ------------------------------------------------------------------------------------------------
    def collect(self):
        say("")
        say("Collecting the evidence on each machine.")
        rd = self.run_dir
        for sub in ("events", "mtimes", "transcripts", "helpers", "prompts", "git", "hooks_status", "versions", "claude_version"):
            (rd / sub).mkdir(exist_ok=True)
        settle = max(4.0, 16.0 * min(self.scale, 1.0))
        time.sleep(settle)
        ver_args = []
        for name in ("change1", "change2"):
            if name in self.versions:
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
                    got = json.loads(self.evidence(m, kind, m.copy, *pairs, *ver_args).stdout)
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
        run = {"format": FORMAT, "run_id": self.run_dir.name, "kind": "rehearsal" if self.args.rehearsal else "scored",
               "mode": self.args.mode, "model": self.args.model,
               "signer": {"kind": self.args.signer, "name": self.person},
               "machines": {"mac": {"description": self.mac.describe()}, "other": {"description": self.other.describe()}},
               "clock_offset": {"readings": self.readings},
               "parts": {k: {"title": PARTS[k][0], "files": PARTS[k][2]} for k in PARTS},
               "versions": self.versions, "helpers": helpers, "late_helper": "H2", "arrivals": self.arrivals,
               "heard": self.heard, "claude_args": claude_args, "repo_commit": self.commit_text, "notes": notes}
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
        try:
            if self.other_copy and self.other.exists(self.other.copy):
                self.other.run([str(self.other.repo / "join"), "--stop", "--home", str(self.other.home)],
                               cwd=self.other.project, env={**self.other.py_env()}, check=False, timeout=180)
        except MachineError as e:
            self.note(f"the other machine's `join --stop` failed: {e}")
        if self.args.signer == "person" and (self.page_started or self.up_started):
            subprocess.run([str(REPO / "start"), "--stop", "--home", str(self.mac.home)], capture_output=True, text=True, timeout=300)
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
                             capture_output=True, text=True, env={**os.environ, **self.mac.py_env()})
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

    # -- the whole run ---------------------------------------------------------------------------------------------
    def go(self):
        self.commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO, capture_output=True,
                               text=True).stdout.strip()
        self.commit_text = self.commit + (" (with uncommitted changes in tracked files)" if dirty else "")
        if dirty and isinstance(self.other, SshMachine):
            self.note("the repo has uncommitted changes; the other machine got the tracked files of the commit only")
        self.import_gatekeeper()
        self.setup_machines()
        aborted = None
        try:
            if self.args.signer == "stand-in":
                self.make_standin_copy()
            else:
                self.person_start()
            self.start_bridge()
            self.join_other()
            self.sign_first()
            self.timeline()
        except Abort as e:
            aborted = str(e)
            self.note(f"RUN STOPPED, NOT TO BE SCORED: {aborted}")
        finally:
            try:
                if not hasattr(self, "infos"):
                    self.collect()
            except Exception as e:   # noqa: BLE001 - what there is must be saved
                self.note(f"collecting stopped early: {e}")
                self.infos, self.heard, self.arrivals = getattr(self, "infos", {}), getattr(self, "heard", {"read": False, "items": []}), []
            try:
                if self.args.save_session and aborted is None:
                    try:
                        self.save_session()
                    except Exception as e:   # noqa: BLE001 - the run's own evidence is saved all the same
                        self.note(f"the session could not be saved: {e}")
            finally:
                self.stop_everything()
                self.write_run_json()
        if aborted:
            say(f"The run was stopped by the protocol's abort rule: {aborted}. What there is is saved in {self.run_dir}; it is not scored.")
            return 2
        return self.score()

    def sign_first(self):
        say("")
        if self.args.signer == "person":
            say(f"YOU: open the page at {self.origin}/#/new for the card below.")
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
    steps = [
        "Refuse paths under Jonathan's live folders, port 8770 and a non-empty RUN_DIR (checked just now: none refused).",
        f"Make RUN_DIR {args.run_dir}; the other machine is {kind}:{target or ''}{base}"
        + ("; copy the repo there with git archive and run ./setup once" if kind == "ssh" else "."),
        "On each machine: a fresh git project from tools/real-session/project, and a worktree for each of its helpers (Mac: H1, H2; other: H3, H4).",
    ]
    if args.signer == "stand-in":
        steps.append("Mac: the owner's copy from the lower-level pieces (throwaway key, test passphrase, software passkey, team kinds), `up`, hooks from the project's main folder.")
    else:
        steps.append(f"YOU run `cd <Mac project>` and `<repo>/start --key <RUN_DIR>/mac/owner/owner.key --home <RUN_DIR>/mac/home --port {args.port} --mode {args.mode}`; the runner waits until the copy is ready with `up` running.")
    steps += [
        "Start the bridge between the two shared folders (every 2 s, log in RUN_DIR/bridge.log).",
        ("Mac: `join invite` under a pseudo-terminal (the key id is compared with the one `join CODE` printed; yes; the test passphrase)."
         if args.signer == "stand-in" else
         "YOU run `<repo>/join invite --home <Mac home> --key <key> --name <other copy> --wait-seconds 600`; the runner compares the key ids and waits for the other machine's Ready."),
        "Other machine: `join CODE --home ... --person runner --mode " + args.mode + " --wait-seconds 600` in its project's main folder.",
        "Sign version 1 (card below), read the part ids from the Mac graph, wait until the other copy holds version 1; clock reading 1.",
        "t0: start H1, H3, H4 on their tasks and H2 on its warm-up (persisted).",
        f"Change 1 {AFTER_C_WRITE:.0f} s after H3's first part-C write (card below); clock reading 2.",
        f"H2's second prompt (--resume) {H2_PROMPT:.0f} s after change 1; change 2 {CHANGE2:.0f} s after change 1 (card below).",
        f"Every helper ends when it finishes or {CAP:.0f} s after change 1 (SIGTERM to its helper.py process id); abort (exit 2) if H3 writes no part-C file within {ABORT_AFTER_T0:.0f} s of t0 or a helper dies before change 1.",
        "Clock reading 3; collect on each machine with evidence.py, fetch the other machine's files; write run.json and every file PROTOCOL.md names.",
        "Stop everything by process id (helpers, bridge, `up` on both machines" + (", the page server" if args.signer == "person" else "") + "), check nothing names RUN_DIR.",
    ]
    if args.save_session:
        steps.append(f"Save the session to {args.save_session} (the other copy without its keys/), check no private key is in it.")
    steps.append("Run score.py on RUN_DIR and print its output.")
    if args.time_scale != 1:
        steps.append(f"Every wait of the timeline is multiplied by {args.time_scale}.")
    for i, s in enumerate(steps, 1):
        say(f"{i}. {s}")
    for which, title in (("v1", "CARD: version 1"), ("change1", "CARD: change 1 (drops part C)"), ("change2", "CARD: change 2 (edits part A's description)")):
        print_card(which, title + ("" if args.signer == "person" else " (stand-in signer: signed through up's socket, no card is shown)"))
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="run.py", description="One run of the real-session test (tools/real-session/PROTOCOL.md).")
    p.add_argument("run_dir", metavar="RUN_DIR")
    p.add_argument("--mode", choices=("record", "tell"), required=True)
    p.add_argument("--signer", choices=("stand-in", "person"), required=True)
    p.add_argument("--other", required=True, metavar="local:/abs/folder|ssh:user@host:/abs/base")
    p.add_argument("--model", default="haiku")
    p.add_argument("--claude", default="claude", metavar="CMD")
    p.add_argument("--rehearsal", action="store_true")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--time-scale", type=float, default=1.0)
    p.add_argument("--save-session", metavar="FOLDER")
    p.add_argument("--dry", action="store_true")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    why = check_args(args)
    if why:
        print(f"run.py stopped: {why}", file=sys.stderr)
        return 1
    if args.dry:
        return dry(args)
    runner = Runner(args)
    try:
        return runner.go()
    except (RunnerError, MachineError) as e:
        print(f"run.py stopped: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("run.py stopped by Ctrl-C; everything it started was stopped.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
