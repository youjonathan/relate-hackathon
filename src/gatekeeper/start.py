"""`start`: from a finished `./setup` to the kit running for one person and their agents
(docs/start.md).

One command, run from the project's folder: it makes (or finds) the owner's key, the laptop's
copy on the team's kinds, the page server, the person's passkey (made in the browser, admitted
here after the person compares its fingerprint), the laptop's one helper identity, `up` and the
hooks. It signs the two permission slips with the owner key, asking its passphrase on the
terminal, and nothing else: it never makes or uses a passkey, signs no change, writes no version.

Everything it keeps is outside the project, in one folder (`--home`). Running it again with
everything in place asks nothing and changes nothing.
"""

import argparse
import base64
import contextlib
import errno
import hashlib
import io
import json
import math
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import copy as copy_mod, githubadmit, githubkeys, hooks, invitecodes, keys, kindsupgrade, launcher, launcher_win, oscompat, ownerkeyio, passkeys, secretstore, setupkit, slips, teamrelease
from .cli import (CliError, _ask_passphrase, _make_owner_key,
                  _new_passphrase, cd_then, default_key_path, new_key_example, script_command, shell_quote)
from .copy import Copy, CopyError
from .gatekeeper import GatekeeperError
from .invitecodes import (COPY_SUFFIX, DEFAULT_PREFIX, HELPER_SUFFIX, LEGACY_PREFIX, PERSON_MAX, Home, StartError, check_git_address,  # noqa: F401
                          check_person, command_of, read_json)
from .name import PRODUCT_NAME

REPO = Path(__file__).resolve().parents[2]
TEAM_KINDS = REPO / "kinds" / "team.toml"
START_SCRIPT = REPO / "start"
BRIDGE_SCRIPT = REPO / "tools" / "shared-bridge" / "bridge.py"
FIRST_PORT = 8770
LAST_PORT = 8870
DEFAULT_MODE = "tell"
WAIT_PASSKEY_SECONDS = 20 * 60  # how long a run waits for the person to make their passkey
PASSPHRASE_TRIES = 3
STOP_WAIT_SECONDS = 90  # how long a run waits for a stopped process to exit
LISTEN_WAIT_SECONDS = 90  # how long a run waits for the page server to say it is listening
HELPER_COMMANDS = ("claude", "codex", "opencode", "cursor-agent", "aider", "gemini")  # what the helper check calls an AI coding helper
SHELL_MARKER = "/.claude/shell-snapshots/"   # a shell Claude Code starts carries this in its command line
RUNNERS = re.compile(r"(?i)python(?:\d+(?:\.\d+)*)?|node|bun|deno")   # programs that run a script: look at the script
HELPER_PATH_END = re.compile(r"/(?:" + "|".join(map(re.escape, HELPER_COMMANDS)) + r")(?:\s+[^/]*)?\Z")
PARENT_LEVELS = 4   # how many parents up the helper check looks
HELPER_COMMAND_SHOWN = 80   # how much of a helper's command the check prints
ADMISSION_FILE = re.compile(r"\A(?P<name>.+)-(?P<fingerprint>[0-9a-f]{16})\.json\Z")


def say(text: str = "") -> None:
    print(text, flush=True)


# ---- the words and the events (the desktop app reads `--events`) ----------------------------------------

WORDS = {
    # stand-in words (picks page)
    "step_copy": "Your team copy is ready.",
    # stand-in words (picks page)
    "step_page": "The team page is running.",
    # stand-in words (picks page)
    "step_slips": "Your permission slips are in place.",
    # stand-in words (picks page)
    "step_up": "Your agent's listener is running.",
    # stand-in words (picks page)
    "step_hooks": "Your agents are wired in.",
    # stand-in words (picks page)
    "step_done": "Everything is running.",
    # stand-in words (picks page)
    "events_need_person": "Give --person NAME, the name the team will know you by; this run cannot ask. Nothing was made",
    # stand-in words (picks page)
    "events_need_github": "The app starts a project with --github LOGIN (you are signed in with GitHub); nothing was made",
    # stand-in words (picks page)
    "app_cannot_ask": "The app cannot ask this ({why}); nothing more was done. Run the same command in Terminal to answer it",
    # stand-in words (picks page)
    "app_fingerprint": "The app's own key fingerprint was given, so there is no question to answer.",
    # stand-in words (picks page)
    "stop_helpers": "Stop the agents listed above, then start again. Nothing was admitted",
    # stand-in words (picks page)
    "pub_other_key": "The public key at {pub} belongs to another owner key than the one the app holds; nothing was changed",
    # stand-in words (picks page)
    "copy_other_key": "The copy at {copy} was made for a different owner key than the one the app holds; nothing was changed. "
                      "Start a new copy with a new --home",
    # stand-in words (picks page)
    "made_pub": "Saved the owner's public key at {pub} (key id {key_id}). The private key stays in the app.",
    # stand-in words (picks page)
    "stopped": "Stopped. Nothing is half done that the next run cannot carry on from.",
    # stand-in words (picks page)
    "bad_answer": "--answer takes publish=yes or publish=no, not {given}; nothing was made",
    # stand-in words (picks page)
    "publish_ask_public": ("{url} is a public repository: anyone on the internet can read what is pushed there, including every "
                           "signed change with its words and reasons, and who signed it and when. Push the team's plan to this repo?"),
    # stand-in words (picks page)
    "publish_ask_unknown": ("{url} may be a public repository (it could not be checked). If it is, anyone on the internet can read "
                            "what is pushed there, including every signed change with its words and reasons, and who signed it "
                            "and when. Push the team's plan to this repo?"),
    # stand-in words (picks page)
    "check_skipped_app": "Could not check that {login} is a collaborator of {repo}. Going on; check it on GitHub if the team's copies cannot push.",
}


class Asked(Exception):
    """`--events` needs an answer it was not given: the `ask` event is out, nothing was made, the exit status is 3."""


class Events:
    """`--events`: stdout carries one JSON object per line and nothing else. The real stdout is kept for the
    events; file descriptor 1 now leads to stderr (so a child process that writes to it cannot break the stream)
    and `sys.stdout` turns every line other code prints into a `say` event."""

    def __init__(self):
        self.out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        sys.stdout.flush()
        os.dup2(2, 1)
        self.pending = ""
        self.real_stdout = sys.stdout
        sys.stdout = self

    def send(self, event: str, **fields) -> None:
        self.out.write(json.dumps({"event": event, **fields}) + "\n")
        self.out.flush()

    def write(self, text: str) -> int:
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            if line.strip():
                self.send("say", text=line)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        if self.pending.strip():
            self.send("say", text=self.pending)
        self.pending = ""
        sys.stdout = self.real_stdout


EVENTS: Events | None = None
GIVEN_ANSWERS: dict = {}   # `--answer KEY=yes|no`: the app's answers to questions a terminal would ask
GIVEN_OWNER_KEY = None   # the private key `--owner-key-stdin` read: it signs, nothing on disk is read or asked


def event(name: str, **fields) -> None:
    if EVENTS is not None:
        EVENTS.send(name, **fields)


def step(key: str, words: str, **fields) -> None:
    """The progress callback: a `step` event for the app's ticking lines; the plain command line prints nothing here."""
    event("step", key=key, text=WORDS[words], **fields)


# ---- where things live -------------------------------------------------------------------

def project_of(folder: Path) -> Path:
    """The project is the main working folder of the git repo the person stands in (the first
    `git worktree list` shows), whichever folder or worktree of it that is; outside a repo it is the
    folder itself."""
    folder = folder.resolve()
    try:
        main = hooks.worktrees(folder)[0]
    except (OSError, IndexError):
        return folder
    return main if main.is_dir() else folder


def default_home(project: Path) -> Path:
    label = re.sub(r"[^A-Za-z0-9._-]", "-", project.name) or "project"
    digest = hashlib.sha256(str(project).encode("utf-8")).hexdigest()[:8]
    return Path.home() / ".local" / "share" / PRODUCT_NAME / f"{label}-{digest}"


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---- processes: found and stopped only by process id, after a check ------------------------

def up_pid(copy_root: Path) -> int | None:
    """The process id of this copy's running `up`, by the stop rule in CLAUDE.md: the copy's
    state file says "up": true and `ps` shows `gatekeeper up` with this copy folder."""
    try:
        state = read_json(copy_root / "state.json")
    except StartError:
        return None
    if not state or state.get("up") is not True:
        return None
    cmd = command_of(state.get("pid"))
    return state["pid"] if cmd and f"gatekeeper up {copy_root} --shared" in cmd else None


def page_pid(home: Home) -> int | None:
    """The page server's process id, by the same rule, from `pageserver.json` in the home."""
    try:
        state = read_json(home.page)
    except StartError:
        return None
    if not state or state.get("up") is not True:
        return None
    cmd = command_of(state.get("pid"))
    ok = cmd and f"gatekeeper.pageserver {home.copy} --port {state.get('port')}" in cmd
    return state["pid"] if ok else None


def bridge_pid(home: Home) -> int | None:
    """The git-mode bridge's process id, by the same rule, from `bridge.json` in the home: the file says
    up and `ps` shows `bridge.py` with this home's git store."""
    return invitecodes.bridge_pid(home, command_of)


def pid_gone(pid: int) -> bool:
    if oscompat.IS_WINDOWS:   # `os.kill(pid, 0)` would end the process there
        return oscompat.pid_alive(pid) is False   # an ended process is not 'still active' even before it is collected
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return command_of(pid) is None  # a zombie is gone for our purposes


def wait_until(check, seconds: float, step: float = 0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(step)
    return None


def log_tail(path: Path, offset: int = 0, lines: int = 6) -> str:
    try:
        text = path.read_bytes()[offset:].decode("utf-8", "replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])


def is_started_up(pid, proc: subprocess.Popen) -> bool:
    """Whether the process id an `up` wrote in its state file is the one `proc` started. On Windows the venv's
    `python.exe` is a launcher that runs the real Python as its child, so the file holds the child's id."""
    if pid == proc.pid:
        return True
    return bool(oscompat.IS_WINDOWS and isinstance(pid, int) and oscompat.parent_pid(pid) == proc.pid)


def stop_process(pid: int) -> None:
    """Ask the process with this recorded id to stop: SIGTERM on POSIX. On Windows the venv's `python.exe` is a launcher
    that runs the real Python as its child, so the recorded id may be the launcher's: `taskkill /T` ends it and everything
    it started. Raises what `os.kill` raises: `ProcessLookupError` when there is no such process, else `OSError`."""
    if not oscompat.IS_WINDOWS:
        os.kill(pid, signal.SIGTERM)
        return
    try:
        done = subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise OSError(errno.ETIMEDOUT, "taskkill did not finish in 30 seconds") from None
    if done.returncode == 128:   # taskkill's code for 'no such process'
        raise ProcessLookupError(pid)
    if done.returncode != 0:
        raise OSError(errno.EPERM, (done.stderr or done.stdout or b"taskkill failed").decode("utf-8", "replace").strip())


def spawn(argv: list[str], log_path: Path, cwd: Path, drop: tuple = ()) -> subprocess.Popen:
    """Start a program that keeps running after this command ends: a new session, no input,
    its output in a log. `drop` names environment variables the program does not get."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1")
    with open(log_path, "ab") as log:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                cwd=str(cwd), env=env, start_new_session=True)


def port_is_free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except (OSError, OverflowError):
            return False
    return True


def check_port(port: int) -> int:
    if not 1 <= port <= 65535:
        raise StartError(f"--port {port} is not a port number; give a whole number from 1 to 65535 "
                         "(for example 8770). Nothing was made")
    return port


def check_wait_seconds(seconds: float) -> float:
    if not (isinstance(seconds, (int, float)) and math.isfinite(seconds) and seconds > 0):
        raise StartError(f"--wait-seconds {seconds} is not a number of seconds to wait; give a number above 0 "
                         "(for example 1200). Nothing was made")
    return seconds


def first_free_port() -> int:
    for port in range(FIRST_PORT, LAST_PORT + 1):
        if port_is_free(port):
            return port
    raise StartError(f"no free port from {FIRST_PORT} to {LAST_PORT}; close something and run again, "
                     "or give --port")


# ---- the terminal ---------------------------------------------------------------------------

def need_terminal(why: str) -> None:
    if EVENTS is not None:
        raise StartError(WORDS["app_cannot_ask"].format(why=why))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise StartError(f"this needs a terminal to {why}; run it in a terminal window")


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        raise StartError("no answer was typed; nothing more was done. Run the same command again to carry on") from None


# ---- the checks that come before anything is made -------------------------------------------

def check_owner_key(key_path: Path, person: str | None = None) -> bool:
    """True when the key is there and encrypted (to use); False when there is none (to make).
    An existing key is never changed: one with no passphrase is refused. `person` (when known)
    names the folder in the example path the refusals give for a new key."""
    pub_path = key_path.parent / "owner.pub"
    own_folder = ("A new owner key needs a folder of its own, because its public key is always saved as "
                  f"owner.pub beside it. For example: --key {new_key_example(key_path, person)}.")
    if key_path.exists():
        try:
            encrypted = keys.is_encrypted(key_path)
        except (OSError, keys.KeyFileError) as e:
            raise StartError(f"the owner key at {key_path} cannot be read ({e}); nothing was changed") from None
        if not encrypted:
            raise StartError(
                f"The owner key at {key_path} has no passphrase, and this command never uses a key like that. "
                "Either give --key a path in a new folder (a key with a passphrase is made there), or move the "
                f"old key aside yourself and run again. {own_folder} Nothing was made or changed.")
        if not pub_path.exists():
            raise StartError(f"{pub_path} is missing next to the owner key; nothing was changed. "
                             f"Put the public key back, or give --key a path in a new folder. {own_folder}")
        return True
    if pub_path.exists():
        raise StartError(f"{pub_path} is there but the key is not; not overwriting. {own_folder} "
                         "Nothing was made or changed.")
    return False


def check_copy(home: Home, copy_name: str, pub_path: Path | None, owner_public=None) -> bool:
    """True when the copy is already made and fits; False when it still has to be made.
    A copy made with another kinds file, another name or another owner is never touched. A copy
    whose kinds in force are not the repo's `kinds/team.toml` fits when the repo's file only adds
    to them (`pending_upgrade` says so); a file that does more than add stops the run, with why."""
    toml_path = home.copy / "copy.toml"
    if not toml_path.exists():
        return False
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StartError(f"{toml_path} cannot be read; nothing was changed") from None
    pending_upgrade(home)
    if data.get("name") != copy_name:
        raise StartError(f"the copy at {home.copy} is named {data.get('name')!r}, not {copy_name!r}; "
                         "nothing was changed")
    if owner_public is not None:   # `--owner-key-stdin`: the key the app holds, not a file
        try:
            same = (home.copy / "owner.pub").read_text().strip() == base64.b64encode(
                owner_public.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
        except OSError:
            same = False
        if not same:
            raise StartError(WORDS["copy_other_key"].format(copy=home.copy))
    if pub_path is not None:
        try:
            same = (home.copy / "owner.pub").read_text().strip() == pub_path.read_text().strip()
        except OSError:
            same = False
        if not same:
            raise StartError(f"the copy at {home.copy} was made for a different owner key than the one at "
                             f"{pub_path.parent}; nothing was changed. Run with the key it was made with "
                             "(--key), or start a new copy with a new --home")
    return True


# ---- the owner key: loaded only to sign, dropped straight after ----------------------------

def with_owner_key(key_path: Path, prompt: str, use):
    """Ask the passphrase on the terminal, call `use(private key)` and let the key go; the result
    of `use` is returned. The passphrase and the loaded key live only inside this function. With
    `--owner-key-stdin` the key was given: nothing is asked and no file is read."""
    if GIVEN_OWNER_KEY is not None:
        return use(GIVEN_OWNER_KEY)
    need_terminal("ask the owner key's passphrase")
    for attempt in range(PASSPHRASE_TRIES):
        try:
            passphrase = _ask_passphrase(prompt)
        except CliError as e:
            raise StartError(str(e)) from None
        if not passphrase:
            say("Nothing was typed; the owner key's passphrase is not empty. That counts as one wrong try.")
            continue
        try:
            private = keys.load_private_key(key_path, passphrase)
        except keys.WrongPassphrase:
            say("That passphrase does not open the owner key.")
            continue
        except Exception:
            raise StartError(f"cannot read the owner key at {key_path}") from None
        finally:
            passphrase = None
        try:
            return use(private)
        finally:
            private = None
    raise StartError("the passphrase was wrong three times; nothing was signed. Run the same command again")


def sign_with_owner_key(key_path: Path, jobs: list[bytes]) -> list[str]:
    """Sign each text with the owner key, asking its passphrase once."""
    return with_owner_key(key_path, "Owner key passphrase (signs this laptop's slips): ",
                          lambda private: [keys.sign(private, data) for data in jobs])


def pending_upgrade(home: Home):
    """None when the copy in the home already has the repo's `kinds/team.toml` in force (or once did),
    or its kinds in force already hold everything the file has; otherwise `(copy, newer kinds, the file's bytes)` when that file only adds to the copy's kinds in
    force. A StartError, with the reason (which kind, link or field), when it does more than add."""
    try:
        data = TEAM_KINDS.read_bytes()
        copy = Copy.open(home.copy)
        new = kindsupgrade.read(data, str(TEAM_KINDS))
    except (OSError, CopyError, kindsupgrade.UpgradeError) as e:
        raise StartError(f"{e}; nothing was changed") from None
    if new.sha256 == copy.kinds.sha256 or new.sha256 in copy.kinds_history:
        return None
    if wrong := kindsupgrade.problems(copy.kinds, new):
        if kindsupgrade.held(copy.kinds, new):
            return None   # the kinds in force hold everything this file has: nothing to offer
        raise StartError(
            f"The copy at {home.copy} was made with an older kinds file than this repo's kinds/team.toml, "
            "so the newer pieces would not work in it, and the newer file cannot be taken as an upgrade "
            f"because it does more than add: {'; '.join(wrong)}. Nothing was changed. To start a new copy, "
            f"stop this one ({script_command(START_SCRIPT)} --stop), then run again with a new --home.")
    return copy, new, data


def offer_upgrade(home: Home, key_path: Path, upgrade) -> None:
    """Say what the newer kinds file adds, ask once (only a typed yes or y goes on), stop this
    project's page server and `up` (the copy lock is theirs), ask the owner key's passphrase and put
    the newer kinds in force with a signed record in the change log. The run then starts both again."""
    from .gatekeeper import Gatekeeper, GatekeeperError
    copy, new, data = upgrade
    need_terminal("ask whether to upgrade the copy's kinds")
    say(f"The copy at {home.copy} has older kinds than this repo's kinds/team.toml. The newer file only adds:")
    for line in kindsupgrade.additions(copy.kinds, new):
        say(f"  {line}")
    say("Nothing is removed or changed in what you already have; your signed changes and slips stay valid and "
        "no new passkey is needed. The owner signs the upgrade into the change log.")
    if ask("Put these kinds in force in this copy? (yes/no) ").lower() not in ("yes", "y"):
        raise StartError("the kinds were not upgraded; nothing was changed. Run again and answer yes to upgrade, "
                         "or start a new copy with a new --home")
    if stop_everything(home) != 0:
        raise StartError("the page server or `up` could not be stopped, so the copy's kinds were not upgraded; "
                         "nothing was changed by the upgrade")

    def put_in_force(private) -> object:
        try:
            gk = Gatekeeper.open(home.copy, lock_attempts=8, lock_wait=0.25)
        except GatekeeperError as e:
            raise StartError(f"the copy could not be opened to upgrade it: {e}") from None
        with gk:
            return gk.upgrade_kinds(data, private)

    out = with_owner_key(key_path, "Owner key passphrase (puts the newer kinds in force): ", put_in_force)
    if out.outcome != "accepted":
        raise StartError(f"the kinds were not upgraded: {out.headline}: {out.reason}")
    say(f"Upgraded the copy's kinds: signed with the owner key as record {out.seq} in the change log.")


def make_owner_key(key_path: Path) -> None:
    need_terminal("ask for the owner key's passphrase")
    say(f"No owner key at {key_path} yet. It will be made now, protected by a passphrase you type twice.")
    say("Nothing shows as you type. You will be asked for it again each time something new must be signed.")
    try:
        passphrase = _new_passphrase()
        _make_owner_key(key_path, passphrase)
    except CliError as e:
        raise StartError(str(e).replace("; pick one, or use --no-passphrase", "; run again and type one")) from None
    finally:
        passphrase = None
    say(f"Made the owner key at {key_path} (key id {keys.key_id(keys.load_public_key(key_path.parent / 'owner.pub'))}).")


# ---- the copy, the page server, `up` -----------------------------------------------------------

def make_copy(home: Home, copy_name: str, pub_path: Path) -> None:
    try:
        copy_mod.init_copy(home.copy, copy_name, pub_path, TEAM_KINDS)
    except CopyError as e:
        raise StartError(str(e)) from None
    say(f"Made the copy {copy_name} at {home.copy} with the team's kinds.")


def make_graph_once(copy: Copy) -> None:
    """The page server cannot start on a graph nobody has opened; open and close it once."""
    from .gatekeeper import Gatekeeper, GatekeeperError
    if any(copy.graph_dir.iterdir()):
        return
    try:
        Gatekeeper.open(copy.root, lock_attempts=2, lock_wait=0.1).close()
    except GatekeeperError as e:
        raise StartError(f"the copy's graph could not be made: {e}") from None


def start_page_server(home: Home, port: int, person: str, project: Path | None = None) -> int:
    log_path = home.logs / "pageserver.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    proc = spawn([sys.executable, "-u", "-m", "gatekeeper.pageserver", str(home.copy), "--port", str(port),
                  "--person", person, "--claude-code", *(["--project", str(project)] if project else [])],
                 log_path, home.root)
    # its process id is kept at once, so that an interrupted wait leaves nothing running untracked
    record = {"up": True, "pid": proc.pid, "port": port, "copy": str(home.copy), "person": person,
              "log": str(log_path)}
    write_json(home.page, record)

    def give_up() -> None:
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
            with contextlib.suppress(subprocess.SubprocessError):
                proc.wait(timeout=30)
        with contextlib.suppress(OSError):
            write_json(home.page, {**record, "up": False})

    listening = f"listening on http://localhost:{port}/"
    try:
        ok = wait_until(lambda: proc.poll() is not None or listening in log_tail(log_path, offset, 50), LISTEN_WAIT_SECONDS)
    except BaseException:   # Ctrl-C included: stop what was started, then let it go on
        give_up()
        raise
    if proc.poll() is not None or not ok:
        give_up()
        raise StartError(f"the page server did not start (log: {log_path}): {log_tail(log_path, offset)}")
    return proc.pid


def push_marker_path(home: Home) -> Path:
    """Where `up` leaves the mark that a person's change is to be pushed at once (git mode); in the home, never in `shared/`."""
    return home.root / "push-now"


def start_up(home: Home, copy: Copy, helper: str, project: Path | None = None, push_marker: Path | None = None) -> int:
    project = project if project is not None else project_of(Path.cwd())  # `start` and `join` run in the project's folder
    log_path = home.logs / "up.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    proc = spawn([sys.executable, "-m", "gatekeeper", "up", str(home.copy), "--shared", str(home.shared),
                  "--helper", helper, "--project", str(project),
                  *(["--push-marker", str(push_marker)] if push_marker is not None else [])], log_path, home.root,
                 drop=("ANTHROPIC_API_KEY",))   # `up` never needs the key; the page server holds its own copy

    def ready():
        if proc.poll() is not None:
            return True
        try:
            state = read_json(copy.state_path)
        except StartError:
            return False
        return bool(state and state.get("up") is True and is_started_up(state.get("pid"), proc)
                    and copy.socket_path.exists())

    try:
        wait_until(ready, 180)
    except BaseException:   # Ctrl-C included: `up` has no process id kept yet, so stop what was started
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
        raise
    running = up_pid(home.copy)
    if proc.poll() is not None or running is None or not is_started_up(running, proc):
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
        raise StartError(f"`up` did not start (log: {log_path}): {log_tail(log_path, offset)}")
    return running


def open_in_browser(url: str) -> None:
    if os.environ.get("RELATE_NO_BROWSER") == "1":   # tests and checks set this: never a browser on the laptop
        say(f"Opening the browser is switched off (RELATE_NO_BROWSER=1); open {url} yourself.")
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.Popen([opener, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        say(f"Could not run {opener}; open {url} yourself.")


# ---- the helper check before a person is admitted --------------------------------------------

STOP_HELPERS_FIRST = (
    "Before you go on, stop every AI coding helper working in this project. A helper could "
    "leave a request of its own to be admitted. This command shows you the fingerprint to compare and admits only "
    "the key you confirm.")


def processes_in(folders: list[Path]) -> list[tuple[int, str, str]] | None:
    """(process id, program name, command) of every process whose working folder is inside one of
    `folders`, from `lsof` (no sudo, no package; its `c` field is the program name: whole on this Mac, but other
    systems may cut it, so `looks_like_helper` also takes a cut name); None when `lsof` is missing or fails. Best effort: it sees only what the person's own
    account may see. Windows has no `lsof`: None, "cannot tell" (see `codex_found`, `check_helpers`)."""
    if oscompat.IS_WINDOWS:
        return None
    try:
        done = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fpcn"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode not in (0, 1) or not done.stdout:
        return None
    roots = []
    for f in folders:
        with contextlib.suppress(OSError):
            roots.append(f.resolve())
    found, pid, names = [], None, {}
    for line in done.stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("c") and pid is not None:
            names[pid] = line[1:]
        elif line.startswith("n") and pid is not None:
            where = Path(line[1:])
            if any(where == r or r in where.parents for r in roots) and pid not in [p for p, _n, _c in found]:
                found.append((pid, names.get(pid, ""), command_of(pid) or ""))
    return found


def looks_like_helper(command: str, name: str = "") -> bool:
    """Whether a process is one of `HELPER_COMMANDS`: by its program `name` (as `lsof` or `ps -o comm=`
    gives it, which does not split at spaces), by the command line's program name, by the script's name
    when a runner (`RUNNERS`: `node`, `python3.12`, `…/MacOS/Python` and so on) starts it, by the program
    path ending in the name (a folder name with a space, such as "Application Support", cuts the words), or
    by the marker of a shell Claude Code started (`SHELL_MARKER`).
    It errs to safe: a program started by full path whose last argument names a helper (for example
    `/usr/bin/less /Users/x/notes/claude`) is flagged too, and the person is only asked."""
    if SHELL_MARKER in command:
        return True
    for h in HELPER_COMMANDS:
        if name and (name == h or (len(name) >= 9 and h.startswith(name))):
            return True
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    names = []
    if words:
        names.append(os.path.basename(words[0]))
        if RUNNERS.fullmatch(names[0]):
            script = next((w for w in words[1:] if not w.startswith("-") and w not in ("run", "x")), None)   # `deno run`, `bun run`
            if script:
                names.append(os.path.basename(script))
    names = [n.rsplit(".", 1)[0] if n.endswith((".js", ".mjs", ".cjs", ".ts", ".py")) else n for n in names]
    if any(n in HELPER_COMMANDS for n in names):
        return True
    return command.startswith("/") and HELPER_PATH_END.search(command.split(" -", 1)[0]) is not None


def parent_of(pid: int) -> int | None:
    return oscompat.parent_pid(pid)


def program_name_of(pid: int) -> str:
    """The program's base name from `ps -o comm=` (whole path, spaces kept)."""
    return oscompat.process_name(pid)


def helper_parents(pid: int, stop_at: set[int], levels: int = PARENT_LEVELS) -> list[tuple[int, str]]:
    """The parents of `pid` (a few levels up, stopping at process 1 or a process in `stop_at`) that are
    helpers: (process id, command). Read-only."""
    found, here = [], pid
    for _ in range(levels):
        here = parent_of(here)
        if here is None or here <= 1 or here in stop_at:
            break
        cmd = command_of(here) or ""
        if looks_like_helper(cmd, program_name_of(here)):
            found.append((here, cmd))
    return found


STOP_HELPERS_GITHUB = "Stop every AI coding helper working in this project before you go on."   # stand-in words (picks page)


def check_helpers(project: Path, skip: set[int], passkey: bool = True) -> None:
    """Say to stop the helpers, then look (best effort) for ones working in this project, directly or as
    the parent of a process that is; any found: ask whether to carry on. It never touches a process. A
    "no" is a stop with nothing admitted."""
    say(STOP_HELPERS_FIRST if passkey else STOP_HELPERS_GITHUB)
    folders = [project]
    with contextlib.suppress(OSError):
        folders += hooks.worktrees(project)
    seen = processes_in(folders)
    if seen is None:
        # stand-in words (picks page)
        why = "Windows cannot list which programs work in a folder" if oscompat.IS_WINDOWS else "lsof did not work here"
        say(f"The check for running helpers could not run ({why}); carrying on. The "
            "fingerprint comparison still protects the admission.")
        return
    mine = {os.getpid(), os.getppid(), *skip}
    helpers, lines = set(), []
    for pid, name, cmd in seen:
        if pid in mine:
            continue
        if looks_like_helper(cmd, name):
            if pid not in helpers:
                helpers.add(pid)
                lines.append((pid, cmd, "working in this project"))
        for parent, pcmd in helper_parents(pid, mine):
            if parent not in helpers:
                helpers.add(parent)
                lines.append((parent, pcmd, f"its child, process id {pid} ({name or 'a process'}), is working in this project"))
    if not helpers:
        say("This check (best effort) found no AI coding helper working in this project's folders. It cannot "
            "see every helper. A Claude Code session whose own working folder is elsewhere is seen only while "
            "one of its commands is running in this project and still attached to it; between commands, or "
            "when a command was left running on its own, it is not seen. Nor is one under another name.")
        return
    say("These look like AI coding helpers working in this project:")
    for pid, cmd, why in lines:
        cut = cmd if len(cmd) <= HELPER_COMMAND_SHOWN else cmd[:HELPER_COMMAND_SHOWN - 3] + "..."
        say(f"  process id {pid}:  {cut}  ({why})")
    say("(This command does not stop them; you do.)")
    if EVENTS is not None:
        raise StartError(WORDS["stop_helpers"])
    need_terminal("answer whether to carry on")
    if ask("Stop them first. Carry on anyway? (yes/no) ").lower() != "yes":
        raise StartError("Stopped at your word, before the passkey. Nothing was admitted. What is already made "
                         "stays (the owner key, the copy, start.json) and the page server is still running. "
                         "Stop the helpers and run the same command again; it carries on from here.")


# ---- the person's passkey and the two slips ----------------------------------------------------------

def person_slip_of(copy: Copy, person: str, origin: str):
    """The person's slip: a GitHub slip as it is (it has no address), a passkey slip when it is for
    this page's address; None when there is none. A passkey slip for another address could never
    sign here, so it stops the run with the plain reason."""
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(person)
    if slip is None or not slip.is_person:
        return None
    if slip.form == "github":
        return slip
    if slip.origin != origin:
        raise StartError(
            f"{person}'s passkey slip in this copy is for {slip.origin}, but this page is at {origin}, so it "
            f"could not sign here and nothing was changed. Run again with --port {slip.origin.rsplit(':', 1)[-1]} "
            "(the port the passkey was made on), or start a new copy with a new --home.")
    return slip


ADMIT_PROBLEMS = (githubadmit.AdmitError, slips.SlipError, GatekeeperError, CopyError, OSError)   # one plain line each
GITHUB_FINGERPRINT_QUESTION = ("Check it matches the key fingerprint your own desktop app shows (the app's "
                               "sign-in screen). Same? (yes/no) ")
SWITCH_WARNING = ("Switch only after every copy of this project shows {person}'s last passkey change: a passkey "
                  "change still travelling when the new slip is installed is refused for good on a copy that "
                  "had not read it. Every copy must also run the code that knows GitHub slips. ")


def repo_of_url(url: str) -> str | None:
    """OWNER/REPO when `url` is a GitHub address (github.com); None otherwise."""
    m = re.fullmatch(r"(?:https://(?:[^/@]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                     r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", (url or "").strip())
    return f"{m[1]}/{m[2]}" if m else None


def project_repo(project: Path) -> str | None:
    """OWNER/REPO of the project's GitHub repo, from the project folder's `origin` when it is on
    github.com; None otherwise."""
    try:
        done = subprocess.run(["git", "-C", str(project), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return repo_of_url(done.stdout)


def warn_repo_access(login: str, project: Path) -> None:
    repo = project_repo(project)
    if repo is None:
        return
    reach = githubkeys.check_repo_access(login, repo)
    if reach is False:
        say(f"Warning: GitHub says {login} cannot reach {repo}; check you mean this account.")
    elif reach is None:
        say(f"Note: could not check whether {login} can reach {repo}.")


# ---- git mode: the team's plan on branches of the project's own repository (docs/sync.md) ---------

HOME_LINE = re.compile(r"relate-home ([A-Za-z0-9_-]{8,64})")   # the first line of every commit the bridge pushes


def repo_key(url: str) -> str:
    """A form of a repo address that two spellings of the same repo share: github.com addresses by
    lowercase OWNER/REPO, any other by its path or text without a trailing `.git` or slash."""
    if (repo := repo_of_url(url)) is not None:
        return "github.com/" + repo.lower()
    text = re.sub(r"(?i)\A(https?://)[^/@:]+@", r"\1", url.strip())
    if text.startswith("file://"):
        text = text[len("file://"):]
    if text.startswith("/"):
        with contextlib.suppress(OSError):
            text = str(Path(text).resolve())
    return re.sub(r"(?:\.git)?/*\Z", "", text)


def same_repo(a: str, b: str) -> bool:
    return repo_key(a) == repo_key(b)


def host_owner_repo(url: str) -> tuple[str, str, str] | None:
    """(host, owner, repo), lowercase, of an address: `https://[user@]host[:port]/owner/repo[.git]`,
    `[user@]host:owner/repo[.git]` (an ssh alias too), `ssh://...`; the last two path parts are the owner and
    the repo. None when the address has no such shape."""
    text = re.sub(r"(?:\.git)?/*\Z", "", url.strip())
    m = (re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*://(?:[^/@]*@)?([^/:@]*)(?::\d+)?/(?:.*/)?([^/]+)/([^/]+)", text)
         or re.fullmatch(r"(?:[^/@:\s]+@)?([^/:@\s]+):(?:.*/)?([^/:]+)/([^/:]+)", text))
    return tuple(x.lower() for x in m.groups()) if m else None


def repo_relation(a: str, b: str) -> str:
    """`same` (the same repo by `repo_key`, or the same host, owner and repo), `other-host` (the same owner and
    repo name on different hosts: an ssh alias that only `~/.ssh/config` knows can look like this), or `different`."""
    if same_repo(a, b):
        return "same"
    x, y = host_owner_repo(a), host_owner_repo(b)
    if x is None or y is None or x[1:] != y[1:]:
        return "different"
    return "same" if x[0] == y[0] else "other-host"


def project_origin(project: Path) -> str:
    """The project folder's `origin` address, read once; a StartError when there is none."""
    try:
        done = subprocess.run(["git", "-C", str(project), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is None or done.returncode != 0 or not done.stdout.strip():
        raise StartError(f"the project folder {project} has no `origin` remote, and git mode shares the plan "
                         "through the project's own repository. Add the repo's address (git remote add origin "
                         "ADDRESS) and run again, or leave out --share git to use a shared folder. Nothing was made")
    return check_git_address(done.stdout.strip())


def add_git_config(env: dict, config) -> None:
    """Add `KEY=VALUE` git settings to an environment the way the bridge does: through GIT_CONFIG_COUNT and
    GIT_CONFIG_KEY_n / GIT_CONFIG_VALUE_n, never a command line."""
    n0 = int(env["GIT_CONFIG_COUNT"]) if str(env.get("GIT_CONFIG_COUNT", "")).isdigit() else 0
    for i, kv in enumerate(config):
        key, _eq, value = kv.partition("=")
        env[f"GIT_CONFIG_KEY_{n0 + i}"], env[f"GIT_CONFIG_VALUE_{n0 + i}"] = key, value
    if config:
        env["GIT_CONFIG_COUNT"] = str(n0 + len(config))


def uses_app_permission(config) -> bool:
    """Whether these git settings hand git the app's kept GitHub permission (the credential helper is among them)."""
    return any(k.lower().startswith("credential.") and k.lower().endswith(".helper") and CREDENTIAL_HELPER.name in v
               for k, _eq, v in (kv.partition("=") for kv in config))


def git_env(config=()) -> dict:
    """The environment for the few git commands here: never a prompt, no hooks from a template, the
    person's own ssh command kept (else ssh in batch mode, as the bridge does); `config` (`KEY=VALUE` settings) given
    to git through its environment."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file:https:http:ssh:git")
    add_git_config(env, config)
    if uses_app_permission(config):   # an empty askpass wins over GIT_ASKPASS, SSH_ASKPASS and core.askPass: git asks nobody once the helper has nothing
        env["GIT_ASKPASS"] = ""
        env.pop("SSH_ASKPASS", None)
    if "GIT_SSH_COMMAND" not in env:
        try:
            have = subprocess.run(["git", "config", "--get", "core.sshCommand"], capture_output=True,
                                  timeout=10, stdin=subprocess.DEVNULL, env=env).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            have = b""
        if not have:
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=10"
    return env


def last_line(text: bytes) -> str:
    lines = [x.strip() for x in text.decode("utf-8", "replace").splitlines() if x.strip()]
    keep = [x for x in lines if x.startswith(("remote:", "fatal:", "error:"))] or lines
    return (keep[-1] if keep else "no answer")[:200]


def remote_relate_branches(url: str, config=(), prefix: str = LEGACY_PREFIX) -> dict[str, str]:
    """`<prefix><copy>` branch name (the part after the prefix) -> commit id, by `git ls-remote`; a
    StartError, one plain line, when the remote does not answer."""
    try:
        done = subprocess.run(["git", "ls-remote", "--heads", "--", url, f"refs/heads/{prefix}*"],
                              capture_output=True, timeout=60, stdin=subprocess.DEVNULL, env=git_env(config))
    except (OSError, subprocess.SubprocessError) as e:
        raise StartError(f"cannot reach {url} ({type(e).__name__}); nothing was made. Check the address and "
                         "your git login (the one you use to push to it), then run again") from None
    if done.returncode != 0:
        raise StartError(f"cannot reach {url} ({last_line(done.stderr)}); nothing was made. Check the address "
                         "and your git login (the one you use to push to it), then run again")
    found = {}
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/" + prefix) and re.fullmatch(r"[0-9a-f]{40}", sha):
            found[ref[len("refs/heads/" + prefix):]] = sha
    return found


def branch_home_id(url: str, copy_name: str, config=(), prefix: str = LEGACY_PREFIX) -> str | None:
    """The home id named by the last commit of the remote's `<prefix><copy_name>` (the bridge's first
    line, `relate-home <id>`); None when the branch cannot be read or its last commit names no home.
    Read by fetching only that branch into a store that is thrown away."""
    folder = tempfile.mkdtemp(prefix="relate-branch-")
    try:
        env = git_env(config)
        base = ["git", "--git-dir", folder, "-c", "core.hooksPath=/dev/null"]
        subprocess.run(["git", "init", "--bare", "-q", "--template=", folder], capture_output=True,
                       timeout=30, stdin=subprocess.DEVNULL, env=env, check=True)
        got = subprocess.run([*base, "fetch", "-q", "--no-tags", "--depth=1", "--", url,
                              f"+refs/heads/{prefix}{copy_name}:refs/relate-check"],
                             capture_output=True, timeout=120, stdin=subprocess.DEVNULL, env=env)
        if got.returncode != 0:
            return None
        subject = subprocess.run([*base, "log", "-1", "--format=%s", "refs/relate-check"], capture_output=True,
                                 text=True, timeout=30, stdin=subprocess.DEVNULL, env=env).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    m = HOME_LINE.fullmatch(subject)
    return m[1] if m else None


def check_copy_name_free(url: str, copy_name: str, home_id: str, advice: str, config=(), prefix: str = LEGACY_PREFIX) -> None:
    """Fetch first, on the run that makes the copy (callers skip it on a rerun: the bridge pushes its own
    files over anything on its branch): a remote that does not answer stops the run with nothing made; a
    `<prefix><copy_name>` branch on the remote whose last commit names another home is shown, and only a typed
    yes carries on (the name may be this person's own, or the claim junk); anything else stops with nothing made."""
    heads = remote_relate_branches(url, config, prefix)
    if copy_name not in heads:
        return
    other = branch_home_id(url, copy_name, config, prefix)
    if other is None or other == home_id:
        return
    need_terminal("answer whether the copy name is yours")
    say(f"The copy name {copy_name} is already claimed on {url}: its branch {prefix}{copy_name} was last pushed by "
        f"another home (id {other[:8]}), and a second home with the same name would fight it. {advice}")
    if ask("If you are sure this name is yours or the claim is junk, type yes to carry on: ").lower() != "yes":
        raise StartError(f"the copy name {copy_name} is already claimed on {url} by another home (id {other[:8]}); "
                         "nothing was made")


def bridge_module():
    """The bridge's own code (`tools/shared-bridge/bridge.py`), loaded as a module: the one place that asks GitHub whether a repo is public."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("relate_shared_bridge", BRIDGE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def github_slug(url: str, also=()) -> str | None:
    """OWNER/REPO when the address (or, failing that, one of `also`: the code's own address for a joiner) is on github.com, in any
    spelling the bridge knows (any case, a port, http, git+ssh, www, the scp form, or an ssh alias that `ssh -G` resolves to github.com)."""
    bridge = bridge_module()
    for candidate in (url, *also):
        if (slug := bridge.github_repo(candidate)) is not None:
            return slug
    return None


def repo_visibility(url: str, also=()) -> str:
    """`not-github` (nothing is looked up), `public` (an anonymous `git ls-remote https://github.com/OWNER/REPO` answers), `private`
    (not found, or it asks for a login) or `unknown` (a network failure, a time-out). No token, no ssh, no GitHub API."""
    slug = github_slug(url, also)
    return "not-github" if slug is None else bridge_module().repo_visibility(slug)


def bridge_blocked(home: Home) -> bool:
    """Whether the bridge's own state says it is holding its pushes for want of an agreement."""
    with contextlib.suppress(OSError, ValueError, AttributeError):
        return bool(json.loads((home.plan / "relate-state.json").read_text(encoding="utf-8")).get("publish_blocked"))
    return False


def publish_paragraph(url: str, seen: str, prefix: str = LEGACY_PREFIX) -> str:
    if seen == "public":
        opening = f"{url} is a public repository: anyone on the internet can read it."
    elif seen == "private":
        opening = (f"{url} looked private just now, but the bridge is holding its pushes because it saw the repo public, or could not "
                   "tell. If it is public, anyone on the internet can read it.")
    else:
        opening = (f"This could not tell whether {url} is public (a network that is down, a time-out, or an answer it does not "
                   "know). If it is public, anyone on the internet can read it.")
    return (f"{opening} The team's plan is pushed to it, on branches named {prefix}<copy>, every few seconds. So all of this "
            "becomes readable by anyone: every signed change with its words and reasons, who signed it and when, which AI "
            "helpers heard it and when, the demo steps and runs, the event, the research notes, and the permission slips "
            "with their GitHub logins and key fingerprints. Old versions stay readable by their commit id even after they "
            "are replaced, and the repo's activity page lists every push. A \"no\" pushes nothing and starts no bridge "
            "(leave out --share git to use a shared folder instead).")


def publish_step(url: str, kept: dict | None, blocked: bool = False, also=(), prefix: str = LEGACY_PREFIX) -> dict:
    """Whether the team's plan may be pushed to this repo, asked once (before the bridge first starts): whenever the kept answer
    does not agree to a public repo and the anonymous look says public or cannot tell (or the bridge says it is holding its
    pushes, `blocked`), it names what becomes readable and goes on only on a typed yes (or y); anything else is a StartError and
    nothing is pushed. Returns the answer to keep: `repo`, `github` (OWNER/REPO or None), `seen`, `agreed_public` and `at`. An
    agreement kept for this repo is not asked again; a private look asks nothing; an address off github.com asks nothing (said
    once)."""
    seen = repo_visibility(url, also)
    same = isinstance(kept, dict) and kept.get("repo") == url
    if same and kept.get("agreed_public") is True:
        return kept
    fresh = {"repo": url, "github": github_slug(url, also), "seen": seen, "agreed_public": False,
             "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if seen == "not-github":
        if not (same and kept.get("seen") == "not-github"):
            say(f"{url} is not on github.com, so whether it is public is not checked; if anyone can read that repo, "
                "anyone can read the team's plan on it. (A `url.<base>.insteadOf` setting can send pushes somewhere other "
                "than the address that was looked at.)")
        return kept if same and kept.get("seen") == "not-github" else fresh
    if seen == "private" and not blocked:
        return kept if same and kept.get("seen") == "private" else fresh
    if EVENTS is not None:   # the app answers with `--answer publish=yes|no`; with none, it is asked and nothing is made
        given = GIVEN_ANSWERS.get("publish")
        if given is None:
            event("ask", key="publish", text=WORDS["publish_ask_public" if seen == "public" else "publish_ask_unknown"].format(url=url))
            raise Asked()
        answer = given
    else:
        need_terminal("answer whether the team's plan may be pushed to a repo anyone can read")
        say(publish_paragraph(url, seen, prefix))
        answer = ask("Type yes to push the plan to this repo: ")
    if answer.lower() not in ("yes", "y"):
        raise StartError(f"not carried on: the plan was not agreed to be pushed to {url}, which looked "
                         f"{'public' if seen == 'public' else 'private' if seen == 'private' else 'of unknown visibility'}. "
                         "Nothing was pushed and the bridge did not start (a copy may already be made on this laptop; run the "
                         "same command again to be asked again)")
    return {**fresh, "agreed_public": True}


def write_publish(home: Home, answer: dict) -> None:
    """The kept answer, for the bridge to read every round: `publish.json` in the home, a plain file of mode 0600."""
    path = home.root / "publish.json"
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(answer, indent=2, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def project_git_config(project: Path) -> list[str]:
    """The project's own git settings that decide how its remote is reached (`core.sshCommand`, `url.*.insteadOf`,
    `credential.*`, `http.*`, from its own `.git/config`), each as `KEY=VALUE`, to give the bridge as
    `--git-config`. Nothing when there are none."""
    try:
        done = subprocess.run(["git", "-C", str(project), "config", "--local", "-z", "--get-regexp",
                               r"^(core\.sshcommand|url\..*\.(push)?insteadof|credential\..*|http\..*)$"],
                              capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for entry in done.stdout.decode("utf-8", "replace").split("\0"):
        key, sep, value = entry.partition("\n")
        if key and sep and "\n" not in value:
            found.append(f"{key}={value}")
    return found


CREDENTIAL_HELPER = BRIDGE_SCRIPT.with_name("github_credential.py")
REAL_KEYCHAIN_PROGRAM = "/usr/bin/security"   # the Mac's own Keychain program
KEYCHAIN_PROGRAM_VAR = "RELATE_TEST_KEYCHAIN_PROGRAM"   # tests only: the stand-in Keychain program (an absolute path to an executable file)
WINDOWS_STORE_PROGRAM = "credential-manager"   # Windows: no program is run; the helper reads the key store (`secretstore`, item github)
GITHUB_BASE_VAR = "RELATE_GITHUB_GIT"                   # tests only: replaces https://github.com (honoured here only with the stand-in Keychain)


def is_real_keychain_program(path: str) -> bool:
    """Whether this file is the Mac's own Keychain program: its real path is the real program's, or its contents are the
    same bytes (a copy at another path; the size is compared first). The real program is only read as a file, never run."""
    try:
        if os.path.realpath(path) == os.path.realpath(REAL_KEYCHAIN_PROGRAM):
            return True
        if os.path.getsize(path) != os.path.getsize(REAL_KEYCHAIN_PROGRAM):
            return False
        with open(path, "rb") as ours, open(REAL_KEYCHAIN_PROGRAM, "rb") as real:
            while True:
                a, b = ours.read(65536), real.read(65536)
                if a != b:
                    return False
                if not a:
                    return True
    except OSError:
        return False


def keychain_program() -> str | None:
    """The program the credential helper runs to read the kept GitHub permission: the Mac's own `security`; in tests the
    stand-in named by RELATE_TEST_KEYCHAIN_PROGRAM. When that variable is set but names no usable program (a path that is
    not absolute, missing, not executable, or the Mac's own `security` itself, a link to it or a copy of it: its real path and
    its contents are checked) there is no Keychain at all (None), never the real program. `desktop/keep.js` `securityProgram`
    accepts any absolute path to a file and does not look at its real path or contents. On Windows it is the marker
    `credential-manager` (the key store is read through `secretstore`, not a program)."""
    if oscompat.IS_WINDOWS:
        return WINDOWS_STORE_PROGRAM
    test = os.environ.get(KEYCHAIN_PROGRAM_VAR)
    if test:
        if not (os.path.isabs(test) and os.path.isfile(test) and os.access(test, os.X_OK)):
            return None
        return None if is_real_keychain_program(test) else test
    return REAL_KEYCHAIN_PROGRAM


def using_test_keychain_program() -> bool:
    """Whether the program in use is a test's stand-in (the variable names a usable one), never the real one. On Windows:
    whether the key store is a `RELATE_SECRETSTORE` stand-in."""
    if oscompat.IS_WINDOWS:
        try:
            return secretstore._standin_path() is not None
        except secretstore.StoreUnavailable:
            return False
    return bool(os.environ.get(KEYCHAIN_PROGRAM_VAR)) and keychain_program() is not None


def app_permission_target(url: str, also=()) -> tuple[str, str, str] | None:
    """(the repo's https address, protocol, host) the app's kept permission may be handed to, or None. Only a repo on
    github.com over https (a GitHub ssh address has the same repo's https address); in tests, only while the stand-in
    Keychain program is the one in use, also an address under RELATE_GITHUB_GIT. None too when there is no Keychain
    program (see `keychain_program`)."""
    if keychain_program() is None:
        return None
    slug = github_slug(url, also)
    if slug is not None:
        return f"https://github.com/{slug}", "https", "github.com"
    base = os.environ.get(GITHUB_BASE_VAR, "").rstrip("/")
    m = re.fullmatch(r"(https?)://([A-Za-z0-9.-]+(?::[0-9]{1,5})?)", base) if using_test_keychain_program() else None
    if m:
        for candidate in (url, *also):
            if candidate.startswith(base + "/"):
                return candidate, m[1], m[2]
    return None


def credential_helper_argv(protocol: str, host: str) -> list[str]:
    return [str(kit_python()), str(CREDENTIAL_HELPER), "--protocol", protocol, "--host", host, "--program", keychain_program()]


def app_git_config(https_url: str, protocol: str, host: str) -> list[str]:
    """The settings that make git read the app's kept permission from the Keychain, at the moment it needs it, for this
    host: an empty helper (git's way to drop the helpers set earlier, so the laptop's own helpers neither answer first nor
    get a `store` of the token), then the helper. They hold paths only, never the token."""
    key = f"credential.{protocol}://{host}.helper"
    argv = credential_helper_argv(protocol, host)
    if oscompat.IS_WINDOWS:   # git runs the `!` command with its own sh: forward slashes, single quotes
        argv = [x.replace("\\", "/") for x in argv]
    return [f"{key}=", f"{key}=!{' '.join(shlex.quote(x) for x in argv)}"]


def new_home_id() -> str:
    return secrets.token_hex(12)


def kit_python() -> Path:
    py = setupkit.venv_python(REPO)
    return py if py.exists() else Path(sys.executable)


def strip_login(text: str) -> str:
    """An address or a git setting's name without any login part: the login runs to the LAST `@` before the first `/` after
    `//` (`//u:p@ss@host/` becomes `//host/`). Every setting name and address that `start`, `join` or the bridge prints, logs
    or raises goes through this one rule (the bridge keeps its own copy of it, `strip_login` in
    `tools/shared-bridge/bridge.py`; the two are the same)."""
    return re.sub(r"//[^/]*@", "//", text)


def describe_git_config(items: list[str]) -> list[str]:
    """The project's git settings in plain words, for showing once. The values of `credential.*` and `http.*`
    (they can hold a token or a header) are never printed: only that they are set."""
    lines = []
    for item in items:
        key, _eq, value = item.partition("=")
        if key == "core.sshcommand":
            lines.append(f"  ssh command: {value}")
        elif key.startswith("url.") and key.endswith(("insteadof", "pushinsteadof")):
            base = strip_login(key[len("url."):key.rindex(".")])   # a login in an address is never shown
            lines.append(f"  address rewrite{' (push)' if key.endswith('pushinsteadof') else ''}: {base} replaces "
                         f"{strip_login(value)}")
        else:
            lines.append(f"  {strip_login(key)}: set")
    return lines


def git_settings_step(project: Path, saved: dict | None) -> list[str]:
    """The project's own git settings for reaching its remote, read ONCE (the first `start` or `join`), shown in
    plain words and kept in `start.json` / `join.json` beside `origin`. A later run uses the kept ones and only
    notes, without printing any value, when the project's settings are no longer the same."""
    now = project_git_config(project)
    if saved is not None and isinstance(saved.get("git_config"), list):
        kept = [str(x) for x in saved["git_config"]]
        if sorted(now) != sorted(kept):
            changed = sorted({strip_login(x.partition("=")[0]) for x in set(now) ^ set(kept)})
            say("Note: the project's own git settings for reaching its remote changed since the first run "
                f"({', '.join(changed)}); this kit keeps using the ones it kept then.")
        return kept
    if now:
        say("The project's own git settings for reaching its remote, kept for the bridge (the values of credential "
            "and http settings are never printed):")
        for line in describe_git_config(now):
            say(line)
    return now


def start_bridge(home: Home, copy_name: str, home_id: str, url: str, git_config: list[str] = (),
                 prefix: str = LEGACY_PREFIX) -> int:
    """Start the bridge in git mode (`tools/shared-bridge/bridge.py`, with the kit's `.venv` Python) for this
    home's copy (the kept git settings go in a private file of mode 0600, `--git-config-file`); its process id is kept at once in `bridge.json`. An earlier bridge of this home that is
    still exiting is waited for first (up to 30 seconds), so two never run together. A StartError, with the
    log's last lines, when it does not come up."""
    with contextlib.suppress(StartError):
        old = (read_json(home.bridge) or {}).get("pid")
        cmd = command_of(old) or ""
        if cmd and "bridge.py" in cmd and f"--git-store {home.plan}" in cmd and not wait_until(lambda: pid_gone(old), 30):
            raise StartError(f"the earlier bridge (process id {old}) is still running after a stop; wait for it to end "
                             "and run this again")
    log_path = home.logs / "bridge-out.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    py = str(kit_python())
    config_file = home.root / "bridge-git.conf"
    if git_config:   # the private way: a file of mode 0600 (nothing of it on the bridge's command line)
        fd = os.open(config_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(f"{kv}\n" for kv in git_config))
        os.chmod(config_file, 0o600)
    else:
        with contextlib.suppress(OSError):
            config_file.unlink()
    kept = read_json(home.root / "publish.json") or {}
    slug = kept.get("github") if kept.get("repo") == url and isinstance(kept.get("github"), str) else None
    proc = spawn([py, "-u", str(BRIDGE_SCRIPT), str(home.shared), f"git:{url}", "--mine", copy_name,
                  "--git-store", str(home.plan), "--home-id", home_id, "--owner-pub", str(home.copy / "owner.pub"),
                  "--python", py, "--log", str(home.logs / "bridge.log"),
                  "--publish-file", str(home.root / "publish.json"), "--push-marker", str(push_marker_path(home)),
                  *(["--github-repo", slug] if slug else []),
                  *(["--branch-prefix", prefix] if prefix != LEGACY_PREFIX else []),
                  *(["--git-config-file", str(config_file)] if git_config else [])], log_path, home.root,
                 drop=("ANTHROPIC_API_KEY",))   # no git, ssh or credential-helper program the bridge runs can read the key
    record = {"up": True, "pid": proc.pid, "store": str(home.plan), "url": url, "log": str(log_path)}
    write_json(home.bridge, record)

    def give_up() -> None:
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
            with contextlib.suppress(subprocess.SubprocessError):
                proc.wait(timeout=30)
        with contextlib.suppress(OSError):
            write_json(home.bridge, {**record, "up": False})

    try:
        ok = wait_until(lambda: proc.poll() is not None or f"pid {proc.pid}" in log_tail(log_path, offset, 50), 60)
    except BaseException:
        give_up()
        raise
    if proc.poll() is not None or not ok:
        give_up()
        raise StartError(f"the bridge did not start (log: {log_path}): {log_tail(log_path, offset)}")
    return proc.pid


def stop_bridge(home: Home, label: str = "The bridge") -> int:
    """Stop this home's bridge by the stop rule (`bridge_pid`, then SIGTERM); 0, or 1 when something was
    not as the file says, said plainly."""
    try:
        state = read_json(home.bridge)
    except StartError as e:
        say(f"{label}: {e}; stopped nothing of it")
        return 1
    if not state or state.get("up") is not True:
        say(f"{label}: not running (its file does not say it is up).")
        return 0
    pid = bridge_pid(home)
    if pid is None:
        say(f"{label}: its file says it is up, but process {state.get('pid')} is not the bridge running on "
            f"{home.plan}; stopped nothing of it. If it died, run the start or join command again.")
        return 1
    try:
        stop_process(pid)
    except ProcessLookupError:
        pass
    except OSError as e:
        say(f"{label}: could not stop process id {pid} ({e.strerror or e}); stopped nothing more of it.")
        return 1
    if not wait_until(lambda: pid_gone(pid), 30):   # the bridge ends within seconds of a SIGTERM
        say(f"{label}: sent it a stop (process id {pid}) but it is still running after 30 seconds; stopped nothing more of it.")
        return 1
    with contextlib.suppress(OSError):
        write_json(home.bridge, {**state, "up": False})
    say(f"{label}: stopped (process id {pid}).")
    return 0


def admit_collaborator(login: str, url: str, go_on_unchecked: bool = False) -> None:
    """The collaborator rule of git mode: a login is admitted only if GitHub says it is a collaborator of
    the repo the plan travels on (`gh api repos/OWNER/REPO/collaborators/LOGIN` answers 204). Not on
    github.com: no check, said. The repo's own owner is not checked (the repo is theirs). No `gh` logged in
    (or no answer): one plain line, and only a typed yes carries on; with `go_on_unchecked` (the app, which
    cannot ask) it says so and carries on. A check that says "not a collaborator" always stops."""
    repo = repo_of_url(url)
    if repo is None:
        say(f"The repo {url} is not on github.com, so the check that {login} is a collaborator of it was not made.")
        return
    if repo.split("/", 1)[0].lower() == login.lower():
        return
    reach = githubkeys.check_repo_access(login, repo)
    if reach is True:
        return
    if reach is False:
        raise StartError(f"GitHub says {login} is not a collaborator of {repo}, the repo the team's plan travels "
                         f"on, so {login} cannot be admitted. Add {login} to the repo's collaborators first, "
                         "then run this again. Nothing was changed")
    if go_on_unchecked:
        say(WORDS["check_skipped_app"].format(login=login, repo=repo))
        return
    need_terminal("answer whether to carry on without the collaborator check")
    say(f"The check that {login} is a collaborator of {repo} could not be made (no `gh` logged in, or GitHub "
        "did not answer).")
    if ask("Admit them without it? Only a typed yes carries on (yes/no) ").lower() != "yes":
        raise StartError(f"Not admitted: {login}'s place on {repo} was not checked. Nothing was changed. Log in "
                         "with `gh auth login` and run this again, or answer yes")


def github_slip_job(copy: Copy, project: Path, person: str, login: str, current,
                    fingerprint: str | None = None, git_url: str | None = None, confirmed: bool = False) -> bytes | None:
    """The GitHub-form slip to sign for `person`, or None when nothing is to change. `current` is
    the person's installed slip: none (a new person, version 1), a passkey slip (an offer to
    switch: the next version with the same key and copy; yes only) or a GitHub slip (the same
    login: nothing; another login: a StartError). Reads GitHub and asks only when a slip is to
    be made."""
    if current is not None and current.form == "github":
        if current.is_login(login):
            return None
        raise StartError(f"{person} is already admitted with the GitHub account {current.github}, so "
                         f"{login} cannot be used; nothing was changed")
    if current is not None or not confirmed:   # `confirmed`: the app gave its own fingerprint, so nothing is asked
        need_terminal("check the key's fingerprint")
    if current is not None:
        say(f"{person} has a passkey in this copy. Switching makes the next version of {person}'s slip "
            "the GitHub form, with the same key and copy; the passkey stops signing.")
        if ask("Switch " + person + " to GitHub? " + SWITCH_WARNING.format(person=person)
               + "(yes/no) ").lower() not in ("yes", "y"):
            raise StartError("Not switched. Nothing was changed.")
    try:
        user = githubkeys.read_user(login)
        if git_url is not None:
            admit_collaborator(user.login, git_url, EVENTS is not None)   # git mode: a collaborator of the repo, or not admitted
        found = githubkeys.read_relate_keys(user.login)
        if not found:
            raise StartError(f"{user.login} has no Relate key on GitHub; sign in with GitHub in the desktop "
                             "app first, then run this again. Nothing was changed")
        chosen = githubadmit.choose_relate_key(user.login, found, fingerprint)
    except (githubkeys.GitHubError, githubadmit.AdmitError) as e:
        raise StartError(f"{e}. Nothing was changed") from None
    say(f"{user.login}'s key for {person}: {chosen.title}")
    say(f"The key's fingerprint:  {chosen.fingerprint}")
    if confirmed:
        say(WORDS["app_fingerprint"])
    elif ask(GITHUB_FINGERPRINT_QUESTION).lower() not in ("yes", "y"):
        raise StartError("Not confirmed. Nothing was admitted.")
    if git_url is None:
        warn_repo_access(user.login, project)
    try:
        plan = githubadmit.plan_github_slip(copy, person, user.login, user.id, chosen.key)
        githubadmit.keep_new_carrier(copy, person, plan)   # kept before the slip is signed; a run stopped here is carried on from
    except ADMIT_PROBLEMS as e:
        raise StartError(f"{e}. Nothing was changed") from None
    if (notice := githubadmit.switch_notice(person, plan)) is not None:
        say(notice)
    return plan.text.encode("utf-8")


def admission_files(copy: Copy, person: str) -> list[Path]:
    """Every request file the page wrote for `person` (`<person>-<16 hex>.json`), by name."""
    folder = copy.root / "admission"
    if not folder.is_dir():
        return []
    found = []
    for p in folder.glob(f"{person}-*.json"):
        m = ADMISSION_FILE.fullmatch(p.name)
        if m and m["name"] == person:
            found.append(p)
    return sorted(found)


def read_admission(path: Path, origin: str) -> tuple[dict, bytes]:
    """One request file, checked with the rules a slip holds its passkey lines by."""
    def bad(why: str) -> StartError:
        return StartError(f"the passkey request {path} {why}; nothing was admitted. You may delete that file "
                          "yourself (it is only a request)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise bad("cannot be read") from None
    names = ("passkey", "credential", "origin")
    if not isinstance(data, dict) or set(data) != set(names) or not all(isinstance(data[n], str) for n in names):
        raise bad("is not a request the page makes")
    try:
        _p, _c, _o, _f = slips._parse_passkey_lines(data)
        der = passkeys.b64u_decode(data["passkey"], "passkey")
    except (slips.SlipError, passkeys.PasskeyError) as e:
        raise bad(f"is bad ({e})") from None
    if data["origin"] != origin:
        raise bad(f"was made on {data['origin']}, not on {origin}, so it could never sign here")
    return data, der


def readable_admissions(copy: Copy, person: str, origin: str) -> tuple[list[tuple[Path, dict, bytes]], list[StartError]]:
    good, bad = [], []
    for path in admission_files(copy, person):
        try:
            data, der = read_admission(path, origin)
        except StartError as e:
            bad.append(e)
        else:
            good.append((path, data, der))
    return good, bad


def wait_for_admission(copy: Copy, person: str, origin: str, seconds: float) -> list[tuple[Path, dict, bytes]]:
    """Wait for the page to write `admission/<person>-<fingerprint>.json`; the requests that can be
    used come back, and a file that cannot is said plainly. Ctrl-C and a long wait end with a plain
    line; the next run carries on from here."""
    try:
        found = wait_until(lambda: admission_files(copy, person), seconds, step=0.5)
    except KeyboardInterrupt:
        raise StartError("Stopped while waiting for the passkey. Nothing was admitted; the next run "
                         "carries on from here.") from None
    if not found:
        waited = f"{int(seconds // 60)} minutes" if seconds >= 120 else f"{seconds:g} seconds"
        raise StartError(f"No passkey arrived in {waited}. Nothing was admitted; "
                         "run the same command again to carry on from here.")
    good, bad = readable_admissions(copy, person, origin)
    for e in bad:
        say(f"Skipping: {e}")
    if not good:
        raise bad[0]
    return good


def confirm_fingerprint(der: bytes, question: str = "Does the page show the same fingerprint? (yes/no) ") -> bool:
    need_terminal("compare the passkey's fingerprint")
    say(f"The passkey that was made has the fingerprint:  {passkeys.key_fingerprint(der)}")
    for _ in range(3):
        answer = ask(question).lower()
        if answer in ("yes", "y"):
            return True
        if answer in ("no", "n"):
            return False
        say("Please type yes or no.")
    return False


def fresh_requests(copy: Copy, person: str, origin: str) -> list[tuple[Path, dict, bytes]]:
    """The folder read again, now: a request that arrived since the last look is in it. A file that
    cannot be used is left out here (it was said plainly the first time)."""
    return readable_admissions(copy, person, origin)[0]


def not_yours(path: Path) -> StartError:
    return StartError("Nothing was admitted: you said the page's fingerprint is not the same, so the "
                      f"passkey request at {path} may not be yours. Delete that file yourself, "
                      "make the passkey again on the page, and run the same command again.")


@dataclass(frozen=True)
class AdmissionTexts:
    """What `choose_admission` says and asks: `start`'s own words (the owner admitting their own passkey)."""
    first_question: str = "Does the page show the same fingerprint? (yes/no) "
    choose_action: str = "choose which passkey is yours"
    only_one: str = ("Only one is yours: the one your page shows as \"Your passkey's fingerprint\". Any other was "
                     "made by something else on this laptop.")
    type_prompt: str = "Type the first four characters of the fingerprint your page shows: "
    check_page: str = "Check your page, and run the same command again."
    last_look: str = "One request starts that way. Check its whole fingerprint against your page's."
    last_question: str = "Is that exactly the fingerprint your page shows? (yes/no) "
    delete_advice: str = ("Delete the requests you did not make (they are only requests), make your passkey "
                          "again on the page, and run the same command again.")


def choose_admission(requests: list[tuple[Path, dict, bytes]], reload,
                     texts: AdmissionTexts = AdmissionTexts()) -> tuple[Path, dict, bytes]:
    """Which request is the person's. The folder is read again (`reload()`) at each step that
    decides, because a program on the laptop can post a request at any moment and the person's own
    may arrive after the first look. One request: the person compares its fingerprint with the page's
    (yes/no). More than one: every fingerprint is listed and the person types the first group of four
    characters of the one the page shows; the folder is read again, only a group that matches exactly
    one request in that fresh list goes on, and then that request's whole fingerprint is shown for a
    last yes/no. The newest is never picked silently. `texts` holds the words said and asked."""
    current = reload() or requests
    if len(current) == 1:
        path, _data, der = current[0]
        if not confirm_fingerprint(der, texts.first_question):
            raise not_yours(path)
        again = reload()    # one more look: a second request may have come while the person compared
        if len(again) == 1 and again[0][0] == path:
            return current[0]
        if not again:
            raise StartError(f"the passkey request at {path} is gone; nothing was admitted. "
                             "Run the same command again")
        current = again
    need_terminal(texts.choose_action)
    say(f"There {'is' if len(current) == 1 else 'are'} {len(current)} passkey "
        f"{'request' if len(current) == 1 else 'requests'} for this name. Their fingerprints:")
    for _path, _data, der in current:
        say(f"  {passkeys.key_fingerprint(der)}")
    say(texts.only_one)
    typed = "".join(ask(texts.type_prompt).lower().split())
    fresh = reload()    # the person's own request may have arrived only now: match against what is there now
    hits = [r for r in fresh if passkeys.key_fingerprint(r[2]).split()[0] == typed]
    if len(typed) != 4 or not hits:
        raise StartError(f"Nothing was admitted: {typed or 'nothing'!r} is not the first four characters of any "
                         f"of the fingerprints in the folder now. {texts.check_page}")
    if len(hits) > 1:
        files = "\n".join(f"  {r[0]}" for r in hits)
        raise StartError(
            f"Nothing was admitted: more than one request for this name starts with {typed!r}. That can mean "
            "another program on this laptop sent one. The files are:\n"
            f"{files}\n"
            f"{texts.delete_advice}")
    path, _data, der = hits[0]
    say(texts.last_look)
    if not confirm_fingerprint(der, texts.last_question):
        raise not_yours(path)
    return hits[0]


def carrier_public_b64(copy: Copy, name: str) -> str:
    """The public half of `name`'s key kept in the copy: made if there is none, reused if an
    earlier run was stopped between making the key and installing the slip."""
    try:
        private = copy_mod.load_helper_key(copy, name)
        if private is None:
            return keys.public_key_b64(copy_mod.create_helper_key(copy, name))
        return keys.public_key_b64(private.public_key())
    except (CopyError, OSError) as e:
        raise StartError(f"{e}. It is this copy's own key for {name}; nothing was signed or changed by this "
                         "step. Put the key file back from a backup, or start a new copy with a new --home") from None


def installed_key_b64(copy: Copy, helper: str, current) -> str:
    """The key the installed slip names, if this copy's key file for `helper` still is that key.
    A missing or other key file stops the run: a new key would fail every older record by this helper."""
    try:
        private = copy_mod.load_helper_key(copy, helper)
    except (CopyError, OSError) as e:
        raise StartError(f"{e}. It is this copy's own key for {helper}; nothing was signed or changed. Put "
                         "the key file back from a backup, or start a new copy with a new --home") from None
    if current.key is None or current.copy is None:
        raise StartError(f"the installed slip for {helper} names no key or copy, so a next version cannot "
                         "follow it; nothing was signed or changed")
    wanted = keys.public_key_b64(current.key)
    if private is None or keys.public_key_b64(private.public_key()) != wanted:
        raise StartError(
            f"this copy's key file for {helper} ({copy.keys_dir / (helper + '.key')}) is "
            f"{'missing' if private is None else 'not the key the installed slip names'}, so a newer slip for it "
            "cannot be made: a new key would make every older record by this helper fail its check. Nothing "
            "was signed or changed. Put the key file back from a backup, or start a new copy with a new --home")
    return wanted


def helper_slip_text(name: str, key_b64: str, copy_name: str, lines, version: int = 1) -> bytes:
    allow = "".join(f'  "{line}",\n' for line in lines)
    return (f'helper = "{name}"\nversion = {version}\nkey = "{key_b64}"\ncopy = "{copy_name}"\n'
            f"allow = [\n{allow}]\n").encode("utf-8")


def helper_slip_job(copy: Copy, helper: str, current) -> bytes | None:
    """The helper slip to sign now, or None when the installed one already lists this code's lines:
    version 1 when the copy has none, else the next version of the same slip: the key and copy of
    the installed slip (`hooks.SLIP_LINES` read against the kinds in force), and only if the
    helper's key file here is that key, else a StartError and nothing is made. An unusable slip is
    found here, before the passphrase is asked."""
    if current is not None and {g.line() for g in current.grants} == canonical_lines(hooks.SLIP_LINES, copy.kinds):
        return None
    if current is None:
        key_b64, copy_name = carrier_public_b64(copy, helper), copy.name
    else:
        key_b64, copy_name = installed_key_b64(copy, helper, current), current.copy
    text = helper_slip_text(helper, key_b64, copy_name, hooks.SLIP_LINES,
                            1 if current is None else current.version + 1)
    slips.parse_slip(text, kinds=copy.kinds)
    return text


def canonical_lines(lines, kinds) -> set[str]:
    return {slips.parse_grant(line, kinds).line() for line in lines}


# ---- hooks -------------------------------------------------------------------------------------------

def hook_rows(project: Path):
    """One row per working folder: whether our Claude Code hooks cover it (`installed`: local entries, or the
    shared files with this clone's kit file) and the same for Codex (`codex.installed`)."""
    folders = hooks.worktrees(project)
    kit = hooks.read_kit(folders[0]) if folders else None
    rows = []
    for f in folders:
        local = hooks.status_of(f)
        shared = kit is not None
        rows.append({"folder": str(f),
                     "installed": bool(local["installed"] or (shared and hooks.shared_present(f, hooks.SHARED_SETTINGS))),
                     "codex": {"installed": bool(local["codex"]["installed"]
                                                 or (shared and hooks.shared_present(f, hooks.CODEX_SETTINGS)))}})
    return rows


def shared_files(codex: bool = False, opencode: bool = False, main: Path | None = None) -> list[Path]:
    """The files `hooks install --shared` writes into the project. `.gitattributes` is there on every system (the
    launchers' line ends, for a Windows teammate's checkout); `.relate-hook.cmd` where it is (and on Windows, where
    the install writes it)."""
    cmd = launcher_win.LAUNCHER_CMD_PATH
    return ([hooks.LAUNCHER_PATH, hooks.SHARED_SETTINGS] + ([hooks.CODEX_SETTINGS] if codex else [])
            + ([hooks.OPENCODE_PLUGIN_PATH] if opencode else []) + [launcher_win.ATTRIBUTES]
            + ([cmd] if oscompat.IS_WINDOWS or (main is not None and (main / cmd).exists()) else []))


def hooks_in_place(project: Path, copy_root: Path, person: str, mode: str, codex: bool = False,
                   opencode: bool = False) -> bool:
    """The project's main working folder holds the shared files with our entries (the launcher as the code
    writes it; the Codex file too when `codex`; the OpenCode plugin as the current copy when `opencode`), and
    this clone's kit file names this copy, person and mode."""
    folders = hooks.worktrees(project)
    if not folders:
        return False
    main = folders[0]
    try:
        if not (main / hooks.LAUNCHER_PATH).is_file() or \
                (main / hooks.LAUNCHER_PATH).read_bytes() != launcher.LAUNCHER.encode("utf-8"):
            return False
        have = {line.strip() for line in (main / launcher_win.ATTRIBUTES).read_text(encoding="utf-8").splitlines()} \
            if (main / launcher_win.ATTRIBUTES).exists() else set()
        if not set(launcher_win.ATTRIBUTE_LINES) <= have:
            return False   # the line-end rules for a Windows checkout are still to be written
    except (OSError, ValueError):
        return False
    if not hooks.shared_current(main, hooks.SHARED_SETTINGS, False, copy_root) or \
            (codex and not hooks.shared_current(main, hooks.CODEX_SETTINGS, True, copy_root)):
        return False   # every moment's group as the code writes it now, so a project gets a moment added since
    if opencode and not hooks.opencode_plugin_current(main):
        return False
    if not hooks.excludes_present(main, hooks.opencode_state_excludes(main)):
        return False   # a plugin that came by `git pull` after the last run: its state folder is still to be excluded
    kit = hooks.read_kit(main)
    return bool(kit and kit.get("RELATE_COPY") == str(Path(copy_root).resolve()) and kit.get("RELATE_PERSON") == person
                and kit.get("RELATE_MODE") == mode)


def shared_bytes(main: Path, codex: bool, opencode: bool = False) -> dict:
    out = {}
    for rel in shared_files(codex, opencode, main):
        try:
            out[rel] = (main / rel).read_bytes()
        except OSError:
            out[rel] = None
    return out


def commit_note(main: Path, changed: list[Path]) -> list[str]:
    """What the person commits after an install that wrote or changed a shared file; never done for them."""
    if not changed:
        return []
    names = ", ".join(str(c) for c in changed)
    return [f"Commit these files in {main}: {names}. {start_commit_why()}"]


def start_commit_why() -> str:
    # stand-in words (picks page)
    return ("Why: so every working folder made from a commit that has them gets the hooks; helpers in folders "
            "on older commits are told once those folders take the commit. The files must reach the remote's default "
            "branch (for example main) too: a working folder Claude Code makes with --worktree starts from it, so until the "
            "files are there it has no hooks. "
            "Nothing is committed for you.")


def install_hooks(project: Path, copy_root: Path, person: str, mode: str, codex: bool = False,
                  opencode: bool = False) -> list[Path]:
    """`hooks install --shared` on the project's main working folder. Returns the shared files it wrote or
    changed (relative names); a warning is passed on, the routine lines are summed up by the run."""
    folders = hooks.worktrees(project)
    main = folders[0] if folders else Path(project)
    before = shared_bytes(main, codex, opencode)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = hooks.main(["install", str(main), "--copy", str(copy_root), "--person", person,
                           "--mode", mode, "--shared", *(["--codex"] if codex else []),
                           *(["--opencode"] if opencode else [])])
    if code != 0:
        raise StartError(f"the hooks were not installed: {err.getvalue().strip() or out.getvalue().strip()}")
    for line in out.getvalue().splitlines():   # a warning or a file left as it was is passed on
        if line.startswith("warning:") or ": left " in line:
            say(line)
    after = shared_bytes(main, codex, opencode)
    return [rel for rel in after if after[rel] != before.get(rel)]


CODEX_PROGRAM = "codex"
CODEX_COMMAND = re.compile(r"(?:\A|[/\s])codex(?:\.(?:js|mjs|cjs|ts))?(?:\s|\Z)")


def codex_found(project: Path) -> str | None:
    """A short reason when Codex is found in the project, else None: a `.codex` folder in a working
    folder, our Codex hooks already installed in one, or a Codex process working in one (best effort and
    read-only, as the helper check is)."""
    folders = hooks.worktrees(project)
    for r in hook_rows(project):
        if (r.get("codex") or {}).get("installed") or hooks.shared_present(Path(r["folder"]), hooks.CODEX_SETTINGS):
            return f"the Codex hooks are already installed in {r['folder']}"
    for f in folders:
        if (f / hooks.CODEX_SETTINGS.parent).is_dir():
            return f"a .codex folder in {f}"
    if shutil.which(CODEX_PROGRAM) is None:   # no codex program here: no process to look for, and no scan
        return None
    mine = {os.getpid(), os.getppid()}
    for pid, name, cmd in processes_in(folders) or []:
        if pid not in mine and looks_like_helper(cmd, name) and (
                name == CODEX_PROGRAM or CODEX_COMMAND.search(cmd.split(" -", 1)[0])):
            return f"a Codex process, id {pid}, is working in this project"
    return None


def codex_hooks_wanted(project: Path, home: Home, state: dict, person: str, mode: str) -> bool:
    """Whether the Codex hooks are wanted: the answer kept in `state["codex_hooks"]` ("yes" or "no"), asked
    once when Codex is found in the project and there is none yet. Without a terminal it asks nothing and
    keeps nothing, and prints the command to do it by hand."""
    if state.get("codex_hooks"):
        return state["codex_hooks"] == "yes"
    why = codex_found(project)
    if why is None:
        return False
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        say(f"Not asked (no terminal): Codex was found in this project ({why}). To install the hooks for "
            f"Codex too, run: python -m gatekeeper.hooks install {shell_quote(project)} --shared --copy "
            f"{shell_quote(home.copy)} --person {shell_quote(person)} --mode {mode} --codex")
        return False
    answer = ask(f"Codex was found in this project ({why}). Install the hooks for Codex too, so Codex helpers "
                 "hear a signed change at their next step? (yes/no) ")
    state["codex_hooks"] = "yes" if answer.lower() in ("yes", "y") else "no"
    write_json(home.state, state)
    return state["codex_hooks"] == "yes"


OPENCODE_PROGRAM = "opencode"
OPENCODE_COMMAND = re.compile(r"(?:\A|[/\s])opencode(?:\.(?:js|mjs|cjs|ts))?(?:\s|\Z)")


def opencode_found(project: Path) -> str | None:
    """A short reason when OpenCode is found in the project, else None: our plugin already in a working
    folder, a `.opencode` folder in one, or (only where an `opencode` program is found) an OpenCode process
    working in one (best effort and read-only, as the helper check is)."""
    folders = hooks.worktrees(project)
    for f in folders:
        if hooks.opencode_plugin_state(f) in ("current", "older"):
            # stand-in words (picks page)
            return f"the OpenCode plugin is already in {f}"
    for f in folders:
        if (f / hooks.OPENCODE_PLUGIN_PATH.parent.parent).is_dir():
            # stand-in words (picks page)
            return f"a .opencode folder in {f}"
    if shutil.which(OPENCODE_PROGRAM) is None:   # no opencode program here: no process to look for, and no scan
        return None
    mine = {os.getpid(), os.getppid()}
    for pid, name, cmd in processes_in(folders) or []:
        if pid not in mine and looks_like_helper(cmd, name) and (
                name == OPENCODE_PROGRAM or OPENCODE_COMMAND.search(cmd.split(" -", 1)[0])):
            # stand-in words (picks page)
            return f"an OpenCode process, id {pid}, is working in this project"
    return None


def opencode_hooks_wanted(project: Path, home: Home, state: dict, person: str, mode: str) -> bool:
    """Whether the OpenCode plugin is wanted: the answer kept in `state["opencode_hooks"]` ("yes" or "no"),
    asked once when OpenCode is found in the project. Without a terminal it asks nothing and keeps nothing,
    and prints the command to do it by hand."""
    if state.get("opencode_hooks"):
        return state["opencode_hooks"] == "yes"
    why = opencode_found(project)
    if why is None:
        return False
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        # stand-in words (picks page)
        say(f"Not asked (no terminal): OpenCode was found in this project ({why}). To be asked, and to install the "
            f"plugin for OpenCode too, run this again in a terminal: "
            f"{cd_then(project, command_line(home, '--person ' + shell_quote(person)))}")
        return False
    # stand-in words (picks page)
    answer = ask(f"OpenCode was found in this project ({why}). Install the plugin for OpenCode too, so OpenCode "
                 "helpers hear a signed change? (yes/no) ")
    state["opencode_hooks"] = "yes" if answer.lower() in ("yes", "y") else "no"
    write_json(home.state, state)
    return state["opencode_hooks"] == "yes"


def opencode_count(project: Path) -> tuple[int, int]:
    """(working folders that have our OpenCode plugin, working folders) of the project."""
    folders = hooks.worktrees(project)
    return sum(1 for f in folders if hooks.opencode_status(f)["installed"]), len(folders)


def hooks_step(project: Path, home: Home, state: dict, person: str, mode: str) -> list:
    """The run's hooks step: the shared hook files (Claude Code's, and Codex's when wanted) and this clone's
    kit file, installed where they are not in place. The rows are returned."""
    codex = codex_hooks_wanted(project, home, state, person, mode)
    opencode = opencode_hooks_wanted(project, home, state, person, mode)
    if not hooks_in_place(project, home.copy, person, mode, codex, opencode):
        changed = install_hooks(project, home.copy, person, mode, codex, opencode)
        rows = hook_rows(project)
        say(f"Installed the hooks: {sum(1 for r in rows if r['installed'])} of {len(rows)} working folder(s) covered.")
        for line in commit_note(hooks.worktrees(project)[0], changed):
            say(line)
        if codex:
            say(hooks.CODEX_APPROVE)
        if opencode:
            say(hooks.OPENCODE_NOTE.format(plugin=hooks.OPENCODE_PLUGIN_PATH))
    for line in hooks.statusline_sync(project, home.copy):  # whatever is in place: the switch `room` may have changed
        say(line)
    return hook_rows(project)


# ---- the standing sentence that makes a helper say a signed change back ---------------------------------------

SAY_BACK_SENTENCE = ("When the hooks tell you about a signed change, record in one line, with the say-back "
                     "command they name, what the change means for your task.")

DECIDED_SENTENCE = ("When you make a choice or leave out part of what was asked, record it in one line, with the "
                    "decide command the hooks name: what you chose, why, and what over.")

NOTE_SENTENCE = ("When you read something for this project that the team should keep (a page, a thread, a talk, "
                 "another team's entry), save it as a research note with the note command the hooks name, saying "
                 "what it supports, contradicts or concerns.")

# each standing sentence: its key in `start.json`, the words, the line before it is shown, and what it makes helpers do
SENTENCES = (
    ("say_back_sentence", SAY_BACK_SENTENCE, "say-back sentence",
     "A helper records its own one-line reading of a signed change only when the project's instructions "
     "ask it to. This is the sentence:",
     "to make helpers record what a signed change means for them"),
    ("note_sentence", NOTE_SENTENCE, "note sentence",
     "A helper saves what it read as a research note for the team only when the project's instructions "
     "ask it to. This is the sentence:",
     "to make helpers save what they read as research notes"),
    ("decided_sentence", DECIDED_SENTENCE, "decide sentence",
     "A helper records the choices it makes, one line each, only when the project's instructions "
     "ask it to. This is the sentence:",
     "to make helpers record the choices they make"))


def offer_sentences(project: Path, state: dict, which=SENTENCES, filename: str = "CLAUDE.md", suffix: str = "",
                    answer: str | None = None) -> bool:
    """Once per project and sentence (each answer kept in `state` under its key: "added", "declined" or
    "present"): show the standing sentences not yet answered and ask once to put them in the project's
    `filename` (`CLAUDE.md`, or Codex's `AGENTS.md` with `suffix` "_agents" on the keys). Only yes or y adds them, each as its own paragraph, touching nothing else. True when
    `state` changed. Needs a terminal to ask; without one it asks nothing and keeps nothing. An `answer` ("yes" or
    "no") is used as if typed, with or without a terminal, and nothing is asked."""
    todo = [item for item in which if not state.get(item[0] + suffix)]
    if not todo:
        return False
    path = project / filename
    try:
        text = path.read_bytes().decode("utf-8") if path.exists() else None
    except (OSError, UnicodeDecodeError):
        for _key, sentence, label, _intro, _why in todo:
            say(f"Could not read {path}, so the {label} was not offered; add it by hand: {sentence}")
        return False
    flat = " ".join(text.split()) if text is not None else ""
    changed = False
    for key, sentence, *_ in list(todo):
        if text is not None and sentence in flat:   # wrapped or spaced differently by hand
            state[key + suffix] = "present"
            changed = True
    todo = [item for item in todo if not state.get(item[0] + suffix)]
    if not todo:
        return changed
    if answer is None and not (sys.stdin.isatty() and sys.stdout.isatty()):
        for _key, sentence, _label, _intro, why in todo:
            say(f"Not asked (no terminal): {why}, add this sentence to {path}: {sentence}")
        return changed
    many = len(todo) > 1
    for _key, sentence, _label, intro, _why in todo:
        say(intro)
        say(f"  {sentence}")
    what = "these sentences" if many else "this sentence"
    verb = f"Add {what} to" if text is not None else f"Create the file and add {what} to"
    if (answer if answer is not None else ask(f"{verb} {path}? (yes/no) ")).lower() not in ("yes", "y"):
        for key, *_ in todo:
            state[key + suffix] = "declined"
        say(f"Nothing was added. To add {'them' if many else 'it'} by hand later, put "
            f"{'those sentences' if many else 'that sentence'} in {path} as {'their own paragraphs' if many else 'its own paragraph'}.")
        return True
    crlf = (text or "").count("\r\n")
    eol = "\r\n" if crlf > (text or "").count("\n") - crlf else "\n"   # the file's own line ending
    words = (eol * 2).join(item[1] for item in todo) + eol
    if not text:
        new = words
    else:
        ends = text[len(text.rstrip("\r\n")):].count("\n")   # blank lines are kept, never removed
        new = text + ("" if ends >= 2 else eol if ends == 1 else eol * 2) + words
    try:
        path.write_bytes(new.encode("utf-8"))
    except OSError as e:
        raise StartError(f"could not write {path}: {e}; the {'sentences were' if many else 'sentence was'} not added") from None
    for key, *_ in todo:
        state[key + suffix] = "added"
    say(f"Added {'the sentences' if many else 'the sentence'} to {path}. That changed a file in your repo: helpers in "
        "other worktrees see it only once it is committed and in their checkout, and you commit it yourself.")
    return True


def agents_offer_wanted(project: Path, state: dict) -> bool:
    """Whether the standing sentences are also offered in `AGENTS.md`: when Codex hooks are wanted (Codex reads
    it), or when OpenCode is wanted and the project already has one. OpenCode reads `AGENTS.md` and, in a folder
    without one, `CLAUDE.md` instead, so with none the `CLAUDE.md` offer covers it and none is made for it."""
    return state.get("codex_hooks") == "yes" or (state.get("opencode_hooks") == "yes" and (project / "AGENTS.md").exists())


def offer_say_back_sentence(project: Path, state: dict, filename: str = "CLAUDE.md",
                            key: str = "say_back_sentence") -> bool:
    """`offer_sentences` for the say-back and decide sentences without the note sentence (`key` is the
    say-back state key, with "_agents" for `AGENTS.md`)."""
    return offer_sentences(project, state, (SENTENCES[0], SENTENCES[2]), filename, key[len("say_back_sentence"):])


# ---- the closing words ---------------------------------------------------------------------------------

def command_line(home: Home, extra: str = "") -> str:
    """The start command with the home named, so it works pasted into a terminal in any folder."""
    parts = [script_command(START_SCRIPT), "--home", shell_quote(home.root)]
    if extra:
        parts.append(extra)
    return " ".join(parts)


def has_version(copy_root: Path) -> bool | None:
    """Whether the copy's change log already holds a signed Version (read only; the same entries
    the app's list is made from); None when the log cannot be read."""
    try:
        raw = (copy_root / "changes.jsonl").read_bytes().decode("utf-8")
    except FileNotFoundError:
        return False
    except (OSError, UnicodeDecodeError):
        return None
    for line in raw.split("\n")[:-1]:
        try:
            entry = json.loads(line)
            if entry["kind"] in ("own", "received") and entry["record"]["action"]["action"] == "change_of_mind":
                return True
        except (ValueError, KeyError, TypeError):
            continue
    return False


def next_step_line(has: bool | None) -> str:
    if has is None:
        return ("Next, in the app: sign your next change in Talk (the idea's first version, if none is "
                "signed yet). Nothing has been signed for you.")
    if has:
        return "The app is ready for the next change: write and sign it in Talk. Nothing has been signed for you."
    return "Next, in the app: write and sign the idea's first version in Talk. Nothing has been signed for you."


def uncovered_lines(rows) -> list[str]:
    """One line naming each working folder the hooks do not cover yet (a folder on a commit without the shared files)."""
    left = [r["folder"] for r in rows if not r["installed"]]
    if not left:
        return []
    return ["                   not covered yet: " + ", ".join(left)
            + " (it gets the hooks once it takes the commit that has the shared files)"]


def opencode_closing_line(state: dict) -> str:
    have, total = opencode_count(Path(state["project"]))
    # stand-in words (picks page)
    return (f"  OpenCode plugin: {have} of {total} working folders; OpenCode loads it with no approval, "
            "in a session started after the file is there")


def closing_words(home: Home, state: dict, up: int, page: int, rows, github: str | None = None,
                  bridge: int | None = None) -> list[str]:
    copy_root = home.copy
    have = sum(1 for r in rows if r["installed"])
    try:
        claim = hooks.claim_command(copy_root)
    except Exception:
        claim = (f'python -m gatekeeper.hooks claim --copy {shlex.quote(str(copy_root))} '
                 '--choice PART_ID "task title"')
    if github is not None:
        app = ["  The app:         open the desktop app, sign in with GitHub as " + github + ", and confirm changes there"]
    else:
        app = [f"  The app:         http://localhost:{state['port']}/   (make a change at http://localhost:{state['port']}/#/new)"]   # stand-in words (picks page)
    return [
        "",
        f"Ready. The kit is running for {state['person']} on this laptop.",
        "",
        *app,
        f"  up (All-Nighter): running, process id {up}",
        f"  Page server:     running, process id {page}",
        *([f"  Bridge (git):    running, process id {bridge}; the team's plan travels on {state.get('branch_prefix') or LEGACY_PREFIX}* branches of "
           f"{state['git_url']}"] if bridge is not None else []),
        f"  The copy folder: {copy_root}",
        f"  Hooks:           {have} of {len(rows)} working folders of {state['project']} covered now, in {state['mode']} mode",
        *uncovered_lines(rows),
        *([f"  Codex hooks:     {sum(1 for r in rows if (r.get('codex') or {}).get('installed'))} of {len(rows)} "
           "working folders; Codex runs them only after the person approves them in /hooks"]
          if state.get("codex_hooks") == "yes" else []),
        *([opencode_closing_line(state)] if state.get("opencode_hooks") == "yes" else []),
        f"  Logs:            {home.logs}",
        "",
        next_step_line(has_version(copy_root)),
        "",
        "What a helper does next. Before it works, it takes a task, with this command in its working folder:",
        f"  {claim}",
        "A helper's work is recorded only after it has taken a task this way.",
        "",
        f"To stop everything this started (from any folder): {command_line(home, '--stop')}",
        f"After a restart of this laptop, run the same command again (from any folder of {state['project']}): "
        f"{cd_then(state['project'], command_line(home))}",
    ]


# ---- stopping ----------------------------------------------------------------------------------------

def stop_everything(home: Home) -> int:
    """Stop this project's page server and `up` by the rule in CLAUDE.md: the process id from its
    file, only if the file says it is up and `ps` shows that program with this copy folder; then
    SIGTERM. A check that fails stops nothing and says so. Never by name or pattern."""
    if not home.root.is_dir():
        raise StartError(f"nothing was started with this --home ({home.root}); nothing to stop")
    problems = 0
    for label, state_path, finder in (("The page server", home.page, lambda: page_pid(home)),
                                       ("up", home.copy / "state.json", lambda: up_pid(home.copy))):
        try:
            state = read_json(state_path)
        except StartError as e:
            say(f"{label}: {e}; stopped nothing of it")
            problems += 1
            continue
        if not state or state.get("up") is not True:
            say(f"{label}: not running (its file does not say it is up).")
            continue
        pid = finder()
        if pid is None:
            say(f"{label}: its file says it is up, but process {state.get('pid')} is not that program "
                f"running on {home.copy}; stopped nothing of it. If it died, run the start command again.")
            problems += 1
            continue
        try:
            stop_process(pid)
        except ProcessLookupError:
            pass   # it ended between the check and the stop: that is what was asked for
        except OSError as e:
            say(f"{label}: could not stop process id {pid} ({e.strerror or e}); stopped nothing more of it.")
            problems += 1
            continue
        if not wait_until(lambda: pid_gone(pid), STOP_WAIT_SECONDS):
            say(f"{label}: sent it a stop (process id {pid}) but it is still running; stopped nothing more of it.")
            problems += 1
            continue
        if label == "The page server":
            write_json(home.page, {**state, "up": False})
        say(f"{label}: stopped (process id {pid}).")
    if home.bridge.exists():   # git mode: the bridge, stopped by the same rule
        problems += stop_bridge(home)
    return 1 if problems else 0


def stop_up(home: Home) -> None:
    """Stop this copy's `up` by the stop rule in CLAUDE.md (`up_pid`, then SIGTERM, then wait for
    it to exit); a StartError, with how to carry on, if it cannot be."""
    pid = up_pid(home.copy)
    how = f"stop it ({command_line(home, '--stop')}) and run the start command again"
    if pid is None:
        raise StartError(f"`up` is not the program its file says; its new slip is not in force until you {how}")
    try:
        stop_process(pid)
    except ProcessLookupError:
        return
    except OSError as e:
        raise StartError(f"could not stop `up` (process id {pid}: {e.strerror or e}); its new slip is not "
                         f"in force until you {how}") from None
    if not wait_until(lambda: pid_gone(pid), STOP_WAIT_SECONDS):
        raise StartError(f"`up` (process id {pid}) is still running after a stop; its new slip is not in "
                         f"force until you {how}")


# ---- the run -----------------------------------------------------------------------------------------

def _origin_now(project: Path) -> str | None:
    try:
        return project_origin(project)
    except StartError:
        return None


# stand-in words (picks page)
FOLDER_DEFAULT_LINE = ("Your team shares its records through a folder on this laptop. To share through git instead, add a remote to "
                       "this project (git remote add origin ADDRESS) before the first start.")
FOLDER_DEFAULT_LINE_BAD_ORIGIN = ("Your team shares its records through a folder on this laptop. This project's remote address holds a "
                                  "login or token, so it cannot be used for records. Set the remote to the plain address "
                                  "(git remote set-url origin ADDRESS) before the first start to share through git.")


def folder_default_line(project) -> str:
    """The line said when the folder is the default: one about a remote whose address holds a login or token when the
    project has such an `origin`, else the one about adding a remote."""
    try:
        project_origin(Path(project))
    except StartError as e:
        if "holds a password or a token" in str(e):
            return FOLDER_DEFAULT_LINE_BAD_ORIGIN
    return FOLDER_DEFAULT_LINE


def check_given_key(pub_path: Path, given) -> bool:
    """`--owner-key-stdin`: True when `pub_path` (where the owner's public key is kept) is there and is the given key's;
    False when it is not there yet. Another key's file is never overwritten. Nothing reads or writes owner.key."""
    if not pub_path.exists():
        return False
    try:
        same = pub_path.read_text().strip() == base64.b64encode(
            given.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    except OSError:
        same = False
    if not same:
        raise StartError(WORDS["pub_other_key"].format(pub=pub_path))
    return True


def save_given_public(pub_path: Path, given) -> None:
    folder = pub_path.parent
    if not folder.exists():
        folder.mkdir(mode=0o700, parents=True)
        os.chmod(folder, 0o700)
    keys.save_public_key(given.public_key(), pub_path)
    say(WORDS["made_pub"].format(pub=pub_path, key_id=keys.key_id(given.public_key())))


def parse_answers(given: list[str] | None) -> dict:
    """`--answer publish=yes|no` (repeatable, the last one for a key wins) as {key: "yes"|"no"}; anything else is refused."""
    answers = {}
    for item in given or []:
        key, _, value = item.partition("=")
        if key != "publish" or value not in ("yes", "no"):
            raise StartError(WORDS["bad_answer"].format(given=item))
        answers[key] = value
    return answers


def run(args) -> int:
    global GIVEN_OWNER_KEY, GIVEN_ANSWERS
    GIVEN_ANSWERS = parse_answers(args.answer)
    project = project_of(Path.cwd())
    home = Home(Path(args.home).expanduser().resolve() if args.home else default_home(project))
    if args.stop:
        return stop_everything(home)
    if args.events and args.person is None and not (read_json(home.state) or {}).get("person"):
        raise StartError(WORDS["events_need_person"])
    if args.events and args.github is None:
        raise StartError(WORDS["events_need_github"])
    if args.owner_key_stdin:
        try:
            GIVEN_OWNER_KEY = ownerkeyio.read_owner_key(sys.stdin)
        except ownerkeyio.OwnerKeyError as e:
            raise StartError(str(e)) from None
    if args.port is not None:
        check_port(args.port)
    check_wait_seconds(args.wait_seconds)
    key_path = Path(args.key).expanduser().resolve() if args.key else None
    saved = read_json(home.state)

    # -- what this run is about, from the saved state first --
    if args.events and saved and args.person and saved.get("person"):   # the app always passes its own name; the kept one wins
        args.person = saved["person"]
    person = args.person or (saved or {}).get("person")
    if saved and args.person and args.person != saved["person"]:
        raise StartError(f"this project's kit is set up for {saved['person']!r}, so {args.person!r} cannot be "
                         "used with it (the person's slip is bound to the name); nothing was changed")
    if saved and key_path and saved.get("key") and str(key_path) != saved["key"]:   # a judge-owned home keeps its key in the Keychain: no "key"
        raise StartError(f"this project's kit uses the owner key at {saved['key']}, not {key_path}; "
                         "nothing was changed")
    if saved and args.port and args.port != saved["port"]:
        raise StartError(f"this project's page is on port {saved['port']} and keeps it (the passkey is tied "
                         f"to that address), so --port {args.port} cannot be used; nothing was changed")
    if saved and saved.get("project") != str(project):
        raise StartError(f"{home.root} belongs to the project at {saved.get('project')}; nothing was changed")
    if person is None:
        need_terminal("ask your name")
        person = ask("Your name, for the signature on your changes (lowercase, like jonathan): ")
    person = check_person(person)
    if args.key_fingerprint is not None and args.github is None:
        raise StartError("--key-fingerprint goes with --github; nothing was changed")
    if args.github is not None and not githubkeys.is_login(args.github):
        raise StartError(f"{args.github!r} is not a GitHub login (1 to 39 letters, digits and single hyphens); "
                         "nothing was changed")
    if saved:   # a kept answer wins
        share = saved.get("share") or "folder"
    elif args.share:
        share = args.share
    else:
        from . import share as share_mod
        share = share_mod.default_share(project)
        if share == "folder":
            say(folder_default_line(project))
    if saved and args.share and args.share != (saved.get("share") or "folder"):
        raise StartError(f"this project's kit shares through {'git' if saved.get('share') == 'git' else 'a folder'}, "
                         f"so --share {args.share} cannot be used with it; nothing was changed. To change, "
                         "start a new kit with a new --home")
    git = share == "git"
    key_path = key_path or Path((saved or {}).get("key") or default_key_path())
    mode = args.mode or (saved or {}).get("mode") or DEFAULT_MODE
    copy_name = f"{person}{COPY_SUFFIX}"
    helper = f"{copy_name}{HELPER_SUFFIX}"
    if saved and (saved.get("copy") != copy_name or saved.get("helper") != helper):
        raise StartError(f"{home.state} names a different copy; nothing was changed")

    # -- every check before anything is made --
    if (home.copy / "copy.toml").exists() and GIVEN_OWNER_KEY is None and not key_path.exists():
        try:
            made_with = keys.key_id(keys.load_public_key(home.copy / "owner.pub"))
            made_with = f" (key id {made_with})"
        except Exception:
            made_with = ""
        raise StartError(
            f"The copy at {home.copy} exists, but there is no owner key at {key_path}. The copy was made with "
            f"the owner key whose public key file is {home.copy / 'owner.pub'}{made_with}, "
            "and this command will not make a new key for an existing copy, so nothing was changed. Put the key file "
            "back at the saved path above, or start a new copy with a new --home.")
    pub_path = key_path.parent / "owner.pub"
    if GIVEN_OWNER_KEY is not None:
        key_present = check_given_key(pub_path, GIVEN_OWNER_KEY)
        copy_exists = check_copy(home, copy_name, None, GIVEN_OWNER_KEY.public_key())
    else:
        key_present = check_owner_key(key_path, person)
        copy_exists = check_copy(home, copy_name, pub_path if key_present else None)
    upgrade = pending_upgrade(home) if copy_exists else None
    git_url = home_id = None
    prefix = LEGACY_PREFIX
    if git:   # read the origin once, show it, keep it; fetch first and refuse a copy name another home uses
        if saved:
            git_url, home_id = saved["git_url"], saved["home_id"]
            if (now := _origin_now(project)) is not None and not same_repo(now, git_url):
                say(f"Note: the project's origin is now {now}; this kit keeps sharing through {git_url}.")
        else:
            git_url, home_id = project_origin(project), new_home_id()
        git_config = git_settings_step(project, saved)
        kept_prefix = saved.get("branch_prefix") if saved else DEFAULT_PREFIX   # a home made before keeps relate/
        prefix = kept_prefix or LEGACY_PREFIX
        if saved is None:   # only the run that makes the copy; a rerun is not stopped by anything on the remote
            check_copy_name_free(git_url, copy_name, home_id,
                                 "If it is not yours, stop here and start again with another name (--person NAME).",
                                 prefix=prefix)
        if not saved:
            say(f"Git mode: the team's plan will travel on branches named {prefix}<copy> of the project's own "
                f"repository, {git_url} (its `origin`, read once and kept). Anyone who can read that repo can read the plan.")
        publish = publish_step(git_url, (saved or {}).get("publish"), bridge_blocked(home), prefix=prefix)   # public or unknown: asked, once, before anything is pushed
    page_running = page_pid(home)
    if saved:
        port = saved["port"]
        if page_running is None and not port_is_free(port):
            raise StartError(
                f"Port {port} is taken by something else. This project's passkey is tied to "
                f"http://localhost:{port}, so a different port would make every signature fail; nothing was "
                f"changed. Close what uses port {port} and run the same command again.")
    else:
        port = args.port or first_free_port()
        if not port_is_free(port):
            raise StartError(f"port {port} is taken by something else; pick another with --port")

    # -- make --
    home.root.mkdir(parents=True, exist_ok=True)
    os.chmod(home.root, 0o700)
    home.shared.mkdir(exist_ok=True)
    home.logs.mkdir(exist_ok=True)
    if not key_present:
        if GIVEN_OWNER_KEY is not None:
            save_given_public(pub_path, GIVEN_OWNER_KEY)
        else:
            make_owner_key(key_path)
    state = {"version": 1, "project": str(project), "person": person, "copy": copy_name, "helper": helper,
             "port": port, "key": str(key_path), "mode": mode, "home": str(home.root), "copy_dir": str(home.copy),
             "shared": str(home.shared)}
    if git:
        state.update(share="git", home_id=home_id, git_url=git_url, git_config=git_config, git_store=str(home.plan),
                     publish=publish)
        if kept_prefix:
            state["branch_prefix"] = kept_prefix
        write_publish(home, publish)
    for key, *_ in SENTENCES:
        for kept in (key, key + "_agents"):
            if saved and saved.get(kept):
                state[kept] = saved[kept]
    for kept in ("codex_hooks", "opencode_hooks"):
        if saved and saved.get(kept):
            state[kept] = saved[kept]
    if not copy_exists:
        make_copy(home, copy_name, pub_path)
    elif upgrade is not None:
        offer_upgrade(home, key_path, upgrade)
        page_running = page_pid(home)   # stopped for the upgrade: started again below
    copy = Copy.open(home.copy)
    make_graph_once(copy)
    step("copy", "step_copy")
    teamrelease.write_marker(copy, helper, home.shared)   # this laptop's release, for the team to read
    origin = f"http://localhost:{port}"
    person_slip = person_slip_of(copy, person, origin)   # before anything starts or is saved: one for another address stops here
    if saved != state:
        write_json(home.state, state)

    started_page = False
    if page_running is None:
        page_running = start_page_server(home, port, person, project)
        started_page = True
        say(f"Started the page server at {origin}/ (process id {page_running}).")
    step("page", "step_page")

    # -- the passkey and the two slips --
    book, _errors = copy_mod.load_slipbook(copy)
    helper_slip = book.current(helper)
    jobs: list[tuple[str, bytes]] = []   # (what, slip text) to sign together with one passphrase
    if args.github is not None:
        if person_slip is None or person_slip.form == "passkey":
            check_helpers(project, {p for p in (page_running, up_pid(home.copy)) if p}, passkey=False)
        text = github_slip_job(copy, project, person, args.github, person_slip, args.key_fingerprint,
                              git_url, confirmed=bool(args.events and args.key_fingerprint is not None))   # None: same login, nothing to do
        if text is not None:
            jobs.append((person, text))
    elif person_slip is None:
        check_helpers(project, {p for p in (page_running, up_pid(home.copy)) if p})
        url = f"{origin}/#/new"   # the page sends this address on to Talk while Talk is on
        say(f"Next: make your passkey. Open {url} in your browser and choose \"Make a passkey for this laptop\".")
        if args.no_open:
            say("(--no-open: nothing was opened for you.)")
        else:
            open_in_browser(url)
            started_page = False
        say("Waiting for it. Press Ctrl-C to stop; the next run carries on from here.")
        requests = wait_for_admission(copy, person, origin, args.wait_seconds)
        _found, data, _der = choose_admission(requests, lambda: fresh_requests(copy, person, origin))
        text = slips.person_slip_text(person, carrier_public_b64(copy, person), copy.name, data["passkey"],
                                      data["credential"], data["origin"], copy.kinds)
        jobs.append((person, text.encode("utf-8")))
    elif person_slip.form == "github":
        say(f"{person} confirms changes in the desktop app: open it, sign in with GitHub as {person_slip.github}.")
    elif started_page and not args.no_open:
        open_in_browser(f"{origin}/#/new")
    if (text := helper_slip_job(copy, helper, helper_slip)) is not None:
        if helper_slip is not None:
            say(f"The helper's slip in this copy (version {helper_slip.version}) lists other lines than this "
                f"code's list; version {helper_slip.version + 1} will be signed.")
        jobs.append((helper, text))
    if jobs:
        sigs = sign_with_owner_key(key_path, [data for _name, data in jobs])
        for (name, data), sig in zip(jobs, sigs):
            try:
                copy_mod.install_slip(copy, data, sig)
            except slips.SlipError as e:
                raise StartError(f"the slip for {name} was not installed: {e}") from None
            say(f"Signed and installed the slip for {name}.")
    step("slips", "step_slips")

    # -- up, after both slips are in --
    up = up_pid(home.copy)
    if up is not None and jobs:
        say(f"Restarting up (process id {up}) so the new slip is in force.")
        stop_up(home)
        up = None
    if up is None:
        up = start_up(home, copy, helper, project, push_marker_path(home) if git else None)
        say(f"Started up for {helper} (process id {up}).")
    step("up", "step_up")

    # -- the bridge (git mode), after up --
    bridge = None
    if git:
        bridge = bridge_pid(home)
        if bridge is None:
            bridge = start_bridge(home, copy_name, home_id, git_url, git_config, prefix)
            say(f"Started the bridge to {git_url} (process id {bridge}).")

    # -- hooks --
    rows = hooks_step(project, home, state, person, mode)

    changed = offer_sentences(project, state)
    if agents_offer_wanted(project, state):
        changed = offer_sentences(project, state, SENTENCES, "AGENTS.md", "_agents") or changed
    if changed:
        write_json(home.state, state)
    step("hooks", "step_hooks")

    now = copy_mod.load_slipbook(copy)[0].current(person)
    for line in closing_words(home, state, up, page_running, rows, now.github if now is not None and now.form == "github" else None,
                              bridge):
        say(line)
    step("done", "step_done", home=str(home.root), copy=str(home.copy), port=port, project=str(project))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="start",
        description="From a finished ./setup to the kit running for you and your agents. Run it in your "
                    "project's folder. Safe to run again.")
    p.add_argument("--person", metavar="NAME", help="your name (asked once, then kept)")
    p.add_argument("--key", metavar="PATH", help=f"the owner key (default {default_key_path()})")
    p.add_argument("--home", metavar="DIR", help="where this project's copy, shared folder and logs live "
                   "(default under ~/.local/share/%s)" % PRODUCT_NAME)
    p.add_argument("--mode", choices=hooks.MODES, help=f"what the hooks do (default {DEFAULT_MODE}; kept)")
    p.add_argument("--port", type=int, metavar="N", help=f"the page's port on the first run (default: the first "
                   f"free one from {FIRST_PORT}; kept for good)")
    p.add_argument("--github", metavar="LOGIN", help="admit your own person by your GitHub login instead of "
                   "a passkey (you confirm each change in the desktop app); on a person with a passkey it "
                   "offers to switch")
    p.add_argument("--key-fingerprint", metavar="FP", help="with --github: pick the Relate key with this "
                   "fingerprint (when the newest is older than 30 minutes, or there are several)")
    p.add_argument("--share", choices=("folder", "git"), help="how copies swap records: git, on branches of the "
                   "project's own repository (its origin; docs/sync.md; the default when the project has an origin), or a "
                   "shared folder (the folder bridge or a synced folder; the default when it has none); kept")
    p.add_argument("--no-open", action="store_true", help="do not open the browser; just print the address")
    p.add_argument("--wait-seconds", type=float, default=WAIT_PASSKEY_SECONDS, metavar="N",
                   help=f"how long to wait for your passkey (default {WAIT_PASSKEY_SECONDS})")
    p.add_argument("--stop", action="store_true", help="stop this project's page server and up, and nothing else")
    p.add_argument("--events", action="store_true", help="for the desktop app: one JSON object per line on stdout, "
                   "nothing else, and never a question (needs --person and --github)")
    p.add_argument("--answer", action="append", metavar="KEY=yes|no", help="for the desktop app: answer a question "
                   "start would ask, in advance (only publish: may the plan be pushed to a repo anyone can read)")
    p.add_argument("--owner-key-stdin", action="store_true", help="the owner key comes as one line of JSON on stdin "
                   '({"owner_key_pem": ...}); owner.key is never read or written, no passphrase is asked, and the '
                   "public key is saved as owner.pub where it is saved otherwise")
    return p


def main(argv: list[str] | None = None) -> int:
    global EVENTS, GIVEN_OWNER_KEY
    args = build_parser().parse_args(argv)
    try:
        if args.events:
            signal.signal(signal.SIGINT, signal.default_int_handler)   # a background start may have it ignored
            EVENTS = Events()
        return run(args)
    except Asked:
        return 3
    except StartError as e:
        if EVENTS is None:
            print(str(e), file=sys.stderr, flush=True)
        else:
            event("error", text=str(e))
        return 1
    except KeyboardInterrupt:
        if EVENTS is None:
            print(WORDS["stopped"], file=sys.stderr, flush=True)
        else:
            say(WORDS["stopped"])
            event("error", text=WORDS["stopped"])
        return 1
    except Exception as e:   # `--events` keeps its promise that stdout is only events
        if EVENTS is None:
            raise
        event("error", text=f"{type(e).__name__}: {e}")
        return 1
    finally:
        GIVEN_OWNER_KEY = None
        if EVENTS is not None:
            EVENTS.close()
            EVENTS = None


if __name__ == "__main__":
    sys.exit(main())
