"""The dark line: make one helper miss a signed change of mind on purpose, the same way every
time, and bring it back (docs/darkline.md).

    python -m gatekeeper.darkline miss --kind gatekeeper --copy DIR
    python -m gatekeeper.darkline miss --kind helper --pid N --folder FOLDER
    python -m gatekeeper.darkline back --kind gatekeeper --copy DIR
    python -m gatekeeper.darkline back --kind helper
    python -m gatekeeper.darkline scene ROOT --kind gatekeeper|helper

`miss` and `back` print one line saying exactly what they did, with the process ids, and refuse
with one plain line when a check fails. They stop only the one process they checked.

`scene` is the product under a made condition. The gatekeepers, the hooks program and the
signing are the real product. Made on purpose: the failure, and the helper, which is a scripted
program that runs the real hooks exactly as Claude Code does, with the same JSON on stdin. The
passkey is a software passkey made for the scene; it protects nothing.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import changes, client, hooks, keys, labels, oscompat, passkeys, slips
from .copy import init_copy, install_slip, store_helper_key, Copy
from .kinds import load as load_kinds
from .pagedata import PageData

PKG = __package__ or "gatekeeper"
HELPER_MARK = f"{PKG}.darkline"
SRC = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[2]
TEAM_KINDS = REPO / "kinds" / "team.toml"
EXAMPLE_RECORDS = REPO / "demo" / "sessions" / "example" / "records" / "jonathan.jsonl"
ORIGIN = "http://localhost:8765"
ENV = {**os.environ, "PYTHONPATH": str(SRC), "DO_NOT_TRACK": "1"}

KINDS = ("gatekeeper", "helper")
WAIT = 90.0  # seconds to wait for an `up` to answer

# the scene's people and helpers; every name comes from team_example.py or the saved example session
JONATHAN, MATTHEW = "jonathan", "matthew"
HELPER_OF = {JONATHAN: "jonathan-helper", MATTHEW: "matthew-helper"}
SESSION = {JONATHAN: "3a7a1111-2222-4333-8444-555566667777", MATTHEW: "7e0a1111-2222-4333-8444-555566667777"}
WHO = {JONATHAN: "Jonathan's helper", MATTHEW: "Matthew's helper"}
FIRST_TASK = ("Account sign-in", "account.py")       # Matthew's helper, before the failure
MEANWHILE_TASK = ("Copy alerts", ["alerts.swift", "clipboard.py"])  # Matthew's helper, while the gatekeeper is down
JONATHAN_TASK = ("Laptop link", "link.py")


class DarkLineError(Exception):
    """A plain reason a command refuses; nothing was stopped."""


# ---- looking at a process -----------------------------------------------------------------

def command_of(pid: int) -> str | None:
    """The command line of a process as `ps -ww -o command= -p PID` shows it (`-ww` stops `ps` cutting the line at 80 characters when piped, as it does on Linux), as one text (it is never
    split at spaces: a folder may have spaces in its name), or None."""
    if oscompat.IS_WINDOWS:
        return oscompat.process_command(pid)
    try:
        done = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True)
    except (OSError, ValueError):
        return None
    text = done.stdout.strip()
    return text if done.returncode == 0 and text else None


def alive(pid: int) -> bool:
    """True while the process runs (a process that has exited and not been collected is not alive)."""
    if oscompat.IS_WINDOWS:   # `os.kill(pid, 0)` would end the process there; None (cannot tell) counts as running
        return oscompat.pid_alive(pid) is not False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return True
    return bool(state) and not state.startswith("Z")


# the program is a Python (a path to a file whose name begins with Python); the words follow it at once
_PROGRAM = r"(?P<prog>/(?:[^/\n]+/)*[Pp]ython[0-9.]*)"
_UP = re.compile(_PROGRAM + rf" -m {re.escape(PKG)} up (?P<copy>.+?) --shared (?P<shared>.+) "
                 r"--helper (?P<helper>\S+)(?: --every (?P<every>\S+))?(?: --project (?P<project>.+))?")
_HELPER = re.compile(_PROGRAM + rf" -m {re.escape(HELPER_MARK)} helper-program --copy (?P<copy>.+?) "
                     r"--folder (?P<folder>.+?) --person (?P<person>[a-z0-9-]+) --session (?P<session>\S+) "
                     r"--mode (?P<mode>record|tell|stop)")


def _same_folder(given: str, wanted: Path) -> bool:
    """The command line names the folder by an absolute path equal to the one asked for."""
    return os.path.isabs(given) and Path(given).resolve() == wanted


def parse_up(text: str | None, copy: Path) -> dict | None:
    """The parts of `PYTHON -m gatekeeper up DIR --shared SHARED --helper NAME [--every N] [--project FOLDER]` if that
    is exactly the command line and DIR is the absolute path of `copy`; otherwise None."""
    m = _UP.fullmatch(text) if text else None
    if not m or not Path(m["prog"]).is_file() or not _same_folder(m["copy"], copy):
        return None
    return {"copy": str(copy), "shared": m["shared"], "helper": m["helper"], "every": m["every"],
            "project": m["project"]}


def is_helper_of(text: str | None, folder: Path) -> bool:
    """True if the command line is exactly the scene's scripted helper program for this folder."""
    m = _HELPER.fullmatch(text) if text else None
    return bool(m) and Path(m["prog"]).is_file() and _same_folder(m["folder"], folder)


def _wait_gone(pid: int, seconds: float = 15.0) -> bool:
    end = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


def _kill_checked(pid: int, still_ours) -> None:
    """SIGKILL one process id, after a last look that it is still the process that was checked."""
    if not still_ours(command_of(pid)):
        raise DarkLineError(f"process id {pid} changed before it could be stopped; nothing was stopped")
    if oscompat.IS_WINDOWS:   # `os.kill` ends the process for any signal there (SIGKILL does not exist)
        os.kill(pid, signal.SIGTERM)
    else:
        os.kill(pid, signal.SIGKILL)


# ---- miss and back -----------------------------------------------------------------------

def saved_path(copy: Path) -> Path:
    """Where `miss` keeps the arguments of the `up` it stopped (beside the copy, never inside it)."""
    return copy.parent / f".darkline-{copy.name}.json"


def _state_of(copy: Path) -> dict:
    try:
        state = json.loads((copy / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise DarkLineError(f"{copy / 'state.json'} cannot be read, so this is not a copy with a running "
                            "All-Nighter; nothing was stopped") from None
    if not isinstance(state, dict):
        raise DarkLineError(f"{copy / 'state.json'} is not a state file; nothing was stopped")
    return state


def miss_gatekeeper(copy_dir) -> str:
    """Stop that laptop's `up` with SIGKILL, by the process id in its state.json, after checking
    that state.json says it is up and that the process is `gatekeeper up` for this copy folder.
    Saves the arguments so `back` can start it again. Returns the one line to print."""
    copy = Path(copy_dir).resolve()
    state = _state_of(copy)
    pid = state.get("pid")
    if state.get("up") is not True:
        raise DarkLineError(f"{copy / 'state.json'} does not say All-Nighter is up; nothing was stopped")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        raise DarkLineError(f"{copy / 'state.json'} has no usable process id; nothing was stopped")
    words = command_of(pid)
    if words is None:
        raise DarkLineError(f"process id {pid} (from state.json) is not running; nothing was stopped")
    parts = parse_up(words, copy)
    if parts is None:
        raise DarkLineError(f"process id {pid} (from state.json) is not `{PKG} up` for {copy}, started with "
                            "the absolute path of the copy; nothing was stopped")
    if parts["every"] is not None and not parts["every"].isdigit():
        raise DarkLineError(f"process id {pid} was started with --every {parts['every']}, which is not a whole "
                            "number of seconds, so `back` could not start it again; nothing was stopped")
    path = saved_path(copy)
    tmp = path.with_name(path.name + ".tmp")
    saved = {"copy": parts["copy"], "shared": parts["shared"], "helper": parts["helper"],
             "every": int(parts["every"]) if parts["every"] else None, "project": parts["project"],
             "stopped_pid": pid}
    tmp.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    _kill_checked(pid, lambda w: parse_up(w, copy) is not None)
    if not _wait_gone(pid):
        raise DarkLineError(f"sent SIGKILL to process id {pid} but it is still running")
    return (f"missed (All-Nighter): stopped `{PKG} up` for {copy} (process id {pid}) with SIGKILL; "
            f"its arguments are saved in {path}; nothing else was stopped")


def miss_helper(pid, folder) -> str:
    """Stop the helper's own program, by the process id the caller gives, after checking that its
    command line is the scripted helper program for this working folder."""
    folder = Path(folder).resolve()
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        raise DarkLineError("a process id is needed (--pid); nothing was stopped")
    words = command_of(pid)
    if words is None:
        raise DarkLineError(f"process id {pid} is not running; nothing was stopped")
    if not is_helper_of(words, folder):
        raise DarkLineError(f"process id {pid} is not the helper program for {folder}; nothing was stopped")
    _kill_checked(pid, lambda w: is_helper_of(w, folder))
    if not _wait_gone(pid):
        raise DarkLineError(f"sent SIGKILL to process id {pid} but it is still running")
    return (f"missed (helper): stopped the helper program for {folder} (process id {pid}) with SIGKILL; "
            "nothing else was stopped")


def _saved_parts(saved, copy: Path) -> dict | None:
    """The saved parts, each checked on its own, or None. Nothing in the file is ever run as it stands."""
    if not isinstance(saved, dict) or saved.get("copy") != str(copy) or not os.path.isabs(saved["copy"]):
        return None
    shared, helper, every = saved.get("shared"), saved.get("helper"), saved.get("every")
    if not (isinstance(shared, str) and os.path.isabs(shared) and Path(shared).is_dir() and copy.is_dir()):
        return None
    if not (isinstance(helper, str) and slips.HELPER_NAME.fullmatch(helper)):
        return None
    if every is not None and (not isinstance(every, int) or isinstance(every, bool) or every < 1):
        return None
    project = saved.get("project")
    if project is not None and not (isinstance(project, str) and os.path.isabs(project) and Path(project).is_dir()):
        return None
    return {"shared": shared, "helper": helper, "every": every, "project": project}


def back_gatekeeper(copy_dir) -> tuple[str, subprocess.Popen]:
    """Start `up` again, built from known parts (this Python, `-m gatekeeper up`, the copy folder,
    `--shared`, `--helper`, `--every` and `--project`) that `miss` saved and that are checked one by one. Waits
    until it answers. Returns the one line to print and the process."""
    copy = Path(copy_dir).resolve()
    path = saved_path(copy)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise DarkLineError(f"{path} cannot be read, so there is nothing saved to start again; "
                            "nothing was started") from None
    parts = _saved_parts(saved, copy)
    if parts is None:
        raise DarkLineError(f"{path} does not hold the arguments of `{PKG} up` for {copy} (the copy and shared "
                            "folders must exist and be absolute, the helper name a helper name, --every a whole "
                            "number); nothing was started")
    try:
        state = json.loads((copy / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    running = state.get("pid") if isinstance(state, dict) and state.get("up") is True else None
    if isinstance(running, int) and alive(running) and parse_up(command_of(running), copy) is not None:
        raise DarkLineError(f"`{PKG} up` for {copy} is already running (process id {running}); nothing was started")
    argv = [sys.executable, "-m", PKG, "up", str(copy), "--shared", parts["shared"], "--helper", parts["helper"]]
    if parts["every"] is not None:
        argv += ["--every", str(parts["every"])]
    if parts["project"] is not None:
        argv += ["--project", parts["project"]]
    log = copy.parent / f".darkline-{copy.name}-up.log"
    with open(log, "ab") as err:
        proc = subprocess.Popen(argv, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                start_new_session=True)
    end = time.monotonic() + WAIT
    while True:
        if proc.poll() is not None:
            raise DarkLineError(f"`{PKG} up` for {copy} exited with {proc.returncode} on start (see {log})")
        try:
            if client.call(copy, {"op": "ping"}, timeout=1)["ok"]:
                break
        except (client.GatekeeperDown, client.NoAnswer):
            pass
        if time.monotonic() > end:
            stop_own(proc)
            raise DarkLineError(f"`{PKG} up` for {copy} (process id {proc.pid}) did not answer in {WAIT:g} "
                                "seconds; it was stopped")
        time.sleep(0.1)
    return (f"back (All-Nighter): started `{PKG} up` for {copy} again with the same arguments; the stopped "
            f"process id was {saved.get('stopped_pid')}, the new one is {proc.pid}; it answers"), proc


def stop_own(proc: subprocess.Popen) -> None:
    """Stop a process this program started, through its own handle: SIGTERM, then SIGKILL."""
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            if oscompat.IS_WINDOWS:   # `send_signal(SIGTERM)` already ended it there; `kill` is the same call
                proc.kill()
            else:
                proc.send_signal(signal.SIGKILL)
            proc.wait(timeout=30)


def back_helper() -> str:
    return ("back (helper): nothing to restart; the helper's next session starts as any session does "
            "(a resumed session keeps its id, so its line lights when it hears)")


# ---- the scripted helper -----------------------------------------------------------------

def helper_program(copy: Path, folder: Path, person: str, session: str, mode: str) -> int:
    """The scripted helper: one JSON step per line on stdin, one JSON answer per line on stdout.
    Every hook moment runs the real hook command, the shell line Claude Code runs, with the same
    JSON on stdin; a task is taken with the real `claim` command."""
    command = hooks.hook_command(copy, mode, person)
    for line in sys.stdin:
        step = json.loads(line)
        if step["step"] == "claim":
            done = subprocess.run([sys.executable, "-m", hooks.MODULE, "claim", "--copy", str(copy), "--choice",
                                   step["choice"], "--session", session, step["title"]],
                                  capture_output=True, text=True, cwd=folder, env=ENV, timeout=120)
            reply = {"code": done.returncode, "output": None, "text": done.stdout.strip() or done.stderr.strip()}
        else:
            extra = {}
            if step["step"] == "write":  # the helper writes a file, then Claude Code runs the hook after it
                target = folder / step["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"# {step['path']}\n", encoding="utf-8")
                extra = {"tool_name": "Write", "tool_input": {"file_path": str(target)}}
                event = "PostToolUse"
            else:
                event = step["event"]
                extra = step.get("extra", {})
            data = {"session_id": session, "cwd": str(folder), "hook_event_name": event, **extra}
            done = subprocess.run(command, shell=True, input=json.dumps(data), capture_output=True, text=True,
                                  cwd=folder, timeout=120)
            out = json.loads(done.stdout) if done.stdout.strip() else None
            reply = {"code": done.returncode, "output": out, "text": done.stderr.strip()[-300:]}
        print(json.dumps(reply), flush=True)
    return 0


class Helper:
    """One scripted helper program, started and stopped by its process id."""

    def __init__(self, copy: Path, folder: Path, person: str, session: str, log: Path, mode: str = "tell"):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder.resolve()
        self.errors = open(log, "a")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", HELPER_MARK, "helper-program", "--copy", str(copy), "--folder", str(self.folder),
             "--person", person, "--session", session, "--mode", mode],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, text=True, env=ENV)
        self.pid = self.proc.pid

    def step(self, step: str, **kw) -> dict:
        self.proc.stdin.write(json.dumps({"step": step, **kw}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise DarkLineError(f"the helper program (process id {self.pid}) gave no answer")
        return json.loads(line)

    def stop(self) -> None:
        """End the helper's own program by closing its input, then wait for it by its process."""
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
                self.proc.wait(timeout=30)
        else:
            self.proc.wait()
        self.errors.close()


# ---- the scene ---------------------------------------------------------------------------

def _example_statements() -> list[str]:
    """The two signed statements of the saved example session, word for word."""
    texts = []
    for line in EXAMPLE_RECORDS.read_text(encoding="utf-8").split("\n"):
        if not line:
            continue
        act = json.loads(line)["action"]
        if act.get("action") == "change_of_mind":
            texts.append(act["statement"])
    if len(texts) != 2:
        raise DarkLineError(f"{EXAMPLE_RECORDS} does not hold two signed versions")
    return texts


def _build_world(root: Path, passkey) -> dict:
    kinds = load_kinds(TEAM_KINDS)
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, root / "owner.pub")
    shared = root / "shared"
    shared.mkdir()
    copies = {n: init_copy(root / n, n, root / "owner.pub", TEAM_KINDS).resolve() for n in (JONATHAN, MATTHEW)}
    carrier, carrier_pub = keys.generate_keypair()
    helper_keys = {n: keys.generate_keypair() for n in (JONATHAN, MATTHEW)}
    texts = [slips.person_slip_text(JONATHAN, keys.public_key_b64(carrier_pub), JONATHAN,
                                    passkeys.b64u_encode(passkey.public_key_spki_der),
                                    passkeys.b64u_encode(passkey.credential_id), ORIGIN, kinds).encode()]
    allow = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    for n in (JONATHAN, MATTHEW):
        texts.append((f'helper = "{HELPER_OF[n]}"\nversion = 1\nkey = "{keys.public_key_b64(helper_keys[n][1])}"\n'
                      f'copy = "{n}"\nallow = [\n{allow}]\n').encode())
    for n, root_dir in copies.items():
        copy = Copy.open(root_dir)
        for data in texts:
            install_slip(copy, data, keys.sign(owner, data))
        store_helper_key(copy, HELPER_OF[n], helper_keys[n][0])
    store_helper_key(Copy.open(copies[JONATHAN]), JONATHAN, carrier)
    return {"shared": shared.resolve(), "copies": copies}


def _start_up(copy: Path, shared: Path, helper: str, log: Path, track: list) -> subprocess.Popen:
    """Start an `up`; it is on the clean-up list (`track`) the moment it exists."""
    with open(log, "ab") as err:
        proc = subprocess.Popen([sys.executable, "-m", PKG, "up", str(copy), "--shared", str(shared), "--helper",
                                 helper, "--every", "30"], env=ENV, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=err)
    track.append(proc)
    end = time.monotonic() + WAIT
    while True:
        if proc.poll() is not None:
            raise DarkLineError(f"`{PKG} up` for {copy} exited with {proc.returncode} on start (see {log})")
        try:
            if client.call(copy, {"op": "ping"}, timeout=1)["ok"]:
                return proc
        except (client.GatekeeperDown, client.NoAnswer):
            pass
        if time.monotonic() > end:
            raise DarkLineError(f"`{PKG} up` for {copy} did not answer in {WAIT:g} seconds")
        time.sleep(0.1)


def _swap(copies: list[Path]) -> None:
    """Every running copy shares its records and reads the others', twice, so all of them arrive."""
    for _ in range(2):
        for c in copies:
            answer = client.call(c, {"op": "sync"}, timeout=120)
            if not answer.get("ok"):
                raise DarkLineError(f"a sync on {c} failed: {answer}")


def _sign(jonathan: Path, passkey, text: str) -> None:
    answer = client.call(jonathan, {"op": "change", "person": JONATHAN, "statement": text,
                                "assertion": passkey.assertion(text.encode("utf-8"), ORIGIN),
                                "credential": passkeys.b64u_encode(passkey.credential_id)}, timeout=60)
    if not (answer.get("ok") and answer["outcome"]["outcome"] == "accepted"):
        raise DarkLineError(f"Jonathan's signed change was not accepted: {answer}")


def _read(jonathan: Path, names: dict[str, str]) -> dict:
    """What pagedata reads on Jonathan's copy: for each helper, heard or not heard, lit or dark, for
    the one current version."""
    with PageData(jonathan) as pd:
        current = [v for v in pd.changes()["changes"] if v["current"]]
        helpers = pd.helpers()
        version = current[0]["id"]
        graph = pd.graph(version)
    lit = {p["helper"]: p["lit"] for p in graph["paths"]}
    rows = {}
    for h in helpers["helpers"]:
        heard = next(x["heard"] for x in h["heard"] if x["version"] == version)
        rows[names.get(h["id"], h["id"])] = {"heard": heard, "lit": lit.get(h["id"]), "agent": h["name"]}
    return {"version": version, "helpers": rows,
            "coverage": f"{helpers['coverage']}; {graph['coverage'].split('; ', 1)[-1]}"}


def _works(jonathan: Path, names: dict[str, str], version: str) -> dict:
    """The label of every piece of work, from Jonathan's change log, with each work's files."""
    labelled = labels.labels_of(labels.read_log(jonathan / "changes.jsonl"), version)
    with PageData(jonathan) as pd:
        graph = pd.graph()
    name = {i["id"]: i["name"] for i in graph["items"]}
    files: dict[str, list[str]] = {}
    for link in graph["links"]:
        if link["link"] == "CHANGED":
            files.setdefault(link["from"], []).append(name[link["to"]])
    works = [{"work": w.work, "title": name.get(w.work), "who": names.get(w.agent, w.agent), "label": w.label,
              "files": sorted(files.get(w.work, []))} for w in labelled.labels]
    return {"works": works, "coverage": labelled.coverage()}


def run_scene(root, kind: str, say=print) -> dict:
    """Run the scene once in the new folder `root`. Returns what happened (the points `pagedata`
    was read at, the told text, the labels, the checks); stops every `up` and helper it started,
    each by its own process, and lists their process ids under `pids`."""
    if kind not in KINDS:
        raise DarkLineError(f"--kind is one of {', '.join(KINDS)}")
    root = Path(root).resolve()
    if root.exists() and any(root.iterdir()):
        raise DarkLineError(f"{root} is not empty; the scene needs a new, empty folder")
    root.mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir()
    v1_text, v2_text = _example_statements()
    v1, v2 = changes.parse_statement(v1_text), changes.parse_statement(v2_text)
    if v2.based_on:  # the scene has no research notes, so version 2 is signed without the example's citation
        import dataclasses
        v2 = dataclasses.replace(v2, based_on=())
        v2_text = passkeys.canonical_statement(changes._dict(v2)).decode("utf-8")
    choice = {c.title: c.id for c in v1.adds}
    v2_drops = [c.title for c in v1.adds if c.id in v2.goes]
    passkey = passkeys.SoftwarePasskey()
    names = {hooks.agent_item_id(n, SESSION[n]): WHO[n] for n in (JONATHAN, MATTHEW)}
    result: dict = {"kind": kind, "root": str(root), "points": {}, "pids": {"up": [], "helper": []}}
    procs: list[subprocess.Popen] = []  # every `up` started, added the moment it starts
    helpers: list[Helper] = []

    def line(text=""):
        say(text)

    def point(key: str, title: str) -> dict:
        got = _read(jonathan, names)
        result["points"][key] = got
        line(f"pagedata on Jonathan's copy, {title} (version {got['version']}):")
        for who in (WHO[MATTHEW], WHO[JONATHAN]):
            row = got["helpers"].get(who)
            if row is None:
                line(f"  {who}: not in the graph on Jonathan's copy (no line)")
                continue
            line(f"  {who} ({row['agent']}): {'heard' if row['heard'] else 'not heard'}, "
                 f"line {'no line' if row['lit'] is None else 'lit' if row['lit'] else 'dark'}")
        line(f"  covers: {got['coverage']}")
        return got

    try:
        line(f"The dark line, kind: {kind}. Folder: {root}")
        line("What is real: All-Nighter (`up`) on each laptop copy, the hooks program, the sorting, the labels, the")
        line("sync and the signing are the product as it runs. What is made on purpose: the failure, and the helper:")
        line("Matthew's helper and Jonathan's helper are scripted programs that run the real hooks exactly as Claude Code does")
        line("(the same JSON on stdin). The passkey is a software passkey made for this scene; it protects nothing.")
        line()
        world = _build_world(root, passkey)
        jonathan, matthew, shared = world["copies"][JONATHAN], world["copies"][MATTHEW], world["shared"]
        both = [jonathan, matthew]
        up = {}
        for n, copy in ((JONATHAN, jonathan), (MATTHEW, matthew)):
            up[n] = _start_up(copy, shared, HELPER_OF[n], root / "logs" / f"{n}-up.log", procs)
        result["pids"]["up"] += [p.pid for p in procs]
        line(f"1. Two laptop copies, each with its own `up`: Jonathan's (process id {up[JONATHAN].pid}) and Matthew's "
             f"(process id {up[MATTHEW].pid}), sharing {shared}.")
        _sign(jonathan, passkey, v1_text)
        _swap(both)
        line(f"2. Jonathan signs {v1.version}: \"{v1.sentence}\".")
        matthew_helper = Helper(matthew, root / "work" / MATTHEW, MATTHEW, SESSION[MATTHEW], root / "logs" / "matthew-helper.log")
        jonathan_helper = Helper(jonathan, root / "work" / JONATHAN, JONATHAN, SESSION[JONATHAN], root / "logs" / "jonathan-helper.log")
        helpers += [matthew_helper, jonathan_helper]
        result["pids"]["helper"] += [matthew_helper.pid, jonathan_helper.pid]
        for h in (matthew_helper, jonathan_helper):
            answer = h.step("hook", event="SessionStart", extra={"source": "startup"})
            if answer["code"] != 0:
                raise DarkLineError(f"a session start failed: {answer}")
        task, path = FIRST_TASK
        for h, (title, file) in ((matthew_helper, (task, path)), (jonathan_helper, JONATHAN_TASK)):
            claimed = h.step("claim", choice=choice[title], title=title)
            if claimed["code"] != 0:
                raise DarkLineError(f"a task was not taken: {claimed}")
            h.step("write", path=file)
        line(f"3. Matthew's helper (process id {matthew_helper.pid}) takes the task \"{task}\" and touches {path}; "
             f"Jonathan's helper (process id {jonathan_helper.pid}) takes \"{JONATHAN_TASK[0]}\" and touches {JONATHAN_TASK[1]}.")
        _swap(both)
        point("before", "after version 1, before the failure")
        line()

        # the failure, made on purpose
        if kind == "gatekeeper":
            said = miss_gatekeeper(matthew)
            up[MATTHEW].wait(timeout=30)
        else:
            said = miss_helper(matthew_helper.pid, matthew_helper.folder)
            matthew_helper.proc.wait(timeout=30)
        line(f"4. {said}")
        result["miss"] = said
        _sign(jonathan, passkey, v2_text)
        line(f"5. Jonathan signs {v2.version}: \"{v2.sentence}\" (it drops {' and '.join(v2_drops)}).")
        answer = jonathan_helper.step("hook", event="UserPromptSubmit")
        if not answer["output"] or v2.sentence not in answer["output"]["hookSpecificOutput"]["additionalContext"]:
            raise DarkLineError("Jonathan's helper did not hear his words")
        if kind == "helper":
            _swap(both)  # Matthew's gatekeeper is up, so version 2 reaches his copy; his helper is not there to hear it
        line("   Jonathan's helper takes its next step and hears his words.")
        if kind == "gatekeeper":
            title, files = MEANWHILE_TASK
            matthew_helper.step("claim", choice=choice[title], title=title)
            quiet = [matthew_helper.step("write", path=f)["output"] for f in files]
            result["meanwhile_told"] = quiet
            line(f"6. All-Nighter on Matthew's laptop is down and his helper keeps working: it takes the task "
                 f"\"{title}\" and touches {' and '.join(files)}. The hooks let the work through and note it; "
                 "nothing is heard.")
            if any(q is not None for q in quiet):
                raise DarkLineError("a hook said something while All-Nighter was down")
        else:
            line("6. The helper's program is ended, so it builds nothing.")
        point("during", "while the failure lasts")
        line()

        # the failure ends
        if kind == "gatekeeper":
            said, proc = back_gatekeeper(matthew)
            procs.append(proc)
            result["pids"]["up"].append(proc.pid)
            line(f"7. {said}")
            line("   It took in the notes before it served anything. Jonathan's and Matthew's copies swap records.")
            _swap(both)
        else:
            said = back_helper()
            line(f"7. {said}")
            matthew_helper = Helper(matthew, root / "work" / MATTHEW, MATTHEW, SESSION[MATTHEW], root / "logs" / "matthew-helper.log")
            helpers.append(matthew_helper)
            result["pids"]["helper"].append(matthew_helper.pid)
            line(f"   Matthew's helper starts a new session of the same conversation (process id {matthew_helper.pid}).")
        result["back"] = said
        point("after_back", "after it is back, before the helper's next step")
        if kind == "gatekeeper":
            nxt = matthew_helper.step("hook", event="UserPromptSubmit")
            what = "the helper's next step (a prompt)"
        else:
            nxt = matthew_helper.step("hook", event="SessionStart", extra={"source": "resume"})
            what = "the new session's start, before its first step"
        told = (nxt["output"] or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
        result["told"] = told
        result["told_has_jonathan_words"] = v2.sentence in told
        line(f"8. {what}: the hook gives Matthew's helper "
             f"{'Jonathan' + chr(39) + 's words, \"' + v2.sentence + '\"' if result['told_has_jonathan_words'] else 'nothing of Jonathan' + chr(39) + 's words'}.")
        _swap(both)
        point("after_told", "after the helper hears")
        line()
        done = _works(jonathan, names, v2.version)
        result["works"] = done["works"]
        line(f"The label of every piece of work (from Jonathan's change log, {done['coverage']}):")
        for w in done["works"]:
            line(f"  {w['title']} ({w['work']}, {w['who']}; files {', '.join(w['files']) or 'none'}): {w['label']}")
        matthew_works = [w for w in done["works"] if w["who"] == WHO[MATTHEW]]

        def row(point_key):
            return result["points"][point_key]["helpers"]

        checks = {
            "after the failure Matthew's helper is not heard (dark) on Jonathan's copy":
                row("during").get(WHO[MATTHEW], {}).get("heard") is False
                and row("during").get(WHO[MATTHEW], {}).get("lit") is False,
            "after the failure every other helper is heard (lit)":
                row("during").get(WHO[JONATHAN], {}).get("heard") is True
                and all(r["heard"] and r["lit"] for who, r in row("during").items() if who != WHO[MATTHEW]),
            "after it is back the helper hears Jonathan's words before its next action": result["told_has_jonathan_words"],
            "after it is back Matthew's helper is heard and its line is lit":
                row("after_told").get(WHO[MATTHEW], {}).get("heard") is True
                and row("after_told").get(WHO[MATTHEW], {}).get("lit") is True,
        }
        if kind == "gatekeeper":
            meanwhile = [w for w in matthew_works if sorted(w["files"]) == sorted(MEANWHILE_TASK[1])]
            checks["the two files touched meanwhile belong to work labelled built before it heard"] = (
                len(meanwhile) == 1 and meanwhile[0]["label"] == labels.BEFORE_HEARD)
        else:
            checks["the helper built nothing while it was down"] = all(
                w["label"] == labels.BEFORE_CHANGE for w in matthew_works) and len(matthew_works) == 1
        result["checks"] = checks
        result["ok"] = all(checks.values())
        line()
        for text, ok in checks.items():
            line(f"  {'PASS' if ok else 'FAIL'}: {text}")
        line(f"RESULT: {'PASS' if result['ok'] else 'FAIL'}: {sum(checks.values())} of {len(checks)} checks")
        result["summary"] = {
            "points": {k: {who: (r["heard"], r["lit"]) for who, r in p["helpers"].items()}
                       for k, p in result["points"].items()},
            "works": sorted((w["title"], w["who"], w["label"], tuple(w["files"])) for w in done["works"]),
            "told_has_jonathan_words": result["told_has_jonathan_words"]}
        return result
    finally:
        for h in helpers:
            try:
                h.stop()
            except Exception as e:  # noqa: BLE001
                say(f"could not stop the helper program (process id {h.pid}): {e}")
        for p in procs:
            try:
                stop_own(p)
            except Exception as e:  # noqa: BLE001
                say(f"could not stop All-Nighter (process id {p.pid}): {e}")
        result["left_running"] = [p.pid for p in procs if p.poll() is None] + [
            h.pid for h in helpers if h.proc.poll() is None]


# ---- the command line --------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog=f"python -m {HELPER_MARK}",
                                description="Make one helper miss a signed change on purpose, and bring it back.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("miss", "back"):
        s = sub.add_parser(name)
        s.add_argument("--kind", required=True, choices=KINDS)
        s.add_argument("--copy", help="the laptop's copy folder (kind gatekeeper)")
        if name == "miss":
            s.add_argument("--pid", type=int, help="the helper program's process id (kind helper)")
            s.add_argument("--folder", help="the helper's working folder (kind helper)")
    s = sub.add_parser("scene")
    s.add_argument("root", help="a new, empty folder")
    s.add_argument("--kind", required=True, choices=KINDS)
    s = sub.add_parser("helper-program")
    s.add_argument("--copy", required=True)
    s.add_argument("--folder", required=True)
    s.add_argument("--person", required=True)
    s.add_argument("--session", required=True)
    s.add_argument("--mode", default="tell", choices=("record", "tell", "stop"))
    args = p.parse_args(argv)
    try:
        if args.cmd == "helper-program":
            return helper_program(Path(args.copy), Path(args.folder).resolve(), args.person, args.session, args.mode)
        if args.cmd == "scene":
            return 0 if run_scene(args.root, args.kind)["ok"] else 1
        if args.kind == "gatekeeper":
            if not args.copy:
                raise DarkLineError("--copy is needed for kind gatekeeper; nothing was done")
            print(miss_gatekeeper(args.copy) if args.cmd == "miss" else back_gatekeeper(args.copy)[0])
        elif args.cmd == "miss":
            if args.pid is None or not args.folder:
                raise DarkLineError("--pid and --folder are needed for kind helper; nothing was stopped")
            print(miss_helper(args.pid, args.folder))
        else:
            print(back_helper())
        return 0
    except DarkLineError as e:
        print(f"refused: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
